"""Pseudonimiseert een bankexport (CAMT.053 of American Express-CSV) (#63).

Maakt een kopie met dezelfde structuur, zonder namen, IBAN's, omschrijvingen
en kenmerken, en met verschoven bedragen en datums, om de import met een
andere bank te laten testen. Gepseudonimiseerd is niet geanonimiseerd: kijk
het resultaat altijd zelf na voordat je het deelt. Werking, garanties en
grenzen staan in CONTRIBUTING.md onder "Een echte export pseudonimiseren".

Gebruik:
    python3 tools/anonimiseer.py export.xml [amex.csv ...] [--uit MAP] [--sleutelbestand PAD]
"""
import argparse
import codecs
import csv
import errno
import hashlib
import hmac
import importlib.util
import io
import os
import re
import secrets
import stat
import sys
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))

import parsers  # noqa: E402

_spec = importlib.util.spec_from_file_location("privacy_check", os.path.join(ROOT, "tools", "privacy_check.py"))
privacy_check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(privacy_check)


class Weigering(Exception):
    """Een fout met een melding zonder inhoud uit de invoer."""


class DatumFout(Exception):
    """De verschoven datums worden anders gelezen; probeer een andere verschuiving."""


# ------------------------------------------------------------------ vaste waarden

WEKEN_MIN, WEKEN_MAX = 26, 156
SEQ_MIN, SEQ_MAX = 1000, 999999

CONSONANTS = "bcdfghjklmnpqrstvwxz"   # zonder y: dan zijn medeklinkers en klinkers eenduidig
VOWELS = "aeiou"
ACCENTED = "éèëêïîöôüûáàâäç"          # alle in cp1252, met een hoofdletter in cp1252

# Labels in gestructureerde omschrijvingen (/TRTP/.../IBAN/...): alleen tussen
# twee schuine strepen blijven ze staan.
SLASH_LABELS = ("TRTP", "IBAN", "BIC", "NAME", "REMI", "EREF", "MARF", "CSID", "ORDP", "BENM",
                "RTRN", "ADDR", "ULTC", "ULTD", "PURP", "ISDT", "CDTRREF", "CDTRREFTP", "CD", "ISSR",
                "SCOR", "USTD", "STRD")

# Toegestane codes per XML-pad (achteraan het pad, van ouder naar blad).
# Alleen een waarde uit de lijst blijft staan; al het andere wordt vervangen.
BAL_TYPES = {"OPBD", "CLBD", "PRCD", "ITBD", "CLAV", "FWAV", "ITAV", "OPAV", "INFO", "XPCD"}
DOMAINS = {"PMNT", "CAMT", "ACMT", "XTND", "LDAS", "FORX", "SECU", "TRAD", "DERV", "CMDT"}
FAMILIES = {"RCDT", "ICDT", "RDDT", "IDDT", "CCRD", "MCRD", "MCOP", "LBOX", "CNTR", "DRFT", "CHCK",
            "RRCT", "IRCT", "ICHQ", "RCHQ", "OTHR", "NTAV", "MDOP", "ACCB", "CAPL", "FTDP", "NDFX",
            "CSHI", "CWDL", "OPCL"}
SUBFAMILIES = {"ESCT", "STDO", "BOOK", "ESDD", "BBDD", "PMDD", "UPDD", "POSD", "POSC", "CWDL", "XBCT",
               "DMCT", "SALA", "RRTN", "OTHR", "CHRG", "INTR", "FEES", "NTAV", "DPST", "AUTT", "ATXN",
               "SDVA", "PRCT", "RPCR", "RCDD", "SMRR", "CDPT", "TAXE", "ADJT", "COMM", "VCOM", "CASH",
               "ACCC", "ACCO", "ACCT", "CHKD", "OODD", "SMCD", "XBDD"}
CURRENCIES = {"EUR", "USD", "GBP", "CHF", "SEK", "NOK", "DKK", "PLN", "CZK", "HUF", "JPY", "CAD", "AUD",
              "NZD", "TRY", "RON", "BGN", "ISK", "HKD", "SGD", "CNY", "ZAR", "MXN", "BRL", "INR", "THB"}
PURPOSES = {"SALA", "PENS", "BENE", "TAXS", "SUPP", "OTHR", "CBFF", "GDDS", "SCVE", "INTC", "CASH",
            "RINP", "IDCP", "CHAR", "TAXR", "GOVT", "LOAN", "INSU", "RENT", "ELEC", "GASB", "WTER"}
RETURN_REASONS = {"AC01", "AC04", "AC06", "AC13", "AG01", "AG02", "AM04", "AM05", "BE05", "CNOR", "DNOR",
                  "FF01", "MD01", "MD02", "MD06", "MD07", "MS02", "MS03", "RC01", "RR01", "RR02", "RR03",
                  "RR04", "SL01", "FOCR", "DUPL", "TECH", "FRAD", "CUST", "AM09"}
ACCOUNT_TYPES = {"CACC", "SVGS", "CARD", "LOAN", "CASH", "TRAN", "OTHR", "MOMA", "ONDP"}

CODE_PATHS = (
    (("CdtDbtInd",), {"CRDT", "DBIT"}),
    (("Ntry", "Sts"), {"BOOK", "PDNG", "INFO", "FUTR"}),
    (("Sts", "Cd"), {"BOOK", "PDNG", "INFO", "FUTR"}),
    (("Ntry", "RvslInd"), {"true", "false", "1", "0"}),
    (("MsgPgntn", "LastPgInd"), {"true", "false", "1", "0"}),
    (("Bal", "Tp", "CdOrPrtry", "Cd"), BAL_TYPES),
    (("BkTxCd", "Domn", "Cd"), DOMAINS),
    (("Domn", "Fmly", "Cd"), FAMILIES),
    (("Domn", "Fmly", "SubFmlyCd"), SUBFAMILIES),
    (("BkTxCd", "Prtry", "Cd"), set(parsers._VL_CODES)),
    (("Purp", "Cd"), PURPOSES),
    (("CtgyPurp", "Cd"), PURPOSES),
    (("Rsn", "Cd"), RETURN_REASONS),
    (("Acct", "Ccy"), CURRENCIES),
    (("Acct", "Tp", "Cd"), ACCOUNT_TYPES),
)
# Alle bewaarde codes samen: een vervanging mag er nooit een van worden.
KEPT_CODES = set().union(*(v for _, v in CODE_PATHS))

