#!/usr/bin/env python3
"""FinApp: lokaal overzicht van je uitgaven en vaste lasten.

Start:  python3 app.py        (opent automatisch je browser)
Opties: python3 app.py --port 8765 --db /pad/naar/finapp.db --no-browser

Alles draait op je eigen computer. De server luistert standaard alleen op
127.0.0.1 en er wordt niets naar internet verstuurd. Alleen Python 3.9+
(standaard op macOS) is nodig; er zijn geen extra pakketten.
"""
import argparse
import base64
import contextlib
import errno
import functools
import gzip
import hmac
import io
import ipaddress
import itertools
import json
import math
import re
import os
import secrets
import shlex
import shutil
import socketserver
import sqlite3
import stat
import sys
import tempfile
import threading
import time
import traceback
import unicodedata
import webbrowser
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import engine  # noqa: E402
import mortgage  # noqa: E402
import parsers  # noqa: E402
import rules as default_rules  # noqa: E402
import version as app_version  # noqa: E402

STATIC = HERE / "static"


def _code_hash():
    """Codehash van deze installatie, één keer per proces berekend."""
    global _CODE_HASH
    if _CODE_HASH is None:
        _CODE_HASH = app_version.code_hash()
    return _CODE_HASH


_CODE_HASH = None

_COMMIT_RE = re.compile(r"[0-9a-f]{40}")


def build_info(env=None):
    """Is dit een ontwikkelversie? Het Dockerfile zet FINAPP_BUILD_VERSION en
    FINAPP_BUILD_REVISION. Wijkt de versie af van app/version.py (zoals 'dev'
    bij het image :dev of bij zelf bouwen), dan is het geen release. De
    commit alleen als het een echte commit-hash is (niet 'unknown').
    Zonder Docker ontbreken de variabelen: dan geen ontwikkelversie."""
    env = os.environ if env is None else env
    built = (env.get("FINAPP_BUILD_VERSION") or "").strip()
    rev = (env.get("FINAPP_BUILD_REVISION") or "").strip().lower()
    dev = bool(built) and built != app_version.VERSION
    commit = rev if dev and _COMMIT_RE.fullmatch(rev) else None
    return {"dev": dev, "commit": commit}


def version_lines(build, code_hash):
    """De regels bij het starten over versie en codehash."""
    if not build["dev"]:
        return ["FinApp %s, codehash %s" % (app_version.VERSION, code_hash)]
    name = "ontwikkelversie (%s)" % build["commit"][:7] if build["commit"] else "ontwikkelversie"
    return ["FinApp %s, codehash %s" % (name, code_hash),
            "Alleen om te testen, met een kopie van je database: een ontwikkelversie "
            "kan onaf zijn en hoort bij geen release."]


def default_db_path():
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / "FinApp"
    else:
        base = Path.home() / ".finapp"
    return base / "finapp.db"


SCHEMA = """
CREATE TABLE IF NOT EXISTS transactions (
    uid TEXT PRIMARY KEY, source TEXT, account TEXT, date TEXT, amount INTEGER,
    counterparty TEXT, counterparty_iban TEXT, description TEXT, tx_type TEXT,
    creditor_id TEXT, mandate_id TEXT, cardholder TEXT, foreign_amt TEXT,
    merchant_key TEXT, import_id INTEGER, country TEXT DEFAULT '',
    reversal INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_tx_date ON transactions(date);
CREATE TABLE IF NOT EXISTS imports (
    id INTEGER PRIMARY KEY AUTOINCREMENT, filename TEXT, source TEXT,
    imported_at TEXT, added INTEGER, duplicates INTEGER, date_from TEXT, date_to TEXT
);
CREATE TABLE IF NOT EXISTS tx_overrides (uid TEXT PRIMARY KEY, category TEXT);
CREATE TABLE IF NOT EXISTS merchant_rules (key TEXT PRIMARY KEY, category TEXT);
CREATE TABLE IF NOT EXISTS recurring_overrides (key TEXT PRIMARY KEY, state TEXT);
CREATE TABLE IF NOT EXISTS categories (name TEXT PRIMARY KEY, kind TEXT, color TEXT, sort INTEGER);
CREATE TABLE IF NOT EXISTS settings (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS tx_flags (uid TEXT PRIMARY KEY, exclude INTEGER);
CREATE TABLE IF NOT EXISTS vacations (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, start TEXT, end TEXT);
CREATE TABLE IF NOT EXISTS balances (account TEXT, date TEXT, kind TEXT, amount INTEGER, PRIMARY KEY (account, date, kind));
CREATE TABLE IF NOT EXISTS assets (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, side TEXT, sort INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS valuations (asset_id INTEGER, date TEXT, value INTEGER, PRIMARY KEY (asset_id, date));
CREATE TABLE IF NOT EXISTS labels (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE, color TEXT, archived_at TEXT);
CREATE TABLE IF NOT EXISTS tx_labels (uid TEXT, label_id INTEGER, PRIMARY KEY (uid, label_id));
CREATE TABLE IF NOT EXISTS mortgage_parts (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, principal INTEGER,
    rate REAL, term_months INTEGER, start TEXT, kind TEXT);
CREATE TABLE IF NOT EXISTS mortgage_rates (part_id INTEGER, date TEXT, rate REAL, PRIMARY KEY (part_id, date));
CREATE TABLE IF NOT EXISTS mortgage_corrections (part_id INTEGER, date TEXT, balance INTEGER, PRIMARY KEY (part_id, date));
CREATE TABLE IF NOT EXISTS own_rules (id INTEGER PRIMARY KEY AUTOINCREMENT, mode TEXT NOT NULL DEFAULT 'contains',
    pattern TEXT NOT NULL, category TEXT NOT NULL, source TEXT NOT NULL DEFAULT '', sign TEXT NOT NULL DEFAULT '',
    sort INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS error_log (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL,
    code TEXT NOT NULL, method TEXT NOT NULL, route TEXT NOT NULL, error_type TEXT NOT NULL,
    message TEXT NOT NULL DEFAULT '', traceback TEXT NOT NULL, version TEXT NOT NULL DEFAULT '');
"""



class DatabaseFout(Exception):
    """De database kan niet worden geopend of omgezet; de tekst is bedoeld voor de gebruiker."""


class InvoerFout(ValueError):
    """Invoer die de gebruiker moet aanpassen: een 400 met deze tekst (#65).
    Elke andere uitzondering is een fout in de code en geeft een 500."""


# ---------------------------------------------------------------- back-up (#17)
# Plan: docs/plans/2026-12-24-backup-downloaden-en-terugzetten.md

class BackupFout(Exception):
    """Een back-up kon niet worden gemaakt; de tekst is bedoeld voor de gebruiker."""


# Statuscodes van sqlite3_backup_step die Python aan de progress-callback
# doorgeeft. Python 3.9 en 3.10 hebben er geen constanten voor.
SQLITE_OK, SQLITE_BUSY, SQLITE_LOCKED, SQLITE_DONE = 0, 5, 6, 101

COPY_STEP = 256             # pagina's per stap van Connection.backup()
COPY_DEADLINE = 120.0       # seconden dat een kopie hooguit mag duren, ook wachtend op een slot
COPY_BUSY_TIMEOUT = 0.2     # seconden busy-timeout van de verbindingen van een kopie

BUSY_MESSAGE = "De database bleef te lang bezet. Probeer het over enkele ogenblikken opnieuw."

COPY_DONE = "gekopieerd"
COPY_NOT = "niet gekopieerd"
COPY_UNCERTAIN = "onzeker"


class CopyFout(Exception):
    """copy_db is mislukt. outcome is COPY_NOT (er is zeker niets in het doel
    vastgelegd) of COPY_UNCERTAIN (niet vast te stellen); cause is de
    oorspronkelijke fout."""

    def __init__(self, outcome, cause):
        super().__init__("%s: %s" % (type(cause).__name__, cause))
        self.outcome = outcome
        self.cause = cause


def copy_db(src, dst, deadline, clock=time.monotonic, step=COPY_STEP, busy_timeout=COPY_BUSY_TIMEOUT,
            immutable=False):
    """Kopieert de database src naar dst (paden) met Connection.backup(), in
    stappen, op eigen verbindingen die altijd weer sluiten. Beide moeten al
    bestaan: src gaat open met mode=ro en dst met mode=rw, zodat er nooit
    een lege database wordt aangemaakt als een bestand ontbreekt. immutable:
    src is een geüpload bestand; SQLite maakt er dan geen -wal of -shm bij. deadline
    is een tijdstip van clock (monotoon); een stap die al loopt, kan de
    deadline iets overschrijden. Geeft COPY_DONE terug of gooit CopyFout.

    Python roept na elke sqlite3_backup_step de progress-callback aan met de
    status van die stap (nagelezen in de broncode van 3.9 tot en met 3.12).
    Gooit de callback, dan breekt Python af met sqlite3_backup_finish; dat
    draait alleen een kopie terug die nog niet is vastgelegd. Na SQLITE_DONE
    is de kopie al vastgelegd: daarom gooit de callback alleen bij OK, BUSY
    of LOCKED, en nooit bij een andere status. remaining == 0 bewijst niets."""
    seen = {"done": False, "called": False}
    ours = []

    def progress(status, remaining, total):
        seen["called"] = True
        if status == SQLITE_DONE:
            seen["done"] = True
            return
        if status in (SQLITE_OK, SQLITE_BUSY, SQLITE_LOCKED) and clock() > deadline:
            e = TimeoutError("de database bleef te lang bezet")
            ours.append(e)
            raise e

    s = d = None
    try:
        s = sqlite3.connect(_db_uri(src, "ro", immutable), uri=True, timeout=busy_timeout)
        d = sqlite3.connect(_db_uri(dst, "rw"), uri=True, timeout=busy_timeout)
        s.backup(d, pages=step, progress=progress)
        return COPY_DONE
    except Exception as e:
        if seen["done"]:
            return COPY_DONE
        if (ours and e is ours[0]) or not seen["called"]:
            raise CopyFout(COPY_NOT, e) from e
        raise CopyFout(COPY_UNCERTAIN, e) from e
    finally:
        for c in (d, s):
            if c is not None:
                c.close()


def seal_copy(path):
    """Maakt van een kopie een losstaand bestand (journal_mode DELETE) en
    controleert haar; voor de download en de kopie vóór terugzetten."""
    with contextlib.closing(sqlite3.connect(_db_uri(path, "rw"), uri=True)) as c:
        c.execute("PRAGMA journal_mode=DELETE")
        if c.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise sqlite3.DatabaseError("de kopie is beschadigd")


def _db_uri(path, mode, immutable=False):
    """SQLite-URI voor een bestaand bestand; mode 'ro' of 'rw' maakt nooit een bestand aan."""
    return "%s?mode=%s%s" % (Path(path).resolve().as_uri(), mode, "&immutable=1" if immutable else "")


# Tijdelijke bestanden staan naast de database, met de volledige naam van de
# database ervoor: finapp.db.tmp-<doel>-<8 tekens>. Zo raakt het opruimen
# geen bestanden van een andere database in dezelfde map. Twee FinApps
# tegelijk op dezelfde database worden niet ondersteund; daar beschermt dit
# niet tegen. In Docker is /tmp een tmpfs in het geheugen; de map van de
# database niet.
TMP_KINDS = ("download", "upload", "work", "new", "backup")
_SIDECARS = ("-wal", "-shm", "-journal")


def tmp_file(db_path, kind):
    """Een nieuw, leeg tijdelijk bestand (rechten 0600) naast de database;
    geeft het pad terug. De descriptor van mkstemp gaat direct dicht; lukt
    dat niet, dan gaat het bestand meteen weer weg."""
    db_path = Path(db_path)
    fd, name = tempfile.mkstemp(dir=str(db_path.parent), prefix="%s.tmp-%s-" % (db_path.name, kind))
    try:
        os.close(fd)
    except BaseException:
        remove_tmp(name)
        raise
    return Path(name)


def remove_tmp(path):
    """Verwijdert een tijdelijk bestand met de -wal, -shm en -journal die
    SQLite ernaast kan hebben gemaakt. Gooit nooit, zodat een fout bij het
    opruimen een oorspronkelijke fout niet verdringt; een bestand dat er niet
    is, is goed, een ander probleem komt op stderr."""
    for p in [str(path)] + [str(path) + x for x in _SIDECARS]:
        try:
            os.unlink(p)
        except FileNotFoundError:
            pass
        except OSError as e:
            print("FinApp: tijdelijk bestand %s niet opgeruimd (%s)" % (p, e.strerror or e), file=sys.stderr)


def tmp_pattern(db_path, kinds=TMP_KINDS):
    """De namen van tijdelijke bestanden: mkstemp kiest 8 tekens uit a-z, 0-9 en _."""
    return re.compile(r"%s\.tmp-(?:%s)-[a-z0-9_]{8}(?:-wal|-shm|-journal)?" % (
        re.escape(Path(db_path).name), "|".join(re.escape(k) for k in kinds)))


def cleanup_tmp(db_path, kinds=TMP_KINDS):
    """Ruimt bij het starten tijdelijke bestanden van een afgebroken proces op:
    alleen gewone bestanden naast de database die precies op het patroon
    passen. Migratieback-ups en andere bestanden blijven altijd staan. Geeft
    de verwijderde namen terug."""
    db_path = Path(db_path)
    pat = tmp_pattern(db_path, kinds)
    removed = []
    try:
        names = os.listdir(str(db_path.parent))
    except OSError:
        return removed
    for n in sorted(names):
        if not pat.fullmatch(n):
            continue
        p = db_path.parent / n
        try:
            if stat.S_ISREG(os.lstat(str(p)).st_mode):
                os.unlink(str(p))
                removed.append(n)
        except OSError as e:
            print("FinApp: tijdelijk bestand %s niet opgeruimd (%s)" % (p, e.strerror or e), file=sys.stderr)
    return removed


# Eigen herkenningsregels (#50): alleen letterlijk zoeken ('contains').
OWN_RULE_MIN = 2            # tekens na normaliseren
OWN_RULE_MAX = 100          # tekens, zonder witruimte aan de randen
OWN_RULE_SOURCES = ("", "bank", "amex")
OWN_RULE_SIGNS = ("", "in", "out")
# Hypotheekpatroon (#104): ook letterlijk zoeken, met | als "of".
MORTGAGE_MATCH_DEFAULT = "HYPOTHE"
MORTGAGE_MATCH_MAX = 500    # tekens, zonder witruimte aan de randen
# de datumgrenzen gelden voor alle invoer, niet alleen de hypotheek (#124)
MORTGAGE_DATE_MIN, MORTGAGE_DATE_MAX = parsers.DATE_MIN, parsers.DATE_MAX
PART_GONE = "Dit leningdeel bestaat niet meer; ververs de pagina"
RULES_MAX_BODY = 64 * 1024  # grootte van een verzoek aan /api/rules
CHANGED_EXAMPLES = 10       # zo veel gewijzigde transacties toont Testen


def rule_categories(catalog):
    """De categorieën die een eigen regel mag kiezen: de hele catalogus,
    behalve categorieën die alleen per transactie gelden (TX_ONLY)."""
    return [c["name"] for c in catalog if c["name"] not in default_rules.TX_ONLY]


def validate_own_rule(rule, allowed):
    """Controleert een eigen regel en geeft de opgeschoonde velden terug.
    'allowed' zijn de toegestane categorieën (rule_categories). Gebruikt bij
    toevoegen, bewerken, testen en laden. Geeft een InvoerFout met een
    melding voor de gebruiker."""
    if not isinstance(rule, dict):
        raise InvoerFout("Ongeldige regel")

    def text(key, default=""):
        # de standaardwaarde alleen als het veld ontbreekt; null is ongeldig
        if key not in rule:
            return default
        v = rule[key]
        if not isinstance(v, str):
            raise InvoerFout("Ongeldige waarde voor %s" % key)
        return v

    if text("mode", "contains") != "contains":
        raise InvoerFout("Een eigen regel zoekt op tekst die in de tegenpartij of omschrijving voorkomt")
    # opgeslagen zonder witruimte aan de randen; de grenzen gelden voor de
    # genormaliseerde tekst, waarop ook gezocht wordt
    pattern = text("pattern").strip()
    norm = engine.normalize_text(pattern)
    if len(norm) < OWN_RULE_MIN:
        raise InvoerFout("De tekst van een regel heeft minstens %d tekens" % OWN_RULE_MIN)
    if len(norm) > OWN_RULE_MAX or len(pattern) > 4 * OWN_RULE_MAX:
        raise InvoerFout("De tekst van een regel is hooguit %d tekens" % OWN_RULE_MAX)
    category = text("category")
    if category in default_rules.TX_ONLY:
        raise InvoerFout("%s kies je per transactie, niet met een regel" % category)
    if category not in allowed:
        raise InvoerFout("Onbekende categorie")
    source, sign = text("source"), text("sign")
    if source not in OWN_RULE_SOURCES:
        raise InvoerFout("Kies als bron bank, Amex of beide")
    if sign not in OWN_RULE_SIGNS:
        raise InvoerFout("Kies als richting af, bij of beide")
    return {"mode": "contains", "pattern": pattern, "category": category, "source": source, "sign": sign}


def mortgage_terms(pattern):
    """De zoekteksten van het hypotheekpatroon (#104): het patroon opgedeeld
    bij |, elk deel genormaliseerd zoals bij de eigen regels (engine.normalize_text).
    Lege delen vallen weg; zonder terugval, dus een leeg patroon geeft []."""
    return [t for t in (engine.normalize_text(p) for p in str(pattern or "").split("|")) if t]


def _migrate_1(c):
    """Wat de app tot versie 1 bij elke start deed."""
    cols = {r[1] for r in c.execute("PRAGMA table_info(transactions)")}
    if "country" not in cols:
        c.execute("ALTER TABLE transactions ADD COLUMN country TEXT DEFAULT ''")
    # plaatsnaam in het naamveld van kaartbetalingen herstellen
    for r in c.execute("SELECT uid, counterparty, description FROM transactions "
                       "WHERE source='bank' AND merchant_key NOT LIKE 'INC|%'").fetchall():
        fixed = parsers.card_merchant(r["counterparty"], r["description"])
        if fixed:
            c.execute("UPDATE transactions SET counterparty=?, merchant_key=? WHERE uid=?",
                      (fixed.strip(), parsers.normalize_name(fixed), r["uid"]))


# Omzettingen van bestaande gegevens, op volgorde: functie n brengt de database van versie n-1
# naar versie n (PRAGMA user_version). Elke functie draait één keer, in een transactie, nadat
# er een back-up is gemaakt. SCHEMA is dan al toegepast, dus nieuwe tabellen bestaan al (leeg).
# Een nieuwe tabel hoort in SCHEMA; een nieuwe kolom of een wijziging van bestaande gegevens is
# een nieuwe functie hier, met de kolom ook in SCHEMA voor nieuwe databases. Pas een functie
# die op main staat nooit meer aan: databases die haar al hebben gehad, zien de wijziging niet.
# Standaardcategorieën tot en met versie 1 (bevroren, #95), plus de naam die
# de oude RENAMES nog omzette.
_V1_DEFAULTS = (
    "Wonen", "Energie & water", "Telecom & internet", "Verzekeringen", "Zorg & apotheek",
    "Leningen & studieschuld", "Belastingen & overheid", "Software & abonnementen", "Streaming & media",
    "Boodschappen", "Horeca & uit eten", "Auto, laden & parkeren", "Openbaar vervoer", "Reizen & vakantie",
    "Winkelen", "Huis & tuin", "Persoonlijke verzorging", "Sport & wellness", "Huisdieren",
    "Cadeaus & attenties", "Beroep & lidmaatschappen", "Cultuur & uitjes", "Hobby & spellen",
    "Loterijen & goede doelen", "Bank- & kaartkosten", "Creditcard ICS (ongespecificeerd)",
    "Creditcard Amex (ongespecificeerd)", "Contant geld", "Betalingen aan personen", "Overig", "Salaris",
    "Schenkingen & giften", "Terugbetalingen (Tikkie e.d.)", "Overige inkomsten", "Interne overboeking",
    "Creditcard aflossing", "Vermogen & beleggen", "Aflossing hypotheek", "Kinderen & school",
)
# Standaardcategorieën van versie 2 met hun soort (bevroren).
_V2_KINDS = dict(
    [(n, "expense") for n in (
        "Huur & hypotheek", "VvE & servicekosten", "Energie", "Water", "Telecom & internet",
        "Gemeentelijke belastingen", "Huis & tuin", "Laden & tanken", "Parkeren", "Auto & onderhoud",
        "Openbaar vervoer & taxi", "Boodschappen", "Persoonlijke verzorging", "Huisdieren", "Zorgverzekering",
        "Zorgkosten", "Tandarts", "Brillen & lenzen", "Software & apps", "Streaming", "Kranten & tijdschriften",
        "Boeken & luisterboeken", "Uit eten & drinken", "Bezorging & afhaal", "Cultuur & uitjes",
        "Sport & wellness", "Hobby & spellen", "Reizen", "Overnachtingen", "Uitgaven op vakantie",
        "Verzekeringen", "Leningen & studieschuld", "Belastingen & overheid", "Bank- & kaartkosten", "Winkelen",
        "Cadeaus & attenties", "Goede doelen", "Loterijen", "Beroep & lidmaatschappen", "Overig",
        "Betalingen aan personen", "Contant geld", "Creditcard (ongespecificeerd)")]
    + [(n, "income") for n in (
        "Salaris", "Belastingdienst & toeslagen", "Rente & dividend", "Terugbetalingen (Tikkie e.d.)",
        "Schenkingen & giften", "Overige inkomsten")]
    + [(n, "transfer") for n in (
        "Interne overboeking", "Creditcard aflossing", "Sparen & beleggen", "Aflossing hypotheek")])
