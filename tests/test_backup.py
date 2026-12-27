"""Tests voor de back-up (#17). Deel 1, downloaden: copy_db met deadline en
uitkomst, de tijdelijke bestanden en het opruimen bij het starten, en
GET /api/backup met de controles van toegang en X-FinApp. Deel 2,
terugzetten: de controle van het bestand, het ontvangen, en bevestigen met
de automatische kopie en de vier uitkomsten.

Het ontwerp staat in docs/plans/2026-12-24-backup-downloaden-en-terugzetten.md.
Elk wachten heeft een bovengrens, zodat een vastloper de tests niet laat
hangen. Alle gegevens zijn verzonnen.

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import base64
import contextlib
import errno
import http.client
import json
import os
import socket
import stat
import sqlite3
import struct
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app"))

import app  # noqa: E402

WAIT = 10          # seconden; bovengrens voor elk wachten
ACCOUNT = "NL00DEMO0000000001"
FIXED_NOW = datetime(2026, 12, 24, 14, 5, 33)


def setUpModule():
    # welke SQLite deze tests heeft gedraaid, staat zo in de uitvoer
    print("\ntest_backup: SQLite %s, Python %s" % (sqlite3.sqlite_version, sys.version.split()[0]),
          file=sys.stderr)


def add_tx(db, uid, d, amount, counterparty="Supermarkt Voorbeeld", description="boodschappen"):
    c = sqlite3.connect(db)
    c.execute("INSERT INTO transactions (uid, source, account, date, amount, counterparty, counterparty_iban, "
              "description, tx_type, creditor_id, mandate_id, cardholder, foreign_amt, merchant_key, import_id) "
              "VALUES (?,?,?,?,?,?,'',?,'overboeking','','','','',?,1)",
              (uid, "bank", ACCOUNT, d, amount, counterparty, description, counterparty.upper()))
    c.commit()
    c.close()


def dump(db):
    """Alle tabellen met hun rijen en de user_version: de logische inhoud."""
    c = sqlite3.connect("file:%s?mode=ro" % db, uri=True)
    try:
        names = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        return {"user_version": c.execute("PRAGMA user_version").fetchone()[0],
                "tables": {n: sorted(map(tuple, c.execute('SELECT * FROM "%s"' % n))) for n in names}}
    finally:
        c.close()


def start_server(store, auth=None, lan=False):
    """Een server op een vrije poort, zoals in test_laadtijd.py."""
    srv = app.Server(("127.0.0.1", 0), app.make_handler(store, 0))
    port = srv.server_address[1]
    srv.RequestHandlerClass = app.make_handler(store, port, lan=lan, auth=auth)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, port


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.db = os.path.join(self.dir.name, "finapp.db")
        self.store = app.Store(self.db)
        self.store.now = lambda: FIXED_NOW
        add_tx(self.db, "t1", "2026-01-10", -2500)
        add_tx(self.db, "t2", "2026-02-10", -3100)
        c = sqlite3.connect(self.db)
        c.execute("INSERT INTO settings VALUES ('own_ibans', ?)", (json.dumps([ACCOUNT]),))
        c.commit()
        c.close()

    def server(self, **kw):
        srv, port = start_server(self.store, **kw)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return srv, port

    def get(self, port, path="/api/backup", headers=None, host=None):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=WAIT)
        try:
            conn.putrequest("GET", path, skip_host=True)
            conn.putheader("Host", host or "127.0.0.1:%d" % port)
            for k, v in (headers if headers is not None else [("X-FinApp", "1")]):
                conn.putheader(k, v)
            conn.endheaders()
            r = conn.getresponse()
            return r.status, dict(r.getheaders()), r.read()
        finally:
            conn.close()

    def leftovers(self):
        return sorted(n for n in os.listdir(self.dir.name) if ".tmp-" in n)

    def wait_no_leftovers(self):
        end = time.monotonic() + WAIT
        while self.leftovers() and time.monotonic() < end:
            time.sleep(0.02)
        self.assertEqual(self.leftovers(), [])

    def saved(self, body):
        path = os.path.join(self.dir.name, "download.db")
        with open(path, "wb") as f:
            f.write(body)
        return path


# ------------------------------------------------------------------ copy_db

class CopyDb(Base):
    def target(self, name="kopie.db"):
        """Een leeg doelbestand: copy_db maakt zelf nooit een bestand aan."""
        path = os.path.join(self.dir.name, name)
        if not os.path.exists(path):
            open(path, "w").close()
        return path

    def test_maakt_geen_bestanden_aan(self):
        missing = os.path.join(self.dir.name, "weg.db")
        for src, dst in ((missing, self.target()), (self.db, os.path.join(self.dir.name, "nieuw.db"))):
            with self.subTest(src=src, dst=dst):
                with self.assertRaises(app.CopyFout) as cm:
                    app.copy_db(src, dst, time.monotonic() + WAIT)
                self.assertEqual(cm.exception.outcome, app.COPY_NOT)
        self.assertFalse(os.path.exists(missing))
        self.assertFalse(os.path.exists(os.path.join(self.dir.name, "nieuw.db")))

    def test_gekopieerd(self):
        dst = self.target()
        self.assertEqual(app.copy_db(self.db, dst, time.monotonic() + WAIT), app.COPY_DONE)
        self.assertEqual(dump(dst), dump(self.db))

    def test_deadline_precies_bij_de_laatste_stap(self):
        # alles in één stap: de enige callback heeft status SQLITE_DONE. De klok
        # staat dan al voorbij de deadline, maar na SQLITE_DONE wordt nooit
        # meer afgebroken: de kopie is al vastgelegd.
        dst = self.target()
        calls = []
        late = lambda: calls.append(1) or 10 ** 9   # noqa: E731
        self.assertEqual(app.copy_db(self.db, dst, 0, clock=late, step=-1), app.COPY_DONE)
        self.assertEqual(dump(dst), dump(self.db))
        self.assertEqual(calls, [], "bij SQLITE_DONE wordt de klok niet eens gelezen")

    def test_deadline_voorbij_vóór_de_laatste_stap(self):
        old = self.target("oud.db")
        c = sqlite3.connect(old)
        c.execute("CREATE TABLE t (x)")
        c.execute("INSERT INTO t VALUES ('blijft')")
        c.commit()
        c.close()
        before = dump(old)
        with self.assertRaises(app.CopyFout) as cm:
            app.copy_db(self.db, old, 0, clock=lambda: 10 ** 9, step=1)
        self.assertEqual(cm.exception.outcome, app.COPY_NOT)
        self.assertIsInstance(cm.exception.cause, TimeoutError)
        self.assertEqual(dump(old), before)

    def test_geblokkeerde_bron(self):
        hold = sqlite3.connect(self.db, isolation_level=None)
        hold.execute("BEGIN EXCLUSIVE")
        try:
            start = time.monotonic()
            with self.assertRaises(app.CopyFout) as cm:
                app.copy_db(self.db, self.target(), time.monotonic() + 0.3, busy_timeout=0.05)
            self.assertEqual(cm.exception.outcome, app.COPY_NOT)
            self.assertLess(time.monotonic() - start, WAIT)
        finally:
            hold.execute("ROLLBACK")
            hold.close()

    def test_geblokkeerd_doel(self):
        dst = self.target()
        c = sqlite3.connect(dst)
        c.execute("CREATE TABLE t (x)")
        c.commit()
        c.close()
        before = dump(dst)
        hold = sqlite3.connect(dst, isolation_level=None)
        hold.execute("BEGIN IMMEDIATE")
        try:
            with self.assertRaises(app.CopyFout) as cm:
                app.copy_db(self.db, dst, time.monotonic() + 0.3, busy_timeout=0.05)
            self.assertEqual(cm.exception.outcome, app.COPY_NOT)
        finally:
            hold.execute("ROLLBACK")
            hold.close()
        self.assertEqual(dump(dst), before)

    def test_lezer_of_schrijver_op_de_bron_houdt_niets_tegen(self):
        # een open leestransactie, of een schrijver die nog niet vastlegt
        # (BEGIN IMMEDIATE), blokkeert het lezen van de bron niet
        for begin in ("BEGIN", "BEGIN IMMEDIATE"):
            with self.subTest(begin=begin):
                hold = sqlite3.connect(self.db, isolation_level=None)
                hold.execute(begin)
                hold.execute("SELECT count(*) FROM transactions").fetchone()
                try:
                    self.assertEqual(app.copy_db(self.db, self.target(begin + ".db"), time.monotonic() + WAIT),
                                     app.COPY_DONE)
                finally:
                    hold.execute("ROLLBACK")
                    hold.close()

    def test_foutcode_van_een_stap_is_onzeker(self):
        # Een doel in WAL-modus met een andere paginagrootte: de stap geeft een
        # foutcode (geen OK, BUSY, LOCKED of DONE). Dan is niet vast te stellen
        # of er iets is vastgelegd.
        c = sqlite3.connect(self.db)
        src_page = c.execute("PRAGMA page_size").fetchone()[0]
        c.close()
        page = 4096 if src_page == 8192 else 8192       # altijd anders dan de bron
        dst = self.target()
        c = sqlite3.connect(dst)
        c.execute("PRAGMA page_size=%d" % page)
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("CREATE TABLE t (x)")
        c.commit()
        self.assertEqual(c.execute("PRAGMA page_size").fetchone()[0], page)
        c.close()
        with self.assertRaises(app.CopyFout) as cm:
            app.copy_db(self.db, dst, time.monotonic() + WAIT)
        self.assertEqual(cm.exception.outcome, app.COPY_UNCERTAIN)

    def test_fout_vóór_de_eerste_stap(self):
        with self.assertRaises(app.CopyFout) as cm:
            app.copy_db(self.db, os.path.join(self.dir.name, "bestaat-niet", "x.db"), time.monotonic() + WAIT)
        self.assertEqual(cm.exception.outcome, app.COPY_NOT)

    def test_verbindingen_gaan_dicht(self):
        made = []
        real = sqlite3.connect

        def connect(*a, **k):
            c = real(*a, **k)
            made.append(c)
            return c

        with mock.patch.object(app.sqlite3, "connect", connect):
            app.copy_db(self.db, self.target(), time.monotonic() + WAIT)
        self.assertEqual(len(made), 2)
        for c in made:
            with self.assertRaises(sqlite3.ProgrammingError):
                c.execute("SELECT 1")


# ------------------------------------------------------------------ tijdelijke bestanden

class TijdelijkeBestanden(Base):
    def test_naam_en_rechten(self):
        p = app.tmp_file(self.db, "download")
        self.addCleanup(app.remove_tmp, p)
        self.assertRegex(p.name, r"^finapp\.db\.tmp-download-[a-z0-9_]{8}$")
        self.assertTrue(app.tmp_pattern(app.Path(self.db)).fullmatch(p.name))
        self.assertEqual(os.stat(str(p)).st_mode & 0o777, 0o600)

    def test_remove_tmp_met_bijbestanden(self):
        p = app.tmp_file(self.db, "download")
        for x in ("-wal", "-shm", "-journal"):
            open(str(p) + x, "w").close()
        app.remove_tmp(p)
        app.remove_tmp(p)          # een tweede keer is geen fout
        self.assertEqual(self.leftovers(), [])

    def test_opruimen_bij_het_starten(self):
        d = self.dir.name
        weg = ["finapp.db.tmp-download-abcd_123", "finapp.db.tmp-download-abcd_123-wal",
               "finapp.db.tmp-download-zz99zz99-journal", "finapp.db.tmp-upload-abcd1234",
               "finapp.db.tmp-work-abcd1234-shm", "finapp.db.tmp-new-abcd1234", "finapp.db.tmp-backup-abcd1234"]
        blijft = ["finapp.backup-v1-20261224-140512.db",           # migratieback-up
                  "finapp.backup-v2-20261224-140512-voor-terugzetten.db",
                  "finapp.db.tmp-download-abc1234",                # 7 tekens
                  "finapp.db.tmp-download-ABCD1234",               # hoofdletters
                  "finapp.db.tmp-download-abcd12345",              # 9 tekens
                  "finapp.db.tmp-restore-abcd1234",                # onbekend doel
                  "finapp.tmp-download-abcd1234",                  # alleen de stam
                  "finapp.sqlite.tmp-download-abcd1234",           # andere database, zelfde stam
                  "finapp.sqlite",
                  "ander.db.tmp-download-abcd1234",                # andere database
                  "finapp.db.tmp-download-abcd1234.db"]
        for n in weg + blijft:
            open(os.path.join(d, n), "w").close()
        os.mkdir(os.path.join(d, "finapp.db.tmp-download-dir12345"))   # een map blijft ook
        self.assertEqual(app.cleanup_tmp(self.db), sorted(weg))
        left = set(os.listdir(d))
        self.assertTrue(set(blijft) <= left, set(blijft) - left)
        self.assertFalse(set(weg) & left)
        self.assertIn("finapp.db.tmp-download-dir12345", left)
        self.assertIn("finapp.db", left)
        # en vanuit de andere database in dezelfde map: alleen haar eigen bestand
        self.assertEqual(app.cleanup_tmp(os.path.join(d, "finapp.sqlite")), ["finapp.sqlite.tmp-download-abcd1234"])
        self.assertIn("finapp.tmp-download-abcd1234", os.listdir(d))

    def test_fout_bij_opruimen_verdringt_niets(self):
        p = app.tmp_file(self.db, "download")
        self.addCleanup(lambda: os.path.exists(str(p)) and os.unlink(str(p)))
        real = os.unlink
        calls = []

        def unlink(path, *a, **k):
            calls.append(path)
            if path == str(p):
                raise PermissionError(13, "Permission denied", path)
            return real(path, *a, **k)

        open(str(p) + "-wal", "w").close()
        with mock.patch.object(app.os, "unlink", unlink), mock.patch("sys.stderr"):
            app.remove_tmp(p)                    # gooit niet
        self.assertEqual(calls, [str(p)] + [str(p) + x for x in ("-wal", "-shm", "-journal")])
        self.assertFalse(os.path.exists(str(p) + "-wal"), "de andere bestanden gaan toch weg")

    def test_descriptor_sluiten_mislukt(self):
        with mock.patch.object(app.os, "close", side_effect=OSError(errno.EIO, "I/O error")):
            with self.assertRaises(OSError):
                app.tmp_file(self.db, "download")
        self.assertEqual(self.leftovers(), [])

    def test_main_ruimt_op_vóór_het_eerste_verzoek(self):
        leftover = os.path.join(self.dir.name, "finapp.db.tmp-download-k3j9x2ab")
        open(leftover, "w").close()

        class Stop(Exception):
            pass

        with mock.patch.object(sys, "argv", ["app.py", "--db", self.db, "--no-browser", "--port", "0"]), \
                mock.patch.object(app, "Server", side_effect=Stop), \
                mock.patch("builtins.print"):
            with self.assertRaises((Stop, SystemExit)):
                app.main()
        self.assertFalse(os.path.exists(leftover))


# ------------------------------------------------------------------ GET /api/backup

class Download(Base):
    def test_geldige_logische_kopie(self):
        _, port = self.server()
        status, headers, body = self.get(port)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "application/octet-stream")
        self.assertEqual(headers["Content-Disposition"], 'attachment; filename="finapp-backup-2026-12-24-1405.db"')
        self.assertEqual(int(headers["Content-Length"]), len(body))
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        csp = [x.strip() for x in headers["Content-Security-Policy"].split(";")]
        for part in ("default-src 'self'", "frame-ancestors 'none'", "form-action 'self'", "base-uri 'none'"):
            self.assertIn(part, csp)
        self.assertTrue(body.startswith(b"SQLite format 3\x00"))
        path = self.saved(body)
        self.assertEqual(dump(path), dump(self.db))
        c = sqlite3.connect(path)
        try:
            self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(c.execute("PRAGMA journal_mode").fetchone()[0], "delete")
            self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0], len(app.MIGRATIONS))
        finally:
            c.close()
        self.wait_no_leftovers()

    def test_vanuit_wal_modus(self):
        c = sqlite3.connect(self.db)
        c.execute("PRAGMA journal_mode=WAL")
        c.close()
        hold = sqlite3.connect(self.db)      # houdt de -wal open, zodat t3 daarin blijft
        self.addCleanup(hold.close)
        self.assertEqual(hold.execute("SELECT count(*) FROM transactions").fetchone()[0], 2)
        add_tx(self.db, "t3", "2026-03-10", -900)
        self.assertTrue(os.path.getsize(self.db + "-wal") > 0)
        _, port = self.server()
        status, _, body = self.get(port)
        self.assertEqual(status, 200)
        path = self.saved(body)
        got = dump(path)
        self.assertIn("t3", [r[0] for r in got["tables"]["transactions"]])
        self.assertEqual(got, dump(self.db))
        c = sqlite3.connect(path)
        self.assertEqual(c.execute("PRAGMA journal_mode").fetchone()[0], "delete")
        c.close()

    def test_maakt_het_bewaarde_antwoord_niet_ongeldig(self):
        srv, port = self.server()
        cache = srv.RequestHandlerClass.data_cache
        self.assertEqual(self.get(port, "/api/data", headers=[])[0], 200)
        computed = cache.computed
        self.assertEqual(self.get(port)[0], 200)
        self.assertEqual(self.get(port, "/api/data", headers=[])[0], 200)
        self.assertEqual(cache.computed, computed)

    def test_x_finapp_precies_een_keer(self):
        _, port = self.server()
        for headers in ([], [("X-FinApp", "0")], [("X-FinApp", "1"), ("X-FinApp", "1")], [("X-FinApp", "")]):
            with self.subTest(headers=headers):
                status, _, body = self.get(port, headers=headers)
                self.assertEqual(status, 403)
                self.assertEqual(json.loads(body)["error"], "Ontbrekende header")
        self.assertEqual(self.leftovers(), [])

    def test_bezette_database(self):
        _, port = self.server()
        hold = sqlite3.connect(self.db, isolation_level=None)
        hold.execute("BEGIN EXCLUSIVE")
        try:
            with mock.patch.object(app, "COPY_DEADLINE", 0.3):
                status, _, body = self.get(port)
        finally:
            hold.execute("ROLLBACK")
            hold.close()
        self.assertEqual(status, 500)
        self.assertEqual(json.loads(body)["error"], app.BUSY_MESSAGE)
        self.assertEqual(self.leftovers(), [])

    def test_slot_bezet(self):
        # een andere wijziging houdt Store.lock vast: de download wacht hooguit
        # tot de deadline, maakt geen tijdelijk bestand en meldt "bezet"
        _, port = self.server()
        held, release = threading.Event(), threading.Event()

        def holder():
            with self.store.lock:
                held.set()
                release.wait(WAIT)

        t = threading.Thread(target=holder, daemon=True)
        t.start()
        self.assertTrue(held.wait(WAIT))
        made = []
        real = app.tmp_file
        try:
            with mock.patch.object(app, "COPY_DEADLINE", 0.3), \
                    mock.patch.object(app, "tmp_file", lambda *a: made.append(a) or real(*a)):
                start = time.monotonic()
                status, _, body = self.get(port)
                waited = time.monotonic() - start
        finally:
            release.set()
            t.join(WAIT)
        self.assertEqual(status, 500)
        self.assertEqual(json.loads(body)["error"], app.BUSY_MESSAGE)
        self.assertGreaterEqual(waited, 0.25)
        self.assertLess(waited, WAIT)
        self.assertEqual(made, [], "geen tijdelijk bestand zonder slot")
        self.assertEqual(self.leftovers(), [])
        self.assertEqual(self.get(port)[0], 200)      # daarna gaat het gewoon

    def test_verdwenen_database(self):
        # copy_db opent de bron met mode=ro: een ontbrekende database wordt
        # nooit als lege database aangemaakt (en dus nooit als back-up verstuurd)
        _, port = self.server()
        os.unlink(self.db)
        status, _, body = self.get(port)
        self.assertEqual(status, 500)
        self.assertTrue(json.loads(body)["error"].startswith("De back-up kon niet worden gemaakt ("))
        self.assertFalse(os.path.exists(self.db))
        self.assertEqual(sorted(os.listdir(self.dir.name)), [])

    def test_schijf_vol(self):
        _, port = self.server()

        def full(*a, **k):
            raise OSError(errno.ENOSPC, "No space left on device")

        with mock.patch.object(app, "copy_db", full), mock.patch.object(app.ErrorLog, "_stderr") as err:
            status, _, body = self.get(port)
        self.assertEqual(status, 500)
        # vaste woorden in het antwoord; de technische tekst alleen op stderr
        self.assertIn("(de schijf is vol)", json.loads(body)["error"])
        self.assertNotIn("No space left", json.loads(body)["error"])
        self.assertIn("No space left on device", err.call_args[0][0])
        self.assertEqual(self.leftovers(), [])
        with mock.patch.object(app.tempfile, "mkstemp", full):
            status, _, body = self.get(port)
        self.assertEqual(status, 500)
        self.assertEqual(self.leftovers(), [])

    def test_beschadigde_kopie(self):
        _, port = self.server()
        real = app.copy_db

        def corrupt(src, dst, *a, **k):
            out = real(src, dst, *a, **k)
            c = sqlite3.connect(str(dst))
            page = c.execute("PRAGMA page_size").fetchone()[0]
            c.close()
            with open(str(dst), "r+b") as f:       # vaste plek: de kop van de tweede pagina
                f.seek(page)
                f.write(b"\xff" * 8)
            return out

        with mock.patch.object(app, "copy_db", corrupt):
            status, _, body = self.get(port)
        self.assertEqual(status, 500, body)
        self.assertEqual(self.leftovers(), [])

    def test_afgebroken_download_laat_niets_achter(self):
        # genoeg gegevens dat het versturen niet in één keer in de socket past
        c = sqlite3.connect(self.db)
        c.executemany("INSERT INTO settings VALUES (?, ?)",
                      [("vulling%d" % i, json.dumps("x" * 4000)) for i in range(1500)])
        c.commit()
        c.close()
        _, port = self.server()
        # het versturen wacht tot de browser (deze socket) weg is
        closed, aborted = threading.Event(), []
        real = app.shutil.copyfileobj

        def copy(src, dst, *a):
            closed.wait(WAIT)
            try:
                real(src, dst, *a)
            except (BrokenPipeError, ConnectionResetError) as e:
                aborted.append(e)
                raise

        with mock.patch.object(app.shutil, "copyfileobj", copy):
            s = socket.create_connection(("127.0.0.1", port), timeout=WAIT)
            try:
                s.sendall(("GET /api/backup HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nX-FinApp: 1\r\n\r\n"
                           % port).encode())
                first = b""
                while b"\r\n" not in first:
                    chunk = s.recv(1)
                    self.assertTrue(chunk, "verbinding dicht vóór de statusregel")
                    first += chunk
                self.assertTrue(first.startswith(b"HTTP/1.0 200"), first)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))  # sluiten met RST
            finally:
                s.close()
                closed.set()
            self.wait_no_leftovers()
        self.assertEqual(len(aborted), 1)

    def test_wachtwoord_ingesteld(self):
        _, port = self.server(auth=("finapp", "geheim-wachtwoord"))
        ok = "Basic " + base64.b64encode(b"finapp:geheim-wachtwoord").decode()
        bad = "Basic " + base64.b64encode(b"finapp:fout").decode()
        self.assertEqual(self.get(port)[0], 401)
        self.assertEqual(self.get(port, headers=[("X-FinApp", "1"), ("Authorization", bad)])[0], 401)
        status, _, body = self.get(port, headers=[("X-FinApp", "1"), ("Authorization", ok)])
        self.assertEqual(status, 200)
        self.assertEqual(dump(self.saved(body)), dump(self.db))
        self.wait_no_leftovers()

    def test_zonder_wachtwoord_op_deze_computer(self):
        _, port = self.server()
        self.assertEqual(self.get(port)[0], 200)
        self.assertEqual(self.get(port, host="voorbeeld.nl")[0], 403)

    def test_thuisnetwerk_zonder_wachtwoord(self):
        # FINAPP_NO_PASSWORD=1: geen auth; 127.0.0.1 telt als privé-adres
        _, port = self.server(lan=True)
        self.assertEqual(self.get(port, host="192.168.1.20:%d" % port)[0], 200)
        self.assertEqual(self.get(port, host="voorbeeld.nl")[0], 403)


# ------------------------------------------------------------------ terugzetten (deel 2)

BACKUP_NAME = "finapp-backup-2026-11-30-2114.db"
V0_TRANSACTIONS = """CREATE TABLE transactions (
    uid TEXT PRIMARY KEY, source TEXT, account TEXT, date TEXT, amount INTEGER,
    counterparty TEXT, counterparty_iban TEXT, description TEXT, tx_type TEXT,
    creditor_id TEXT, mandate_id TEXT, cardholder TEXT, foreign_amt TEXT,
    merchant_key TEXT, import_id INTEGER)"""
LATEST = len(app.MIGRATIONS)
# SCHEMA zoals vóór _migrate_4, zonder de kolom labels.archived_at (#174),
# en daarvan afgeleid vóór _migrate_3, ook zonder de kolom reversal (#153)
ARCHIVED_COLUMN = ", archived_at TEXT);"
assert app.SCHEMA.count(ARCHIVED_COLUMN) == 1
SCHEMA_V3 = app.SCHEMA.replace(ARCHIVED_COLUMN, ");")
REVERSAL_COLUMN = ",\n    reversal INTEGER NOT NULL DEFAULT 0"
assert SCHEMA_V3.count(REVERSAL_COLUMN) == 1
SCHEMA_V2 = SCHEMA_V3.replace(REVERSAL_COLUMN, "")


def make_db(path, version=LATEST, sql=(), page_size=None, wal=False):
    """Een database zoals FinApp haar van deze versie maakte, met verzonnen
    gegevens, daarna de statements in sql (elk via executescript)."""
    c = sqlite3.connect(path)
    if page_size:
        c.execute("PRAGMA page_size=%d" % page_size)
    if version == 0:
        c.execute(V0_TRANSACTIONS)
    else:
        c.executescript(app.SCHEMA if version >= 4 else SCHEMA_V3 if version == 3 else SCHEMA_V2)
    if version == 1:
        c.executescript("DROP TABLE own_rules; DROP TABLE error_log;")
    c.execute("PRAGMA user_version=%d" % version)
    for i, (d, amount) in enumerate((("2017-01-03", -4500), ("2026-11-28", -1999), ("2026-11-02", 250000))):
        c.execute("INSERT INTO transactions (uid, source, account, date, amount, counterparty, counterparty_iban, "
                  "description, tx_type, creditor_id, mandate_id, cardholder, foreign_amt, merchant_key, import_id) "
                  "VALUES (?, 'bank', ?, ?, ?, 'Bakkerij Voorbeeld', '', 'brood', '', '', '', '', '', "
                  "'BAKKERIJ VOORBEELD', 1)", ("b%d" % (i + 1), ACCOUNT, d, amount))
    if version >= 1:
        c.execute("INSERT INTO imports (filename, source, imported_at, added, duplicates, date_from, date_to) "
                  "VALUES ('demo.xml', 'bank', '2026-11-29T10:00:00', 3, 0, '2017-01-03', '2026-11-28')")
        c.execute("INSERT INTO tx_overrides VALUES ('b1', ?)", ("Wonen" if version == 1 else "Boodschappen",))
        c.execute("INSERT INTO settings VALUES ('own_ibans', ?)", (json.dumps([ACCOUNT]),))
        c.execute("INSERT INTO labels (name, color) VALUES ('Verbouwing', '#3a6fb3')")
        c.execute("INSERT INTO tx_labels VALUES ('b2', 1)")
    if version >= 2:
        c.execute("INSERT INTO own_rules (pattern, category, sort) VALUES ('bakkerij', 'Boodschappen', 1)")
    c.commit()
    for q in sql:
        c.executescript(q)
    if wal:
        c.execute("PRAGMA journal_mode=WAL")
    c.commit()
    c.close()
    return path


def rows(db, sql):
    c = sqlite3.connect("file:%s?mode=ro" % db, uri=True)
    try:
        return c.execute(sql).fetchall()
    finally:
        c.close()


class RestoreBase(Base):
    def setUp(self):
        super().setUp()
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        self.other = other.name
        self.auth = None
        self.srv, self.port = self.server()
        self.before = dump(self.db)
        quiet = mock.patch("builtins.print")      # de regel "Back-up teruggezet uit ..."
        self.print = quiet.start()
        self.addCleanup(quiet.stop)
        stderr = mock.patch.object(app.ErrorLog, "_stderr")     # de technische oorzaak (_cause)
        self.stderr = stderr.start()
        self.addCleanup(stderr.stop)

    def backup(self, *sql, **kw):
        path = os.path.join(self.other, BACKUP_NAME)
        for p in (path, path + "-wal", path + "-shm"):
            if os.path.exists(p):
                os.unlink(p)
        return make_db(path, sql=sql, **kw)

    def post(self, path, body, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=WAIT)
        try:
            h = {"X-FinApp": "1", "X-FinApp-Generation": self.store.gen_token}
            if self.auth:
                h["Authorization"] = self.auth
            h.update(headers or {})
            h = {k: v for k, v in h.items() if v is not None}      # None: die kop niet sturen
            conn.request("POST", path, body=body, headers=h)
            r = conn.getresponse()
            return r.status, json.loads(r.read() or b"{}")
        finally:
            conn.close()

    def check(self, path):
        with open(path, "rb") as f:
            return self.post("/api/restore/check", f.read(), {"X-Filename": BACKUP_NAME})

    def confirm(self, token, action="confirm"):
        return self.post("/api/restore", json.dumps({"action": action, "token": token}).encode())

    def restore(self, path):
        status, res = self.check(path)
        self.assertEqual(status, 200, res)
        return self.confirm(res["token"])

    def copies(self):
        return sorted(n for n in os.listdir(self.dir.name) if n.startswith("finapp.backup-"))

    def assertUnchanged(self):
        self.assertEqual(dump(self.db), self.before)
        self.assertEqual(self.copies(), [])
        self.wait_no_leftovers()

    def raw(self, request, shutdown=False):
        """Een eigen verzoek over een ruwe socket; leest tot de server de verbinding sluit."""
        s = socket.create_connection(("127.0.0.1", self.port), timeout=WAIT)
        try:
            s.sendall(request)
            if shutdown:
                s.shutdown(socket.SHUT_WR)
            data = b""
            chunk = s.recv(65536)
            while chunk:
                data += chunk
                chunk = s.recv(65536)
        finally:
            s.close()
        head, _, body = data.partition(b"\r\n\r\n")
        return int(head.split()[1]), json.loads(body)

    def head(self, path, *lines):
        return ("POST %s HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nX-FinApp: 1\r\nX-FinApp-Generation: %s\r\n%s\r\n"
                % (path, self.port, self.store.gen_token, "".join(x + "\r\n" for x in lines))).encode()


class Controle(RestoreBase):
    def test_geldig_zelfde_versie(self):
        status, res = self.check(self.backup())
        self.assertEqual(status, 200, res)
        self.assertEqual(res["filename"], BACKUP_NAME)
        self.assertEqual(res["file"], {"transactions": 3, "from": "2017-01-03", "to": "2026-11-28", "imports": 1,
                                       "last_import": "2026-11-29T10:00:00", "own_rules": 1, "version": LATEST})
        self.assertEqual(res["live"]["transactions"], 2)
        self.assertEqual(res["latest"], LATEST)
        self.assertIn(res["expires_in"], (app.RESTORE_TOKEN_TTL - 1, app.RESTORE_TOKEN_TTL))
        # alleen de verse database staat klaar; niets veranderd, geen migratieback-up
        self.assertEqual([n.split("-")[1] for n in self.leftovers()], ["new"])
        self.assertEqual(dump(self.db), self.before)
        self.assertEqual(sorted(os.listdir(self.dir.name)), ["finapp.db"] + self.leftovers())
        self.assertEqual(self.confirm(res["token"], "cancel"), (200, {"ok": True}))
        self.assertUnchanged()

    def test_geweigerd(self):
        def raw_file(data):
            path = os.path.join(self.other, "ander.db")
            with open(path, "wb") as f:
                f.write(data)
            return path

        def damaged(cut):
            path = self.backup()
            with open(path, "r+b") as f:
                if cut:
                    f.truncate(os.path.getsize(path) // 2)
                else:
                    f.seek(4096)
                    f.write(b"\xff" * 64)         # vaste plek: de kop van de tweede pagina
            return path

        def plain():
            path = os.path.join(self.other, "zonder-finapp.db")
            c = sqlite3.connect(path)
            c.execute("CREATE TABLE iets (x)")
            c.close()
            return path

        b = self.backup
        not_finapp = "Dit is geen back-up van FinApp: %s. Er is niets veranderd."
        unreadable = "De gegevens in dit bestand kan FinApp niet lezen (%s). Er is niets veranderd."
        cases = [
            ("geen database", lambda: raw_file(b"geen database " * 100), app.R_NOT_DB),
            ("beschadigd", lambda: damaged(False), app.R_CORRUPT),
            ("afgekapt", lambda: damaged(True), app.R_CORRUPT),
            ("geen FinApp-tabellen", plain, not_finapp % "de tabel transactions ontbreekt"),
            ("tabel ontbreekt", lambda: b("DROP TABLE imports"), not_finapp % "de tabel imports ontbreekt"),
            ("trigger", lambda: b("CREATE TRIGGER t AFTER UPDATE ON transactions BEGIN DELETE FROM settings; END"),
             app.R_FOREIGN),
            ("view", lambda: b("CREATE VIEW v AS SELECT uid FROM transactions"), app.R_FOREIGN),
            ("virtuele tabel", lambda: b("CREATE VIRTUAL TABLE v USING fts4(x)"), app.R_FOREIGN),
            ("versie te hoog", lambda: b("PRAGMA user_version=%d" % (LATEST + 1)),
             app.R_NEWER % (LATEST + 1, LATEST)),
            ("versie negatief", lambda: b("PRAGMA user_version=-1"), not_finapp % "onbekende databaseversie -1"),
            ("kolom ontbreekt", lambda: b("DROP TABLE labels; CREATE TABLE labels (id INTEGER PRIMARY KEY, name TEXT)"),
             not_finapp % "de kolom labels.color ontbreekt"),
            ("ander type", lambda: b("ALTER TABLE assets RENAME TO a; CREATE TABLE assets (id INTEGER PRIMARY KEY, "
                                     "name TEXT, side TEXT, sort TEXT)"),
             not_finapp % "de kolom assets.sort heeft een ander type"),
            ("andere primaire sleutel", lambda: b("DROP TABLE tx_flags; CREATE TABLE tx_flags (uid TEXT, exclude INTEGER)"),
             not_finapp % "de primaire sleutel van tx_flags wijkt af"),
            ("ontbrekend id", lambda: b("INSERT INTO valuations VALUES (NULL, '2026-01-01', 100)"),
             unreadable % "ongeldige waarde in valuations.asset_id"),
            # INT (geen INTEGER) PRIMARY KEY laat NULL toe; ingevoegd kreeg die een nieuw id
            ("id NULL", lambda: b("ALTER TABLE labels RENAME TO oud; CREATE TABLE labels (id INT PRIMARY KEY, "
                                  "name TEXT UNIQUE, color TEXT, archived_at TEXT); "
                                  "INSERT INTO labels VALUES (NULL, 'Los', '#000000', NULL)"),
             unreadable % "ongeldige waarde in labels.id"),
            ("verplicht veld NULL", lambda: b("UPDATE transactions SET date=NULL WHERE uid='b1'"),
             unreadable % "ongeldige waarde in transactions.date"),
            ("bedrag als tekst", lambda: b("UPDATE transactions SET amount='twaalf' WHERE uid='b1'"),
             unreadable % "ongeldige waarde in transactions.amount"),
            # reversal is 0 of 1 (#153)
            ("terugboeking 5", lambda: b("UPDATE transactions SET reversal=5 WHERE uid='b1'"),
             unreadable % "ongeldige waarde in transactions.reversal"),
            ("terugboeking -1", lambda: b("UPDATE transactions SET reversal=-1 WHERE uid='b1'"),
             unreadable % "ongeldige waarde in transactions.reversal"),
            ("datum buiten het formaat", lambda: b("UPDATE transactions SET date='28-11-2026' WHERE uid='b2'"),
             unreadable % "ongeldige datum in transactions.date"),
            ("datum buiten het bereik", lambda: b("INSERT INTO vacations (name, start, end) VALUES "
                                                  "('x', '1066-10-14', '2026-01-01')"),
             unreadable % "ongeldige datum in vacations.start"),
            ("BLOB in tekstkolom", lambda: b("UPDATE transactions SET counterparty=X'00ff' WHERE uid='b1'"),
             unreadable % "ongeldige waarde in transactions.counterparty"),
            ("instelling van verkeerd type", lambda: b("UPDATE settings SET v='\"NL00\"' WHERE k='own_ibans'"),
             unreadable % "instelling own_ibans heeft een ongeldig type"),
            ("instelling geen JSON", lambda: b("INSERT INTO settings VALUES ('home_learn', 'ja')"),
             unreadable % "instelling home_learn is geen geldige JSON"),
            ("instelling NaN", lambda: b("INSERT INTO settings VALUES ('iets', 'NaN')"),
             unreadable % "instelling iets is geen geldige JSON"),
        ]
        for label, make, message in cases:
            with self.subTest(label):
                status, res = self.check(make())
                self.assertEqual((status, res["error"]), (400, message))
                self.assertUnchanged()

    def test_expressies_in_het_schema(self):
        # SQLite rekent expressies in het schema uit bij integrity_check en
        # bij de omzettingen; zulke bestanden worden vóór die controle
        # geweigerd. De CHECK faalt op een bestaande rij: kwam het bestand
        # bij integrity_check, dan was het antwoord R_CORRUPT geweest.
        b, big = self.backup, "printf('%.*c', 10, 'x')"
        recreate = ("ALTER TABLE tx_flags RENAME TO oud; CREATE TABLE tx_flags (uid TEXT PRIMARY KEY, exclude "
                    "INTEGER %s); PRAGMA ignore_check_constraints=ON; INSERT INTO tx_flags (uid, exclude) VALUES ('b1', 1)")
        cases = [
            ("gegenereerde kolom", lambda: b("ALTER TABLE transactions ADD COLUMN g TEXT AS (%s)" % big)),
            ("opgeslagen gegenereerde kolom", lambda: b(recreate % (", g TEXT GENERATED ALWAYS AS (%s) STORED" % big))),
            ("CHECK", lambda: b(recreate % "CHECK (exclude < 0)")),
            ("CHECK op de tabel", lambda: b(recreate % ", CHECK (exclude < 0)")),
            ("COLLATE", lambda: b("ALTER TABLE transactions ADD COLUMN k TEXT COLLATE NOCASE")),
            ("DEFAULT met een expressie", lambda: b(recreate % ("DEFAULT (%s)" % big))),
            ("index op een expressie", lambda: b("CREATE INDEX e ON transactions(%s)" % big)),
            ("gedeeltelijke index", lambda: b("CREATE INDEX p ON transactions(uid) WHERE amount > 0")),
            ("eigen index, andere definitie",
             lambda: b("DROP INDEX ix_tx_date; CREATE INDEX ix_tx_date ON transactions(lower(date))")),
            ("vreemde index", lambda: b("CREATE INDEX extra ON transactions(account)")),
            ("versie 0 met CHECK", lambda: make_db(os.path.join(self.other, "v0.db"), version=0, sql=(
                "ALTER TABLE transactions RENAME TO oud; " + V0_TRANSACTIONS[:-1] + ", CHECK (amount > 0)); "
                "PRAGMA ignore_check_constraints=ON; INSERT INTO transactions SELECT * FROM oud",))),
        ]
        for label, make, in cases:
            with self.subTest(label):
                status, res = self.check(make())
                self.assertEqual((status, res["error"]), (400, app.R_FOREIGN))
                self.assertUnchanged()
        # wat FinApp zelf maakt blijft geldig: letterlijke DEFAULT's, de eigen index, autoindexen
        self.assertEqual(self.check(self.backup())[0], 200)

    def test_grenzen_voor_de_veiligheid(self):
        b, big = self.backup, 2 ** 53
        part = ("INSERT INTO mortgage_parts (name, principal, rate, term_months, start, kind) "
                "VALUES ('Deel', %s, %s, %s, '2020-01-01', 'aflossingsvrij')")
        unreadable = "De gegevens in dit bestand kan FinApp niet lezen (%s). Er is niets veranderd."
        bad = unreadable % "ongeldige waarde in %s"
        cases = [
            # 10**12 maanden liet de leesproef eindeloos rekenen
            ("looptijd enorm", part % (100000, 3, 10 ** 12), bad % "mortgage_parts.term_months"),
            ("looptijd boven 100 jaar", part % (100000, 3, 1201), bad % "mortgage_parts.term_months"),
            ("looptijd nul", part % (100000, 3, 0), bad % "mortgage_parts.term_months"),
            ("rente enorm", part % (100000, 1e9, 360), bad % "mortgage_parts.rate"),
            ("renteherziening enorm", "INSERT INTO mortgage_rates VALUES (1, '2026-01-01', -1e9)",
             bad % "mortgage_rates.rate"),
            ("hoofdsom te groot", part % (big, 3, 360), bad % "mortgage_parts.principal"),
            ("restschuld te klein", "INSERT INTO mortgage_corrections VALUES (1, '2026-01-01', %d)" % -big,
             bad % "mortgage_corrections.balance"),
            ("labelkleur met CSS", "UPDATE labels SET color='red;background:url(x)'", bad % "labels.color"),
            ("labelkleur te kort", "UPDATE labels SET color='#3a6fb'", bad % "labels.color"),
            ("soort van een post", "INSERT INTO assets (name, side) VALUES ('Fiets', '<b>bezit</b>')",
             bad % "assets.side"),
            ("soort ontbreekt", "INSERT INTO assets (name) VALUES ('Fiets')", bad % "assets.side"),
            ("bedrag te groot", "UPDATE transactions SET amount=%d WHERE uid='b1'" % big,
             bad % "transactions.amount"),
            ("waarde te klein", "INSERT INTO valuations VALUES (1, '2026-01-01', %d)" % -big, bad % "valuations.value"),
            ("negatief id", "INSERT INTO vacations (id, name, start, end) VALUES (-1, 'x', '2026-01-01', '2026-01-02')",
             bad % "vacations.id"),
            ("teller op het maximum", "UPDATE sqlite_sequence SET seq=%d WHERE name='imports'" % (2 ** 63 - 1),
             unreadable % "ongeldige teller voor imports"),
            ("hypotheekpatroon te lang", "INSERT INTO settings VALUES ('mortgage_match', '\"%s\"')" % ("x" * 10001),
             unreadable % "instelling mortgage_match heeft een ongeldig type"),
        ]
        for label, sql, message in cases:
            with self.subTest(label):
                status, res = self.check(b(sql))
                self.assertEqual((status, res["error"]), (400, message))
                self.assertUnchanged()
        # precies op de grenzen: geldig, en mortgage.schedule rekent ermee zonder vast te lopen
        annuity = part.replace("aflossingsvrij", "annuitair")
        status, res = self.check(b(part % (1, -100, 1), annuity % (big - 1, 100, 1200), annuity % (-(big - 1), -100, 1200),
                                   "INSERT INTO mortgage_rates VALUES (2, '2030-01-01', -100), (3, '2030-01-01', 100)",
                                   "INSERT INTO mortgage_corrections VALUES (1, '2026-01-01', 0), "
                                   "(2, '2040-01-01', %d)" % -(big - 1),
                                   "UPDATE labels SET color='#ABCdef'", "INSERT INTO assets (name, side) VALUES "
                                   "('Fiets', 'bezit'), ('Lening', 'schuld')",
                                   "UPDATE transactions SET amount=%d WHERE uid='b1'" % -(big - 1),
                                   "UPDATE sqlite_sequence SET seq=%d WHERE name='imports'" % (big - 1),
                                   "INSERT INTO settings VALUES ('mortgage_match', '\"%s\"')" % ("x" * 10000)))
        self.assertEqual(status, 200, res)
        self.assertEqual(self.confirm(res["token"], "cancel"), (200, {"ok": True}))
        self.assertUnchanged()

    def test_oudere_hypotheekwaarden(self):
        # vóór #65 nam de app elke positieve looptijd aan, een renteherziening
        # zonder grens en een negatieve restschuld; de invoer laat ze staan,
        # dus ook het terugzetten
        part = ("INSERT INTO mortgage_parts (name, principal, rate, term_months, start, kind) "
                "VALUES ('Deel', 20000000, 3.1, %d, '2020-01-01', 'annuitair')")
        path = self.backup(part % 6, part % 840, "INSERT INTO mortgage_rates VALUES (1, '2020-03-01', 25), "
                           "(2, '2021-01-01', -0.5)", "INSERT INTO mortgage_corrections VALUES (2, '2022-01-01', -100)")
        status, res = self.restore(path)
        self.assertEqual(status, 200, res)
        parts = app.Store(self.db).data()["mortgage"]["parts"]
        self.assertEqual([(p["term_months"], [r["rate"] for r in p["rates"]], [c["balance"] for c in p["corrections"]])
                          for p in parts], [(6, [25.0], []), (840, [-0.5], [-100])])

    def test_oudere_datums(self):
        # alle datums strikt JJJJ-MM-DD (parsers.valid_date), ook bij vakanties,
        # waarderingen en de hypotheek; oude vormen uit een database van vóór
        # #124 zet #156 om in de live gegevens
        unreadable = "De gegevens in dit bestand kan FinApp niet lezen (%s). Er is niets veranderd."
        asset = "INSERT INTO assets (name, side) VALUES ('Fiets', 'bezit')"
        part = ("INSERT INTO mortgage_parts (name, principal, rate, term_months, start, kind) "
                "VALUES ('Deel', 20000000, 3, 360, '%s', 'annuitair')")
        for label, sql, message in [
                ("vakantie met tijd", ("INSERT INTO vacations (name, start, end) VALUES ('Zon', '2026-01-01T10:00:00', "
                                       "'2026-01-05')",), "ongeldige datum in vacations.start"),
                ("hypotheekstart zonder streepjes", (part % "20240201",), "ongeldige datum in mortgage_parts.start"),
                ("waardering als weekdatum", (asset, "INSERT INTO valuations VALUES (1, '2024-W01-1', 100)"),
                 "ongeldige datum in valuations.date"),
                ("vrije tekst", (asset, "INSERT INTO valuations VALUES (1, 'gisteren', 100)"),
                 "ongeldige datum in valuations.date"),
                ("geen datum", ("INSERT INTO vacations (name, start, end) VALUES ('x', '2026-13-45', '2026-12-31')",),
                 "ongeldige datum in vacations.start"),
                ("jaar buiten het bereik", ("INSERT INTO vacations (name, start, end) VALUES ('x', '1899-12-31', "
                                            "'2026-12-31')",), "ongeldige datum in vacations.start"),
                # een NULL in een primaire sleutel weigerde build_fresh al
                ("datum ontbreekt", (asset, "INSERT INTO valuations VALUES (1, NULL, 100)"),
                 "ongeldige waarde in valuations.date")]:
            with self.subTest(label):
                status, res = self.check(self.backup(*sql))
                self.assertEqual((status, res["error"]), (400, unreadable % message))
                self.assertUnchanged()
        path = self.backup("INSERT INTO vacations (name, start, end) VALUES ('Zon', '2026-01-01', '2026-01-05')",
                           asset, "INSERT INTO valuations VALUES (1, '2026-01-01', 100)", part % "2026-01-01")
        status, res = self.restore(path)
        self.assertEqual(status, 200, res)
        self.assertEqual(rows(self.db, "SELECT start, end FROM vacations"), [("2026-01-01", "2026-01-05")])
        self.assertEqual(rows(self.db, "SELECT date FROM valuations"), [("2026-01-01",)])

    def test_aantal_objecten(self):
        # FinApp maakt 34 tabellen en indexen; elk object kost geheugen in de controle
        own = len(rows(self.backup(), "SELECT name FROM sqlite_master"))
        extra = lambda n: ";".join("CREATE TABLE x%d (a TEXT)" % i for i in range(n))   # noqa: E731
        status, res = self.check(self.backup(extra(app.RESTORE_MAX_OBJECTS - own)))
        self.assertEqual(status, 200, res)
        self.assertEqual(self.confirm(res["token"], "cancel"), (200, {"ok": True}))
        status, res = self.check(self.backup(extra(app.RESTORE_MAX_OBJECTS - own + 1)))
        self.assertEqual((status, res["error"]),
                         (400, "Dit is geen back-up van FinApp: meer dan 200 tabellen en indexen. Er is niets veranderd."))
        self.assertUnchanged()

    def test_ongeldige_utf8(self):
        # in het schema: UnicodeDecodeError uit de foutmelding van SQLite; in
        # de gegevens: sqlite3.OperationalError. Het slot gaat vrij en er
        # blijft niets achter.
        def schema():
            # in het bestand zelf: writable_schema is in de SQLite van macOS geblokkeerd
            # een tabelnaam met ongeldige UTF-8 en een onvolledige definitie:
            # de foutmelding van SQLite bevat de naam
            path = self.backup("CREATE TABLE eQQa (x TEXT, yQQz TEXT)")
            with open(path, "rb") as f:
                data = f.read()
            self.assertEqual(data.count(b"eQQa"), 3)
            self.assertEqual(data.count(b"yQQz TEXT)"), 1)
            with open(path, "wb") as f:
                f.write(data.replace(b"yQQz TEXT)", b"yQQz TEXT(").replace(b"eQQa", b"e\xff\xfea"))
            return path
        cases = [("schema", schema, app.R_CORRUPT),
                 ("gegevens", lambda: self.backup("UPDATE transactions SET counterparty=CAST(X'41ff' AS TEXT)"),
                  "De gegevens in dit bestand kan FinApp niet lezen (")]
        for label, make, message in cases:
            with self.subTest(label):
                status, res = self.check(make())
                self.assertEqual(status, 400, res)
                self.assertTrue(res["error"].startswith(message), res["error"])
                self.assertUnchanged()
        # elders in de controle: geen 500 zonder uitleg, maar R_CHECK_FAILED
        bad = UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")
        with mock.patch.object(app, "build_fresh", side_effect=bad):
            status, res = self.check(self.backup())
        self.assertEqual((status, res["error"]), (500, app.R_CHECK_FAILED % "een onverwachte fout"))
        self.assertUnchanged()
        self.assertEqual(self.check(self.backup())[0], 200)     # het slot is weer vrij

    def test_trigger_wordt_niet_uitgevoerd(self):
        # versie 1: _migrate_1 werkt transacties bij, wat de trigger zou
        # afvuren; het bestand wordt al bij het lezen geweigerd, vóór er een
        # werkkopie is
        with mock.patch.object(app, "build_fresh", side_effect=AssertionError("werkkopie omgezet")) as built:
            status, res = self.check(self.backup("CREATE TRIGGER t AFTER UPDATE ON transactions BEGIN "
                                                 "INSERT INTO settings VALUES ('gezet', '1'); END", version=1))
        self.assertEqual((status, res["error"]), (400, app.R_FOREIGN))
        self.assertFalse(built.called)
        self.assertUnchanged()

    def test_trusted_schema_niet_uit_te_zetten(self):
        class Stubborn(sqlite3.Connection):
            def execute(self, sql, *a):
                return super().execute("SELECT 1" if sql == "PRAGMA trusted_schema" else sql, *a)

        real = sqlite3.connect
        with mock.patch.object(app.sqlite3, "connect", lambda *a, **k: real(*a, factory=Stubborn, **k)):
            status, res = self.check(self.backup())
        self.assertEqual((status, res["error"]), (500, app.R_OLD_SQLITE % sqlite3.sqlite_version))
        self.assertUnchanged()

    def test_omzetting_faalt(self):
        def broken(c):
            raise sqlite3.IntegrityError("verzonnen fout")

        with mock.patch.object(app, "MIGRATIONS", [app._migrate_1, broken]):
            status, res = self.check(self.backup(version=1))
        self.assertEqual((status, res["error"]), (400, app.R_MIGRATE % (2, "de database is onleesbaar")))
        self.assertIn("IntegrityError: verzonnen fout", self.stderr.call_args[0][0])
        self.assertUnchanged()

    def test_termijn_van_de_controle(self):
        with mock.patch.object(app, "RESTORE_CHECK_DEADLINE", -1):
            status, res = self.check(self.backup())
        self.assertEqual((status, res["error"]), (500, app.R_TOO_SLOW))
        self.assertUnchanged()
        # de termijn zit op de leesverbinding, de werkkopie en de verse database
        work = make_db(os.path.join(self.other, "werk.db"))
        new = os.path.join(self.other, "vers.db")
        open(new, "w").close()
        calls = []

        def guard():
            calls.append(1)
            return True

        # voor de verse database: de werkkopie zonder termijn, zodat alleen die verbinding hem heeft
        real = app.open_untrusted
        work_unguarded = mock.patch.object(app, "open_untrusted", lambda uri, phase, guard=None: real(uri, phase))
        for label, run, extra in (("lezen", lambda: app.inspect_upload(work, guard), contextlib.nullcontext()),
                                  ("werkkopie", lambda: app.build_fresh(work, new, LATEST, 4096, guard),
                                   contextlib.nullcontext()),
                                  ("verse database", lambda: app.build_fresh(work, new, LATEST, 4096, guard), work_unguarded)):
            with self.subTest(label):
                del calls[:]
                with mock.patch.object(app, "PROGRESS_STEPS", 1), extra, \
                        self.assertRaises((app.RestoreFout, sqlite3.OperationalError)):
                    run()
                self.assertTrue(calls)

    def test_upload_krijgt_geen_wal_of_shm(self):
        up = self.backup(wal=True)
        self.assertEqual(open(up, "rb").read(20)[18:20], b"\x02\x02")     # WAL in de kop
        self.assertEqual(app.inspect_upload(up), LATEST)
        work = os.path.join(self.other, "werk.db")
        open(work, "w").close()
        app.copy_db(up, work, time.monotonic() + WAIT, immutable=True)
        self.assertFalse([n for n in os.listdir(self.other) if n.startswith(BACKUP_NAME + "-")])

    def test_authorizer(self):
        work = self.backup()
        refused = [(app.AUTH_READ, "INSERT INTO settings VALUES ('x', '1')"),
                   (app.AUTH_READ, "CREATE TABLE x (y)"),
                   (app.AUTH_WORK, "ATTACH DATABASE ':memory:' AS x"),
                   (app.AUTH_WORK, "CREATE VIEW v AS SELECT 1"),
                   (app.AUTH_WORK, "CREATE TRIGGER t AFTER INSERT ON settings BEGIN SELECT 1; END"),
                   (app.AUTH_WORK, "CREATE VIRTUAL TABLE v USING fts4(x)"),
                   (app.AUTH_WORK, "DROP TABLE settings"),
                   (app.AUTH_WORK, "PRAGMA writable_schema=ON"),
                   (app.AUTH_WORK, "PRAGMA journal_mode=WAL"),
                   (app.AUTH_WORK, "SELECT random()")]
        for phase, sql in refused:
            with self.subTest(sql):
                c = app.open_untrusted(app._db_uri(work, "rw"), phase)
                try:
                    with self.assertRaisesRegex(sqlite3.DatabaseError, "not authorized|prohibited"):
                        c.execute(sql)
                finally:
                    c.close()


class Herstellen(RestoreBase):
    def test_oudere_versies_en_de_automatische_kopie(self):
        # precies de migratieback-up die Store bij het starten maakt; de
        # omzettingen draaien daarbij onder de echte authorizer (AUTH_WORK)
        for version in range(LATEST):
            with self.subTest(version=version):
                old = make_db(os.path.join(self.other, "oud-v%d.db" % version), version=version)
                kept = app.Store(old).backup_path
                self.assertEqual(rows(str(kept), "PRAGMA user_version"), [(version,)])
                status, res = self.check(str(kept))
                self.assertEqual(status, 200, res)
                self.assertEqual(res["file"]["version"], version)
                before = dump(self.db)
                status, done = self.confirm(res["token"])
                self.assertEqual(status, 200, done)
                self.assertEqual(done["migrated_from"], version)
                self.assertEqual(rows(self.db, "PRAGMA user_version"), [(LATEST,)])
                self.assertEqual(rows(self.db, "SELECT uid FROM transactions ORDER BY uid"), [("b1",), ("b2",), ("b3",)])
                if version == 1:
                    self.assertEqual(rows(self.db, "SELECT category FROM tx_overrides"), [("Huur & hypotheek",)])
                # _migrate_3 (#153): de kolom reversal, 0 voor elke bestaande transactie
                self.assertEqual(rows(self.db, "SELECT uid, reversal FROM transactions ORDER BY uid"),
                                 [("b1", 0), ("b2", 0), ("b3", 0)])
                # _migrate_4 (#174): elk label open, de koppelingen blijven
                if version >= 1:
                    self.assertEqual(rows(self.db, "SELECT id, name, archived_at FROM labels"), [(1, "Verbouwing", None)])
                    self.assertEqual(rows(self.db, "SELECT uid, label_id FROM tx_labels"), [("b2", 1)])
                # de automatische kopie terugzetten geeft de gegevens van daarvoor terug
                self.assertEqual(self.restore(done["backup_path"])[0], 200)
                self.assertEqual(dump(self.db)["tables"]["transactions"], before["tables"]["transactions"])
        self.wait_no_leftovers()

    def test_huidige_versie_met_terugboeking(self):
        # een back-up van de huidige versie wordt aangenomen, met reversal zoals hij was (#153)
        path = self.backup("UPDATE transactions SET reversal=1 WHERE uid='b3'")
        status, res = self.check(path)
        self.assertEqual((status, res["file"]["version"]), (200, LATEST))
        status, done = self.confirm(res["token"])
        self.assertEqual(status, 200, done)
        self.assertIsNone(done["migrated_from"])
        self.assertEqual(rows(self.db, "SELECT uid, reversal FROM transactions ORDER BY uid"),
                         [("b1", 0), ("b2", 0), ("b3", 1)])
        self.wait_no_leftovers()

    def test_huidige_versie_met_afgerond_project(self):
        # #174: archived_at komt terug zoals het was, NULL en een datum
        path = self.backup("INSERT INTO labels (name, color, archived_at) VALUES ('Fietsreis', '#b36f3a', '2026-05-03')",
                           "INSERT INTO tx_labels VALUES ('b1', 2)")
        status, res = self.check(path)
        self.assertEqual((status, res["file"]["version"]), (200, LATEST))
        status, done = self.confirm(res["token"])
        self.assertEqual(status, 200, done)
        self.assertEqual(rows(self.db, "SELECT id, name, archived_at FROM labels ORDER BY id"),
                         [(1, "Verbouwing", None), (2, "Fietsreis", "2026-05-03")])
        self.assertEqual(rows(self.db, "SELECT uid, label_id FROM tx_labels ORDER BY uid"), [("b1", 2), ("b2", 1)])
        self.wait_no_leftovers()

    def test_ongeldige_afrondingsdatum(self):
        unreadable = "De gegevens in dit bestand kan FinApp niet lezen (%s). Er is niets veranderd."
        for bad in ("'3-5-2026'", "'2026-02-30'", "'gisteren'", "20260503"):
            with self.subTest(bad):
                status, res = self.check(self.backup("UPDATE labels SET archived_at=%s" % bad))
                self.assertEqual((status, res["error"]), (400, unreadable % "ongeldige datum in labels.archived_at"))
                self.assertUnchanged()

    def test_alleen_eigen_tabellen_kolommen_en_tellers(self):
        path = self.backup("ALTER TABLE transactions ADD COLUMN geheim TEXT",
                           "UPDATE transactions SET geheim='weg', amount='1250' WHERE uid='b1'",
                           "CREATE TABLE vreemd (x)",
                           "INSERT INTO settings VALUES ('later', '{\"a\": [1, {\"b\": null}]}')",
                           "INSERT INTO error_log (at, code, method, route, error_type, traceback) "
                           "VALUES ('2026-11-29T10:00:00Z', 'ABC234', 'POST', '/api/import', 'ValueError', '')",
                           "DELETE FROM tx_labels; DELETE FROM labels; UPDATE sqlite_sequence SET seq=50 WHERE name='labels'")
        status, res = self.restore(path)
        self.assertEqual(status, 200, res)
        live = dump(self.db)["tables"]
        self.assertNotIn("vreemd", live)
        self.assertEqual(rows(self.db, "SELECT count(*) FROM pragma_table_info('transactions') WHERE name='geheim'"),
                         [(0,)])
        self.assertEqual(rows(self.db, "SELECT amount, typeof(amount) FROM transactions WHERE uid='b1'"),
                         [(1250, "integer")])
        self.assertEqual(rows(self.db, "SELECT v FROM settings WHERE k='later'"), [('{"a": [1, {"b": null}]}',)])
        self.assertEqual(rows(self.db, "SELECT code FROM error_log"), [("ABC234",)])
        self.assertEqual(rows(self.db, "SELECT seq FROM sqlite_sequence WHERE name='labels'"), [(50,)])
        self.assertEqual(rows(self.db, "PRAGMA integrity_check"), [("ok",)])


class Ontvangen(RestoreBase):
    def test_ongeldige_lengte(self):
        for path in app.RESTORE_ROUTES:
            for lines in ([], ["Content-Length: 10", "Content-Length: 10"], ["Content-Length: -1"],
                          ["Content-Length: 1e3"], ["Content-Length: 1234567890"],
                          ["Transfer-Encoding: chunked", "Content-Length: 10"]):
                with self.subTest(path=path, lines=lines):
                    self.assertEqual(self.raw(self.head(path, *lines) + b"0123456789"),
                                     (400, {"error": app.R_BAD_LENGTH}))
        self.assertUnchanged()

    def test_te_groot_zonder_lezen(self):
        self.assertEqual(app.RESTORE_MAX_UPLOAD, 209715200)       # 200 MiB, zoals in de meldingen
        # tot en met de grens komt het verzoek door de lengtecontrole (en strandt het hier op de ruimte)
        with mock.patch.object(app.shutil, "disk_usage", return_value=mock.Mock(free=0)):
            for n, status in ((209715199, 507), (209715200, 507), (209715201, 413)):
                with self.subTest(n=n):
                    self.assertEqual(self.raw(self.head("/api/restore/check", "Content-Length: %d" % n))[0], status)
        for path, limit, message in (("/api/restore/check", app.RESTORE_MAX_UPLOAD, app.R_TOO_BIG),
                                     ("/api/restore", app.RESTORE_MAX_REQUEST, "Verzoek te groot")):
            with self.subTest(path=path):
                self.assertEqual(self.raw(self.head(path, "Content-Length: %d" % (limit + 1))),
                                 (413, {"error": message}))
        self.assertUnchanged()

    def test_afgebroken_stilgevallen_of_te_traag(self):
        with open(self.backup(), "rb") as f:
            data = f.read()
        req = self.head("/api/restore/check", "Content-Length: %d" % len(data))

        def stalled():         # de enige echte time-out: de socket valt stil
            with mock.patch.object(app, "RESTORE_READ_TIMEOUT", 0.2):
                return self.raw(req + data[:1000])

        def slow():            # de klok staat na het begin voorbij de totale deadline
            ticks = iter([0.0])
            self.store.clock = lambda: next(ticks, 10.0 ** 9)
            try:
                return self.raw(req + data[:1000])
            finally:
                self.store.clock = time.monotonic

        def cut():
            return self.raw(req + data[:1000], shutdown=True)

        for label, run in (("stilgevallen", stalled), ("te traag", slow), ("afgebroken", cut)):
            with self.subTest(label):
                self.assertEqual(run(), (400, {"error": app.R_INCOMPLETE}))
                self.assertUnchanged()

    def test_een_tegelijk(self):
        self.assertTrue(self.store.restore.lock.acquire(timeout=WAIT))
        try:
            for path in app.RESTORE_ROUTES:
                with self.subTest(path=path):
                    self.assertEqual(self.post(path, b"{}"), (409, {"error": app.R_BUSY, "reason": "restore_busy"}))
        finally:
            self.store.restore.lock.release()
        self.assertUnchanged()

    def test_te_weinig_ruimte_voor_de_upload(self):
        path = self.backup()
        free = app.need_space(3 * os.path.getsize(path)) - 1
        with mock.patch.object(app.shutil, "disk_usage", return_value=mock.Mock(free=free)):
            status, res = self.check(path)
        self.assertEqual(status, 507)
        self.assertTrue(res["error"].startswith("Er is te weinig vrije ruimte"), res)
        self.assertUnchanged()


class Bevestigen(RestoreBase):
    def checked(self, *sql, **kw):
        status, res = self.check(self.backup(*sql, **kw))
        self.assertEqual(status, 200, res)
        return res["token"]

    def assertFailedBefore(self, res, cause):
        self.assertEqual(res, {"error": app.R_FAILED % cause})
        self.assertUnchanged()

    def test_teruggezet(self):
        srv, self.port = self.server(auth=("finapp", "geheim-wachtwoord"))
        self.auth = "Basic " + base64.b64encode(b"finapp:geheim-wachtwoord").decode()
        os.chmod(self.db, 0o640)
        status, _, body = self.get(self.port, "/api/data", headers=[("Authorization", self.auth)])
        self.assertEqual(sorted(t["uid"] for t in json.loads(body)["transactions"]), ["t1", "t2"])   # in de cache
        status, res = self.restore(self.backup())
        self.assertEqual(status, 200, res)
        self.assertEqual(res["migrated_from"], None)
        self.assertEqual(res["filename"], BACKUP_NAME)
        # de automatische kopie: de gegevens van daarvoor, met de rechten van de database
        self.assertEqual(os.path.basename(res["backup_path"]),
                         "finapp.backup-v%d-20261224-140533-voor-terugzetten.db" % LATEST)
        self.assertEqual(dump(res["backup_path"]), self.before)
        self.assertEqual(res["backup_size"], os.path.getsize(res["backup_path"]))
        self.assertEqual(os.stat(res["backup_path"]).st_mode & 0o777, 0o640)
        # de live database: de back-up, nieuwste versie, heel
        self.assertEqual(dump(self.db), dump(os.path.join(self.other, BACKUP_NAME)))
        self.assertEqual(rows(self.db, "PRAGMA integrity_check"), [("ok",)])
        # deze pagina toont de back-up; met hetzelfde wachtwoord
        status, _, body = self.get(self.port, "/api/data", headers=[("Authorization", self.auth)])
        self.assertEqual(status, 200)
        self.assertEqual(sorted(t["uid"] for t in json.loads(body)["transactions"]), ["b1", "b2", "b3"])
        self.assertFalse(self.store.restoring.is_set())
        self.wait_no_leftovers()

    def test_kopie_nooit_overschreven(self):
        names = ["finapp.backup-v%d-20261224-140533-voor-terugzetten%s.db" % (LATEST, x) for x in ("", "-2", "-3")]
        self.assertEqual(self.restore(self.backup())[0], 200)
        first = dump(os.path.join(self.dir.name, names[0]))
        self.assertEqual(self.restore(self.backup("DELETE FROM own_rules"))[0], 200)
        # zonder harde links: de naam reserveren en het bestand erover zetten
        with mock.patch.object(app.os, "link", side_effect=OSError(errno.EPERM, "Operation not permitted")):
            self.assertEqual(self.restore(self.backup())[0], 200)
        self.assertEqual(self.copies(), sorted(names))
        self.assertEqual(dump(os.path.join(self.dir.name, names[0])), first)
        self.assertEqual(rows(os.path.join(self.dir.name, names[2]), "SELECT count(*) FROM own_rules"), [(0,)])
        self.wait_no_leftovers()

    def test_automatische_kopie_mislukt(self):
        real = app.copy_db

        def full(src, dst, *a, **k):
            if ".tmp-backup-" in str(dst):
                raise app.CopyFout(app.COPY_NOT, OSError(errno.ENOSPC, "No space left on device"))
            return real(src, dst, *a, **k)

        real_open = os.open

        def no_reservation(path, *a, **k):          # alleen de definitieve naam, niet mkstemp
            if "-voor-terugzetten" in str(path):
                raise PermissionError(errno.EACCES, "Permission denied")
            return real_open(path, *a, **k)

        no_link = OSError(errno.EPERM, "Operation not permitted")
        cases = [("schijf vol", [mock.patch.object(app, "copy_db", full)], "de schijf is vol"),
                 ("geen link en geen reservering", [mock.patch.object(app.os, "link", side_effect=no_link),
                                                    mock.patch.object(app.os, "open", no_reservation)],
                  "geen schrijfrechten in de map van de database"),
                 ("fsync mislukt", [mock.patch.object(app.os, "fsync", side_effect=OSError(errno.EIO, "I/O error"))],
                  "een onverwachte fout")]
        for label, patches, cause in cases:
            with self.subTest(label):
                token = self.checked()
                with contextlib.ExitStack() as stack:
                    for p in patches:
                        stack.enter_context(p)
                    status, res = self.confirm(token)
                self.assertEqual((status, res), (500, {"error": app.R_COPY_FAILED % (cause, self.dir.name)}))
                self.assertUnchanged()

    def test_fsync_van_de_map_niet_ondersteund(self):
        real = os.fsync

        def no_folder(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError(errno.EINVAL, "Invalid argument")
            return real(fd)
        token = self.checked()
        with mock.patch.object(app.os, "fsync", side_effect=no_folder) as fsync:
            status, res = self.confirm(token)
        self.assertEqual(status, 200, res)
        self.assertGreaterEqual(fsync.call_count, 2)        # de kopie en de map

    def test_wachtende_schrijfactie_na_het_vervangen_geweigerd(self):
        real_copy, real_after, real_begin = app.copy_db, app.Restorer._after_check, self.store.begin_write

        def hold(during, waiting):
            # de terugzetting heeft Store.lock; een schrijver begint en wacht op het slot
            def copy(src, dst, *a, **k):
                if str(dst) == self.db and during == "vervangen":
                    hook()
                return real_copy(src, dst, *a, **k)

            def after(restorer):
                if during == "nacontrole":      # de generatie is dan al de nieuwe
                    hook()
                return real_after(restorer)

            def hook():
                started.set()
                self.assertTrue(waiting.wait(WAIT))
            return copy, after

        for during in ("vervangen", "nacontrole"):
            with self.subTest(during):
                token = self.checked()
                started, waiting, got = threading.Event(), threading.Event(), []
                copy, after = hold(during, waiting)

                def begin(token=None):
                    ok = real_begin(token)
                    waiting.set()
                    return ok

                def writer():
                    if started.wait(WAIT):
                        got.append(self.post("/api/delete_import", json.dumps({"id": 1}).encode()))

                with mock.patch.object(app, "copy_db", copy), mock.patch.object(app.Restorer, "_after_check", after), \
                        mock.patch.object(self.store, "begin_write", begin):
                    t = threading.Thread(target=writer, daemon=True)
                    t.start()
                    status, res = self.confirm(token)
                    t.join(WAIT)
                self.assertEqual(status, 200, res)
                self.assertEqual(got, [(409, {"error": app.R_RESTORED_MEANWHILE, "reason": "restored_meanwhile"})])
                self.assertEqual(dump(self.db), dump(os.path.join(self.other, BACKUP_NAME)))
        self.assertEqual(self.post("/api/delete_import", json.dumps({"id": 1}).encode())[0], 200)   # daarna gewoon

    def test_foutenlog_niet_op_tijd_vrij(self):
        token = self.checked()
        self.assertTrue(self.store.errors._db_lock.acquire(timeout=WAIT))
        try:
            with mock.patch.object(app, "RESTORE_WAIT_IDLE", 0):
                status, res = self.confirm(token)
        finally:
            self.store.errors._db_lock.release()
        self.assertEqual(status, 500)
        self.assertFailedBefore(res, "het foutenlog bleef bezet")
        self.assertFalse(self.store.restoring.is_set())

    def test_foutenlog_tijdens_het_terugzetten(self):
        token = self.checked()
        real, seen, lines = app.copy_db, [], []

        def during(src, dst, *a, **k):
            if str(dst) == self.db:
                seen.append(self.store.restoring.is_set())
                seen.append(self.get(self.port, "/api/errors")[0])
                self.store.errors.record("POST", "/api/import", ValueError("verzonnen"))
            return real(src, dst, *a, **k)

        with mock.patch.object(app, "copy_db", during), \
                mock.patch.object(app.ErrorLog, "_stderr", staticmethod(lines.append)):
            self.assertEqual(self.confirm(token)[0], 200)
        self.assertEqual(seen, [True, 503])
        self.assertIn("er wordt een back-up teruggezet", lines[-1])
        self.assertEqual(rows(self.db, "SELECT count(*) FROM error_log"), [(0,)])

    def test_uitkomsten_van_de_vervanging(self):
        real = app.copy_db
        late = lambda: 10 ** 9     # noqa: E731

        def on_live(action):
            def wrapped(src, dst, *a, **k):
                return action(src, dst, *a, **k) if str(dst) == self.db else real(src, dst, *a, **k)
            return wrapped

        def blocked(src, dst, deadline, clock, **k):
            hold = sqlite3.connect(self.db, isolation_level=None)
            hold.execute("BEGIN IMMEDIATE")
            try:
                return real(src, dst, 0, clock=late, busy_timeout=0)
            finally:
                hold.execute("ROLLBACK")
                hold.close()

        def uncertain(*a, **k):
            raise app.CopyFout(app.COPY_UNCERTAIN, sqlite3.OperationalError("verzonnen"))

        cases = [
            ("geblokkeerd", on_live(blocked), None, 500, None),
            ("deadline bij SQLITE_DONE", on_live(lambda s, d, *a, **k: real(s, d, 0, clock=late, step=-1)),
             None, 200, None),
            ("onzeker", on_live(uncertain), None, 500, "restore_uncertain"),
            ("nacontrole mislukt", real, sqlite3.OperationalError("verzonnen"), 500, "restore_replaced_check_failed"),
        ]
        self.print.side_effect = OSError(errno.EIO, "I/O error")     # een kapotte uitvoer verandert niets
        for label, copy, after, status, reason in cases:
            with self.subTest(label):
                for n in self.copies():
                    os.unlink(os.path.join(self.dir.name, n))
                self.before = dump(self.db)
                token = self.checked()
                with contextlib.ExitStack() as stack:
                    stack.enter_context(mock.patch.object(app, "copy_db", copy))
                    if after:
                        stack.enter_context(mock.patch.object(app.Restorer, "_after_check", side_effect=after))
                    got, res = self.confirm(token)
                self.assertEqual(got, status, res)
                if label == "geblokkeerd":
                    self.assertEqual(res, {"error": app.R_FAILED % "de database bleef te lang bezet"})
                    self.assertEqual(dump(self.db), self.before)
                elif reason:
                    text = app.R_UNCERTAIN if reason == "restore_uncertain" else app.R_REPLACED
                    self.assertEqual(res, {"reason": reason, "backup_path": res["backup_path"],
                                           "backup_size": os.path.getsize(res["backup_path"]),
                                           "error": text % ("de database is onleesbaar", res["backup_path"],
                                                            app._mb(res["backup_size"])) + app.R_AGAIN})
                self.assertEqual(dump(os.path.join(self.dir.name, self.copies()[0])), self.before)
                self.assertFalse(self.store.restoring.is_set())
                self.wait_no_leftovers()

    def test_wal_modus(self):
        page = rows(self.db, "PRAGMA page_size")[0][0]
        other = 4096 if page == 8192 else 8192
        # (live in WAL-modus, upload in WAL-modus, paginagrootte van de upload, een lezer op de live database)
        for live_wal, up_wal, size, reader in ((False, True, None, False), (True, False, other, False),
                                               (True, False, None, True)):
            with self.subTest(live_wal=live_wal, up_wal=up_wal, size=size, reader=reader):
                c = sqlite3.connect(self.db)
                c.execute("PRAGMA journal_mode=%s" % ("WAL" if live_wal else "DELETE"))
                c.close()
                token = self.checked(wal=up_wal, page_size=size)
                hold = sqlite3.connect(self.db, isolation_level=None)
                try:
                    if reader:              # houdt het checkpoint tegen, niet het terugzetten
                        hold.execute("BEGIN")
                        hold.execute("SELECT count(*) FROM transactions").fetchone()
                    status, res = self.confirm(token)
                    self.assertEqual(status, 200, res)
                finally:
                    if hold.in_transaction:
                        hold.execute("ROLLBACK")
                    hold.close()
                self.assertEqual(rows(self.db, "PRAGMA journal_mode"), [("wal" if live_wal else "delete",)])
                self.assertEqual(rows(self.db, "SELECT count(*) FROM transactions"), [(3,)])
                if live_wal and not reader:             # wal_checkpoint(TRUNCATE), of al weg
                    self.assertEqual(os.path.getsize(self.db + "-wal") if os.path.exists(self.db + "-wal") else 0, 0)

    def test_verouderd(self):
        def categorize():
            body = json.dumps({"uid": "t1", "category": "Boodschappen"}).encode()
            self.assertEqual(self.post("/api/categorize", body)[0], 200)

        def setting():
            self.assertEqual(self.post("/api/settings", json.dumps({"own_names": ["Demo"]}).encode())[0], 200)

        for label, before, after in (("categorie", None, categorize), ("instelling", None, setting),
                                     ("begon vóór de samenvatting", self.store.begin_write, self.store.end_write)):
            with self.subTest(label):
                if before:
                    before()
                status, res = self.check(self.backup())
                self.assertEqual(status, 200, res)
                after()
                status, stale = self.confirm(res["token"])
                self.assertEqual(status, 409, stale)
                self.assertEqual((stale["reason"], stale["error"], stale["token"]),
                                 ("restore_changed", app.R_CHANGED, res["token"]))
                self.assertEqual(stale["live"]["transactions"], res["live"]["transactions"])  # gelijke aantallen
                self.assertEqual(self.copies(), [])
                self.assertEqual(self.confirm(res["token"])[0], 200)
                os.unlink(os.path.join(self.dir.name, self.copies()[0]))

    def test_tokens(self):
        a = self.checked()
        for token in ("onbekend", "é" * 22, None, 12):
            self.assertEqual(self.confirm(token), (400, {"error": app.R_EXPIRED}))
        self.assertEqual(self.confirm("onbekend", "cancel"), (200, {"ok": True}))
        self.assertEqual(len(self.leftovers()), 1, "een onbekend token verwijdert niets")
        b = self.checked()                                    # vervangt a en haar bestand
        self.assertEqual(len(self.leftovers()), 1)
        self.store.restore._drop(a)                           # de timer van a
        self.assertEqual(self.confirm(a, "cancel"), (200, {"ok": True}))
        self.assertEqual(self.confirm(a), (400, {"error": app.R_EXPIRED}))
        self.assertEqual(len(self.leftovers()), 1)
        start = time.monotonic()
        self.store.clock = lambda: start + app.RESTORE_TOKEN_TTL + 1
        self.assertEqual(self.confirm(b), (400, {"error": app.R_EXPIRED}))
        self.assertUnchanged()

    def test_half_verstuurd_verzoek_houdt_niets_tegen(self):
        """Een POST waarvan de body niet compleet aankomt, telt niet mee: bevestigen lukt meteen."""
        s = socket.create_connection(("127.0.0.1", self.port), timeout=WAIT)
        self.addCleanup(s.close)
        s.sendall(self.head("/api/labels", "Content-Length: 100", "X-FinApp-Generation: " + self.store.gen_token)
                  + b'{"action": "add",')
        time.sleep(0.2)                         # de server leest de body
        status, res = self.restore(self.backup())
        self.assertEqual(status, 200, res)
        self.assertEqual(dump(self.db), dump(os.path.join(self.other, BACKUP_NAME)))

    def test_toegang(self):
        """Zonder X-FinApp, zonder of met een verkeerd wachtwoord of met een ongeldige Host: niets verandert."""
        srv, self.port = self.server(auth=("finapp", "geheim-wachtwoord"))
        self.auth = "Basic " + base64.b64encode(b"finapp:geheim-wachtwoord").decode()
        token = self.checked()
        with open(os.path.join(self.other, BACKUP_NAME), "rb") as f:
            upload = f.read()
        pending, files, before = self.store.restore._pending, sorted(os.listdir(self.dir.name)), dump(self.db)
        wrong = "Basic " + base64.b64encode(b"finapp:verkeerd").decode()
        for label, headers, status in (("zonder X-FinApp", {"X-FinApp": None}, 403),
                                       ("zonder wachtwoord", {"Authorization": None}, 401),
                                       ("verkeerd wachtwoord", {"Authorization": wrong}, 401),
                                       ("ongeldige Host", {"Host": "voorbeeld.invalid"}, 403)):
            for path, body, extra in (("/api/restore", json.dumps({"action": "confirm", "token": token}).encode(), {}),
                                      ("/api/restore/check", upload, {"X-Filename": BACKUP_NAME})):
                with self.subTest(label, path=path):
                    self.assertEqual(self.post(path, body, dict(extra, **headers))[0], status)
                    self.assertIs(self.store.restore._pending, pending)
                    self.assertEqual(sorted(os.listdir(self.dir.name)), files)
                    self.assertEqual(dump(self.db), before)
        self.assertEqual(self.confirm(token)[0], 200)          # de controle stond nog klaar

    def test_hint_tot_en_met_200_mib(self):
        for size, hint in ((209715199, True), (209715200, True), (209715201, False)):
            with self.subTest(size=size):
                token = self.checked()
                fail = app.CopyFout(app.COPY_UNCERTAIN, OSError(errno.EIO, "I/O error"))
                with mock.patch.object(app.Restorer, "_auto_copy", return_value=("/kopie.db", size)), \
                        mock.patch.object(app, "copy_db", side_effect=fail):
                    status, res = self.confirm(token)
                self.assertEqual((status, res["reason"]), (500, "restore_uncertain"))
                self.assertEqual(res["error"].endswith(app.R_AGAIN), hint)

    def test_generatietoken(self):
        """Een POST van een pagina van vóór de terugzetting wordt niet uitgevoerd."""
        def token():
            return json.loads(self.get(self.port, "/api/data")[2])["generation"]

        def label(name, t):
            return self.post("/api/labels", json.dumps({"action": "add", "name": name}).encode(),
                             {"X-FinApp-Generation": t})

        old = token()
        self.assertEqual(label("Voor", old)[0], 200)
        status, res = self.restore(self.backup())
        self.assertEqual(status, 200, res)
        new = token()
        self.assertNotEqual(new, old)
        self.assertNotEqual(app.Store(self.db).gen_token, new, "na een herstart ook een ander token")
        with contextlib.closing(sqlite3.connect(self.db)) as c, c:
            c.execute("INSERT INTO error_log (at, code, method, route, error_type, message, traceback, version)"
                      " VALUES ('2026-12-24T13:05:09Z', 'K7Q2MX', 'POST', '/api/exclude', 'RuntimeError', '', '', '')")
        restored = dump(self.db)
        refused = (409, {"error": app.R_RESTORED_MEANWHILE, "reason": "restored_meanwhile"})
        with open(os.path.join(self.other, BACKUP_NAME), "rb") as f:
            upload = f.read()
        # zonder kop: precies wat een pagina van vóór deze versie stuurt (alleen X-FinApp: 1)
        for name, t in (("oud", old), ("leeg", ""), ("onzin", "é"), ("zonder kop", None)):
            with self.subTest(name):
                self.assertEqual(label("Oud", t), refused)
                self.assertEqual(self.post(app.ERRORS_ROUTE, b'{"action": "clear"}', {"X-FinApp-Generation": t}), refused)
                self.assertEqual(self.post("/api/restore/check", upload,
                                           {"X-Filename": BACKUP_NAME, "X-FinApp-Generation": t}), refused)
                self.assertEqual(dump(self.db), restored)
                self.assertEqual(self.leftovers(), [])
        self.assertEqual(label("juist", new)[0], 200)
        self.assertEqual(self.post(app.ERRORS_ROUTE, b'{"action": "clear"}', {"X-FinApp-Generation": new}),
                         (200, {"ok": True}))
        self.assertEqual(rows(self.db, "SELECT count(*) FROM error_log"), [(0,)])
        self.assertEqual(token(), new)
        # ook in het foutenlog, voor een pagina waarvan /api/data mislukte
        self.assertEqual(json.loads(self.get(self.port, app.ERRORS_ROUTE)[2])["generation"], new)

    def test_ruimte_bij_bevestigen(self):
        mb = 1000 * 1000
        # een back-up tien keer zo groot: kopie (live), groei (vers - live) en journaal (vers)
        self.assertEqual(app.confirm_space(1 * mb, 10 * mb), app.need_space(20 * mb))
        self.assertEqual(app.confirm_space(10 * mb, 1 * mb), app.need_space(11 * mb))
        fill = "INSERT INTO settings VALUES %s" % ",".join("('vulling%d', '\"%s\"')" % (i, "x" * 4000)
                                                           for i in range(300))
        token = self.checked(fill)
        new = os.path.join(self.dir.name, self.leftovers()[0])
        self.assertGreater(os.path.getsize(new), 5 * app._size(self.db))
        need = app.confirm_space(app._size(self.db), os.path.getsize(new))
        with mock.patch.object(app.shutil, "disk_usage", return_value=mock.Mock(free=need - 1)):
            status, res = self.confirm(token)
        self.assertEqual((status, res["error"]), (507, app.R_SPACE % (app._mb(need), app._mb(need - 1))))
        self.assertUnchanged()


if __name__ == "__main__":
    unittest.main()