# Elementen met kinderen die we kennen. Een onbekend element valt helemaal
# weg, ook binnen de camt-namespace: ook een elementnaam kan iets verraden.
# TxsSummry staat er bewust niet in: de parser leest het niet.
CONTAINERS = {
    "Document", "BkToCstmrStmt", "GrpHdr", "MsgRcpt", "MsgPgntn", "Stmt", "FrToDt", "Acct", "Id", "Tp",
    "CdOrPrtry", "Ownr", "Svcr", "FinInstnId", "Othr", "SchmeNm", "PstlAdr", "Bal", "Dt", "CdtLine",
    "Ntry", "BookgDt", "ValDt", "BkTxCd", "Domn", "Fmly", "Prtry", "NtryDtls", "Btch", "TxDtls", "Refs",
    "AmtDtls", "InstdAmt", "TxAmt", "CntrValAmt", "AnncdPstngAmt", "PrtryAmt", "RltdPties", "InitgPty",
    "Dbtr", "DbtrAcct", "UltmtDbtr", "Cdtr", "CdtrAcct", "UltmtCdtr", "TradgPty", "RltdAgts", "DbtrAgt",
    "CdtrAgt", "IntrmyAgt1", "OrgId", "PrvtId", "Purp", "CtgyPurp", "RmtInf", "Strd", "CdtrRefInf",
    "RfrdDocInf", "RtrInf", "Rsn", "Orgtr", "Sts", "Amt", "Pty", "Agt",
}
# Bladen met vrije tekst, namen, kenmerken en identificaties: woord voor woord vervangen.
TEXT_LEAVES = {
    "Nm", "Ustrd", "AddtlNtryInf", "AddtlTxInf", "AddtlStmtInf", "AddtlInf", "StrtNm", "BldgNb", "PstCd",
    "TwnNm", "CtrySubDvsn", "Ctry", "AdrLine", "Dept", "SubDept", "EndToEndId", "AcctSvcrRef", "InstrId",
    "TxId", "PmtInfId", "MsgId", "NtryRef", "MndtId", "ChqNb", "ClrSysRef", "Ref", "Nb", "Id", "BIC",
    "BICFI", "BICOrBEI", "AnyBIC", "BEI", "LEI", "Issr", "Prtry", "MmbId", "Cd", "SubFmlyCd", "Sts",
    "RvslInd", "CdtDbtInd", "Ccy", "LastPgInd",
}
DATE_LEAVES = {"Dt", "DtTm", "CreDtTm", "FrDtTm", "ToDtTm"}
SEQ_LEAVES = {"ElctrncSeqNb", "LglSeqNb", "PgNb"}
CAMT_NS_RE = re.compile(r"urn:iso:std:iso:20022:tech:xsd:camt\.053\.001\.[0-9]{2}")

# Amex-kolommen. Een kolom die hier niet staat, valt helemaal weg.
AMEX_TEXT = {"Omschrijving", "Kaartlid", "Rekening #", "Aanvullende informatie",
             "Vermeld op uw rekeningoverzicht als", "Adres", "Plaats", "Postcode", "Referentie"}
AMEX_COLUMNS = AMEX_TEXT | {"Datum", "Bedrag", "Land"}
HOME_COUNTRY = "NETHERLANDS"

# Woorden die op hun plek blijven staan. Een vervanging wordt er nooit een
# van, zodat er niet per ongeluk een markering ontstaat; de lekcontrole slaat
# ze over. Een vervangen code wordt ook nooit een bewaarde code.
MARKER_WORDS = {"BEA", "GEA", "NR", "DD", "FOREIGN", "SPEND", "AMOUNT", "COMMISSION", HOME_COUNTRY} | set(SLASH_LABELS)
RESERVED = {c.upper() for c in KEPT_CODES} | MARKER_WORDS
RESERVED_TEXT = {c for c in RESERVED if not c.isdigit()}

_ISO_RE = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")
_BEA_TIME_RE = re.compile(r"(?<!\d)(\d{2})\.(\d{2})\.(\d{2})/(\d{2})([.:])(\d{2})(?!\d)")
_DD_RE = re.compile(r"DD:(\s*)(\d{4}-\d{2}-\d{2})")
_MARKER_RE = re.compile(r"[BG]EA Nr")
_SLASH_RE = re.compile(r"(?<=/)(%s)(?=/)" % "|".join(sorted(SLASH_LABELS, key=len, reverse=True)))
_FOREIGN_RE = re.compile(r"(Foreign Spend Amount:)\s*[\d.,]+\s+[A-Za-z ]+?\s+(Commission)")
_IBAN_START_RE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{2})(\d{2})")
_IBAN_SEPS = " .-/"


def _local(tag):
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _ns(tag):
    m = re.match(r"\{(.*)\}", tag) if isinstance(tag, str) else None
    return m.group(1) if m else ""


def _words(s):
    """Woorden (letters en cijfers) in s."""
    return re.findall(r"[^\W_]+", s or "")


# ------------------------------------------------------------------ vervangingen