# Oude naam -> nieuwe naam voor handmatige keuzes en tegenpartij-regels (bevroren).
_V2_RENAMES = (
    ("Wonen", "Huur & hypotheek"), ("Energie & water", "Energie"), ("Auto, laden & parkeren", "Auto & onderhoud"),
    ("Openbaar vervoer", "Openbaar vervoer & taxi"), ("Zorg & apotheek", "Zorgkosten"),
    ("Software & abonnementen", "Software & apps"), ("Streaming & media", "Streaming"),
    ("Horeca & uit eten", "Uit eten & drinken"), ("Reizen & vakantie", "Uitgaven op vakantie"),
    ("Loterijen & goede doelen", "Goede doelen"), ("Vermogen & beleggen", "Sparen & beleggen"),
    ("Creditcard ICS (ongespecificeerd)", "Creditcard (ongespecificeerd)"),
    ("Creditcard Amex (ongespecificeerd)", "Creditcard (ongespecificeerd)"),
    ("Kinderen & school", "Cadeaus & attenties"),
)


def _migrate_2(c):
    """Vaste categorieën in hoofdgroepen (#95): de standaardcategorieën komen
    voortaan uit de code. Eigen categorieën blijven; heet er een als een nieuwe
    standaardcategorie met een andere soort, dan krijgt hij een vrije naam,
    zodat geen boeking anders gaat meetellen. Daarna gaan handmatige keuzes en
    tegenpartij-regels naar de nieuwe namen en verdwijnen de oude
    standaardrijen uit de tabel."""
    old = set(_V1_DEFAULTS)
    taken = old | set(_V2_KINDS)
    taken |= {r[0] for r in c.execute("SELECT name FROM categories")}
    taken |= {r[0] for r in c.execute("SELECT category FROM tx_overrides WHERE category IS NOT NULL")}
    taken |= {r[0] for r in c.execute("SELECT category FROM merchant_rules WHERE category IS NOT NULL")}
    renamed = []
    own = c.execute("SELECT name, kind FROM categories ORDER BY name").fetchall()
    for name, kind in own:
        if name in old or name not in _V2_KINDS:
            continue
        if kind == _V2_KINDS[name]:
            c.execute("DELETE FROM categories WHERE name=?", (name,))
            continue
        new, n = "%s (eigen)" % name, 1
        while new in taken:
            n += 1
            new = "%s (eigen %d)" % (name, n)
        taken.add(new)
        c.execute("UPDATE categories SET name=? WHERE name=?", (new, name))
        c.execute("UPDATE tx_overrides SET category=? WHERE category=?", (new, name))
        c.execute("UPDATE merchant_rules SET category=? WHERE category=?", (new, name))
        renamed.append([name, new])
    for a, b in _V2_RENAMES:
        c.execute("UPDATE tx_overrides SET category=? WHERE category=?", (b, a))
        c.execute("UPDATE merchant_rules SET category=? WHERE category=?", (b, a))
    c.executemany("DELETE FROM categories WHERE name=?", [(n,) for n in sorted(old)])
    if renamed:
        c.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", ("renamed_categories", json.dumps(renamed)))


def _migrate_3(c):
    """Kolom reversal (#153): 1 voor een terugboeking (RvslInd in CAMT.053),
    zodat de indeling de richting van de oorspronkelijke boeking kan nemen.
    Bestaande transacties krijgen 0: RvslInd is nooit opgeslagen, dus een
    eerder ingelezen terugboeking is niet meer te herkennen."""
    cols = {r[1] for r in c.execute("PRAGMA table_info(transactions)")}
    if "reversal" not in cols:
        c.execute("ALTER TABLE transactions ADD COLUMN reversal INTEGER NOT NULL DEFAULT 0")


def _migrate_4(c):
    """Kolom archived_at in labels (#174): de datum (JJJJ-MM-DD) waarop een
    project is afgerond, of NULL zolang het open is. Bestaande labels blijven
    open; staat de kolom er al, dan blijft een waarde erin zoals hij is."""
    cols = {r[1] for r in c.execute("PRAGMA table_info(labels)")}
    if "archived_at" not in cols:
        c.execute("ALTER TABLE labels ADD COLUMN archived_at TEXT")


MIGRATIONS = [_migrate_1, _migrate_2, _migrate_3, _migrate_4]
# Een nieuwe omzetting vraagt ook (#17): een regel in REQUIRED_TABLES, en
# breidt AUTH_WORK uit als ze een handeling of functie gebruikt die daar
# nog niet in staat (de hersteltest in tests/test_backup.py merkt dat op).


class MigratieFout(Exception):
    """Omzetting naar version is mislukt en teruggedraaid; cause is de oorspronkelijke fout."""

    def __init__(self, version, cause):
        super().__init__("%s: %s" % (type(cause).__name__, cause))
        self.version = version
        self.cause = cause


def apply_migrations(c, version):
    """SCHEMA en daarna de omzettingen vanaf version, elk in een eigen
    transactie (c met isolation_level=None). Bij het starten en bij het
    terugzetten van een back-up (#17). Mislukt een omzetting, dan wordt die
    teruggedraaid en volgt MigratieFout."""
    c.executescript(SCHEMA)
    for v in range(version + 1, len(MIGRATIONS) + 1):
        c.execute("BEGIN IMMEDIATE")
        try:
            MIGRATIONS[v - 1](c)
            c.execute("PRAGMA user_version = %d" % v)
            c.execute("COMMIT")
        except Exception as e:
            if c.in_transaction:
                c.execute("ROLLBACK")
            raise MigratieFout(v, e) from e


MORTGAGE_CAT = "Huur & hypotheek"   # waar de hypotheektermijn onder valt (#95)

HOME_NAME_MAX = 40      # tekens in een plaatsnaam van het woongebied
HOME_LIST_MAX = 200     # plaatsen per lijst

LABEL_COLORS = ["#3a6fb3", "#c46a24", "#2e8b57", "#8f3f71", "#b8860b", "#56a3a6", "#9d4b4b", "#6b6fb3"]


def _month_end(key):
    y, m = int(key[:4]), int(key[5:7])
    nxt = date(y + (m == 12), 1 if m == 12 else m + 1, 1)
    return (nxt - timedelta(days=1)).isoformat()


def _months(a, b):
    out, (y, m) = [], (int(a[:4]), int(a[5:7]))
    while "%04d-%02d" % (y, m) <= b:
        out.append("%04d-%02d" % (y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


# ---------------------------------------------------------------- invoer (#65)
SQLITE_INT_MIN, SQLITE_INT_MAX = -2 ** 63, 2 ** 63 - 1
_SURROGATE_RE = re.compile(r"[\ud800-\udfff]")


def _field(body, name, kind, required=True):
    """Een veld uit een verzoek, alleen op aanwezigheid en eenvoudig type
    gecontroleerd; de inhoud controleert de aanroeper. kind: str, bool, int
    (ook cijfertekst; nooit bool, en binnen het bereik van SQLite), list
    (alleen een lijst van tekst) of een tuple van typen. Ontbreekt het veld
    of is het null, dan None, of een InvoerFout als het verplicht is."""
    v = body.get(name)
    if v is None and not required:
        return None
    if kind is int and isinstance(v, str) and re.fullmatch(r"[ \t]*[+-]?[0-9]{1,19}[ \t]*", v):
        v = int(v)
    if kind is int:
        ok = isinstance(v, int) and not isinstance(v, bool) and SQLITE_INT_MIN <= v <= SQLITE_INT_MAX
    elif kind is list:
        ok = isinstance(v, list) and all(isinstance(x, str) for x in v)
    else:
        kinds = kind if isinstance(kind, tuple) else (kind,)
        ok = isinstance(v, kinds) and (bool in kinds or not isinstance(v, bool))
    if not ok:
        raise InvoerFout("Ongeldig verzoek: veld %s ontbreekt of is ongeldig" % name)
    return v


def _valid_text(obj):
    """Geen losse surrogaten (zoals \\ud800 in JSON) in tekst of sleutels: die
    zijn niet als UTF-8 te versturen, dus eenmaal opgeslagen zou /api/data
    blijvend mislukken."""
    stack = [obj]
    while stack:
        x = stack.pop()
        if isinstance(x, str):
            if _SURROGATE_RE.search(x):
                return False
        elif isinstance(x, list):
            stack.extend(x)
        elif isinstance(x, dict):
            stack.extend(x)
            stack.extend(x.values())
    return True


_THOUSANDS_RE = re.compile(r"[1-9]\d{0,2}(?:\.\d{3})+")
_SPACED_RE = re.compile(r"[1-9]\d{0,2}(?:\s\d{3})+")


def _cents(v):
    """Bedrag uit een invoerveld naar centen, zonder float. De komma is het
    decimaalteken; punten in groepen van drie scheiden duizendtallen
    (450.000), een andere punt is een decimaalteken (12.5). Spaties mogen
    alleen tussen groepen van drie vóór de komma (1 234,56, 100 200); een
    andere spatie (12 5) wordt geweigerd. Hoogstens twee cijfers achter de
    komma, ook geen nullen: 0,280 of 250,000 kan een typfout zijn of
    Engelse notatie, en wordt dus geweigerd in plaats van gegokt. Een punt
    met drie cijfers erachter is de Nederlandse notatie voor duizendtallen:
    2.500 is tweeduizend vijfhonderd. Een kommagetal (float) als invoer
    wordt geweigerd; de app stuurt bedragen als tekst."""
    if isinstance(v, (bool, float)):
        raise InvoerFout("Bedrag %r moet als tekst worden doorgegeven" % (v,))
    raw = str(v).strip()
    s = raw.replace("\u20ac", "").strip()
    sign = s[:1] if s[:1] in ("+", "-") else ""
    s = s[len(sign):].strip()
    if re.search(r"\s", s):
        head, comma, tail = s.partition(",")
        if not _SPACED_RE.fullmatch(head) or re.search(r"\s", tail):
            raise InvoerFout("Bedrag '%s' is niet eenduidig te lezen" % raw)
        s = re.sub(r"\s", "", head) + comma + tail
    if "," in s:
        whole, _, dec = s.partition(",")
        if "." in whole:
            if not _THOUSANDS_RE.fullmatch(whole):
                raise InvoerFout("Bedrag '%s' is niet eenduidig te lezen" % raw)
            whole = whole.replace(".", "")
        s = whole + "." + dec
    elif _THOUSANDS_RE.fullmatch(s):
        s = s.replace(".", "")          # 450.000 = vierhonderdvijftigduizend
    m = re.fullmatch(r"(\d*)(?:\.(\d*))?", s)
    if not m or not (m.group(1) or m.group(2)):
        raise InvoerFout("Bedrag '%s' is geen getal" % raw)
    whole, dec = m.group(1) or "0", m.group(2) or ""
    if len(dec) > 2:
        raise InvoerFout("Bedrag '%s' heeft meer dan twee cijfers achter de komma" % raw)
    whole = whole.lstrip("0") or "0"    # eerst normaliseren: int() weigert heel lange reeksen zelf
    if len(whole) > 15:
        raise InvoerFout("Bedrag '%s' is te groot" % raw)
    cents = int(whole) * 100 + int((dec + "00")[:2])
    if cents >= parsers.CENTS_MAX:
        raise InvoerFout("Bedrag '%s' is te groot" % raw)
    return -cents if sign == "-" else cents


def _in_container():
    """True als FinApp in een container draait: Docker maakt /.dockerenv aan,
    Podman /run/.containerenv."""
    return os.path.exists("/.dockerenv") or os.path.exists("/run/.containerenv")


class StoreLock:
    """Store.lock. Voor een schrijfactie uit de handler (begin_write): is er sinds haar
    begin een back-up teruggezet (#17), dan een 409 zonder iets uit te voeren."""

    def __init__(self, store):
        self._lock = threading.Lock()
        self._store = store
        self.acquire, self.release, self.locked = self._lock.acquire, self._lock.release, self._lock.locked

    def __enter__(self):
        self._lock.acquire()
        st = self._store
        gen = getattr(st._writer, "generation", None)
        # begonnen tijdens een terugzetting telt ook: dan kan de generatie al de nieuwe zijn
        if gen is not None and (gen != st.generation or st.restoring.is_set() or st._writer.restoring):
            self._lock.release()
            raise RestoreFout(R_RESTORED_MEANWHILE, 409, reason="restored_meanwhile")
        return self

    def __exit__(self, *exc):
        self._lock.release()


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self._check_writable()
        self.lock = StoreLock(self)
        self.clock = time.monotonic     # voor deadlines; in de tests te vervangen
        self.now = datetime.now         # voor namen van back-ups; in de tests te vervangen
        self.migrated_from = None       # versie van voor het omzetten, als er bij deze start is omgezet
        self.backup_path = None
        # #17 zet deze vlag tijdens het terugzetten; het foutenlog schrijft dan
        # alleen naar stderr (zie ErrorLog)
        self.restoring = threading.Event()
        self.errors = ErrorLog(self)
        # #17: revisie (§5 van het plan) en generatie (+1 bij elke vervanging).
        # gen_token gaat mee in /api/data en wisselt met elke generatie, ook bij
        # een herstart: een POST met een ander token komt van een oude pagina.
        # De vlag restoring, generatie en token veranderen alleen onder
        # _rev_lock, zodat begin_write ze in één keer meet.
        self._rev_lock = threading.Lock()
        self._writer = threading.local()
        self.revision = self.writes_in_flight = self.generation = 0
        self.gen_token = secrets.token_hex(8)
        self.restore = Restorer(self)
        self._migrate()

    def conn(self):
        c = sqlite3.connect(str(self.path))
        c.row_factory = sqlite3.Row
        return c

    def begin_write(self, token=None):
        """Telt een schrijfactie mee; False als token niet het huidige is (of ontbreekt)."""
        with self._rev_lock:
            self.writes_in_flight += 1
            self._writer.generation, self._writer.restoring = self.generation, self.restoring.is_set()
            return token == self.gen_token

    def set_restoring(self, on):
        with self._rev_lock:
            (self.restoring.set if on else self.restoring.clear)()

    def new_generation(self):
        with self._rev_lock:
            self.generation += 1
            self.gen_token = secrets.token_hex(8)

    def end_write(self):
        self._writer.generation = None
        with self._rev_lock:
            self.revision += 1
            self.writes_in_flight -= 1

    def snapshot(self):
        """(revisie, schoon): schoon als er op dit moment geen wijziging loopt."""
        with self._rev_lock:
            return self.revision, self.writes_in_flight == 0

    # ------------------------------------------------------------ schema
    def _migrate(self):
        """Brengt de database naar de versie van de code, met een back-up vooraf."""
        latest = len(MIGRATIONS)
        c = sqlite3.connect(str(self.path), isolation_level=None)    # transacties zelf afbakenen
        c.row_factory = sqlite3.Row
        try:
            version = c.execute("PRAGMA user_version").fetchone()[0]
            fresh = c.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone() is None
            if version > latest:
                raise DatabaseFout(
                    "De database %s heeft versie %d, deze versie van FinApp kent versie %d. De database "
                    "is door een nieuwere FinApp omgezet; werk de code bij." % (self.path, version, latest))
            if fresh:
                c.executescript(SCHEMA)
                c.execute("PRAGMA user_version = %d" % latest)
                return
            if version < latest:
                self.backup_path = self._backup(c, version)
                self.migrated_from = version
            try:
                apply_migrations(c, version)
            except MigratieFout as e:
                raise DatabaseFout(
                    "Het omzetten van de database naar versie %d is mislukt (%s). De database is "
                    "niet gewijzigd en staat nog op versie %d. Back-up: %s"
                    % (e.version, e, e.version - 1, self.backup_path)) from e.cause
        finally:
            c.close()

    def _check_writable(self):
        """Een schrijfproef vóór er iets gebeurt. Zonder deze proef start de
        app en geeft pas de eerste wijziging een fout ('readonly database').
        Voor de map een echte proef met een tijdelijk bestand, omdat ACL's
        (zoals op een Synology) anders kunnen uitvallen dan de bestandsrechten
        doen vermoeden. Voor de database en haar -wal/-shm/-journal os.access:
        een bestand van SQLite openen en sluiten kan de locks van een andere
        verbinding in hetzelfde proces laten vallen."""
        folder = self.path.parent
        target = folder
        try:
            folder.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryFile(dir=folder):
                pass
            for target in [self.path] + [Path(str(self.path) + x) for x in ("-wal", "-shm", "-journal")]:
                if target.exists() and not os.access(target, os.W_OK):
                    raise PermissionError(13, "Permission denied", str(target))
        except OSError as e:
            raise DatabaseFout(self._not_writable(folder, self.path, target, e)) from e

    @staticmethod
    def _not_writable(folder, db, target, error):
        """Melding voor de gebruiker: wat niet lukt, voor wie, en wat eraan te
        doen is. Alleen bij ontbrekende rechten een advies over rechten; dan
        nooit een recursieve chown (de map kan breed zijn, zoals de root van
        een share) en in een container nooit een commando met een pad: dat
        pad bestaat alleen in de container, en op de host kan dezelfde naam
        (bijvoorbeeld /data) een heel andere map zijn. os.path.exists, omdat
        Path.exists zelf een PermissionError kan geven."""
        reason = error.strerror or str(error)
        code = getattr(error, "errno", None)
        if code == errno.EROFS:
            return ("%s staat op een bestandssysteem dat alleen-lezen is gekoppeld (%s). Koppel de map "
                    "met schrijfrechten, in Docker bijvoorbeeld zonder ':ro'." % (target, reason))
        if code not in (errno.EACCES, errno.EPERM):
            return "%s is niet te gebruiken voor de database (%s)." % (target, reason)
        if not hasattr(os, "getuid"):
            return "%s is niet schrijfbaar (%s). Geef deze gebruiker schrijfrechten op die map." % (target, reason)
        uid, gid = os.getuid(), os.getgid()
        who = "gebruiker %d:%d" % (uid, gid)
        in_container = _in_container()
        if not os.path.exists(str(folder)):
            base = folder
            while not os.path.exists(str(base)) and base != base.parent:
                base = base.parent
            what = "De map %s kan niet worden aangemaakt: %s is niet toegankelijk voor %s (%s)." % (
                folder, base, who, reason)
            if in_container:
                hint = ("FinApp draait in een container: geef gebruiker %d:%d schrijfrechten op de map op de "
                        "NAS of computer die in de container %s is. Niet op %s zelf: dat pad bestaat alleen "
                        "in de container." % (uid, gid, base, base))
            else:
                q = shlex.quote(str(folder))
                hint = ("Maak de map aan voor die gebruiker, bijvoorbeeld met: "
                        "sudo mkdir -p %s && sudo chown %d:%d %s" % (q, uid, gid, q))
            return "%s %s" % (what, hint)
        what = "%s is niet schrijfbaar voor %s (%s)." % (target, who, reason)
        if in_container:
            hint = ("FinApp draait in een container: geef gebruiker %d:%d schrijfrechten op de map op de "
                    "NAS of computer die aan %s is gekoppeld, en op de database daarin (en de -wal- en "
                    "-shm-bestanden). Niet op %s zelf: dat pad bestaat alleen in de container. Is er nog "
                    "geen map aan %s gekoppeld, koppel er dan een (in docker-compose.yml onder volumes)."
                    % (uid, gid, folder, folder, folder))
        else:
            # Alleen bestanden die bestaan, elk tussen aanhalingstekens en zonder
            # *: in zsh breekt een * die niets vindt het hele commando af.
            files = [folder] + [f for f in [db] + [Path(str(db) + x) for x in ("-wal", "-shm", "-journal")]
                                if os.path.exists(str(f))]
            hint = ("Geef die gebruiker schrijfrechten op die map en de databasebestanden, bijvoorbeeld met: "
                    "sudo chown %d:%d %s" % (uid, gid, " ".join(shlex.quote(str(f)) for f in files)))
        return "%s %s" % (what, hint)

    def backup_names(self, version, suffix=""):
        """Namen voor een kopie naast de database, op volgorde van voorkeur:
        <stam>.backup-v<versie>-<JJJJMMDD-uummss><suffix>.db, daarna met -2,
        -3, ... (de migratieback-up en de kopie vóór terugzetten, #17)."""
        base = "%s.backup-v%d-%s%s" % (self.path.stem, version, self.now().strftime("%Y%m%d-%H%M%S"), suffix)
        yield self.path.with_name(base + ".db")
        n = 2
        while True:
            yield self.path.with_name("%s-%d.db" % (base, n))
            n += 1

    def _backup(self, c, version):
        """Kopie van de database naast het origineel; geeft het pad terug."""
        target = next(t for t in self.backup_names(version) if not t.exists())
        try:
            dst = sqlite3.connect(str(target))
            try:
                c.backup(dst)
                ok = dst.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            finally:
                dst.close()
            if not ok:
                raise sqlite3.DatabaseError("de kopie is beschadigd")
            os.chmod(str(target), stat.S_IMODE(os.stat(str(self.path)).st_mode))
        except (sqlite3.Error, OSError) as e:
            try:
                target.unlink()         # geen halve kopie laten staan die op een back-up lijkt
            except OSError:
                pass
            raise DatabaseFout(
                "Er kon geen back-up van de database worden gemaakt (%s: %s), dus er is niets omgezet. "
                "Controleer de schijfruimte en de schrijfrechten op %s."
                % (type(e).__name__, e, self.path.parent)) from e
        return target

    def backup_download(self):
        """Een kopie van de database voor de download (#17): (pad, bestandsnaam).
        De aanroeper verwijdert het pad met remove_tmp, ook bij een fout
        tijdens het versturen. Een logische kopie: dezelfde tabellen, rijen en
        user_version, als één losstaand bestand (journal_mode DELETE, ook als
        de database zelf in WAL-modus staat). Onder self.lock, zodat er
        tijdens het kopiëren niets verandert; niet tijdens het versturen.
        Gooit BackupFout met een melding voor de gebruiker."""
        name = "finapp-backup-%s.db" % self.now().strftime("%Y-%m-%d-%H%M")
        # de deadline geldt vanaf hier: het wachten op het slot telt mee
        deadline = self.clock() + COPY_DEADLINE
        if not self.lock.acquire(timeout=max(0.0, deadline - self.clock())):
            raise BackupFout(BUSY_MESSAGE)
        tmp = None
        try:
            try:
                tmp = tmp_file(self.path, "download")
                copy_db(self.path, tmp, deadline, clock=self.clock)
            finally:
                self.lock.release()
            seal_copy(tmp)
        except (CopyFout, sqlite3.Error, OSError) as e:
            if tmp is not None:
                remove_tmp(tmp)
            cause = e.cause if isinstance(e, CopyFout) else e
            if isinstance(cause, TimeoutError):
                raise BackupFout(BUSY_MESSAGE) from e
            raise BackupFout(
                "De back-up kon niet worden gemaakt (%s). Controleer de schijfruimte en de schrijfrechten "
                "op %s." % (_cause(cause), self.path.parent)) from e
        except BaseException:
            if tmp is not None:
                remove_tmp(tmp)
            raise
        return tmp, name

    # ------------------------------------------------------------ lezen
    def catalog(self, c=None):
        """Alle categorieën: de standaardcategorieën uit de code, aangevuld met
        eigen categorieën uit de tabel (uit oudere versies). Bij een gelijke
        naam wint de code; rijen met een ongeldige soort worden overgeslagen."""
        if c is None:
            with self.conn() as c:
                return self.catalog(c)
        cats = default_rules.catalog()
        names = {x["name"] for x in cats}
        colors = {x["name"]: x["color"] for x in default_rules.sections()}
        rows = c.execute("SELECT name, kind FROM categories ORDER BY sort, name").fetchall()
        for i, (name, kind) in enumerate(rows):
            if not name or name in names or kind not in default_rules.OWN_SECTION:
                continue
            section = default_rules.OWN_SECTION[kind]
            names.add(name)
            cats.append({"name": name, "kind": kind, "color": default_rules.tint(colors[section], 0.2),
                         "sort": 1000 + i, "section": section, "own": True})
        return cats

    def settings(self, c=None):
        """De instellingen, met standaardwaarden. Met een verbinding leest het
        via die verbinding (zoals catalog). Neemt zelf nooit self.lock: het
        wordt ook aangeroepen door methoden die dat slot al hebben."""
        if c is None:
            with self.conn() as c:
                return self.settings(c)
        s = {r["k"]: json.loads(r["v"]) for r in c.execute("SELECT k, v FROM settings")}
        s.setdefault("own_ibans", [])
        s.setdefault("own_names", [])
        s.setdefault("closed_accounts", [])
        s.setdefault("mortgage_split", True)
        s.setdefault("mortgage_match", MORTGAGE_MATCH_DEFAULT)
        s.setdefault("home_learn", True)
        s.setdefault("home_places", [])
        s.setdefault("never_learn", [])
        s.setdefault("renamed_categories", [])
        return s

    def data(self, today=None):
        """Alle gegevens voor de frontend. today (JJJJ-MM-DD, standaard
        vandaag) is de peildatum voor hypotheek en vermogen; één datum voor
        de hele berekening, ook rond middernacht.

        Alle invoer wordt onder self.lock op één verbinding verzameld (net als
        bij _test_own_rule), zodat een gelijktijdige wijziging geen antwoord
        oplevert dat half van vóór en half van na die wijziging is. Het
        rekenwerk daarna gebeurt zonder slot, zodat een wijziging daar niet op
        hoeft te wachten. Geen methode die self.lock heeft, mag data()
        aanroepen: het slot is niet herintredend."""
        today = today or date.today().isoformat()
        with self.lock, self.conn() as c:
            token = self.gen_token
            cats = self.catalog(c)
            txs = [dict(r) for r in c.execute("SELECT * FROM transactions ORDER BY date DESC, uid")]
            tx_ov = {r["uid"]: r["category"] for r in c.execute("SELECT * FROM tx_overrides")}
            m_rules = {r["key"]: r["category"] for r in c.execute("SELECT * FROM merchant_rules")}
            rec_ov = {r["key"]: r["state"] for r in c.execute("SELECT * FROM recurring_overrides")}
            imports = [dict(r) for r in c.execute("SELECT * FROM imports ORDER BY id DESC")]
            flags = {r["uid"] for r in c.execute("SELECT uid FROM tx_flags WHERE exclude=1")}
            vacations = [dict(r) for r in c.execute("SELECT * FROM vacations ORDER BY start DESC")]
            labels = [dict(r) for r in c.execute("SELECT * FROM labels ORDER BY name")]
            tx_labels = {}
            for r in c.execute("SELECT uid, label_id FROM tx_labels"):
                tx_labels.setdefault(r["uid"], []).append(r["label_id"])
            balances = [dict(r) for r in c.execute("SELECT * FROM balances ORDER BY date")]
            assets = [dict(r) for r in c.execute("SELECT * FROM assets ORDER BY sort, id")]
            vals = [dict(r) for r in c.execute("SELECT * FROM valuations ORDER BY date")]
            m_parts = [dict(r) for r in c.execute("SELECT * FROM mortgage_parts ORDER BY start, id")]
            m_rates = [dict(r) for r in c.execute("SELECT * FROM mortgage_rates ORDER BY date")]
            m_corr = [dict(r) for r in c.execute("SELECT * FROM mortgage_corrections ORDER BY date")]
            allowed = rule_categories(cats)
            own_rows = self._own_rules(c, allowed)
            st = self.settings(c)
        res = self._categorize_all(txs, cats, st, tx_ov, m_rules, [r for r in own_rows if r["valid"]], vacations)
        home = res["home"]
        kind_of = {c["name"]: c["kind"] for c in cats}
        cat_of = {}
        own_hits, merchant_hits = {}, {}
        for t in txs:
            cat, why, ref = res["by_uid"][t["uid"]]
            if ref:
                hits = own_hits if ref[0] == "eigen" else merchant_hits
                hits[ref[1]] = hits.get(ref[1], 0) + 1
            t["category"], t["reason"] = cat, why
            t["kind"] = kind_of[cat]
            t["has_merchant_rule"] = t["merchant_key"] in m_rules
            t["excluded_by_category"] = cat in getattr(default_rules, "EXCLUDE_FROM_AVERAGES", set())
            t["excluded"] = t["uid"] in flags or t["excluded_by_category"]
            t["labels"] = tx_labels.get(t["uid"], [])
            cat_of[t["uid"]] = cat
        # tegenpartij-regels met de naam uit de nieuwste transactie (txs staat op datum, nieuwste eerst)
        name_of = {}
        for t in txs:
            name_of.setdefault(t["merchant_key"], t["counterparty"] or "")
        merchant_list = [{"key": k, "category": v, "hits": merchant_hits.get(k, 0), "name": name_of.get(k, "")}
                         for k, v in sorted(m_rules.items(), key=lambda kv: (name_of.get(kv[0], "").casefold(), kv[0]))]
        mort = self._mortgage(m_parts, m_rates, m_corr, today)
        if st.get("mortgage_split") and mort["repay_by_month"] and "Aflossing hypotheek" in kind_of:
            txs = self._split_mortgage(txs, mort, st.get("mortgage_match") or MORTGAGE_MATCH_DEFAULT, cat_of)
        end_date = txs[0]["date"] if txs else None
        closed = {(a[0], a[1]) for a in st["closed_accounts"]}
        recurring, member = engine.find_recurring(txs, cat_of, kind_of, rec_ov, end_date, closed)
        for t in txs:
            t["group"] = member.get(t["uid"])
        for v in vacations:
            v["count"] = sum(1 for t in txs if t["reason"] == "vakantie: " + v["name"]
                             and v["start"] <= t["date"] <= v["end"])
        for r in recurring:
            r.pop("uids", None)
            r["override"] = rec_ov.get(r["key"])
        # handmatig als 'niet vast' gemarkeerd, zodat je dat kunt terugdraaien
        excluded = [k for k, v in rec_ov.items() if v == "no"]
        sources, accounts = {}, {}
        for t in txs:
            if t.get("synthetic"):
                continue
            k = (t["source"], t["account"] or "")
            for s in (sources.setdefault(t["source"], {"count": 0, "from": t["date"], "to": t["date"]}),
                      accounts.setdefault(k, {"source": k[0], "account": k[1], "closed": k in closed,
                                              "count": 0, "from": t["date"], "to": t["date"]})):
                s["count"] += 1
                s["from"] = min(s["from"], t["date"])
                s["to"] = max(s["to"], t["date"])
        return {
            "categories": cats, "sections": default_rules.sections(), "settings": st, "transactions": txs,
            "recurring": recurring, "excluded_recurring": excluded,
            "imports": imports, "sources": sources, "end_date": end_date,
            "accounts": [accounts[k] for k in sorted(accounts)],
            "db_path": str(self.path), "vacations": vacations, "home": home,
            "version": app_version.VERSION, "code_hash": _code_hash(), "build": build_info(),
            "labels": labels, "networth": self._networth(txs, balances, assets, vals, today),
            "mortgage": {"parts": mort["parts"], "monthly_balance": mort["monthly_balance"],
                         "interest_by_month": mort["interest_by_month"], "repaid_by_month": mort["repaid_by_month"]},
            "recurring_year_end": self._recurring_year_end(txs, cat_of, kind_of, rec_ov, end_date),
            "own_rules": [dict(r, hits=own_hits.get(r["id"], 0)) for r in own_rows],
            "merchant_rules": merchant_list, "rule_categories": allowed, "generation": token,
        }

    # ------------------------------------------------------------ categoriseren
    @staticmethod
    def _categorize_all(txs, cats, st, tx_ov, m_rules, own_rules, vacations):
        """Categoriseert alle transacties, tot en met de Amex-correctie. Wijzigt
        de transacties niet. Geeft {"by_uid": uid -> (categorie, reden, regel),
        "home": woongebied} terug; regel is ("eigen", id), ("tegenpartij",
        sleutel) of None. Store.data en de testactie voor eigen regels
        gebruiken allebei deze functie, zodat Testen hetzelfde voorspelt als
        wat na opslaan te zien is."""
        cz = engine.Categorizer(cats, tx_ov, m_rules, st["own_ibans"], st["own_names"], vacations,
                                st["home_places"], st["never_learn"], st["home_learn"], own_rules=own_rules)
        cz.prepare(txs)
        home = {"learn": st["home_learn"], "places": sorted(cz.own_places), "never_learn": sorted(cz.never_learn),
                "seen": [{"name": c, "months": n, "learned": c in cz.learned_places}
                         for c, n in sorted(cz.place_months.items(), key=lambda x: (-x[1], x[0]))]}
        kind_of = {c["name"]: c["kind"] for c in cats}
        by_uid = {}
        for t in txs:
            cat, why = cz.categorize(t)
            ref = cz.decided.get(t["uid"])
            if cat not in kind_of:
                cat, why, ref = ("Overige inkomsten" if engine.rule_direction(t) == "in" else "Overig"), \
                    "onbekende categorie", None
            by_uid[t["uid"]] = (cat, why, ref)
        # Amex-aflossingen uit een periode waarvan geen Amex-transacties zijn
        # geïmporteerd, tellen als ongespecificeerde uitgave (anders ontbreken
        # die creditcarduitgaven helemaal). Een aflossing betaalt het overzicht
        # van de maand ervoor, vandaar 31 dagen speling.
        unspec = "Creditcard (ongespecificeerd)"
        if unspec in kind_of:
            amex_dates = [t["date"] for t in txs if t["source"] == "amex"]
            cutoff = None
            if amex_dates:
                d0 = datetime.fromisoformat(min(amex_dates))
                cutoff = (d0 + timedelta(days=31)).date().isoformat()
            for t in txs:
                cat, why, ref = by_uid[t["uid"]]
                if (t["source"] == "bank" and cat == "Creditcard aflossing"
                        and why not in engine.USER_REASONS
                        and (cutoff is None or t["date"] < cutoff)):
                    by_uid[t["uid"]] = (unspec, "geen Amex-gegevens voor deze periode", None)
        return {"by_uid": by_uid, "home": home}

    # ------------------------------------------------------------ eigen regels
    @staticmethod
    def _own_rules(c, allowed):
        """Alle eigen regels in hun volgorde, met per regel of hij geldig is.
        Een ongeldige regel (bijvoorbeeld met een categorie die er niet meer
        is) wordt bij het categoriseren overgeslagen, maar niet gewijzigd."""
        out = []
        for r in c.execute("SELECT * FROM own_rules ORDER BY sort, id"):
            row = dict(r)
            try:
                validate_own_rule(row, allowed)
                row["valid"], row["error"] = True, None
            except InvoerFout as e:
                row["valid"], row["error"] = False, str(e)
                # beschadigde waarden (bijv. bytes) veilig voor de weergave,
                # zodat /api/data blijft werken en de regel te verwijderen is
                for k in ("mode", "pattern", "category", "source", "sign"):
                    if not isinstance(row[k], str):
                        row[k] = ""
            out.append(row)
        return out

    @staticmethod
    def _rule_id(c, body):
        rid = body.get("id")
        # SQLite kent gehele getallen tot 2**63 - 1; daarbuiten geen query
        if isinstance(rid, bool) or not isinstance(rid, int) or not 1 <= rid <= 2 ** 63 - 1:
            raise InvoerFout("Ongeldige regel")
        if not c.execute("SELECT 1 FROM own_rules WHERE id=?", (rid,)).fetchone():
            raise InvoerFout("Onbekende regel")
        return rid

    @staticmethod
    def _renumber(c, ids):
        for n, rid in enumerate(ids):
            c.execute("UPDATE own_rules SET sort=? WHERE id=?", (n, rid))

    def rules_action(self, body):
        """Eigen regels en tegenpartij-regels beheren (POST /api/rules)."""
        if not isinstance(body, dict):
            raise InvoerFout("Ongeldig verzoek")
        act = body.get("action")
        if act == "test":
            return self._test_own_rule(body)
        with self.lock, self.conn() as c:
            allowed = rule_categories(self.catalog(c))
            if act == "add":
                r = validate_own_rule(body.get("rule"), allowed)
                nxt = c.execute("SELECT COALESCE(MAX(sort), -1) + 1 FROM own_rules").fetchone()[0]
                cur = c.execute("INSERT INTO own_rules (mode, pattern, category, source, sign, sort) "
                                "VALUES (?,?,?,?,?,?)",
                                (r["mode"], r["pattern"], r["category"], r["source"], r["sign"], nxt))
                return {"ok": True, "id": cur.lastrowid}
            if act == "update":
                rid = self._rule_id(c, body)
                r = validate_own_rule(body.get("rule"), allowed)
                c.execute("UPDATE own_rules SET mode=?, pattern=?, category=?, source=?, sign=? WHERE id=?",
                          (r["mode"], r["pattern"], r["category"], r["source"], r["sign"], rid))
            elif act == "delete":
                rid = self._rule_id(c, body)
                c.execute("DELETE FROM own_rules WHERE id=?", (rid,))
                self._renumber(c, [x[0] for x in c.execute("SELECT id FROM own_rules ORDER BY sort, id")])
            elif act == "move":
                rid = self._rule_id(c, body)
                to = body.get("to")
                if to not in ("up", "down", "first", "last"):
                    raise InvoerFout("Onbekende richting")
                ids = [x[0] for x in c.execute("SELECT id FROM own_rules ORDER BY sort, id")]
                i = ids.index(rid)
                ids.pop(i)
                j = {"up": max(i - 1, 0), "down": min(i + 1, len(ids)), "first": 0, "last": len(ids)}[to]
                ids.insert(j, rid)
                self._renumber(c, ids)
            elif act == "delete_merchant":
                # Alleen de tegenpartij-regel; handmatige keuzes per transactie
                # blijven staan (anders dan bij Store.categorize).
                key = body.get("key")
                if not isinstance(key, str) or not key:
                    raise InvoerFout("Ongeldige tegenpartij-regel")
                if c.execute("DELETE FROM merchant_rules WHERE key=?", (key,)).rowcount == 0:
                    raise InvoerFout("Onbekende tegenpartij-regel")
            else:
                raise InvoerFout("Onbekende actie")
        return {"ok": True}

    def _test_own_rule(self, body):
        """Wat verandert er als deze regel wordt toegevoegd (zonder id) of een
        bestaande regel vervangt (met id)? Slaat niets op."""
        # Alle invoer onder het slot verzamelen, zodat een gelijktijdige
        # schrijfactie geen halve toestand oplevert. Het rekenwerk daarna kan
        # zonder slot.
        with self.lock, self.conn() as c:
            cats = self.catalog(c)
            allowed = rule_categories(cats)
            new = validate_own_rule(body.get("rule"), allowed)
            rid = self._rule_id(c, body) if "id" in body else None
            rows = self._own_rules(c, allowed)
            txs = [dict(r) for r in c.execute("SELECT * FROM transactions ORDER BY date DESC, uid")]
            tx_ov = {r["uid"]: r["category"] for r in c.execute("SELECT * FROM tx_overrides")}
            m_rules = {r["key"]: r["category"] for r in c.execute("SELECT * FROM merchant_rules")}
            vacations = [dict(r) for r in c.execute("SELECT * FROM vacations ORDER BY start DESC")]
            st = self.settings()
        # een nieuwe regel krijgt id 0; echte id's beginnen bij 1
        new_rule = dict(new, id=rid if rid is not None else 0)
        current = [r for r in rows if r["valid"]]
        if rid is None:
            proposed = current + [new_rule]
        else:
            proposed = [new_rule if r["id"] == rid else r for r in rows]
            proposed = [r for r in proposed if r is new_rule or r["valid"]]
        before = self._categorize_all(txs, cats, st, tx_ov, m_rules, current, vacations)["by_uid"]
        after = self._categorize_all(txs, cats, st, tx_ov, m_rules, proposed, vacations)["by_uid"]
        ref = ("eigen", new_rule["id"])
        rule = engine.prepare_own_rules([new_rule])[0]
        hits = blocked = 0
        changed = []
        for t in txs:  # nieuwste eerst, dan op uid
            b, a = before[t["uid"]], after[t["uid"]]
            if a[2] == ref:
                hits += 1
            elif engine.own_rule_applies(rule, t):
                blocked += 1
            if a[0] != b[0]:
                changed.append({"uid": t["uid"], "date": t["date"], "counterparty": t["counterparty"] or "",
                                "amount": t["amount"],
                                "before": b[0], "before_reason": b[1], "after": a[0], "after_reason": a[1]})
        return {"ok": True, "hits": hits, "blocked": blocked, "changed": len(changed),
                "examples": changed[:CHANGED_EXAMPLES]}

    # Velden per vaste last die het Jaaroverzicht nodig heeft (#100).
    YEAR_END_FIELDS = ("key", "merchant_key", "name", "category", "period", "amount", "monthly",
                       "per_year", "active", "first", "last")

    @staticmethod
    def _recurring_year_end(txs, cat_of, kind_of, overrides, end_date):
        """De vaste lasten zoals ze op 31 december van elk eerder jaar werden
        herkend, voor het Jaaroverzicht (#100): dezelfde herkenning op de
        transacties tot en met die dag, met de handmatige keuzes van nu. Alle
        rekeningen gelden als afgesloten, zodat 31 december voor elke rekening
        de peildatum is; of een last dan nog actief is, bepaalt de termijn
        van de engine. Het jaar van de nieuwste gegevens staat er niet in: daar
        geldt de huidige stand ('recurring')."""
        if not end_date:
            return {}
        accounts = {(t.get("source"), t.get("account") or "") for t in txs}
        first_year = int(min(t["date"] for t in txs)[:4])
        out = {}
        for y in range(first_year, int(end_date[:4])):
            day = "%04d-12-31" % y
            upto = [t for t in txs if t["date"] <= day]
            if not upto:
                continue
            found, _ = engine.find_recurring(upto, cat_of, kind_of, overrides, day, accounts)
            out[str(y)] = [{k: r[k] for k in Store.YEAR_END_FIELDS} for r in found]
        return out

    # ------------------------------------------------------------ hypotheek
    def _mortgage(self, parts, rates, corrs, today):
        today = today[:7]
        out, repay, interest, bal_total, terms, repaid = [], {}, {}, {}, {}, {}
        if not parts:
            return {"parts": [], "repay_by_month": {}, "interest_by_month": {}, "monthly_balance": {},
                    "terms_by_month": {}, "repaid_by_month": {}}
        first = min(p["start"][:7] for p in parts)
        months = _months(first, today)
        for p in parts:
            pr = [r for r in rates if r["part_id"] == p["id"]]
            pc = [c for c in corrs if c["part_id"] == p["id"]]
            sched = mortgage.schedule(p, pr, pc)
            for row in sched:
                repay[row["month"]] = repay.get(row["month"], 0) + row["repayment"]
                interest[row["month"]] = interest.get(row["month"], 0) + row["interest"]
                # afgelost volgens het schema, met wat een correctie extra aflost (of erbij zet)
                repaid[row["month"]] = repaid.get(row["month"], 0) + row["repayment"] + row["extra"]
                # per leningdeel, voor de splitsing van de afschrijvingen
                terms.setdefault(row["month"], []).append((row["interest"] + row["repayment"], row["repayment"]))
            for mk in months:
                b = mortgage.balance_at(p, sched, mk, pc)
                if b is not None:
                    bal_total[mk] = bal_total.get(mk, 0) + b
            cur = next((r for r in sched if r["month"] == today), None)
            yr = today[:4]
            q = dict(p)
            q.update({
                "rates": [{"date": r["date"], "rate": r["rate"]} for r in pr],
                "corrections": [{"date": c["date"], "balance": c["balance"]} for c in pc],
                "balance_now": mortgage.balance_at(p, sched, today, pc),
                "payment_now": (cur["interest"] + cur["repayment"]) if cur else None,
                "interest_now": cur["interest"] if cur else None,
                "repayment_now": cur["repayment"] if cur else None,
                "interest_year": sum(r["interest"] for r in sched if r["month"][:4] == yr),
                "repayment_year": sum(r["repayment"] + r["extra"] for r in sched if r["month"][:4] == yr),
                "end_month": mortgage.end_month(p, sched),
                "rate_now": ([r["rate"] for r in sorted(pr, key=lambda r: r["date"]) if r["date"][:7] <= today] or [p["rate"]])[-1],
            })
            out.append(q)
        return {"parts": out, "repay_by_month": repay, "interest_by_month": interest, "monthly_balance": bal_total,
                "terms_by_month": terms, "repaid_by_month": repaid}

    def _split_mortgage(self, txs, mort, pattern, cat_of):
        """Splitst de hypotheektermijn op de bankrekening in rente (blijft een
        uitgave onder Huur & hypotheek) en aflossing (vermogensopbouw, telt niet mee).
        Bij meerdere afschrijvingen in een maand krijgt elke afschrijving de
        aflossing van haar eigen leningdelen (zie mortgage.split_repayments).
        Een afschrijving telt mee als de tegenpartij of omschrijving een van de
        zoekteksten van het patroon bevat: letterlijk, zonder verschil tussen
        hoofd- en kleine letters, met | als "of" (#104; geen regex, zodat een
        patroon de server niet kan laten vastlopen)."""
        terms = mortgage_terms(pattern) or mortgage_terms(MORTGAGE_MATCH_DEFAULT)
        by_month = {}
        for t in sorted(txs, key=lambda t: (t["date"], t["uid"])):
            if t["source"] != "bank" or t["amount"] >= 0 or t["category"] != MORTGAGE_CAT:
                continue
            text = engine.normalize_text(engine.own_search_text(t))
            if any(term in text for term in terms):
                by_month.setdefault(t["date"][:7], []).append(t)
        reps = mortgage.split_repayments({m: [-t["amount"] for t in ts] for m, ts in by_month.items()},
                                         mort["terms_by_month"])
        rep_of = {t["uid"]: r for m, ts in by_month.items() for t, r in zip(ts, reps.get(m, ()))}
        out = []
        for t in txs:
            out.append(t)
            rep = rep_of.get(t["uid"], 0)
            if rep <= 0:
                continue
            t["orig_amount"] = t["amount"]
            t["split_repayment"] = rep
            t["amount"] = t["amount"] + rep
            s = dict(t)
            s.update({"uid": t["uid"] + "#aflossing", "amount": -rep, "category": "Aflossing hypotheek",
                      "kind": "transfer", "reason": "aflossing volgens hypotheekschema", "synthetic": True,
                      "labels": [], "excluded": False, "excluded_by_category": False, "split_repayment": None})
            cat_of[s["uid"]] = s["category"]
            out.append(s)
        return out

    @staticmethod
    def _number(v, what):
        """Rente of looptijd: tekst met komma of punt, of een getal; nooit inf of nan."""
        try:
            x = float(str(v).replace(",", ".").strip())
        except (ValueError, OverflowError):
            x = math.nan
        if not math.isfinite(x):
            raise InvoerFout("%s is geen getal" % what)
        return x

    @classmethod
    def _percent(cls, v):
        """Rente in procenten; alleen aan het eind mag één %-teken staan."""
        if isinstance(v, str) and v.strip().endswith("%"):
            v = v.strip()[:-1]
        return cls._number(v, "De rente")

    # Grenzen voor de hypotheek (#65): zonder grens kan een enorme looptijd
    # mortgage.schedule() bij het laden laten vastlopen.
    TERM_MONTHS_MIN, TERM_MONTHS_MAX = 12, 600      # 1 tot en met 50 jaar
    RATE_MAX = 20                                   # procent, tot en met

    @classmethod
    def _rate(cls, v, current=None):
        """Rente 0 tot en met RATE_MAX, gecontroleerd vóór het afronden op 4
        decimalen. Een ongewijzigde waarde (current) blijft staan."""
        rate = cls._percent(v)
        if current is not None and rate == current:
            return current
        if not 0 <= rate <= cls.RATE_MAX:
            raise InvoerFout("De rente ligt tussen 0 en %d%%" % cls.RATE_MAX)
        return round(rate, 4)

    @classmethod
    def _term_months(cls, v, current=None):
        """Looptijd in jaren naar hele maanden, 1 tot en met 50 jaar (29,5 jaar
        mag: het formulier toont term_months / 12). Leeg is 30 jaar, 0 een
        fout. Komt de looptijd terug op current, dan blijft die staan."""
        months = cls._number("30" if v in (None, "") else v, "De looptijd") * 12
        if current is not None and abs(months - current) <= 0.01:
            return current
        # eerst de grenzen: zo komt een oneindig product (1e308 jaar) nooit bij round()
        in_range = cls.TERM_MONTHS_MIN - 0.01 <= months <= cls.TERM_MONTHS_MAX + 0.01
        if not in_range or abs(months - round(months)) > 0.01:
            raise InvoerFout("De looptijd is 1 tot en met 50 jaar, in hele maanden")
        return int(round(months))

    @staticmethod
    def _date(v, what):
        """Een datum precies JJJJ-MM-DD tussen MORTGAGE_DATE_MIN en
        MORTGAGE_DATE_MAX, als tekst; voor de hypotheek, vakanties en het
        vermogen (#124). Witruimte aan de randen telt niet mee."""
        d = parsers.strict_date(v.strip() if isinstance(v, str) else v)
        if d is None:
            raise InvoerFout("%s is geen geldige datum" % what)
        if not MORTGAGE_DATE_MIN <= d <= MORTGAGE_DATE_MAX:
            raise InvoerFout("%s ligt tussen %s en %s" % (what, MORTGAGE_DATE_MIN, MORTGAGE_DATE_MAX))
        return d.isoformat()

    @staticmethod
    def _part(c, body):
        """Het leningdeel met body["id"]; bestaat het niet (meer), dan een
        InvoerFout in plaats van een wijziging op nul rijen die als gelukt geldt."""
        row = c.execute("SELECT * FROM mortgage_parts WHERE id=?", (_field(body, "id", int),)).fetchone()
        if row is None:
            raise InvoerFout(PART_GONE)
        return row

    def mortgage_action(self, body):
        act = body.get("action")
        amount, number = (str, int), (str, int, float)
        with self.lock, self.conn() as c:
            if act in ("add_part", "update_part"):
                # bij bewerken worden velden die gelijk zijn aan de opgeslagen waarde
                # niet opnieuw gecontroleerd: een ouder deel buiten de grenzen blijft bewerkbaar
                old = self._part(c, body) if act == "update_part" else None
                name = (_field(body, "name", str, required=False) or "").strip() or "Leningdeel"
                principal = _cents(_field(body, "principal", amount))
                if principal <= 0 and not (old and principal == old["principal"]):
                    raise InvoerFout("Het bedrag moet groter dan 0 zijn")
                rate = self._rate(_field(body, "rate", number), old["rate"] if old else None)
                term = self._term_months(_field(body, "years", number, required=False),
                                         old["term_months"] if old else None)
                start = _field(body, "start", str, required=False) or ""
                if not (old and start == old["start"]):
                    start = self._date(start, "De ingangsdatum")
                kind = body.get("kind")
                if kind not in ("annuitair", "lineair", "aflossingsvrij"):
                    raise InvoerFout("Kies een aflosvorm")
                if act == "add_part":
                    c.execute("INSERT INTO mortgage_parts (name, principal, rate, term_months, start, kind) VALUES (?,?,?,?,?,?)",
                              (name, principal, rate, term, start, kind))
                else:
                    c.execute("UPDATE mortgage_parts SET name=?, principal=?, rate=?, term_months=?, start=?, kind=? WHERE id=?",
                              (name, principal, rate, term, start, kind, old["id"]))
            elif act == "delete_part":
                pid = self._part(c, body)["id"]
                for tbl in ("mortgage_rates", "mortgage_corrections"):
                    c.execute("DELETE FROM %s WHERE part_id=?" % tbl, (pid,))
                c.execute("DELETE FROM mortgage_parts WHERE id=?", (pid,))
            elif act == "add_rate":
                pid = self._part(c, body)["id"]
                d = self._date(_field(body, "date", str), "De datum")
                c.execute("INSERT OR REPLACE INTO mortgage_rates VALUES (?,?,?)",
                          (pid, d, self._rate(_field(body, "rate", number))))
            elif act == "del_rate":
                c.execute("DELETE FROM mortgage_rates WHERE part_id=? AND date=?",
                          (_field(body, "id", int), _field(body, "date", str)))
            elif act == "add_corr":
                part = self._part(c, body)
                d = self._date(_field(body, "date", str), "De datum")
                balance = _cents(_field(body, "balance", amount))
                if balance < 0:
                    raise InvoerFout("Een restschuld kan niet negatief zijn")
                if d[:7] < part["start"][:7]:
                    raise InvoerFout("Een correctie kan niet vóór de ingangsdatum van het leningdeel liggen")
                c.execute("INSERT OR REPLACE INTO mortgage_corrections VALUES (?,?,?)", (part["id"], d, balance))
            elif act == "del_corr":
                c.execute("DELETE FROM mortgage_corrections WHERE part_id=? AND date=?",
                          (_field(body, "id", int), _field(body, "date", str)))
            elif act == "settings":
                # letterlijk zoeken (#104): geen regex om te controleren; zonder
                # zoektekst (leeg, of alleen |) geldt weer de standaard
                pat = (_field(body, "match", str, required=False) or "").strip()
                if len(pat) > MORTGAGE_MATCH_MAX:
                    raise InvoerFout("Het hypotheekpatroon is hooguit %d tekens" % MORTGAGE_MATCH_MAX)
                if not mortgage_terms(pat):
                    pat = MORTGAGE_MATCH_DEFAULT
                split = bool(_field(body, "split", bool, required=False))
                c.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", ("mortgage_split", json.dumps(split)))
                c.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", ("mortgage_match", json.dumps(pat)))
            else:
                raise InvoerFout("Onbekende actie")
        return {"ok": True}

    def _networth(self, txs, balances, assets, vals, today):
        """Maandelijkse eindstanden van de bankrekeningen (teruggerekend vanaf
        het laatste eindsaldo) en de handmatige waarderingen, tot en met de
        peildatum today (JJJJ-MM-DD)."""
        accounts = []
        by_acct = {}
        for t in txs:
            if t["source"] == "bank" and t["account"] and not t.get("synthetic"):
                by_acct.setdefault(t["account"], []).append(t)
        for acct, rows in by_acct.items():
            anchors = [b for b in balances if b["account"] == acct and b["kind"] == "CLBD"]
            if not anchors:
                continue
            anchor = max(anchors, key=lambda b: b["date"])
            months = _months(min(t["date"] for t in rows)[:7], today[:7])
            # Het saldo op een einddatum is het ankersaldo plus alle boekingen
            # na het anker tot en met die datum, of min alle boekingen na die
            # datum tot en met het anker. Beide zijn gelijk aan
            #     anker + som(t/m einddatum) - som(t/m ankerdatum),
            # zodat één oplopende doorloop over de boekingen volstaat (#45).
            # Een gesplitste hypotheektermijn telt met het oorspronkelijke bedrag.
            series = {}
            if months:
                # op datum gesorteerd; bij een gelijke datum maakt de volgorde
                # voor de som niet uit (gehele centen)
                flow = sorted(((t["date"], t.get("orig_amount", t["amount"])) for t in rows), key=lambda x: x[0])
                at_anchor = sum(amt for d, amt in flow if d <= anchor["date"])
                i, upto = 0, 0
                for mk in months:
                    end = min(_month_end(mk), today)
                    while i < len(flow) and flow[i][0] <= end:
                        upto += flow[i][1]
                        i += 1
                    series[mk] = anchor["amount"] + upto - at_anchor
            accounts.append({"account": acct, "anchor_date": anchor["date"], "anchor": anchor["amount"],
                             "monthly": series})
        for a in assets:
            a["valuations"] = [{"date": v["date"], "value": v["value"]} for v in vals if v["asset_id"] == a["id"]]
        return {"accounts": accounts, "assets": assets}

    # ------------------------------------------------------------ labels
    def label(self, body):
        act = body.get("action")
        with self.lock, self.conn() as c:
            if act == "add":
                name = (_field(body, "name", str, required=False) or "").strip()
                if not name:
                    raise InvoerFout("Geef het project een naam")
                n = c.execute("SELECT COUNT(*) FROM labels").fetchone()[0]
                try:
                    cur = c.execute("INSERT INTO labels (name, color) VALUES (?,?)",
                                    (name, LABEL_COLORS[n % len(LABEL_COLORS)]))
                except sqlite3.IntegrityError:
                    raise InvoerFout("Er bestaat al een project met deze naam")
                return {"ok": True, "id": cur.lastrowid}
            if act == "rename":
                name = (_field(body, "name", str, required=False) or "").strip()
                if not name:
                    raise InvoerFout("Geef het project een naam")
                lid = _field(body, "id", int)
                try:
                    c.execute("UPDATE labels SET name=? WHERE id=?", (name, lid))
                except sqlite3.IntegrityError:
                    raise InvoerFout("Er bestaat al een project met deze naam")
            elif act == "delete":
                lid = _field(body, "id", int)
                c.execute("DELETE FROM tx_labels WHERE label_id=?", (lid,))
                c.execute("DELETE FROM labels WHERE id=?", (lid,))
            elif act in ("archive", "reopen"):
                # Afronden (#174) houdt de eerste datum; nog eens afronden of
                # openen verandert niets. Een onbekend id (bijv. net verwijderd
                # in een ander venster) krijgt een duidelijke melding.
                lid = _field(body, "id", int)
                if not c.execute("SELECT 1 FROM labels WHERE id=?", (lid,)).fetchone():
                    raise InvoerFout("Dit project bestaat niet meer; laad de pagina opnieuw")
                if act == "archive":
                    c.execute("UPDATE labels SET archived_at=? WHERE id=? AND archived_at IS NULL",
                              (date.today().isoformat(), lid))
                else:
                    c.execute("UPDATE labels SET archived_at=NULL WHERE id=?", (lid,))
            else:
                raise InvoerFout("Onbekende actie")
        return {"ok": True}

    def tx_labels(self, body):
        """Een label toekennen aan of weghalen van transacties. Alleen bestaande
        transacties krijgen een label: berekende regels (zoals de aflossing bij
        de hypotheeksplitsing) hebben een uid die niet in transactions staat
        (#37). count is het aantal rijen dat echt is toegevoegd of verwijderd,
        dus zonder transacties die het label al hadden of niet hadden."""
        try:
            lid = _field(body, "label_id", int)
        except InvoerFout:
            raise InvoerFout("Ongeldig project")
        try:
            raw = _field(body, "uids", list, required=False) or []
        except InvoerFout:
            raise InvoerFout("Ongeldige lijst met transacties")
        uids = list(dict.fromkeys(raw))
        if body.get("action") not in ("add", "remove"):
            raise InvoerFout("Onbekende actie")
        remove = body["action"] == "remove"
        count = 0
        with self.lock, self.conn() as c:
            # Een label dat intussen (bijv. in een ander venster) is verwijderd,
            # krijgt geen nieuwe rijen; weghalen mag dan wel. Een afgerond
            # label (#174) blijft zoals het is: niet toekennen en niet afhalen.
            row = c.execute("SELECT archived_at FROM labels WHERE id=?", (lid,)).fetchone()
            if row is None and not remove:
                raise InvoerFout("Dit project bestaat niet meer; laad de pagina opnieuw")
            if row is not None and row[0] is not None:
                raise InvoerFout("Dit project is afgerond. Open het eerst weer op Projecten.")
            # per 500, onder de limiet van SQLite voor het aantal parameters
            for i in range(0, len(uids), 500):
                part = uids[i:i + 500]
                marks = ",".join("?" * len(part))
                if remove:
                    cur = c.execute("DELETE FROM tx_labels WHERE label_id=? AND uid IN (%s)" % marks,
                                    [lid] + part)
                else:
                    cur = c.execute("INSERT OR IGNORE INTO tx_labels (uid, label_id) "
                                    "SELECT uid, ? FROM transactions WHERE uid IN (%s)" % marks,
                                    [lid] + part)
                count += cur.rowcount
        return {"ok": True, "count": count}

    # ------------------------------------------------------------ vermogen
    def asset(self, body):
        act = body.get("action")
        with self.lock, self.conn() as c:
            if act == "add":
                name = (_field(body, "name", str, required=False) or "").strip()
                side = body.get("side")
                if not name or side not in ("bezit", "schuld"):
                    raise InvoerFout("Geef een naam en kies bezit of schuld")
                value = _field(body, "value", (str, int), required=False)
                d = self._date(_field(body, "date", str, required=False) or date.today().isoformat(), "De datum")
                cur = c.execute("INSERT INTO assets (name, side) VALUES (?,?)", (name, side))
                aid = cur.lastrowid
                if value not in (None, ""):
                    c.execute("INSERT OR REPLACE INTO valuations VALUES (?,?,?)", (aid, d, _cents(value)))
                return {"ok": True, "id": aid}
            if act == "delete":
                aid = _field(body, "id", int)
                c.execute("DELETE FROM valuations WHERE asset_id=?", (aid,))
                c.execute("DELETE FROM assets WHERE id=?", (aid,))
            elif act == "value":
                aid = _field(body, "id", int)
                d = self._date(_field(body, "date", str, required=False) or date.today().isoformat(), "De datum")
                c.execute("INSERT OR REPLACE INTO valuations VALUES (?,?,?)",
                          (aid, d, _cents(_field(body, "value", (str, int)))))
            elif act == "delvalue":
                c.execute("DELETE FROM valuations WHERE asset_id=? AND date=?",
                          (_field(body, "id", int), _field(body, "date", str)))
            else:
                raise InvoerFout("Onbekende actie")
        return {"ok": True}

    # ------------------------------------------------------------ schrijven
    def import_file(self, filename, blob):
        filename = os.path.basename(filename)
        txs = parsers.detect_and_parse(filename, blob)
        bals = parsers.camt_balances(blob) if txs and txs[0]["source"] == "bank" else []
        with self.lock, self.conn() as c:
            # Een regel met een referentie (#130): de database beslist welke uid
            # hij krijgt, in de volgorde van het bestand. Eerst de uid uit de
            # inhoud als die er al staat; dan ref_uid als die nog vrij is of
            # hetzelfde bedrag heeft (een andere datum of omschrijving geeft dus
            # geen dubbele boeking); anders de uid uit de inhoud.
            def stored(uid):
                return c.execute("SELECT amount FROM transactions WHERE uid=?", (uid,)).fetchone()
            claimed = set()
            for t in txs:
                ref_uid = t.get("ref_uid")
                if not ref_uid:
                    continue
                old = stored(ref_uid)
                fits = old is None or old[0] == t["amount"]
                if fits and ref_uid not in claimed and stored(t["content_uid"]) is None:
                    t["uid"] = ref_uid
                    claimed.add(ref_uid)
                else:
                    t["uid"] = t["content_uid"]
            for b in bals:
                c.execute("INSERT OR REPLACE INTO balances VALUES (?,?,?,?)",
                          (b["account"], b["date"], b["kind"], b["amount"]))
            cur = c.execute(
                "INSERT INTO imports (filename, source, imported_at, added, duplicates, date_from, date_to)"
                " VALUES (?,?,?,?,?,?,?)",
                (filename, txs[0]["source"], datetime.now().isoformat(timespec="seconds"), 0, 0,
                 min(t["date"] for t in txs), max(t["date"] for t in txs)))
            imp_id = cur.lastrowid
            added = dup = 0
            for t in txs:
                try:
                    c.execute(
                        "INSERT INTO transactions (uid, source, account, date, amount, counterparty,"
                        " counterparty_iban, description, tx_type, creditor_id, mandate_id, cardholder,"
                        " foreign_amt, merchant_key, import_id, country, reversal)"
                        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (t["uid"], t["source"], t["account"], t["date"], t["amount"], t["counterparty"],
                         t["counterparty_iban"], t["description"], t["tx_type"], t["creditor_id"],
                         t["mandate_id"], t["cardholder"], t["foreign"], t["merchant_key"], imp_id,
                         t.get("country", ""), 1 if t.get("reversal") else 0))
                    added += 1
                except sqlite3.IntegrityError:
                    dup += 1
                    # een terugboeking die vóór #153 is ingelezen, krijgt bij opnieuw
                    # inlezen alsnog de vlag; alleen van 0 naar 1, de rest van de rij blijft
                    if t.get("reversal"):
                        c.execute("UPDATE transactions SET reversal=1 WHERE uid=? AND reversal=0", (t["uid"],))
            if added:
                c.execute("UPDATE imports SET added=?, duplicates=? WHERE id=?", (added, dup, imp_id))
            else:
                # niets nieuws: geen regel in de importgeschiedenis
                c.execute("DELETE FROM imports WHERE id=?", (imp_id,))
        return {"source": txs[0]["source"], "added": added, "duplicates": dup, "total": len(txs),
                "from": min(t["date"] for t in txs), "to": max(t["date"] for t in txs)}

    def delete_import(self, imp_id):
        with self.lock, self.conn() as c:
            # eerst de labels van deze transacties (#79): anders blijven er
            # onzichtbare rijen achter, en een nieuwe import van hetzelfde
            # bestand (zelfde uid's) zou ze ongevraagd terugbrengen
            c.execute("DELETE FROM tx_labels WHERE uid IN (SELECT uid FROM transactions WHERE import_id=?)", (imp_id,))
            n = c.execute("DELETE FROM transactions WHERE import_id=?", (imp_id,)).rowcount
            c.execute("DELETE FROM imports WHERE id=?", (imp_id,))
        return {"deleted": n}

    def categorize(self, uid, category, scope):
        """Legt een categorie vast voor één transactie of voor alle transacties
        van de tegenpartij. Leeg ("", null of niet meegestuurd) wist de keuze;
        alleen namen uit de catalogus zijn toegestaan. Een categorie uit
        TX_ONLY geldt altijd alleen voor deze transactie. Geeft de gebruikte
        reikwijdte terug."""
        if category == "":
            category = None
        with self.lock, self.conn() as c:
            if category is not None and (not isinstance(category, str)
                                         or category not in {x["name"] for x in self.catalog(c)}):
                raise InvoerFout("Onbekende categorie")
            if category in default_rules.TX_ONLY:
                scope = "tx"
            if scope == "merchant":
                row = c.execute("SELECT merchant_key FROM transactions WHERE uid=?", (uid,)).fetchone()
                if not row:
                    raise InvoerFout("Transactie niet gevonden")
                key = row["merchant_key"]
                if category is not None:
                    c.execute("INSERT OR REPLACE INTO merchant_rules VALUES (?,?)", (key, category))
                else:
                    c.execute("DELETE FROM merchant_rules WHERE key=?", (key,))
                # losse uitzondering op deze transactie vervalt
                c.execute("DELETE FROM tx_overrides WHERE uid=?", (uid,))
            else:
                if category is not None:
                    c.execute("INSERT OR REPLACE INTO tx_overrides VALUES (?,?)", (uid, category))
                else:
                    c.execute("DELETE FROM tx_overrides WHERE uid=?", (uid,))
        return {"ok": True, "scope": "merchant" if scope == "merchant" else "tx"}

    def set_exclude(self, uid, exclude):
        with self.lock, self.conn() as c:
            if exclude:
                c.execute("INSERT OR REPLACE INTO tx_flags VALUES (?,1)", (uid,))
            else:
                c.execute("DELETE FROM tx_flags WHERE uid=?", (uid,))
        return {"ok": True}

    def vacation(self, body):
        with self.lock, self.conn() as c:
            if body.get("action") == "delete":
                c.execute("DELETE FROM vacations WHERE id=?", (_field(body, "id", int),))
            else:
                name = (_field(body, "name", str, required=False) or "").strip() or "Vakantie"
                start = self._date(_field(body, "start", str, required=False) or "", "De begindatum")
                end = self._date(_field(body, "end", str, required=False) or "", "De einddatum")
                if end < start:
                    raise InvoerFout("Geef een geldige begin- en einddatum op")
                c.execute("INSERT INTO vacations (name, start, end) VALUES (?,?,?)", (name, start, end))
        return {"ok": True}

    def home(self, body):
        """Woongebied beheren: plaatsen die bij vakanties als thuis gelden."""
        act = body.get("action")
        with self.lock:
            if act == "set_learn":
                changed = {"home_learn": bool(_field(body, "learn", bool, required=False))}
            else:
                name = engine.normalize_place(_field(body, "name", str, required=False))
                if not name:
                    raise InvoerFout("Geef een plaatsnaam op")
                if len(name) > HOME_NAME_MAX:
                    raise InvoerFout("Een plaatsnaam is hooguit %d tekens" % HOME_NAME_MAX)
                st = self.settings()
                places = [engine.normalize_place(x) for x in st["home_places"]]
                never = [engine.normalize_place(x) for x in st["never_learn"]]
                # een plaats staat op hooguit één van de twee lijsten
                if act == "add":
                    target, other = places, never
                elif act == "never_learn":
                    target, other = never, places
                elif act == "remove":
                    target, other = None, places
                elif act == "allow":
                    target, other = None, never
                else:
                    raise InvoerFout("Onbekende actie")
                if name in other:
                    other.remove(name)
                if target is not None and name not in target:
                    if len(target) >= HOME_LIST_MAX:
                        raise InvoerFout("Een lijst bevat hooguit %d plaatsen" % HOME_LIST_MAX)
                    target.append(name)
                changed = {"home_places": sorted(set(places)), "never_learn": sorted(set(never))}
            with self.conn() as c:
                for k, v in changed.items():
                    c.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (k, json.dumps(v)))
        return {"ok": True}

    def set_recurring(self, key, state):
        with self.lock, self.conn() as c:
            if state in ("yes", "no"):
                c.execute("INSERT OR REPLACE INTO recurring_overrides VALUES (?,?)", (key, state))
            else:
                c.execute("DELETE FROM recurring_overrides WHERE key=?", (key,))
        return {"ok": True}

    def save_settings(self, s):
        ibans = _field(s, "own_ibans", list, required=False) or []
        names = _field(s, "own_names", list, required=False) or []
        clean = {
            "own_ibans": [x.strip().replace(" ", "").upper() for x in ibans if x.strip()],
            "own_names": [x.strip() for x in names if x.strip()],
        }
        with self.lock, self.conn() as c:
            for k, v in clean.items():
                c.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (k, json.dumps(v)))
        return {"ok": True}

    def set_account_closed(self, source, account, closed):
        """Sluit een rekening af of heropent hem. Vaste lasten op een afgesloten
        rekening gelden als gestopt zodra er geen nieuwe boekingen meer komen."""
        key = [str(source or ""), str(account or "")]
        with self.lock, self.conn() as c:
            if not c.execute("SELECT 1 FROM transactions WHERE source=? AND IFNULL(account,'')=? LIMIT 1",
                             key).fetchone():
                raise InvoerFout("Onbekende rekening")
            row = c.execute("SELECT v FROM settings WHERE k='closed_accounts'").fetchone()
            cur = [a for a in (json.loads(row["v"]) if row else []) if list(a) != key]
            if closed:
                cur.append(key)
            c.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", ("closed_accounts", json.dumps(cur)))
        return {"ok": True}