class Pseudo:
    """Alle vaste vervangingen van één run, afgeleid uit de sleutel."""

    def __init__(self, key, weeks=None):
        self.key = key
        self.weeks = weeks if weeks is not None else WEKEN_MIN + self._int("weken", "", WEKEN_MAX - WEKEN_MIN + 1)
        self.factor = 80000 + self._int("factor", "", 45001)     # 0,80000 tot 1,25000
        self.seq_offset = SEQ_MIN + self._int("volgnummer", "", SEQ_MAX - SEQ_MIN)
        self.words = {}          # (domein, hoofdletters van het origineel) -> basis (kleine letters)
        self.used = set()        # (domein, basis) die al in gebruik is
        self.forbidden = set()   # oorspronkelijke woorden vanaf 3 tekens en cijferreeksen vanaf 6
        self.ibans = {}
        self.used_ibans = set()
        self.amounts = {}
        self.perms = {}          # (soort, lengte) -> vaste permutatie zonder vaste punten

    # -- bouwstenen

    def _stream(self, domain, value, n):
        """Een eindeloze reeks bytes uit de HMAC van (domein, waarde, poging)."""
        block = 0
        while True:
            msg = "\x1f".join((domain, value, str(n), str(block))).encode("utf-8")
            for b in hmac.new(self.key, msg, hashlib.sha256).digest():
                yield b
            block += 1

    def _int(self, domain, value, modulo):
        h = hmac.new(self.key, ("%s\x1f%s" % (domain, value)).encode("utf-8"), hashlib.sha256).digest()
        return int.from_bytes(h[:8], "big") % modulo

    # -- woorden

    def _base(self, upper, n):
        """Een nepwoord van dezelfde lengte, in kleine letters. Korte woorden
        uit het hele alfabet, langere afwisselend medeklinker en klinker."""
        out = []
        s = self._stream("woord", upper, n)
        for i, c in enumerate(upper):
            b = next(s)
            if c.isalpha() and c.isascii():
                if len(upper) <= 3:
                    pool = "abcdefghijklmnopqrstuvwxyz"
                else:
                    pool = CONSONANTS if i % 2 == 0 else VOWELS
                out.append(pool[b % len(pool)])
            elif c.isalpha():
                out.append(ACCENTED[b % len(ACCENTED)])
            else:   # cijfers, en andere woordtekens zoals ²
                out.append(str(b % 10))
        return "".join(out)

    def word(self, w, domain="woord"):
        """Vast nepwoord voor w, met dezelfde hoofd- en kleine letters. Nooit
        gelijk aan het origineel of aan een bewaard woord, injectief, en vanaf
        3 tekens nooit een ander oorspronkelijk woord. Losse letters en
        getallen tot 3 cijfers gaan door een vaste permutatie: zo raakt die
        kleine ruimte nooit op."""
        if not w:
            return w
        upper = w.upper()
        if len(upper) != len(w):    # zoals ß -> SS: dan op het woord zelf
            upper = w
        if domain == "woord" and upper.isascii() and (upper.isdigit() and len(upper) <= 3
                                                       or upper.isalpha() and len(upper) == 1):
            new = self._perm(upper)
            return new.lower() if w.islower() else new
        base = self.words.get((domain, upper))
        if base is None:
            exclude = RESERVED if domain == "code" else RESERVED_TEXT
            for n in range(400):
                cand = self._base(upper, n)
                cf = cand.casefold()
                if not (cf == upper.casefold() or cand.upper() in exclude or (domain, cf) in self.used
                        or (len(cand) >= 3 and cf in self.forbidden)
                        or any(r in self.forbidden for r in re.findall(r"[0-9]{6,}", cand))
                        or (len(cand) >= 15 and privacy_check.find_ibans(cand.upper()))):
                    base = cand
                    break
            else:
                raise Weigering("er zijn te weinig nepwoorden voor alle korte woorden; deel een kleinere selectie")
            self.words[(domain, upper)] = base
            self.used.add((domain, base.casefold()))
        return "".join(b.upper() if c.isupper() else b for c, b in zip(w, base))

    def _perm(self, v):
        """v door de vaste permutatie van alle waarden van dezelfde soort en
        lengte: gesorteerd op HMAC, daarna elk vast punt geruild met het
        volgende. Een verschuiving zou de afstanden tussen getallen bewaren."""
        kind = ("cijfers" if v.isdigit() else "letter", len(v))
        if kind not in self.perms:
            vals = (["%0*d" % (len(v), n) for n in range(10 ** len(v))] if v.isdigit()
                    else [chr(65 + n) for n in range(26)])
            order = sorted(vals, key=lambda x: hmac.new(self.key, ("perm\x1f%s\x1f%d\x1f%s" % (kind + (x,))).encode(),
                                                        hashlib.sha256).digest())
            for i in range(len(vals)):
                if order[i] == vals[i]:
                    j = (i + 1) % len(vals)
                    order[i], order[j] = order[j], order[i]
            self.perms[kind] = dict(zip(vals, order))
        return self.perms[kind][v]

    # -- datums

    def shift(self, d):
        return d - timedelta(weeks=self.weeks)

    def shift_iso(self, s):
        """'JJJJ-MM-DD' verschoven, of None als het geen geldige datum is."""
        d = parsers.strict_date(s)
        return self.shift(d).isoformat() if d else None

    # -- bedragen

    def cents(self, a):
        """Vast nieuw bedrag in centen voor een absoluut bedrag a (int >= 0)."""
        if a == 0:
            return 0
        if a not in self.amounts:
            noise = self._int("bedrag", str(a), 6001) - 3000          # -3% tot +3%
            new = max(1, (a * self.factor * (100000 + noise) + 5 * 10 ** 9) // 10 ** 10)
            self.amounts[a] = new + 1 if new == a else new
        return self.amounts[a]

    def signed(self, x):
        return -self.cents(-x) if x < 0 else self.cents(x)

    # -- IBAN's

    def iban(self, compact):
        """Vast nep-IBAN zonder scheidingstekens; landcode blijft, controlegetal 00."""
        key = compact.upper()
        if key not in self.ibans:
            n = 0
            while True:
                s = self._stream("iban", key, n)
                n += 1
                body = [str(next(s) % 10) if c.isdigit() else "ABCDEFGHIJKLMNOPQRSTUVWXYZ"[next(s) % 26]
                        for c in key[4:]]
                fake = key[:2] + "00" + "".join(body)
                if not (fake == key or fake in self.used_ibans or privacy_check.valid_iban(fake)):
                    break
            self.ibans[key] = fake
            self.used_ibans.add(fake)
        fake = self.ibans[key]
        return "".join(f.lower() if c.islower() else f for c, f in zip(compact, fake))

    # -- tekst

    def text(self, s, amex=False):
        """Vrije tekst: woorden vervangen, markeringen op hun plek bewaard."""
        if not s:
            return s
        spans = []      # (begin, einde, vervanging)

        def free(b, e):
            return all(e <= sb or b >= se for sb, se, _ in spans)

        for b, e, compact, seps in find_iban_spans(s):
            out = list(self.iban(compact))
            for pos, ch in sorted(seps):
                out.insert(pos, ch)
            spans.append((b, e, "".join(out)))
        for m in _DD_RE.finditer(s):
            if not free(m.start(), m.end()):
                continue
            new = self.shift_iso(m.group(2))
            if new is None:     # een onmogelijke datum blijft onmogelijk
                y, _, d = m.group(2).split("-")
                new = "%s-00-%s" % (self.word(y), self.word(d))
            spans.append((m.start(), m.end(), "DD:" + m.group(1) + new))
        for m in _ISO_RE.finditer(s):
            new = self.shift_iso(m.group(0))
            if new and free(m.start(), m.end()):
                spans.append((m.start(), m.end(), new))
        for m in _BEA_TIME_RE.finditer(s):
            try:
                nd = self.shift(datetime(2000 + int(m.group(3)), int(m.group(2)), int(m.group(1))))
            except ValueError:
                continue
            if free(m.start(), m.end()):
                t = self._int("tijd", m.group(0), 24 * 60)
                spans.append((m.start(), m.end(), "%s/%02d%s%02d" % (nd.strftime("%d.%m.%y"), t // 60,
                                                                     m.group(5), t % 60)))
        for rx in (_MARKER_RE, _SLASH_RE):
            for m in rx.finditer(s):
                if free(m.start(), m.end()):
                    spans.append((m.start(), m.end(), m.group(0)))
        if amex:
            for m in _FOREIGN_RE.finditer(s):
                for g in (1, 2):
                    if free(m.start(g), m.end(g)):
                        spans.append((m.start(g), m.end(g), m.group(g)))
        out = []
        pos = 0
        for b, e, rep in sorted(spans):
            out.append(self._plain(s[pos:b]) + rep)
            pos = e
        out.append(self._plain(s[pos:]))
        return "".join(out)

    def _plain(self, s, domain="woord"):
        return re.sub(r"[^\W_]+", lambda m: self.word(m.group(0), domain), s)

    def code(self, value, allowed):
        """Een code: blijft als ze toegestaan is, anders vervangen door iets
        dat nooit een bewaarde code is."""
        v = value.strip()
        return v if v in allowed else self._plain(v, "code")


def find_iban_spans(s):
    """IBAN's in s: (begin, einde, zonder scheidingstekens, [(plek, teken)]).

    Aaneen of met losse scheidingstekens; met scheidingstekens alleen als het
    controlegetal klopt of als het groepjes van vier met spaties zijn."""
    found = []
    end = 0
    for m in _IBAN_START_RE.finditer(s):
        if m.start() < end:
            continue
        length = privacy_check.IBAN_LENGTHS.get(m.group(1).upper())
        if not length:
            continue
        chars, seps = [], []
        i = m.start()
        while i < len(s) and len(chars) < length:
            c = s[i]
            if c.isascii() and c.isalnum():
                chars.append(c)
            elif c in _IBAN_SEPS and chars and i + 1 < len(s) and s[i + 1].isascii() and s[i + 1].isalnum():
                seps.append((len(chars) + len(seps), c))
            else:
                break
            i += 1
        if len(chars) != length or (i < len(s) and s[i].isascii() and s[i].isalnum()):
            continue
        compact = "".join(chars)
        if seps:
            grouped = all(ch == " " and (pos - k) % 4 == 0 for k, (pos, ch) in enumerate(seps))
            if not (privacy_check.valid_iban(compact) or grouped):
                continue
        found.append((m.start(), i, compact, seps))
        end = i
    return found


# ------------------------------------------------------------------ CAMT.053

def _fmt_xml(cents, minus):
    return "%s%d.%02d" % ("-" if minus else "", cents // 100, cents % 100)


def _read_amount(text):
    """Bedrag zoals de parser het leest: (centen met teken, had een min)."""
    s = (text or "").strip()
    return parsers._xml_amount(s), s.startswith("-")


class Camt:
    """Eén CAMT.053-bestand: origineel, nieuwe bedragen en tellingen."""

    def __init__(self, data):
        try:
            self.root = ET.fromstring(data)
        except (ET.ParseError, LookupError, ValueError):
            raise Weigering("is geen leesbaar XML-bestand")
        self.ns = _ns(self.root.tag)
        if not CAMT_NS_RE.fullmatch(self.ns):
            raise Weigering("is geen CAMT.053-afschrift met een bekende namespace")
        self.assigned = {}      # element -> nieuwe tekst
        self.stats = {"afschriften": 0, "boekingen": 0, "weggelaten": 0, "attributen": 0, "leeggemaakt": 0}

    def q(self, path):
        return "/".join("{%s}%s" % (self.ns, p) for p in path.split("/"))

    def find(self, el, path):
        return el.find(self.q(path)) if el is not None else None

    def text(self, el, path):
        x = self.find(el, path)
        return (x.text or "").strip() if x is not None and x.text else ""

    def statements(self):
        return self.root.iter("{%s}Stmt" % self.ns)

    def entries(self, stmt):
        return stmt.findall(self.q("Ntry"))

    def account(self, stmt):
        return self.text(stmt, "Acct/Id/IBAN") or self.text(stmt, "Acct/Id/Othr/Id")


def _entry_cents(c, ntry):
    """Bedrag van een boeking met teken, zoals parse_camt053 het leest."""
    v, _ = _read_amount(c.text(ntry, "Amt"))
    return -v if c.text(ntry, "CdtDbtInd") == "DBIT" else v


def _entry_parts(c, ntry, pseudo):
    """(oorspronkelijk, nieuw) bedrag met teken van een boeking. Zet de nieuwe
    teksten in c.assigned. Volgt parse_camt053 voor verzamelboekingen: die
    blijft splitsbaar als ze dat was, en anders niet."""
    amt_el = c.find(ntry, "Amt")
    orig, minus = _read_amount(amt_el.text if amt_el is not None else "")
    sign = c.text(ntry, "CdtDbtInd")
    o_cents = _entry_cents(c, ntry)
    mult = (-1 if minus else 1) * (-1 if sign == "DBIT" else 1)
    dets = ntry.findall(c.q("NtryDtls/TxDtls"))

    def part(det, value):
        """Het deel zoals part_cents in de parser het telt, of None."""
        el = c.find(det, "AmtDtls/TxAmt/Amt")
        el = el if el is not None else c.find(det, "Amt")
        if el is None or (el.get("Ccy") or "EUR").upper() != "EUR" or value is None:
            return None
        own = c.text(det, "CdtDbtInd")
        v = -value if own and own != sign else value
        return -v if o_cents < 0 else v

    new_abs = pseudo.cents(abs(orig))
    if len(dets) > 1:
        els, vals = [], []
        for d in dets:
            el = c.find(d, "AmtDtls/TxAmt/Amt")
            el = el if el is not None else c.find(d, "Amt")
            try:
                vals.append(_read_amount(el.text)[0] if el is not None else None)
            except ValueError:
                vals.append(None)
            els.append(el)
        olds = [part(d, v) for d, v in zip(dets, vals)]
        news = [part(d, None if v is None else pseudo.signed(v)) for d, v in zip(dets, vals)]
        if None not in olds and sum(olds) == o_cents:
            if orig and sum(news) * mult == abs(orig):
                # het totaal mag niet toevallig het origineel zijn: één deel een cent erbij
                j = next(i for i, x in enumerate(news) if x * mult > 0)
                v = pseudo.signed(vals[j])
                c.assigned[els[j]] = _fmt_xml(abs(v) + 1, v < 0)
                news[j] += 1 if news[j] > 0 else -1
            if sum(news) * mult > 0:
                new_abs = sum(news) * mult
            # anders valt de verzameling niet te splitsen; de controle na afloop meldt dat
        else:
            # ongesplitst houden: het nieuwe totaal mag niet toevallig de som zijn
            while (orig and new_abs == abs(orig)) or (None not in news and sum(news) == new_abs * mult):
                new_abs += 1
    if amt_el is not None:
        c.assigned[amt_el] = _fmt_xml(new_abs, minus)
    return o_cents, new_abs * mult


def _booked(c, ntry):
    return (c.text(ntry, "Sts/Cd") or c.text(ntry, "Sts")) in ("", "BOOK")


def _balances(c, stmt):
    """[(element Bal, soort, centen met teken, datum)] van een afschrift."""
    out = []
    for bal in stmt.findall(c.q("Bal")):
        amt = c.find(bal, "Amt")
        try:
            cents, _ = _read_amount(amt.text if amt is not None else "")
        except ValueError:
            continue
        if amt is None or (amt.get("Ccy") or "EUR").upper() != "EUR":
            continue
        if c.text(bal, "CdtDbtInd") == "DBIT":
            cents = -cents
        out.append((bal, c.text(bal, "Tp/CdOrPrtry/Cd"), cents, c.text(bal, "Dt/Dt") or c.text(bal, "Dt/DtTm")[:10]))
    return out


def _chain(stmts, pseudo, k):
    """Nieuwe saldi van één rekening, met k cent extra op elk beginpunt van de keten."""
    new, prev = {}, None
    for c, stmt, entries, bals in stmts:
        booked_o = sum(o for ntry, o, _ in entries if _booked(c, ntry))
        booked_n = sum(n for ntry, _, n in entries if _booked(c, ntry))
        opening = next((b for b in bals if b[1] == "OPBD"), None) or next((b for b in bals if b[1] == "PRCD"), None)
        closing = next((b for b in bals if b[1] == "CLBD"), None)
        if opening is not None:
            new_open = prev[1] + pseudo.signed(opening[2] - prev[0]) if prev else pseudo.signed(opening[2]) + k
        if closing is not None:
            if opening is not None:
                new_close = new_open + booked_n + pseudo.signed(closing[2] - opening[2] - booked_o)
            else:
                new_close = pseudo.signed(closing[2]) + k
        for bal, kind, cents, _ in bals:
            if opening is not None and bal is opening[0]:
                new[bal] = new_open
            elif closing is not None and bal is closing[0]:
                new[bal] = new_close
            elif kind in ("OPBD", "PRCD", "OPAV") and opening is not None:
                new[bal] = new_open + pseudo.signed(cents - opening[2])
            elif closing is not None:
                new[bal] = new_close + pseudo.signed(cents - closing[2])
            else:
                new[bal] = pseudo.signed(cents) + k
        prev = (closing[2], new_close) if closing is not None else None
    return new


def plan_amounts(camts, pseudo):
    """Nieuwe bedragen voor boekingen en saldi, over alle CAMT-bestanden samen,
    zodat afschriften sluiten en op elkaar aansluiten zoals in de invoer. Geen
    saldo dat niet nul is, blijft gelijk aan het origineel."""
    per_acct = {}
    for fi, c in enumerate(camts):
        for si, stmt in enumerate(c.statements()):
            c.stats["afschriften"] += 1
            entries = []
            for ntry in c.entries(stmt):
                c.stats["boekingen"] += 1
                try:
                    o, n = _entry_parts(c, ntry, pseudo)
                except ValueError:
                    if _booked(c, ntry):
                        raise Weigering("bevat een bedrag dat FinApp niet leest")
                    continue    # niet geboekt: de parser slaat haar over
                entries.append((ntry, o, n))
            bals = _balances(c, stmt)
            first = min([b[3] for b in bals if b[3]] or ["9999"])
            per_acct.setdefault(c.account(stmt), []).append(((first, fi, si), (c, stmt, entries, bals)))
    for items in per_acct.values():
        stmts = [s for _, s in sorted(items, key=lambda x: x[0])]
        orig = {b[0]: b[2] for s in stmts for b in s[3]}
        for k in range(1000):
            new = _chain(stmts, pseudo, k)
            if not any(v and new[b] == v for b, v in orig.items()):
                break
        else:
            raise Weigering("geen saldi gevonden die van het origineel verschillen")
        for c, _, _, bals in stmts:
            for bal, _, _, _ in bals:
                amt, ind, cents = c.find(bal, "Amt"), c.find(bal, "CdtDbtInd"), new[bal]
                c.assigned[amt] = _fmt_xml(abs(cents), cents < 0 and ind is None)
                if ind is not None:
                    c.assigned[ind] = "DBIT" if cents < 0 else "CRDT"


def _allowed_codes(path):
    for suffix, allowed in CODE_PATHS:
        if path[-len(suffix):] == suffix:
            return allowed
    return None


def _shift_dttm(pseudo, txt):
    """Een datum verschoven; een tijd erachter wordt T00:00:00 (de parser
    leest alleen de datum). Wat niet strikt te lezen is, breekt de run af."""
    new = pseudo.shift_iso(txt[:10])
    if len(txt) > 10:
        try:
            datetime.fromisoformat(txt.replace("Z", "+00:00"))
            new = new if txt[10] == "T" else None
        except ValueError:
            new = None
    if new is None:
        raise Weigering("bevat een datum die het script niet kan lezen")
    return new + ("T00:00:00" if len(txt) > 10 else "")


def transform_camt(c, pseudo, fields):
    """De nieuwe boom. fields krijgt (veldsoort, origineel, nieuw) per vervangen veld."""

    def attrs(el, name):
        out = {}
        for k, v in el.attrib.items():
            if k == "Ccy" and name == "Amt":
                out[k] = pseudo.code(v, CURRENCIES)
            else:
                c.stats["attributen"] += 1
        return out

    def walk(el, path):
        name = _local(el.tag)
        path = path + (name,)
        kids = list(el)
        if _ns(el.tag) != c.ns or (kids and name not in CONTAINERS):
            c.stats["weggelaten"] += 1      # onbekend: helemaal weg, ook de naam
            return None
        new = ET.Element(el.tag, attrs(el, name))
        for k in kids:
            nk = walk(k, path)
            if nk is not None:
                new.append(nk)
        if kids:
            return new
        txt = (el.text or "").strip()
        allowed = _allowed_codes(path)
        if el in c.assigned:
            new.text = c.assigned[el]
        elif name == "Amt":
            try:
                v, minus = _read_amount(txt)
                new.text = _fmt_xml(pseudo.cents(abs(v)), minus)
            except ValueError:
                c.stats["leeggemaakt"] += 1
        elif allowed is not None:
            new.text = pseudo.code(txt, allowed) if txt else txt
            if new.text != txt:
                fields.append(("code", txt, new.text))
        elif name in DATE_LEAVES:
            new.text = _shift_dttm(pseudo, txt) if txt else txt
        elif name == "IBAN":
            compact = txt.replace(" ", "")
            if re.fullmatch(r"[A-Za-z]{2}[0-9A-Za-z]{2,32}", compact):
                new.text = pseudo.iban(compact)
            else:
                new.text = pseudo.text(txt)
            fields.append(("iban", txt, new.text))
        elif name in SEQ_LEAVES and re.fullmatch(r"[0-9]{1,15}", txt):
            new.text = str(int(txt) + pseudo.seq_offset)
        elif name in TEXT_LEAVES or name in SEQ_LEAVES:
            new.text = pseudo.text(txt)
            fields.append(("naam" if name == "Nm" else "tekst", txt, new.text))
        elif name not in CONTAINERS:
            c.stats["weggelaten"] += 1
            return None
        return new

    root = walk(c.root, ())
    ET.register_namespace("", c.ns)
    tree = ET.ElementTree(root)
    ET.indent(tree)
    buf = io.BytesIO()
    tree.write(buf, encoding="utf-8", xml_declaration=True)
    return buf.getvalue() + b"\n"


# ------------------------------------------------------------------ Amex-CSV

def _decode(data):
    """(tekst, codering voor het schrijven) zoals de parser het leest."""
    if data.startswith(codecs.BOM_UTF8):
        try:
            return data.decode("utf-8-sig"), "utf-8-sig"
        except UnicodeDecodeError:
            pass
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="strict"), "cp1252"


def anonymize_amex(data, pseudo, fields, stats):
    try:
        text, enc = _decode(data)
        rows = list(csv.reader(io.StringIO(text)))
    except (UnicodeDecodeError, csv.Error):
        raise Weigering("is geen leesbaar CSV-bestand in UTF-8 of Windows-1252")
    if not rows:
        raise Weigering("is leeg")
    header = [h.strip() for h in rows[0]]
    keep = [i for i, h in enumerate(header) if h in AMEX_COLUMNS]
    stats["kolommen weggelaten"] = len(header) - len(keep)
    stats["regels"] = len(rows) - 1

    def dates(rs, hdr):
        i = hdr.index("Datum") if "Datum" in hdr else None
        return [r[i].strip() for r in rs if i is not None and i < len(r) and r[i]]

    slash_format = parsers._amex_date_format(dates(rows[1:], header))
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n" if "\r\n" in text else "\n")
    w.writerow([rows[0][i] for i in keep])
    for r in rows[1:]:
        new = []
        for i in [i for i in keep if i < len(r)]:
            col, v = header[i], r[i]
            u = v.strip().upper()
            if col == "Datum" and v.strip():
                fmt = slash_format if "/" in v else "%d-%m-%Y"
                nv = pseudo.shift(datetime.strptime(v.strip(), fmt)).strftime(fmt)
            elif col == "Bedrag" and v.replace("€", "").strip():
                c = pseudo.signed(parsers._amount(v))
                nv = "%s%d,%02d" % ("-" if c < 0 else "", abs(c) // 100, abs(c) % 100)
            elif col in ("Datum", "Bedrag") or (col == "Land" and not u):
                nv = v
            elif col == "Land" and u.startswith(HOME_COUNTRY):
                nv = HOME_COUNTRY
            else:
                nv = pseudo.text(u).upper() if col == "Land" else pseudo.text(v, amex=(col == "Aanvullende informatie"))
                fields.append(("naam" if col == "Kaartlid" else "tekst", v, nv))
            new.append(nv)
        w.writerow(new)
    rows_out = list(csv.reader(io.StringIO(out.getvalue())))
    try:
        if parsers._amex_date_format(dates(rows_out[1:], [h.strip() for h in rows_out[0]])) != slash_format:
            raise DatumFout()
    except parsers.ImportFout:
        raise DatumFout()
    try:
        return out.getvalue().encode(enc)
    except UnicodeEncodeError:
        raise Weigering("kon niet in dezelfde tekencodering worden geschreven")


# ------------------------------------------------------------------ controles

GROUP_FIELDS = ("uid", "account", "merchant_key", "counterparty", "counterparty_iban", "creditor_id",
                "mandate_id", "cardholder", "country", "ref_uid")


def compare_parsed(before, after, weeks):
    """Meldt in een Weigering welke eigenschap van de geparseerde transacties
    niet gelijk bleef; DatumFout als alleen de datums anders uitvallen."""
    if len(before) != len(after):
        raise Weigering("de uitvoer heeft een ander aantal transacties")
    delta = timedelta(weeks=weeks)
    for a, b in zip(before, after):
        if a["source"] != b["source"]:
            raise Weigering("controle 'bron' mislukt")
        if a["tx_type"] != b["tx_type"]:
            raise Weigering("controle 'soort' mislukt")
        if (a["amount"] > 0) != (b["amount"] > 0) or (a["amount"] == 0) != (b["amount"] == 0):
            raise Weigering("controle 'teken van het bedrag' mislukt")
        if datetime.fromisoformat(b["date"]) != datetime.fromisoformat(a["date"]) - delta:
            raise DatumFout()
    for f in GROUP_FIELDS:
        fwd, back = {}, {}
        for a, b in zip(before, after):
            x, y = a.get(f), b.get(f)
            if f == "country" and (x or "").startswith(HOME_COUNTRY):
                x = HOME_COUNTRY    # "NETHERLANDS NL" wordt bewust precies NETHERLANDS
            if fwd.setdefault(x, y) != y or back.setdefault(y, x) != x:
                raise Weigering("controle 'groepering van %s' mislukt" % f)


def statement_report(datas):
    """Per afschrift over alle CAMT-bestanden samen, in de volgorde van de
    saldoketen (datum, bestand, plek): (sluit het, sluit het aan op het vorige
    van dezelfde rekening)."""
    rows = []
    for fi, data in enumerate(datas):
        c = Camt(data)
        for si, stmt in enumerate(c.statements()):
            bals = _balances(c, stmt)
            kinds = {b[1]: b[2] for b in reversed(bals)}
            booked = sum(_entry_cents(c, n) for n in c.entries(stmt) if _booked(c, n))
            rows.append((min([b[3] for b in bals if b[3]] or ["9999"]), fi, si, c.account(stmt),
                         kinds.get("OPBD", kinds.get("PRCD")), kinds.get("CLBD"), booked))
    out, last = [], {}
    for _, _, _, acct, opening, closing, booked in sorted(rows, key=lambda r: r[:3]):
        out.append((None if opening is None or closing is None else opening + booked == closing,
                    None if opening is None or acct not in last else last[acct] == opening))
        if closing is not None:
            last[acct] = closing
    return out


def _output_parts(out, ext):
    """(volledige tekst, structuurwoorden, waarden buiten bedragen en datums)."""
    if ext == "xml":
        root = ET.fromstring(out)
        els = list(root.iter())
        struct = {_local(e.tag).casefold() for e in els} | {"xml", "version", "encoding", "utf", "ccy"}
        struct |= {w.casefold() for w in _words(_ns(root.tag))}
        values = [e.text for e in els if e.text and _local(e.tag) not in DATE_LEAVES | {"Amt"}]
        return out.decode("utf-8"), struct, values + [v for e in els for v in e.attrib.values()]
    text = out.decode(_decode(out)[1])
    rows = list(csv.reader(io.StringIO(text)))
    skip = {i for i, h in enumerate(rows[0]) if h.strip() in ("Datum", "Bedrag")}
    values = [v for r in rows[1:] for i, v in enumerate(r) if i not in skip]
    return text, {w.casefold() for h in rows[0] for w in _words(h)}, values


def leak_check(fields, results):
    """Telt wat er van het origineel in de uitvoer staat: per vervangen veld
    (waarde, woorden, getallen) en als vangnet in de hele uitvoer (woorden
    vanaf 4 tekens en cijferreeksen vanaf 6, buiten bedragen en datums)."""
    problems = 0
    words, digits = set(), set()
    for _, orig, new in fields:
        o = (orig or "").strip()
        ws = {w.casefold() for w in _words(o) if w.upper() not in MARKER_WORDS}
        nw = {w.casefold() for w in _words(new)}
        long_words = {w for w in ws if len(w) >= 4 and not w.isdigit()}
        if ws and ((len(o) >= 4 and o.casefold() in (new or "").casefold()) or long_words & nw
                   or {w for w in ws if w.isdigit() and len(w) >= 5} & nw):
            problems += 1
        words |= long_words
        digits.update(re.findall(r"[0-9]{6,}", o))
    words -= {c.casefold() for c in KEPT_CODES}
    for out, ext, _ in results:
        text, struct, values = _output_parts(out, ext)
        problems += len(words & {w.casefold() for w in _words(text)} - struct)
        problems += len(digits & {d for v in values for d in re.findall(r"[0-9]+", v)})
    return problems


def iban_check(results):
    """Telt wat op een geldige IBAN lijkt, ook met punten of streepjes."""
    n = 0
    for out, _, _ in results:
        for line in out.decode("utf-8", "replace").splitlines():
            n += len(privacy_check.find_ibans(line))
            n += sum(privacy_check.valid_iban(span[2]) for span in find_iban_spans(line))
    return n


# ------------------------------------------------------------------ een run

def kind_of(data):
    head = data[:600].lstrip()
    if head.startswith(b"<?xml") or head.startswith(b"<") or b"camt.053" in head:
        return "xml"
    return "csv"


def run(datas, key, weeks=None):
    """Pseudonimiseert alle invoer samen. Geeft [(bytes, extensie, tellingen)]
    en de totalen. Gooit Weigering met een melding zonder inhoud."""
    pseudo = Pseudo(key, weeks)
    texts = [d.decode("utf-8", "replace") for d in datas]
    pseudo.forbidden = {w.casefold() for t in texts for w in _words(t) if len(w) >= 3}
    pseudo.forbidden.update(r for t in texts for r in re.findall(r"[0-9]{6,}", t))
    kinds = [kind_of(d) for d in datas]
    before = []
    for i, d in enumerate(datas):
        try:
            before.extend(parsers.detect_and_parse("x." + kinds[i], d))
        except parsers.ImportFout:
            raise Weigering("invoer %d is niet te lezen door FinApp" % (i + 1))
    fields = []
    camts = {i: Camt(d) for i, d in enumerate(datas) if kinds[i] == "xml"}
    plan_amounts([camts[i] for i in sorted(camts)], pseudo)
    results = []
    for i, d in enumerate(datas):
        if kinds[i] == "xml":
            results.append((transform_camt(camts[i], pseudo, fields), "xml", dict(camts[i].stats)))
            continue
        stats = {}
        try:
            results.append((anonymize_amex(d, pseudo, fields, stats), "csv", stats))
        except parsers.ImportFout:
            raise Weigering("invoer %d is niet te lezen door FinApp" % (i + 1))
    after = []
    for i, (out, ext, _) in enumerate(results):
        try:
            after.extend(parsers.detect_and_parse("x." + ext, out))
        except parsers.ImportFout:
            raise Weigering("uitvoer %d is niet te lezen door FinApp" % (i + 1))
    compare_parsed(before, after, pseudo.weeks)
    xmls = [i for i, k in enumerate(kinds) if k == "xml"]
    if statement_report([datas[i] for i in xmls]) != statement_report([results[i][0] for i in xmls]):
        raise Weigering("controle 'afschriften sluiten en sluiten aan' mislukt")
    if iban_check(results):
        raise Weigering("de uitvoer bevat iets dat op een geldige IBAN lijkt")
    if leak_check(fields, results):
        raise Weigering("de lekcontrole vond oorspronkelijke tekst in de uitvoer")
    totals = {"namen": len({o.strip() for k, o, _ in fields if k == "naam" and o.strip()}),
              "IBAN's": len(pseudo.ibans), "woorden": len(pseudo.words)}
    return results, totals


def run_with_retry(datas, key):
    weeks = Pseudo(key).weeks
    for attempt in range(40):
        try:
            return run(datas, key, WEKEN_MIN + (weeks - WEKEN_MIN + attempt) % (WEKEN_MAX - WEKEN_MIN + 1))
        except DatumFout:
            continue
    raise Weigering("geen verschuiving van de datums gevonden die de parser hetzelfde laat lezen")


# ------------------------------------------------------------------ opslag
# Bekende beperking: tussen een controle en het gebruik van een pad kan een
# lokale aanvaller het pad nog verwisselen. Dat valt buiten het doel.

def in_git_repo(pad):
    """True als pad in een git-repository ligt."""
    pad = os.path.realpath(pad)
    while True:
        if os.path.exists(os.path.join(pad, ".git")):
            return True
        boven = os.path.dirname(pad)
        if boven == pad:
            return False
        pad = boven


def prepare_outdir(uit):
    if uit is None:
        d = tempfile.mkdtemp(prefix="finapp-anoniem-")   # al rechten 0700
        if in_git_repo(d):
            os.rmdir(d)
            raise Weigering("de tijdelijke map ligt in een git-repository; kies een map met --uit")
        return d
    uit = os.path.abspath(os.path.expanduser(uit))
    if in_git_repo(uit if os.path.exists(uit) else os.path.dirname(uit)):
        raise Weigering("de uitvoermap ligt in een git-repository; kies een map daarbuiten")
    try:
        st = os.lstat(uit)
    except FileNotFoundError:
        try:
            os.mkdir(uit, 0o700)
            os.chmod(uit, 0o700)
        except OSError as e:
            raise Weigering("de uitvoermap kon niet worden aangemaakt (%s)" % _errname(e))
        st = os.lstat(uit)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        raise Weigering("de uitvoermap is een symbolische link of geen map")
    if st.st_uid != os.getuid():
        raise Weigering("de uitvoermap is niet van jou")
    if stat.S_IMODE(st.st_mode) != 0o700:
        raise Weigering("de uitvoermap moet rechten 0700 hebben (chmod 700)")
    return uit


def write_new(path, data):
    """Schrijft een nieuw bestand met rechten 0600; weigert als het al bestaat."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    except BaseException:
        try:
            os.unlink(path)
        except OSError:
            pass
        raise


def read_keyfile(path, state):
    """Leest of maakt het sleutelbestand; eist rechten 0600 en eigenaarschap."""
    path = os.path.abspath(os.path.expanduser(path))
    if in_git_repo(os.path.dirname(path)):
        raise Weigering("het sleutelbestand ligt in een git-repository; zet het daarbuiten")
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        try:
            write_new(path, (secrets.token_hex(32) + "\n").encode("ascii"))
        except OSError as e:
            raise Weigering("het sleutelbestand kon niet worden aangemaakt (%s)" % _errname(e))
        state["sleutel"] = True
        print("Nieuw sleutelbestand aangemaakt. Deel het nooit.")
        st = os.lstat(path)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) or st.st_nlink > 1:
        raise Weigering("het sleutelbestand moet een gewoon bestand zijn, geen link")
    if st.st_uid != os.getuid():
        raise Weigering("het sleutelbestand is niet van jou")
    if st.st_mode & 0o077:
        raise Weigering("het sleutelbestand moet rechten 0600 hebben (chmod 600)")
    try:
        with open(path, "rb") as f:
            key = f.read().strip()
    except OSError as e:
        raise Weigering("het sleutelbestand kon niet worden gelezen (%s)" % _errname(e))
    if len(key) < 16:
        raise Weigering("het sleutelbestand is te kort (minstens 16 tekens)")
    return key


def _errname(e):
    return errno.errorcode.get(e.errno, "OSError") if getattr(e, "errno", None) else type(e).__name__


# ------------------------------------------------------------------ opdrachtregel

class Parser(argparse.ArgumentParser):
    def error(self, message):
        # De melding van argparse kan een pad of andere invoer bevatten.
        sys.stderr.write("Fout in de opdrachtregel. Zie: python3 tools/anonimiseer.py --help\n")
        sys.exit(2)


def main(argv=None):
    ap = Parser(description="Pseudonimiseer een bankexport (CAMT.053 of Amex-CSV) om te delen. Dezelfde "
                "nepnamen, dezelfde datumverschuiving en aansluitende saldi zijn alleen gegarandeerd binnen "
                "één run met alle bestanden samen.", allow_abbrev=False)
    ap.add_argument("bestanden", nargs="+", metavar="BESTAND", help="echte export(s); worden alleen gelezen")
    ap.add_argument("--uit", help="map voor de uitvoer, rechten 0700 (standaard: een nieuwe tijdelijke map)")
    ap.add_argument("--sleutelbestand", help="bestand met de geheime sleutel (rechten 0600), voor herhaalbare uitvoer")
    a = ap.parse_args(argv)
    state = {}

    def stop(reden):
        if state.get("uitvoer"):
            rest = "De uitvoer was al geschreven."
        elif state.get("sleutel"):
            rest = "Er is alleen een nieuw sleutelbestand aangemaakt."
        else:
            rest = "Er is niets geschreven."
        sys.stderr.write("%s %s\n" % (reden, rest))
        return 1
    try:
        return _main(a, state)
    except Weigering as e:
        return stop("Gestopt: %s." % e)
    except KeyboardInterrupt:
        return stop("Afgebroken.")
    except Exception as e:  # noqa: BLE001  geen traceback: die kan inhoud tonen
        return stop("Gestopt door een onverwachte fout (%s)." % type(e).__name__)


def _main(a, state):
    if a.uit and a.sleutelbestand:
        uit = os.path.realpath(os.path.expanduser(a.uit))
        sleutel = os.path.realpath(os.path.expanduser(a.sleutelbestand))
        if sleutel == uit or sleutel.startswith(uit.rstrip(os.sep) + os.sep):
            raise Weigering("het sleutelbestand mag niet in de uitvoermap staan")
    key = read_keyfile(a.sleutelbestand, state) if a.sleutelbestand else secrets.token_bytes(32)
    datas = []
    for i, p in enumerate(a.bestanden, 1):
        try:
            with open(p, "rb") as f:
                datas.append(f.read())
        except OSError as e:
            raise Weigering("invoer %d kon niet worden gelezen (%s)" % (i, _errname(e)))
    results, totals = run_with_retry(datas, key)
    outdir = prepare_outdir(a.uit)
    written = []
    try:
        for i, (data, ext, _) in enumerate(results, 1):
            path = os.path.join(outdir, "anoniem-%d.%s" % (i, ext))
            write_new(path, data)
            written.append(path)
    except BaseException as e:
        for p in written:
            os.unlink(p)
        if isinstance(e, FileExistsError):
            raise Weigering("er staat al een uitvoerbestand in de uitvoermap; kies een lege map")
        if isinstance(e, OSError):
            raise Weigering("de uitvoer kon niet worden geschreven (%s)" % _errname(e))
        raise
    state["uitvoer"] = True
    for i, ((data, ext, stats), path) in enumerate(zip(results, written), 1):
        print("Invoer %d (%s) -> %s" % (i, "CAMT.053" if ext == "xml" else "Amex-CSV", path))
        print("  " + ", ".join("%s: %d" % (k, v) for k, v in sorted(stats.items())))
    print("Samen: " + ", ".join("%s vervangen: %d" % (k, v) for k, v in sorted(totals.items())))
    print("Datums zijn een vast aantal hele weken verschoven, bedragen met een vaste factor.")
    print("Kijk de uitvoer zelf na voordat je haar deelt.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