# ---------------------------------------------------------------- terugzetten (#17)
# Plan: §3 tot en met §5 van docs/plans/2026-12-24-backup-downloaden-en-terugzetten.md.

RESTORE_ROUTES = ("/api/restore/check", "/api/restore")
RESTORE_MAX_UPLOAD = 200 * 1024 * 1024
RESTORE_MAX_REQUEST = 4 * 1024
RESTORE_UPLOAD_DEADLINE = 600.0     # seconden voor de hele upload
RESTORE_READ_TIMEOUT = 30.0         # seconden dat de upload mag stilvallen
RESTORE_TOKEN_TTL = 15 * 60.0       # seconden dat een controle geldig blijft
RESTORE_WAIT_IDLE = 5.0             # seconden wachten op een lopende schrijfactie van het foutenlog
RESTORE_BLOCK = 1000                # rijen per executemany
RESTORE_CHECK_DEADLINE = 300.0      # seconden voor de hele controle van een bestand
PROGRESS_STEPS = 10000              # SQLite-instructies tussen twee blikken op de klok
SPACE_MARGIN = 50 * 1024 * 1024     # bovenop 10% van wat er nodig is
SQLITE_HEADER = b"SQLite format 3\x00"
RESTORE_MAX_OBJECTS = 200           # tabellen en indexen; FinApp maakt er zelf 34

# Verplichte tabellen per user_version (index). Versie 0 is alles van vóór
# de schemaversie; vanaf versie 1 de tabellen die SCHEMA sinds de eerste
# versie in git heeft. Later toegevoegde tabellen maakt SCHEMA zo nodig aan.
_FIRST_TABLES = ("transactions", "imports", "tx_overrides", "merchant_rules", "recurring_overrides",
                 "categories", "settings", "tx_flags", "vacations", "balances", "assets", "valuations",
                 "labels", "tx_labels", "mortgage_parts", "mortgage_rates", "mortgage_corrections")
REQUIRED_TABLES = [("transactions",), _FIRST_TABLES, _FIRST_TABLES, _FIRST_TABLES, _FIRST_TABLES]
# (tabel, kolom) die na de omzettingen een ander type of een andere
# primaire sleutel mag hebben dan in de eigen SCHEMA. Leeg: bij het bouwen
# getoetst aan elke versie van SCHEMA in git (aa832aa, dbd9cc5, 5006894,
# d6b8013), en daar wijkt na _migrate_1 geen kolom af. _migrate_3 voegt
# transactions.reversal toe met hetzelfde type als in SCHEMA (#153),
# _migrate_4 labels.archived_at (#174).
HISTORICAL_COLUMN_EXCEPTIONS = frozenset()

# Waarden die de app nodig heeft, bovenop de controle op type per kolom.
NOT_NULL_COLUMNS = {"transactions": ("date", "amount"), "balances": ("amount",), "valuations": ("value",),
                    "mortgage_parts": ("principal", "start"), "mortgage_corrections": ("balance",),
                    "vacations": ("start", "end")}
DATE_COLUMNS = {"transactions": ("date",), "imports": ("date_from", "date_to"), "vacations": ("start", "end"),
                "balances": ("date",), "valuations": ("date",), "mortgage_parts": ("start",),
                "mortgage_rates": ("date",), "mortgage_corrections": ("date",), "labels": ("archived_at",)}
MAX_INT = 2 ** 53 - 1      # het grootste gehele getal dat JavaScript exact kent
# Grenzen bij het terugzetten: (laagste, hoogste) of een SQL-voorwaarde voor
# een fout. Ruimer dan bij de invoer (besluit van de eigenaar): alleen wat de
# veiligheid vraagt, zodat een back-up met oudere waarden (vóór #65) terug kan.
# De looptijd begrenst de rekenlus van mortgage.schedule. Een andere kolom met
# gehele getallen ligt tussen -MAX_INT en MAX_INT, een id (de naam eindigt op
# id) tussen 0 en MAX_INT. Kleur en soort heeft de app nooit anders opgeslagen,
# reversal is altijd 0 of 1 (#153).
VALUE_RULES = {("mortgage_parts", "term_months"): (1, 1200), ("transactions", "reversal"): (0, 1),
               ("mortgage_parts", "rate"): (-100, 100), ("mortgage_rates", "rate"): (-100, 100),
               ("labels", "color"): "%s NOT GLOB '#" + "[0-9a-fA-F]" * 6 + "'",
               ("assets", "side"): "coalesce(%s NOT IN ('bezit', 'schuld'), 1)"}


def _texts(v):
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def _pairs(v):
    return isinstance(v, list) and all(isinstance(x, list) and len(x) == 2 and _texts(x) for x in v)


def _is(kind):
    return lambda v: isinstance(v, kind)


SETTING_CHECKS = {"own_ibans": _texts, "own_names": _texts, "home_places": _texts, "never_learn": _texts,
                  "closed_accounts": _pairs, "renamed_categories": _pairs,
                  "mortgage_split": _is(bool), "home_learn": _is(bool),
                  # vóór #104 had het patroon geen lengtegrens: alleen tegen misbruik
                  "mortgage_match": lambda v: isinstance(v, str) and len(v) <= 10000}

# Authorizer per fase: (handelingen, PRAGMA's, functies); al het andere,
# zoals ATTACH, triggers, views en virtuele tabellen, wordt geweigerd.
_READ_PRAGMAS = frozenset(("table_list", "table_info", "table_xinfo", "index_list", "integrity_check",
                           "user_version", "trusted_schema"))
_READ_FUNCTIONS = frozenset(("count", "min", "max", "typeof", "length"))
AUTH_READ = (frozenset((sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ)), _READ_PRAGMAS, _READ_FUNCTIONS)
# wat SCHEMA en MIGRATIONS doen; printf en substr roept SQLite zelf aan bij ALTER TABLE ADD COLUMN
AUTH_WORK = (AUTH_READ[0] | {sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE,
                             sqlite3.SQLITE_CREATE_TABLE, sqlite3.SQLITE_CREATE_INDEX, sqlite3.SQLITE_ALTER_TABLE,
                             sqlite3.SQLITE_REINDEX, sqlite3.SQLITE_TRANSACTION},
             _READ_PRAGMAS, _READ_FUNCTIONS | {"like", "printf", "substr"})
_NO_HARDLINKS = {errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS}

NOTHING_CHANGED = " Er is niets veranderd."
R_NOT_DB = "Dit is geen back-up van FinApp: het bestand is geen database." + NOTHING_CHANGED
R_CORRUPT = "Dit bestand is beschadigd: de controle van de database is mislukt." + NOTHING_CHANGED
R_NOT_FINAPP = "Dit is geen back-up van FinApp: %s." + NOTHING_CHANGED
R_FOREIGN = ("Dit bestand bevat onderdelen die FinApp zelf nooit maakt en wordt daarom niet teruggezet."
             + NOTHING_CHANGED)
R_UNREADABLE = "De gegevens in dit bestand kan FinApp niet lezen (%s)." + NOTHING_CHANGED
R_NEWER = ("Deze back-up heeft databaseversie %d; deze FinApp kent versie %d. Werk FinApp eerst bij en zet de "
           "back-up daarna terug." + NOTHING_CHANGED)
R_MIGRATE = "De back-up kon niet worden omgezet naar databaseversie %d (%s)." + NOTHING_CHANGED
R_OLD_SQLITE = ("Deze FinApp kan het bestand niet veilig controleren: SQLite %s is te oud."
                + NOTHING_CHANGED)
R_CHECK_FAILED = "De controle van het bestand is mislukt (%s)." + NOTHING_CHANGED
R_TOO_SLOW = "De controle van het bestand duurde te lang en is afgebroken." + NOTHING_CHANGED
R_TOO_BIG = ("Het bestand is groter dan 200 MiB; zo'n groot bestand kan FinApp niet terugzetten. In de README "
             "staat hoe het met de hand kan.")
R_INCOMPLETE = "Het bestand is niet helemaal aangekomen. Probeer het opnieuw."
R_BAD_LENGTH = "Ongeldige lengte van het verzoek"
R_BUSY = ("Er wordt al een back-up gecontroleerd of teruggezet, misschien in een ander venster. Wacht tot dat "
          "klaar is en probeer het opnieuw.")
R_SPACE = ("Er is te weinig vrije ruimte op de schijf van de database om veilig terug te zetten: nodig is "
           "ongeveer %s, vrij is %s." + NOTHING_CHANGED)
R_EXPIRED = "De controle van het bestand is verlopen. Kies het bestand opnieuw."
R_CHANGED = ("De gegevens in FinApp zijn intussen veranderd. Kijk de samenvatting opnieuw na en bevestig nog "
             "een keer.")
R_COPY_FAILED = ("Er kon geen kopie van de huidige gegevens worden gemaakt (%s), dus er is niets teruggezet. "
                 "Controleer de schijfruimte en de schrijfrechten op %s.")
R_FAILED = "Het terugzetten is mislukt (%s). Je gegevens zijn niet veranderd."
R_REPLACED = ("De back-up is teruggezet, maar de controle daarna is mislukt (%s). De gegevens van vóór het "
              "terugzetten staan in %s (%s).")
R_UNCERTAIN = ("Het terugzetten is mogelijk gelukt, maar dat kon niet worden vastgesteld (%s). De gegevens van "
               "vóór het terugzetten staan in %s (%s).")
R_AGAIN = " Die kopie kun je hier op dezelfde manier terugzetten."
R_RESTORED_MEANWHILE = ("Er is intussen een back-up teruggezet; deze wijziging is niet uitgevoerd. Ververs de "
                        "pagina en probeer het opnieuw.")


class RestoreFout(Exception):
    """Terugzetten geweigerd of mislukt. De tekst is voor de gebruiker; extra
    velden (reason, backup_path, ...) gaan mee in het antwoord."""

    def __init__(self, message, status=400, **extra):
        super().__init__(message)
        self.status = status
        self.extra = extra

    def body(self):
        return dict(self.extra, error=str(self))


def _cause(e):
    """De oorzaak tussen haakjes in een melding, in vaste woorden: geen
    Python-fout of pad in een antwoord. De technische tekst gaat naar stderr."""
    e = e.cause if isinstance(e, (CopyFout, MigratieFout)) else e
    ErrorLog._stderr("FinApp: back-up of terugzetten: %s: %s" % (type(e).__name__, e))
    text, no = str(e).lower(), getattr(e, "errno", None)
    if isinstance(e, TimeoutError) or "locked" in text or "busy" in text:
        return "de database bleef te lang bezet"
    if no in (errno.ENOSPC, errno.EDQUOT) or "disk is full" in text:
        return "de schijf is vol"
    if no in (errno.EACCES, errno.EPERM, errno.EROFS) or "readonly" in text:
        return "geen schrijfrechten in de map van de database"
    return "de database is onleesbaar" if isinstance(e, sqlite3.DatabaseError) else "een onverwachte fout"


def _mb(n):
    """Bytes als '12,3 MB' of '48 MB' (decimaal, zoals een besturingssysteem dat toont)."""
    s = "%.1f" % (n / 1e6)
    return (s[:-2] if s.endswith(".0") else s).replace(".", ",") + " MB"


def _size(path):
    """Grootte van een database met haar -wal, 0 voor wat er niet is."""
    total = 0
    for p in (str(path), str(path) + "-wal"):
        try:
            total += os.path.getsize(p)
        except OSError:
            pass
    return total


def need_space(total):
    """Benodigde vrije ruimte voor total bytes, met de marge."""
    return total + total // 10 + SPACE_MARGIN


def confirm_space(live, new):
    """Wat bevestigen hooguit schrijft (§5): de automatische kopie (live), de
    groei van het live bestand en het journaal of de -wal van de vervanging."""
    return need_space(live + max(0, new - live) + new)


def check_space(folder, need):
    free = shutil.disk_usage(str(folder)).free
    if free < need:
        raise RestoreFout(R_SPACE % (_mb(need), _mb(free)), 507)


def _authorizer(phase):
    actions, pragmas, functions = phase

    def auth(action, arg1, arg2, db, source):
        if action == sqlite3.SQLITE_PRAGMA:
            ok = (arg1 or "").lower() in pragmas
        elif action == sqlite3.SQLITE_FUNCTION:
            ok = (arg2 or "").lower() in functions
        else:
            ok = action in actions
        return sqlite3.SQLITE_OK if ok else sqlite3.SQLITE_DENY
    return auth


def open_untrusted(uri, phase, guard=None):
    """Verbinding op een geüpload bestand of de werkkopie: trusted_schema uit
    (en nagelezen), de authorizer van de fase en de termijn (guard)."""
    c = sqlite3.connect(uri, uri=True, isolation_level=None, timeout=COPY_BUSY_TIMEOUT)
    c.set_progress_handler(guard, PROGRESS_STEPS)
    try:
        c.execute("PRAGMA trusted_schema=OFF")
        if c.execute("PRAGMA trusted_schema").fetchone() != (0,):
            raise RestoreFout(R_OLD_SQLITE % sqlite3.sqlite_version, 500)
        c.set_authorizer(_authorizer(phase))
    except BaseException:
        c.close()
        raise
    return c


# Expressies in het schema rekent SQLite uit bij integrity_check en bij de
# omzettingen, ondanks authorizer en trusted_schema. FinApp maakt zelf nooit
# CHECK, COLLATE, gegenereerde kolommen (AS) of een DEFAULT die geen letterlijke
# waarde is, en alleen de indexen uit SCHEMA (in elke versie in git dezelfde).
_EXPRESSION_RE = re.compile(r"\b(?:CHECK|COLLATE|GENERATED|AS)\b", re.I)
_LITERAL_RE = re.compile(r"NULL|[-+]?[0-9]+(?:\.[0-9]+)?|'(?:[^']|'')*'", re.I)


@functools.lru_cache(maxsize=1)
def _own_indexes():
    with contextlib.closing(sqlite3.connect(":memory:")) as c:
        c.executescript(SCHEMA)
        return {n.lower(): " ".join(q.split()) for n, q in c.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL")}


def _has_expressions(c, kind, name, sql):
    """Of een tabel of index uit het bestand iets bevat dat SQLite zou uitrekenen."""
    if kind == "index":     # zonder sql: een autoindex bij UNIQUE of PRIMARY KEY
        return sql is not None and " ".join(sql.split()) != _own_indexes().get(name.lower())
    cols = c.execute('PRAGMA table_xinfo("%s")' % name.replace('"', '""')).fetchall()
    return bool(_EXPRESSION_RE.search(sql or "")) or any(
        r[6] or (r[4] is not None and not _LITERAL_RE.fullmatch(r[4])) for r in cols)


def inspect_upload(path, guard=None):
    """Het geüploade bestand lezen zonder het te wijzigen (§3); geeft de user_version."""
    with open(str(path), "rb") as f:
        if f.read(len(SQLITE_HEADER)) != SQLITE_HEADER:
            raise RestoreFout(R_NOT_DB)
    try:
        with contextlib.closing(open_untrusted(_db_uri(path, "ro", immutable=True), AUTH_READ, guard)) as c:
            objects = c.execute("SELECT type, name, sql FROM sqlite_master LIMIT ?",
                                (RESTORE_MAX_OBJECTS + 1,)).fetchall()
            if len(objects) > RESTORE_MAX_OBJECTS:      # elk object kost geheugen en tijd in de controle
                raise RestoreFout(R_NOT_FINAPP % ("meer dan %d tabellen en indexen" % RESTORE_MAX_OBJECTS))
            listed = c.execute("PRAGMA table_list").fetchall()       # leeg vóór SQLite 3.37
            if any(t not in ("table", "index") or (sql or "").lstrip().upper().startswith("CREATE VIRTUAL")
                   for t, _, sql in objects) or any(r[2] != "table" for r in listed) \
                    or any(_has_expressions(c, *o) for o in objects):
                raise RestoreFout(R_FOREIGN)
            ok = c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            version = c.execute("PRAGMA user_version").fetchone()[0]
    except (sqlite3.DatabaseError, UnicodeError) as e:     # UnicodeError: ongeldige UTF-8 in het schema
        raise RestoreFout(R_CORRUPT) from e
    if not ok:
        raise RestoreFout(R_CORRUPT)
    if version > len(MIGRATIONS):
        raise RestoreFout(R_NEWER % (version, len(MIGRATIONS)))
    if version < 0:
        raise RestoreFout(R_NOT_FINAPP % ("onbekende databaseversie %d" % version))
    tables = {n.lower() for t, n, _ in objects if t == "table"}
    for t in REQUIRED_TABLES[version]:
        if t not in tables:
            raise RestoreFout(R_NOT_FINAPP % ("de tabel %s ontbreekt" % t))
    return version


def _affinity(decl):
    """De type-affiniteit van SQLite bij een gedeclareerd type (de regels op volgorde)."""
    d = (decl or "").upper()
    for aff, marks in (("integer", ("INT",)), ("text", ("CHAR", "CLOB", "TEXT")), ("blob", ("BLOB",)),
                       ("real", ("REAL", "FLOA", "DOUB"))):
        if any(m in d for m in marks):
            return aff
    return "numeric" if d else "blob"


# per affiniteit de typen die een waarde in de verse database mag hebben
_ALLOWED_TYPES = {"integer": "'integer'", "text": "'text'", "real": "'real','integer'"}


def _columns(new, work, table):
    """De kolommen van table uit de eigen SCHEMA (de verse database), getoetst
    aan de werkkopie: bestaat, zelfde affiniteit, zelfde primaire sleutel."""
    expected = new.execute('PRAGMA table_info("%s")' % table).fetchall()
    got = {r[1].lower(): r for r in work.execute('PRAGMA table_info("%s")' % table)}
    for _, name, decl, _, _, pk in expected:
        g = got.get(name.lower())
        if g is None:
            raise RestoreFout(R_NOT_FINAPP % ("de kolom %s.%s ontbreekt" % (table, name)))
        if (table, name) in HISTORICAL_COLUMN_EXCEPTIONS:
            continue
        if _affinity(g[2]) != _affinity(decl):
            raise RestoreFout(R_NOT_FINAPP % ("de kolom %s.%s heeft een ander type" % (table, name)))
        if g[5] != pk:
            raise RestoreFout(R_NOT_FINAPP % ("de primaire sleutel van %s wijkt af" % table))
    return [(r[1], _affinity(r[2]), r[5]) for r in expected]


def _check_values(c, table, cols):
    """Waarden in de verse database, dus na de typeconversie van SQLite: type,
    NOT NULL en de grenzen van VALUE_RULES."""
    nn = set(NOT_NULL_COLUMNS.get(table, ()))
    conds = []
    for name, aff, _ in cols:
        q, bad = '"%s"' % name, []
        if aff in _ALLOWED_TYPES:
            bad.append("typeof(%s) NOT IN (%s,'null')" % (q, _ALLOWED_TYPES[aff]))
        if name in nn:
            bad.append("%s IS NULL" % q)
        rule = VALUE_RULES.get((table, name))
        if rule is None and aff == "integer":
            rule = (0 if name.endswith("id") else -MAX_INT, MAX_INT)
        if rule is not None:
            bad.append("%s NOT BETWEEN %d AND %d" % ((q,) + rule) if isinstance(rule, tuple) else rule % q)
        conds.append("sum(coalesce(%s, 0))" % " OR ".join(bad) if bad else "0")
    if conds:
        row = c.execute('SELECT %s FROM "%s"' % (", ".join(conds), table)).fetchone()
        for i, (name, _, _) in enumerate(cols):
            if row[i]:
                raise RestoreFout(R_UNREADABLE % ("ongeldige waarde in %s.%s" % (table, name)))
    for name in DATE_COLUMNS.get(table, ()):
        for (v,) in c.execute('SELECT "%s" FROM "%s" WHERE "%s" IS NOT NULL' % (name, table, name)):
            if not parsers.valid_date(v):
                raise RestoreFout(R_UNREADABLE % ("ongeldige datum in %s.%s" % (table, name)))


def _no_constant(name):
    raise ValueError("geen JSON: %s" % name)


def _check_settings(c):
    for k, v in c.execute("SELECT k, v FROM settings"):
        try:
            val = json.loads(v, parse_constant=_no_constant)
        except (TypeError, ValueError, RecursionError):
            raise RestoreFout(R_UNREADABLE % ("instelling %s is geen geldige JSON" % k))
        if not SETTING_CHECKS.get(k, _is(object))(val):
            raise RestoreFout(R_UNREADABLE % ("instelling %s heeft een ongeldig type" % k))


def build_fresh(work, new, version, page_size, guard=None):
    """Zet de werkkopie om en vult daarmee de verse database (§3)."""
    with contextlib.closing(open_untrusted(_db_uri(work, "rw"), AUTH_WORK, guard)) as w, \
            contextlib.closing(sqlite3.connect(_db_uri(new, "rw"), uri=True, isolation_level=None)) as n:
        w.row_factory = sqlite3.Row         # zoals in _migrate: omzettingen lezen kolommen op naam
        n.set_progress_handler(guard, PROGRESS_STEPS)
        try:
            apply_migrations(w, version)
        except (MigratieFout, sqlite3.Error) as e:
            raise RestoreFout(R_MIGRATE % (len(MIGRATIONS), _cause(e))) from e
        n.execute("PRAGMA page_size=%d" % page_size)
        n.execute("PRAGMA journal_mode=DELETE")
        n.executescript(SCHEMA)
        n.execute("PRAGMA user_version=%d" % len(MIGRATIONS))
        tables = [r[0] for r in n.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite%' ORDER BY name")]
        try:
            n.execute("BEGIN")
            for t in tables:
                cols = _columns(n, w, t)
                for name, _, pk in cols:
                    # vóór het invoegen: anders deelt SQLite voor een NULL-id een nieuw id uit
                    if pk and w.execute('SELECT count(*) FROM "%s" WHERE "%s" IS NULL' % (t, name)).fetchone()[0]:
                        raise RestoreFout(R_UNREADABLE % ("ongeldige waarde in %s.%s" % (t, name)))
                names = ", ".join('"%s"' % x[0] for x in cols)
                insert = 'INSERT INTO "%s" (%s) VALUES (%s)' % (t, names, ",".join("?" * len(cols)))
                cur = w.execute('SELECT %s FROM "%s"' % (names, t))
                rows = cur.fetchmany(RESTORE_BLOCK)
                while rows:
                    n.executemany(insert, rows)
                    rows = cur.fetchmany(RESTORE_BLOCK)
                _check_values(n, t, cols)
            # tellers van AUTOINCREMENT: nooit lager dan in de back-up
            for name, seq in w.execute("SELECT name, seq FROM sqlite_sequence"):
                if name in tables and not (isinstance(seq, int) and 0 <= seq <= MAX_INT):
                    raise RestoreFout(R_UNREADABLE % ("ongeldige teller voor %s" % name))
                if name in tables and not n.execute("UPDATE sqlite_sequence SET seq=max(seq, ?) WHERE name=?",
                                                    (seq, name)).rowcount:
                    n.execute("INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)", (name, seq))
            _check_settings(n)
            n.execute("COMMIT")
        except sqlite3.Error as e:
            raise RestoreFout(R_UNREADABLE % _cause(e)) from e


def read_probe(new):
    """De leesproef (§3): de verse database zoals de app haar leest en verstuurt."""
    try:
        d = Store(new).data()      # de versie is al de nieuwste: geen migratieback-up
        encode_data(d)
        json.dumps(d, allow_nan=False)
    except Exception as e:
        raise RestoreFout(R_UNREADABLE % _cause(e)) from e


def summary(c):
    """Wat de samenvatting vóór bevestigen toont (zonder slot)."""
    n, first, last = c.execute("SELECT count(*), min(date), max(date) FROM transactions").fetchone()
    imports, last_import = c.execute("SELECT count(*), max(imported_at) FROM imports").fetchone()
    return {"transactions": n, "from": first, "to": last, "imports": imports, "last_import": last_import,
            "own_rules": c.execute("SELECT count(*) FROM own_rules").fetchone()[0],
            "version": c.execute("PRAGMA user_version").fetchone()[0]}


def fsync_path(path, folder=False):
    """Schrijft path duurzaam naar de schijf. Een map kan niet op elk
    bestandssysteem (EINVAL, ENOTSUP): dan gaat het zonder."""
    fd = os.open(str(path), os.O_RDONLY)
    try:
        os.fsync(fd)
    except OSError as e:
        if not (folder and e.errno in (errno.EINVAL, errno.ENOTSUP, getattr(errno, "EOPNOTSUPP", errno.ENOTSUP))):
            raise
    finally:
        os.close(fd)


def publish_copy(tmp, names):
    """Geeft tmp een definitieve naam uit names zonder ooit iets te
    overschrijven (§4 stap 6): met een harde link, of anders door de naam te
    reserveren met O_EXCL en tmp daarover te zetten. Geeft het pad."""
    link = True
    for final in itertools.islice(names, 1000):
        if link:
            try:
                os.link(str(tmp), str(final))
                return final
            except FileExistsError:
                continue
            except OSError as e:
                if e.errno not in _NO_HARDLINKS:
                    raise
                link = False
        try:
            fd = os.open(str(final), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            continue
        try:
            os.close(fd)
            os.replace(str(tmp), str(final))
        except BaseException:
            try:
                os.unlink(str(final))       # alleen ons eigen, lege, gereserveerde bestand
            except OSError:
                pass
            raise
        return final
    raise FileExistsError(errno.EEXIST, "geen vrije naam voor de kopie")


class Restorer:
    """store.restore: lock (de handler neemt het zonder wachten) en hooguit één klaarstaande controle."""

    def __init__(self, store):
        self.store = store
        self.lock = threading.Lock()
        self._plock = threading.Lock()
        self._pending = None

    # ------------------------------------------------------------ klaarstaande controle
    def _put(self, p):
        """Zet p klaar; een vorige controle vervalt met haar bestand."""
        p["timer"] = threading.Timer(max(0.0, p["expires"] - self.store.clock()), self._drop, (p["token"],))
        p["timer"].daemon = True
        with self._plock:
            old, self._pending = self._pending, p
        if old is not None:
            old["timer"].cancel()
            remove_tmp(old["path"])
        p["timer"].start()

    def _take(self, token):
        """Haalt de controle van dit token weg en geeft haar, of None als het
        token onbekend of verlopen is. Een onbekend token raakt niets."""
        with self._plock:
            p = self._pending
            if (p is None or not isinstance(token, str) or not token.isascii()
                    or not hmac.compare_digest(p["token"], token)):
                return None
            self._pending = None
        p["timer"].cancel()
        if self.store.clock() > p["expires"]:
            remove_tmp(p["path"])
            return None
        return p

    def _drop(self, token):
        """Annuleren of verlopen: alleen de controle van dit token."""
        p = self._take(token)
        if p is not None:
            remove_tmp(p["path"])

    cancel = _drop

    def _answer(self, p):
        return {"token": p["token"], "filename": p["filename"], "size": p["size"], "file": p["file"],
                "live": p["live"], "latest": len(MIGRATIONS),
                "expires_in": max(0, int(p["expires"] - self.store.clock()))}

    def _live(self, p):
        """Samenvatting en momentopname van de live database; de aanroeper heeft Store.lock."""
        with contextlib.closing(self.store.conn()) as c:
            p["live"] = summary(c)
        p["snapshot"] = self.store.snapshot()

    # ------------------------------------------------------------ controle
    def check(self, upload, filename, size):
        """POST /api/restore/check na het ontvangen (§3). Gooit RestoreFout."""
        db, clock = self.store.path, self.store.clock
        deadline = clock() + RESTORE_CHECK_DEADLINE
        guard = lambda: clock() > deadline         # noqa: E731 - progress-handler: True breekt af
        work = new = None
        try:
            version = inspect_upload(upload, guard)
            work = tmp_file(db, "work")
            copy_db(upload, work, deadline, clock=clock, immutable=True)
            new = tmp_file(db, "new")
            with contextlib.closing(sqlite3.connect(_db_uri(db, "ro"), uri=True)) as c:
                page_size = c.execute("PRAGMA page_size").fetchone()[0]
            build_fresh(work, new, version, page_size, guard)
            remove_tmp(work)
            work = None
            read_probe(new)
            if guard():         # ook de leesproef telt mee, al breekt die niet tussentijds af
                raise RestoreFout(R_TOO_SLOW, 500)
            with contextlib.closing(sqlite3.connect(_db_uri(new, "ro"), uri=True)) as c:
                found = dict(summary(c), version=version)
            p = {"token": secrets.token_urlsafe(16), "path": new, "filename": filename, "size": size,
                 "file": found, "version": version, "expires": self.store.clock() + RESTORE_TOKEN_TTL}
            with self.store.lock:
                self._live(p)
        except BaseException as e:
            if new is not None:
                remove_tmp(new)
            if isinstance(e, (RestoreFout, CopyFout, sqlite3.Error)) and clock() > deadline:
                raise RestoreFout(R_TOO_SLOW, 500) from e      # afgebroken door de termijn
            if isinstance(e, (CopyFout, sqlite3.Error, OSError, UnicodeError)):
                raise RestoreFout(R_CHECK_FAILED % _cause(e), 500) from e
            raise
        finally:
            if work is not None:
                remove_tmp(work)
        self._put(p)
        return self._answer(p)

    # ------------------------------------------------------------ bevestigen
    def confirm(self, token):
        """POST /api/restore, action confirm (§4); elke uitkomst behalve succes is een RestoreFout."""
        p = self._take(token)
        if p is None:
            raise RestoreFout(R_EXPIRED)
        store, keep = self.store, False
        try:
            if not store.lock.acquire(timeout=COPY_DEADLINE):
                raise RestoreFout(R_FAILED % "de database bleef te lang bezet", 500)
            try:
                rev, clean = p["snapshot"]
                now_rev, now_clean = store.snapshot()
                if not (clean and now_clean and rev == now_rev):
                    self._live(p)
                    keep = True
                    raise RestoreFout(R_CHANGED, 409, reason="restore_changed", **self._answer(p))
                check_space(store.path.parent, confirm_space(_size(store.path), _size(p["path"])))
                store.set_restoring(True)
                try:
                    return self._replace(p)
                finally:
                    store.set_restoring(False)
            finally:
                store.lock.release()
        finally:
            if keep:
                self._put(p)
            else:
                remove_tmp(p["path"])

    def _replace(self, p):
        """Stap 5 tot en met 8 van §4, onder Store.lock en met de vlag restoring."""
        store, db = self.store, self.store.path
        if not store.errors.wait_idle(RESTORE_WAIT_IDLE):
            raise RestoreFout(R_FAILED % "het foutenlog bleef bezet", 500)
        backup, size = self._auto_copy()
        where = {"backup_path": str(backup), "backup_size": size}

        def after(text, reason, e):         # vervangen of misschien vervangen: met pad en grootte
            msg = text % (_cause(e), backup, _mb(size))
            self._log(msg)
            return RestoreFout(msg + (R_AGAIN if size <= RESTORE_MAX_UPLOAD else ""), 500, reason=reason, **where)

        try:
            copy_db(p["path"], db, store.clock() + COPY_DEADLINE, clock=store.clock)
        except CopyFout as e:
            if e.outcome == COPY_NOT:
                raise RestoreFout(R_FAILED % _cause(e), 500) from e
            store.new_generation()          # wachtende schrijfacties weigeren
            raise after(R_UNCERTAIN, "restore_uncertain", e) from e
        store.new_generation()
        try:
            self._after_check()
        except Exception as e:
            raise after(R_REPLACED, "restore_replaced_check_failed", e) from e
        self._log("Back-up teruggezet uit %s; kopie van daarvoor: %s (%s)" % (p["filename"], backup, _mb(size)))
        return dict(where, ok=True, filename=p["filename"],
                    migrated_from=p["version"] if p["version"] < len(MIGRATIONS) else None)

    def _auto_copy(self):
        """De automatische kopie van de live database (§4 stap 6): (pad, grootte)."""
        store, db = self.store, self.store.path
        tmp = None
        try:
            tmp = tmp_file(db, "backup")
            copy_db(db, tmp, store.clock() + COPY_DEADLINE, clock=store.clock)
            seal_copy(tmp)
            os.chmod(str(tmp), stat.S_IMODE(os.stat(str(db)).st_mode))
            fsync_path(tmp)                 # pas vervangen als de kopie echt op de schijf staat
            final = publish_copy(tmp, store.backup_names(len(MIGRATIONS), "-voor-terugzetten"))
            fsync_path(db.parent, folder=True)
            return final, os.path.getsize(str(final))
        except (CopyFout, sqlite3.Error, OSError) as e:
            raise RestoreFout(R_COPY_FAILED % (_cause(e), db.parent), 500) from e
        finally:
            if tmp is not None:
                remove_tmp(tmp)

    def _after_check(self):
        """Nacontrole op een nieuwe verbinding (§4 stap 8)."""
        with contextlib.closing(sqlite3.connect(_db_uri(self.store.path, "rw"), uri=True,
                                                timeout=COPY_BUSY_TIMEOUT)) as c:
            check = c.execute("PRAGMA quick_check").fetchone()[0]
            if check != "ok":
                raise sqlite3.DatabaseError("quick_check: %s" % check)
            v = c.execute("PRAGMA user_version").fetchone()[0]
            if v != len(MIGRATIONS):
                raise sqlite3.DatabaseError("databaseversie %d" % v)
            if c.execute("PRAGMA journal_mode").fetchone()[0] == "wal":
                try:
                    c.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                except sqlite3.Error:
                    pass        # een lezer houdt het tegen; SQLite doet het later bij een checkpoint

    @staticmethod
    def _log(text):
        try:
            print("FinApp: %s" % text, flush=True)
        except Exception:       # een kapotte uitvoer verdringt nooit de uitkomst
            pass


# ---------------------------------------------------------------- HTTP

# Routes; in het foutenlog en op stderr komt alleen een naam uit deze lijsten
# (of een vaste naam uit _route_label), nooit het pad zoals het binnenkwam.
ERRORS_ROUTE = "/api/errors"
POST_ROUTES = ("/api/import", "/api/categorize", "/api/recurring", "/api/settings", "/api/account",
               "/api/exclude", "/api/vacations", "/api/home", "/api/labels", "/api/tx_labels",
               "/api/assets", "/api/mortgage", "/api/rules", "/api/delete_import", ERRORS_ROUTE)
GET_ROUTES = ("/api/data", "/api/backup", ERRORS_ROUTE)
POST_MAX_BODY = 50 * 1024 * 1024


def _route_label(path):
    if path in POST_ROUTES or path in GET_ROUTES or path in RESTORE_ROUTES:
        return path
    if path in ("/", "/index.html"):
        return "/"
    return "/static/…" if path.startswith("/static/") else "(onbekend pad)"


TRACE_MAX_FRAMES = 100
TRACE_MAX_CHAIN = 5


def _safe_trace(exc):
    """Type en plekken van een uitzondering, met onderliggende uitzonderingen
    erboven (hooguit TRACE_MAX_CHAIN, zonder cycli). Per plek alleen
    bestandsnaam, regel en functie: de tekst van een uitzondering, broncode of
    een pad kan ingevoerde gegevens bevatten (#65, optie B)."""
    chain, seen = [], set()
    e = exc
    while e is not None and id(e) not in seen and len(chain) < TRACE_MAX_CHAIN:
        seen.add(id(e))
        chain.append(e)
        e = e.__cause__ if e.__cause__ is not None else (None if e.__suppress_context__ else e.__context__)
    blocks = []
    for e in reversed(chain):
        frames = traceback.extract_tb(e.__traceback__)[-TRACE_MAX_FRAMES:]
        lines = [type(e).__name__]
        lines += ['  File "%s", line %d, in %s' % (os.path.basename(f.filename or "?"), f.lineno or 0, f.name)
                  for f in frames]
        blocks.append("\n".join(lines))
    return "\n\nDaarvoor:\n".join(blocks)


# ---------------------------------------------------------------- foutenlog (#65)
ERROR_LOG_MAX = 200
ERROR_CODE_CHARS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
RESTORING_MESSAGE = "Er wordt een back-up teruggezet; probeer het zo opnieuw"
# Vaste meldingen voor bekende databasefouten. De tekst van een uitzondering
# zelf komt nooit in het log: FinApp draait ook zonder wachtwoord (optie B).
DB_MESSAGES = {
    "database is locked": "De database was bezet",
    "database or disk is full": "De schijf of de database is vol",
    "attempt to write a readonly database": "De database is alleen-lezen",
    "disk I/O error": "Lezen of schrijven op de schijf mislukte",
    "database disk image is malformed": "De database is beschadigd",
    "unable to open database file": "De database kon niet worden geopend",
}


class TerugzettenBezig(Exception):
    """Het foutenlog is even niet te lezen of te wissen: er wordt een back-up teruggezet (#17)."""


class FoutenlogBezet(Exception):
    """Het slot van het foutenlog kwam niet op tijd vrij."""


def _error_code():
    return "".join(secrets.choice(ERROR_CODE_CHARS) for _ in range(6))


def _known_message(exc):
    if isinstance(exc, sqlite3.Error):
        return DB_MESSAGES.get(str(exc), "")
    if isinstance(exc, OSError) and exc.errno in errno.errorcode:
        return errno.errorcode[exc.errno]             # alleen de naam, zoals ENOSPC; nooit een pad
    return ""


class ErrorLog:
    """De laatste ERROR_LOG_MAX onverwachte fouten, in de tabel error_log
    (store.errors). Neemt nooit Store.lock: een fout kan komen terwijl een
    andere thread dat slot heeft. Elke vergrendeling wordt begrensd
    afgewacht (_db_lock LOCK_TIMEOUT, SQLite SQLITE_TIMEOUT); lukt het niet,
    of zet #17 een back-up terug (store.restoring), dan staat de fout alleen
    op stderr."""

    LOCK_TIMEOUT = 2.0
    SQLITE_TIMEOUT = 1.0

    def __init__(self, store):
        self.store = store
        self._db_lock = threading.Lock()

    def _connect(self):
        # mode=rw: een verdwenen database wordt niet als leeg bestand aangemaakt
        c = sqlite3.connect(_db_uri(self.store.path, "rw"), uri=True, timeout=self.SQLITE_TIMEOUT,
                            isolation_level=None)
        c.row_factory = sqlite3.Row
        return c

    def _run(self, fn):
        """fn(verbinding) binnen _db_lock; de vlag wordt binnen het slot gelezen."""
        if not self._db_lock.acquire(timeout=self.LOCK_TIMEOUT):
            raise FoutenlogBezet()
        try:
            if self.store.restoring.is_set():
                raise TerugzettenBezig(RESTORING_MESSAGE)
            c = self._connect()
            try:
                return fn(c)
            finally:
                try:
                    if c.in_transaction:
                        c.execute("ROLLBACK")
                finally:
                    c.close()
        finally:
            self._db_lock.release()

    @staticmethod
    def _insert(c, row):
        c.execute("BEGIN IMMEDIATE")
        c.execute("INSERT INTO error_log (at, code, method, route, error_type, message, traceback, version)"
                  " VALUES (?,?,?,?,?,?,?,?)", row)
        # minder dan ERROR_LOG_MAX regels: de subquery is NULL en er gaat niets weg
        c.execute("DELETE FROM error_log WHERE id < (SELECT id FROM error_log ORDER BY id DESC LIMIT 1 OFFSET ?)",
                  (ERROR_LOG_MAX - 1,))
        c.execute("COMMIT")

    def record(self, method, route, exc, code=None):
        """Legt een onverwachte fout vast: eerst stderr, dan de tabel, elk
        apart afgeschermd. route is een vaste naam (_route_label). Een fout in
        /api/errors zelf gaat alleen naar stderr. Gooit nooit; geeft de code."""
        code = code or _error_code()
        try:
            at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            row = (at, code, method, route, type(exc).__name__, _known_message(exc), _safe_trace(exc),
                   "%s · %s" % (app_version.VERSION, _code_hash()[:12]))
        except Exception:
            return code
        self._stderr("FinApp: onverwachte fout %s bij %s (%s, versie %s)\n%s"
                     % (code, " ".join(x for x in (method, route) if x), at, row[7], row[6]))
        if route == ERRORS_ROUTE:
            return code
        try:
            self._run(lambda c: self._insert(c, row))
            return code
        except TerugzettenBezig:
            reason = "er wordt een back-up teruggezet"
        except Exception as e:
            reason = type(e).__name__
        self._stderr("FinApp: fout %s niet in het foutenlog bewaard (%s)" % (code, reason))
        return code

    @staticmethod
    def _stderr(text):
        try:
            sys.stderr.write(text + "\n")      # in één keer, zodat niets anders ertussen komt
            sys.stderr.flush()
        except Exception:  # pragma: no cover - stderr is weg; dan niets
            pass

    def list(self):
        return self.listing()[0]

    def listing(self):
        """(regels, generatietoken), samen gelezen binnen _db_lock (#17): het
        token hoort zo altijd bij de getoonde lijst."""
        return self._run(lambda c: ([dict(r) for r in c.execute("SELECT * FROM error_log ORDER BY id DESC")],
                                    self.store.gen_token))

    def clear(self, token):
        """Wist het log. Een ander generatietoken (#17) komt van een pagina van
        vóór een terugzetting: binnen _db_lock gecontroleerd, waar de vlag
        restoring al is gelezen, dus vlak vóór de DELETE."""
        def run(c):
            if token != self.store.gen_token:
                raise RestoreFout(R_RESTORED_MEANWHILE, 409, reason="restored_meanwhile")
            c.execute("DELETE FROM error_log")
        self._run(run)

    def wait_idle(self, timeout):
        """Voor #17: wacht tot een lopende logactie klaar is. True als dat op tijd lukte."""
        if not self._db_lock.acquire(timeout=timeout):
            return False
        self._db_lock.release()
        return True


MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml"}


# ---------------------------------------------------------------- laadtijd (#45)
GZIP_MIN = 1024                                   # kleinere antwoorden niet comprimeren
GZIP_TYPES = {".html", ".js", ".css", ".svg"}     # statische bestanden die gzip krijgen


def _gzip(body):
    """Gzip met vaste instellingen: dezelfde invoer geeft dezelfde bytes."""
    return gzip.compress(body, compresslevel=6, mtime=0)


def accepts_gzip(header):
    """Mag het antwoord met gzip? Leest Accept-Encoding hoofdletterongevoelig,
    met q-waarden: 'gzip;q=0' betekent nee. Een expliciete gzip wint van '*'.
    Alleen de codering 'gzip' zelf telt, niet een naam waar gzip in staat."""
    q_gzip = q_star = None
    for item in (header or "").split(","):
        name, _, params = item.partition(";")
        name = name.strip().lower()
        q = 1.0
        for p in params.split(";"):
            k, _, v = p.partition("=")
            if k.strip().lower() == "q":
                try:
                    q = float(v.strip())
                except ValueError:
                    q = 0.0
                if not 0.0 <= q <= 1.0:          # ook nan en inf: ongeldig, dus niet
                    q = 0.0
        if name == "gzip":
            q_gzip = q
        elif name == "*":
            q_star = q
    q = q_gzip if q_gzip is not None else q_star
    return q is not None and q > 0


def encode_data(d):
    """Het antwoord van /api/data als bytes; ook voor de leesproef bij terugzetten (#17)."""
    return json.dumps(d, ensure_ascii=False).encode("utf-8")


class DataCache:
    """Het laatst berekende antwoord van GET /api/data, bewaard als JSON- en
    gzip-bytes, tot er iets verandert (#45).

    De sleutel is (generatie, peildatum, toestand van het databasebestand):
    - de generatie gaat omhoog met invalidate(), na elk POST dat door de
      controles komt en vóórdat het antwoord teruggaat. Alle wijzigingen
      lopen via POST; een nieuw schrijfpad buiten POST om moet ook
      invalidate() aanroepen;
    - de peildatum: op een nieuwe dag wordt opnieuw gerekend;
    - st_mtime_ns, st_size, st_ino en st_ctime_ns van de database en van
      -wal: een extra vangnet voor wijzigingen buiten de app, geen garantie
      (wie de database met de hand verandert, stopt FinApp eerst). Een lege
      -wal telt als geen -wal: in WAL-modus maakt elke lezer hem aan en
      verdwijnt hij als de laatste verbinding sluit, zonder dat er iets
      veranderd is. Lukt stat() niet, dan wordt er niets bewaard of
      hergebruikt.

    Twee sloten. Het korte slot (_lock) beschermt generatie en bewaard
    antwoord en wordt nooit vastgehouden tijdens rekenen of versturen. Het
    rekenslot (_calc) zorgt dat er maar één aanvraag tegelijk rekent. Het
    korte slot wordt altijd losgelaten vóór het wachten op het rekenslot of
    op Store.lock; binnen het rekenslot neemt Store.data() Store.lock alleen
    voor het verzamelen van de invoer.

    Het foutenlog (Store.errors.record) roept geen invalidate() aan en
    verhoogt _gen niet; wel verandert het databasebestand, dus na een
    vastgelegde fout kan er één keer opnieuw worden gerekend."""

    def __init__(self, store, extra=None):
        self.store = store
        self.extra = dict(extra or {})   # per server constant, zoals "network"
        self._lock = threading.Lock()
        self._calc = threading.Lock()
        self._gen = 0
        self._entry = None               # (sleutel, json-bytes, gzip-bytes)
        self.computed = 0                # aantal berekeningen, voor de tests

    def _file_state(self):
        out = []
        db = str(self.store.path)
        for p, is_wal in ((db, False), (db + "-wal", True)):
            try:
                st = os.stat(p)
            except FileNotFoundError:
                if not is_wal:
                    return None          # zonder database geen geldige sleutel
                out.append(None)
                continue
            except OSError:
                return None
            if is_wal and st.st_size == 0:
                out.append(None)
                continue
            out.append((st.st_mtime_ns, st.st_size, st.st_ino, st.st_ctime_ns))
        return tuple(out)

    def _key(self, today):
        """De huidige sleutel, of None als die niet te bepalen is. Dan vervalt
        ook het bewaarde antwoord: na het herstel van de controle mag een
        oud antwoord niet terugkomen."""
        fs = self._file_state()
        with self._lock:
            gen = self._gen
            if fs is None:
                self._entry = None
        # het token (#17) staat in het antwoord: een ander token, een ander antwoord
        return None if fs is None else (gen, today, fs, self.store.gen_token)

    def _lookup(self, key):
        if key is None:
            return None
        with self._lock:
            e = self._entry
            if e is not None and e[0] == key and key[0] == self._gen:
                return e[1], e[2]
        return None

    def invalidate(self):
        with self._lock:
            self._gen += 1
            self._entry = None

    def get(self):
        """(json-bytes, gzip-bytes) van het actuele antwoord."""
        hit = self._lookup(self._key(date.today().isoformat()))
        if hit:
            return hit
        with self._calc:
            # een andere aanvraag kan intussen hebben gerekend
            today = date.today().isoformat()
            key = self._key(today)
            hit = self._lookup(key)
            if hit:
                return hit
            d = self.store.data(today=today)
            d.update(self.extra)
            raw = encode_data(d)
            gz = _gzip(raw)
            self.computed += 1
            # alleen bewaren als er tijdens het rekenen niets veranderd is
            fs = self._file_state()
            with self._lock:
                if (key is not None and fs is not None and key[0] == self._gen
                        and key[1] == date.today().isoformat() and key[2] == fs):
                    self._entry = (key, raw, gz)
            return raw, gz

    def warm(self):
        """Vooruit rekenen na het starten. Een fout houdt de server niet tegen en komt in het foutenlog."""
        try:
            self.get()
        except Exception as e:
            self.store.errors.record("", "achtergrond: opwarmen", e)


def page(html, dev):
    """index.html zoals de browser hem krijgt. Een ontwikkelversie verwijst
    naar het oranje logo, zodat je aan het tabblad en de kop ziet dat het
    geen release is. Met een eigen adres: browsers bewaren tabbladicoontjes
    los van de gewone cache, dus met één adres voor beide kleuren kan een
    tabblad de kleur houden van de versie die er eerder draaide."""
    if dev:
        html = html.replace(b"/static/logo.svg", b"/static/logo-dev.svg")
    return html


LAN_SUFFIXES = (".local", ".lan", ".home", ".home.arpa", ".internal", ".localdomain")


def _is_private_ip(s):
    try:
        ip = ipaddress.ip_address(s)
    except ValueError:
        return False
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    return ip.is_private or ip.is_loopback or ip.is_link_local


def _hostname(host_header):
    h = (host_header or "").strip().lower()
    if h.startswith("["):                     # [ipv6]:poort
        return h[1:h.find("]")] if "]" in h else h
    return h.rsplit(":", 1)[0] if h.count(":") == 1 else h


def _cred(text):
    """Inloggegevens als bytes. compare_digest weigert tekst met tekens buiten
    ASCII, waardoor een wachtwoord met bijvoorbeeld é of € nooit zou kloppen.
    Normaliseren voorkomt dat dezelfde letter in twee schrijfwijzen verschilt."""
    return unicodedata.normalize("NFC", text).encode("utf-8")


class Server(ThreadingHTTPServer):
    def server_bind(self):
        # HTTPServer.server_bind zoekt de volledige hostnaam op (socket.getfqdn). Op sommige
        # computers duurt dat tientallen seconden, en de app gebruikt de naam nergens.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def make_handler(store, port, lan=False, extra_hosts=(), auth=None, cache=None):
    """lan=False: alleen bereikbaar op deze computer (127.0.0.1).
    lan=True: ook vanaf het thuisnetwerk. Dan worden alleen verzoeken van
    privé-IP-adressen geaccepteerd, met een Host-header die een privé-IP,
    een lokale naam (.local, .lan, ...) of een expliciet toegestane naam is.
    Dat blokkeert DNS-rebinding en verzoeken van buitenaf.
    auth=(gebruiker, wachtwoord): optionele extra inlog (HTTP Basic).
    cache: het bewaarde antwoord van /api/data (DataCache); standaard een
    nieuwe. De handler-klasse heeft hem als H.data_cache, voor het vooruit rekenen."""
    if cache is None:
        # hoe de app bereikbaar is, voor de tekst onder Instellingen → Opslag
        cache = DataCache(store, {"network": {"lan": lan, "login": auth is not None}})
    allowed_hosts = {"127.0.0.1:%d" % port, "localhost:%d" % port}
    dev = build_info()["dev"]
    extra = {h.strip().lower() for h in extra_hosts if h.strip()}

    def host_ok(header):
        if not lan:
            return header in allowed_hosts
        name = _hostname(header)
        return (name in ("localhost",) or _is_private_ip(name) or name.endswith(LAN_SUFFIXES)
                or name in extra or (header or "").lower() in extra)

    class H(BaseHTTPRequestHandler):
        server_version = "FinApp"
        data_cache = cache

        def log_message(self, fmt, *args):
            pass

        # Elk antwoord in fasen (#65): controleren (_guard), uitvoeren en
        # voorbereiden (_prepare) in één try, dan versturen (_write) daarbuiten.
        # Een onverwachte fout wordt het noodantwoord van _fail; is het versturen
        # al begonnen (_started), dan komt er nooit een tweede antwoord.

        def _prepare(self, code, body, ctype="application/json; charset=utf-8", headers=None,
                     compressible=False, gz=None):
            """(status, kopteksten, bytes). compressible: dit antwoord mag met
            gzip (dan altijd Vary); gz: de gzip-bytes als die er al zijn."""
            if isinstance(body, (dict, list)):
                body = json.dumps(body, ensure_ascii=False).encode("utf-8")
            out = list((headers or {}).items())
            # alle Accept-Encoding-kopregels samen, zodat een tweede regel met
            # 'gzip;q=0' niet wegvalt
            if compressible:
                out.append(("Vary", "Accept-Encoding"))
                if accepts_gzip(",".join(self.headers.get_all("Accept-Encoding") or [])):
                    if gz is None and len(body) >= GZIP_MIN:
                        gz = _gzip(body)
                    if gz is not None:
                        body = gz
                        out.append(("Content-Encoding", "gzip"))
            out += [("Content-Type", ctype), ("Content-Length", str(len(body)))]
            return code, out, body

        def _write(self, prepared):
            code, headers, body = prepared
            self._started = True
            self.send_response(code)
            for k, v in headers:
                self.send_header(k, v)
            self._security_headers()
            self.end_headers()
            self.wfile.write(body)

        def _fail(self, method, path, exc):
            """Het noodantwoord: eerst de code en een vaste body (zonder gzip),
            pas daarna het vastleggen, dat zelf nooit gooit."""
            code = _error_code()
            body = ('{"error": "Er ging iets mis op de server (foutcode %s). Kijk voor meer informatie '
                    'onder Instellingen \u2192 Foutenlog.", "code": "%s"}' % (code, code)).encode("utf-8")
            try:
                store.errors.record(method, _route_label(path), exc, code)
            except Exception:  # pragma: no cover - record gooit niet
                pass
            return 500, [("Content-Type", "application/json; charset=utf-8"),
                         ("Content-Length", str(len(body)))], body

        def _handle(self, method, run):
            """run() geeft een voorbereid antwoord, of None als er niets te
            versturen valt (verbinding weg tijdens het lezen van de body, of
            _send_backup verstuurde zelf)."""
            self._started = False
            path = ""
            refused = self._guard(post=method == "POST")
            if refused and method == "POST":
                self.close_connection = True        # de body blijft ongelezen
            try:
                if refused:
                    out = self._prepare(refused[0], refused[1], headers=refused[2])
                else:
                    path = urlparse(self.path).path
                    out = run(path)
            except Exception as e:
                if self._started:                   # half verstuurd: alleen vastleggen
                    self.close_connection = True
                    store.errors.record(method, _route_label(path), e)
                    return
                out = self._fail(method, path, e)
            if out is None:
                return
            try:
                self._write(out)
            except ConnectionError:
                self.close_connection = True
            except Exception as e:
                self.close_connection = True
                store.errors.record(method, _route_label(path), e)

        def _security_headers(self):
            """Koppen voor elk antwoord: niet bewaren, niet raden naar het type,
            en de CSP; frame-ancestors: niet in een frame van een andere site."""
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                             "frame-ancestors 'none'; form-action 'self'; base-uri 'none'")

        def _send_backup(self):
            """GET /api/backup (#17): de database als download. Alleen met precies
            één kop X-FinApp: 1, zodat een andere website geen download kan
            starten (een eigen kop kan alleen een script van FinApp zelf
            meesturen). Een GET, geen POST: een POST maakt het bewaarde
            antwoord van /api/data ongeldig."""
            if (self.headers.get_all("X-FinApp") or []) != ["1"]:
                return self._prepare(403, {"error": "Ontbrekende header"})
            try:
                tmp, name = store.backup_download()
            except BackupFout as e:
                return self._prepare(500, {"error": str(e)})
            try:
                with open(str(tmp), "rb") as f:
                    size = os.fstat(f.fileno()).st_size
                    self._started = True
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Disposition", 'attachment; filename="%s"' % name)
                    self.send_header("Content-Length", str(size))
                    self._security_headers()
                    self.end_headers()
                    shutil.copyfileobj(f, self.wfile, 1024 * 1024)
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True     # de browser brak de download af
            finally:
                remove_tmp(tmp)
            return None

        def _guard(self, post=False):
            """None, of het antwoord bij een weigering: (status, antwoord, kopteksten)."""
            # Bescherming tegen DNS-rebinding en verzoeken vanaf andere websites
            if lan and not _is_private_ip(self.client_address[0]):
                return 403, {"error": "Alleen bereikbaar vanaf het thuisnetwerk"}, None
            if not host_ok(self.headers.get("Host")):
                return 403, {"error": "Ongeldige host"}, None
            if auth:
                ok = False
                hdr = self.headers.get("Authorization") or ""
                if hdr.startswith("Basic "):
                    try:
                        user, _, pw = base64.b64decode(hdr[6:]).decode("utf-8").partition(":")
                        ok = (hmac.compare_digest(_cred(user), _cred(auth[0]))
                              & hmac.compare_digest(_cred(pw), _cred(auth[1])))
                    except Exception:
                        ok = False
                if not ok:
                    return (401, {"error": "Inloggen vereist"},
                            {"WWW-Authenticate": 'Basic realm="FinApp", charset="UTF-8"'})
            if post and self.headers.get("X-FinApp") != "1":
                return 403, {"error": "Ontbrekende header"}, None
            return None

        def do_GET(self):
            self._handle("GET", self._get)

        def _get(self, path):
            if path == "/api/data":
                raw, gz = cache.get()
                return self._prepare(200, raw, compressible=True, gz=gz)
            if path == "/api/backup":
                return self._send_backup()
            if path == ERRORS_ROUTE:
                try:
                    # het token (#17) ook hier: na een mislukte start is er geen /api/data
                    errors, token = store.errors.listing()
                    return self._prepare(200, {"errors": errors, "max": ERROR_LOG_MAX, "generation": token})
                except TerugzettenBezig as e:
                    return self._prepare(503, {"error": str(e)})
            if path in ("/", "/index.html"):
                path = "/static/index.html"
            if path.startswith("/static/"):
                f = (STATIC / path[len("/static/"):]).resolve()
                if STATIC in f.parents and f.is_file():
                    body = f.read_bytes()
                    if f.name == "index.html":
                        body = page(body, dev)
                    return self._prepare(200, body, MIME.get(f.suffix, "application/octet-stream"),
                                         compressible=f.suffix in GZIP_TYPES)
            return self._prepare(404, {"error": "Niet gevonden"})

        def do_POST(self):
            self._handle("POST", self._post_prepared)

        def _post_prepared(self, path):
            # Het bewaarde antwoord van /api/data vervalt na elk POST dat door
            # de controles komt, ook bij een fout of als er niets geschreven
            # is, en vóórdat het antwoord teruggaat. Zo krijgt een GET die de
            # browser daarna doet altijd de wijziging.
            # Een ander generatietoken komt van een pagina van vóór een
            # terugzetting of herstart: niet uitvoeren (#17). Een schrijfactie
            # vergelijkt het in _post, in begin_write.
            token = self.headers.get("X-FinApp-Generation")
            self._writing = False
            try:
                if path in RESTORE_ROUTES and token != store.gen_token:
                    self.close_connection = True            # de body blijft ongelezen
                    res = (409, {"error": R_RESTORED_MEANWHILE, "reason": "restored_meanwhile"})
                else:
                    res = self._restore(path) if path in RESTORE_ROUTES else self._post(path)
            finally:
                if self._writing:
                    store.end_write()
                cache.invalidate()
            return None if res is None else self._prepare(*res)

        # ------------------------------------------------ terugzetten (#17)
        def _restore(self, path):
            """POST /api/restore/check (het bestand) en /api/restore (JSON), met eigen ontvangst (§3)."""
            upload = path == "/api/restore/check"
            lens = self.headers.get_all("Content-Length") or []
            if (self.headers.get_all("Transfer-Encoding") or len(lens) != 1
                    or not re.fullmatch(r"[0-9]{1,9}", lens[0].strip(" \t"))):
                self.close_connection = True
                return (400, {"error": R_BAD_LENGTH})
            length = int(lens[0])
            if length > (RESTORE_MAX_UPLOAD if upload else RESTORE_MAX_REQUEST):
                self.close_connection = True
                return (413, {"error": R_TOO_BIG if upload else "Verzoek te groot"})
            if not store.restore.lock.acquire(blocking=False):
                self.close_connection = True
                return (409, {"error": R_BUSY, "reason": "restore_busy"})
            tmp, received = None, False
            try:
                if upload:
                    check_space(store.path.parent, need_space(3 * length))   # upload, werkkopie, vers
                    try:
                        tmp = tmp_file(store.path, "upload")
                        with open(str(tmp), "wb") as f:
                            self._receive(length, f)
                    except OSError as e:
                        raise RestoreFout(R_CHECK_FAILED % _cause(e), 500) from e
                    received = True
                    name = os.path.basename(unquote(self.headers.get("X-Filename") or ""))[:200]
                    return (200, store.restore.check(tmp, name or "back-up", length))
                buf = io.BytesIO()
                self._receive(length, buf)
                received = True
                try:
                    body = json.loads(buf.getvalue() or b"{}")
                except (ValueError, RecursionError):
                    body = None
                if not isinstance(body, dict) or body.get("action") not in ("confirm", "cancel"):
                    return (400, {"error": "Ongeldig verzoek: onbekende actie"})
                if body["action"] == "cancel":
                    store.restore.cancel(body.get("token"))
                    return (200, {"ok": True})
                return (200, store.restore.confirm(body.get("token")))
            except RestoreFout as e:
                return (e.status, e.body())
            finally:
                if not received:
                    self.close_connection = True        # de body is niet (helemaal) gelezen
                if tmp is not None:
                    remove_tmp(tmp)
                store.restore.lock.release()

        def _receive(self, length, out):
            """Precies length bytes naar out; te weinig, stilvallen of te traag: R_INCOMPLETE."""
            end = store.clock() + RESTORE_UPLOAD_DEADLINE
            while length:
                try:
                    left = end - store.clock()
                    if left <= 0:
                        raise TimeoutError("te traag")
                    self.connection.settimeout(min(RESTORE_READ_TIMEOUT, left))
                    chunk = self.rfile.read1(min(length, 1024 * 1024))
                    if not chunk:
                        raise ConnectionError("te weinig bytes")
                except OSError as e:
                    raise RestoreFout(R_INCOMPLETE) from e
                out.write(chunk)
                length -= len(chunk)
            self.connection.settimeout(self.timeout)

        def _read_body(self, path):
            """De body van een POST, met één lengtecontrole voor alle routes
            (#65). Geeft (None, body) of ((status, antwoord), None). Bij een
            weigering blijft de body ongelezen; de verbinding gaat dan dicht,
            anders zou die body als volgend verzoek worden gelezen."""
            if self.headers.get_all("Transfer-Encoding"):
                self.close_connection = True
                return (400, {"error": "Ongeldig verzoek: Transfer-Encoding wordt niet ondersteund"}), None
            lens = self.headers.get_all("Content-Length") or []
            if len(lens) != 1 or not re.fullmatch(r"[0-9]{1,12}", lens[0].strip(" \t")):
                self.close_connection = True
                return (400, {"error": "Ongeldige lengte van het verzoek"}), None
            length = int(lens[0])
            limit = RULES_MAX_BODY if path == "/api/rules" else POST_MAX_BODY
            if length > limit:
                self.close_connection = True
                return (413, {"error": "Bestand te groot" if path == "/api/import" else "Verzoek te groot"}), None
            raw = self.rfile.read(length)
            if len(raw) != length:
                self.close_connection = True
                return (400, {"error": "Het verzoek is niet volledig ontvangen"}), None
            return None, raw

        def _post(self, path):
            """Voert het POST uit en geeft (status, antwoord) terug, of None als
            de verbinding tijdens het lezen verbrak (niets te antwoorden)."""
            try:
                if path not in POST_ROUTES:
                    self.close_connection = True
                    return (404, {"error": "Niet gevonden"})
                try:
                    refused, raw = self._read_body(path)
                except ConnectionError:
                    self.close_connection = True
                    return None
                if refused:
                    return refused
                # elk POST dat iets kan wijzigen, telt mee in de revisie (#17),
                # pas als de body binnen is: een half verstuurd verzoek houdt
                # een terugzetting dan niet tegen
                if path != ERRORS_ROUTE:
                    self._writing = True
                    if not store.begin_write(self.headers.get("X-FinApp-Generation")):
                        return (409, {"error": R_RESTORED_MEANWHILE, "reason": "restored_meanwhile"})
                if path == "/api/import":
                    fname = unquote(self.headers.get("X-Filename") or "upload")
                    return (200, store.import_file(fname, raw))
                try:
                    body = json.loads(raw or b"{}")
                except (ValueError, RecursionError):
                    # ook UnicodeDecodeError (een ValueError) en te diep geneste JSON
                    return (400, {"error": "Ongeldig verzoek: geen geldige JSON"})
                if not isinstance(body, dict):
                    return (400, {"error": "Ongeldig verzoek: verwacht een JSON-object"})
                if not _valid_text(body):
                    return (400, {"error": "Ongeldig verzoek: de tekst bevat ongeldige tekens"})
                if path == "/api/categorize":
                    return (200, store.categorize(_field(body, "uid", str), body.get("category"),
                                                  _field(body, "scope", str, required=False) or "tx"))
                if path == "/api/recurring":
                    return (200, store.set_recurring(_field(body, "key", str),
                                                     _field(body, "state", str, required=False)))
                if path == "/api/settings":
                    return (200, store.save_settings(body))
                if path == "/api/account":
                    return (200, store.set_account_closed(_field(body, "source", str),
                                                          _field(body, "account", str, required=False),
                                                          bool(_field(body, "closed", bool, required=False))))
                if path == "/api/exclude":
                    return (200, store.set_exclude(_field(body, "uid", str),
                                                   bool(_field(body, "exclude", bool, required=False))))
                if path == "/api/vacations":
                    return (200, store.vacation(body))
                if path == "/api/home":
                    return (200, store.home(body))
                if path == "/api/labels":
                    return (200, store.label(body))
                if path == "/api/tx_labels":
                    return (200, store.tx_labels(body))
                if path == "/api/assets":
                    return (200, store.asset(body))
                if path == "/api/mortgage":
                    return (200, store.mortgage_action(body))
                if path == "/api/rules":
                    return (200, store.rules_action(body))
                if path == "/api/delete_import":
                    return (200, store.delete_import(_field(body, "id", int)))
                if path == ERRORS_ROUTE:
                    if body.get("action") != "clear":
                        raise InvoerFout("Onbekende actie")
                    try:
                        store.errors.clear(self.headers.get("X-FinApp-Generation"))
                    except TerugzettenBezig as e:
                        return (503, {"error": str(e)})
                    return (200, {"ok": True})
                # een route in POST_ROUTES zonder afhandeling hierboven
                return (404, {"error": "Niet gevonden"})
            except (InvoerFout, parsers.ImportFout) as e:
                return (400, {"error": str(e)})
            except RestoreFout as e:            # na een terugzetting (StoreLock)
                return (e.status, e.body())

    return H


def address_lines(lan, port, in_container):
    """De regels bij het starten over waar FinApp te openen is. In een
    container weet de app niet welke poort op de NAS of computer is
    gekoppeld (ports: in docker-compose.yml); dan noemt ze die niet als
    vaststaand adres. Zonder thuisnetwerkmodus is een container van buiten
    niet bereikbaar: 127.0.0.1 is dan het adres binnen de container."""
    if in_container and lan:
        return ["FinApp luistert in de container op poort %d." % port,
                "Open http://<ip-van-dit-apparaat>:<poort>/ met de poort die je bij "
                "ports: hebt gekoppeld (in docker-compose.yml standaard 8765)."]
    if in_container:
        return ["FinApp luistert alleen binnen de container (127.0.0.1:%d)." % port,
                "Zet FINAPP_HOST=0.0.0.0 om haar bereikbaar te maken."]
    host = "<ip-van-dit-apparaat>" if lan else "127.0.0.1"
    return ["FinApp draait op http://%s:%d/" % (host, port)]


def main():
    ap = argparse.ArgumentParser(description="FinApp, lokaal financieel overzicht")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--db", default=os.environ.get("FINAPP_DB") or str(default_db_path()))
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--host", default=os.environ.get("FINAPP_HOST") or "127.0.0.1",
                    help="0.0.0.0 om ook vanaf het thuisnetwerk bereikbaar te zijn (bijv. op een NAS); "
                         "vereist dan FINAPP_PASSWORD")
    a = ap.parse_args()
    lan = a.host not in ("127.0.0.1", "localhost")
    extra_hosts = (os.environ.get("FINAPP_ALLOWED_HOSTS") or "").split(",")
    pw = os.environ.get("FINAPP_PASSWORD") or ""
    auth = ((os.environ.get("FINAPP_USER") or "finapp"), pw) if pw else None
    # In thuisnetwerkmodus kan elk apparaat op het netwerk bij de gegevens.
    # Daarom is een wachtwoord verplicht, tenzij dat bewust is uitgezet.
    if lan and not auth and (os.environ.get("FINAPP_NO_PASSWORD") or "").strip() != "1":
        sys.exit("FinApp start niet: in thuisnetwerkmodus is een wachtwoord verplicht.\n"
                 "Zet FINAPP_PASSWORD (gebruikersnaam via FINAPP_USER, standaard 'finapp').\n"
                 "Wil je bewust zonder wachtwoord draaien, zet dan FINAPP_NO_PASSWORD=1.")

    try:
        store = Store(a.db)
    except DatabaseFout as e:
        sys.exit("FinApp start niet: %s" % e)
    # tijdelijke bestanden van een afgebroken proces, vóór het eerste verzoek
    for name in cleanup_tmp(store.path):
        print("Tijdelijk bestand opgeruimd: %s" % name)
    if store.migrated_from is not None:
        print("Database omgezet van versie %d naar %d." % (store.migrated_from, len(MIGRATIONS)))
        print("Back-up van voor het omzetten: %s" % store.backup_path)
        if store.migrated_from < 2:
            for old, new in store.settings()["renamed_categories"]:
                print("Eigen categorie '%s' heet nu '%s': de standaardcategorie met die naam is van een "
                      "andere soort." % (old, new))
    port = int(os.environ.get("FINAPP_PORT") or a.port)
    for attempt in range(1 if lan else 10):
        try:
            srv = Server((a.host, port), make_handler(store, port, lan, extra_hosts, auth))
            break
        except OSError:
            port += 1
    else:
        sys.exit("Poort %d is niet beschikbaar." % port)
    # het antwoord van /api/data alvast berekenen, één keer, pas nu de poort
    # gelukt is; een aanvraag die eerder binnenkomt, wacht erop (#45)
    threading.Thread(target=srv.RequestHandlerClass.data_cache.warm, daemon=True).start()

    url = "http://%s:%d/" % ("127.0.0.1" if not lan else "<ip-van-dit-apparaat>", port)
    if lan:
        print("Thuisnetwerkmodus: alleen verzoeken van privé-IP-adressen worden geaccepteerd.")
        print("Inlog: %s" % ("aan" if auth else
                             "uit (FINAPP_NO_PASSWORD=1): iedereen op het thuisnetwerk kan bij je gegevens"))
    for line in version_lines(build_info(), _code_hash()):
        print(line)
    for line in address_lines(lan, port, _in_container()):
        print(line)
    print("Database: %s" % a.db)
    print("Sluit dit venster of druk op Ctrl+C om te stoppen.")
    if not a.no_browser and not lan:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nGestopt.")


if __name__ == "__main__":
    main()
