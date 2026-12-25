"""Pseudonimiseert een bankexport (CAMT.053 of American Express-CSV) (#63).

Het resultaat heeft dezelfde structuur als de echte export, maar namen,
IBAN's, omschrijvingen en kenmerken zijn vervangen, en bedragen en datums
verschoven. Zo kun je de import met een andere bank laten testen zonder het
echte bestand te delen.

Gepseudonimiseerd is niet hetzelfde als geanonimiseerd. Wie de gegevens
kent, kan iemand soms herkennen aan het patroon van betalingen. Deel daarom
een zo klein mogelijke selectie, en kijk het resultaat altijd zelf na
voordat je het deelt.

Gebruik:
    python3 tools/anonimiseer.py export.xml [amex.csv ...]
    python3 tools/anonimiseer.py export.xml --uit ~/finapp-anoniem
    python3 tools/anonimiseer.py export.xml --sleutelbestand ~/.finapp-anoniem-sleutel

Wat het script doet:
- Elk woord in een tekstveld (namen, omschrijvingen, kenmerken, adressen)
  wordt een vast nepwoord van dezelfde lengte: letters blijven letters in
  dezelfde hoofd- of kleine letter, cijfers blijven cijfers. Dezelfde
  tegenpartij krijgt zo steeds dezelfde nepnaam. Alleen bekende markeringen
  blijven staan, en alleen op hun plek: "BEA Nr", "GEA Nr", "DD:" voor een
  datum, labels zoals /TRTP/ tussen schuine strepen.
- Elke IBAN wordt ongeldig: de landcode blijft, het controlegetal wordt 00.
- Datums schuiven een geheim aantal hele weken terug; de weekdag en de
  afstand tussen datums blijven gelijk.
- Bedragen gaan maal een geheime factor, met per bedrag een kleine vaste
  afwijking. Een afschrift sluit daarna nog: beginsaldo plus boekingen is het
  eindsaldo. Een afschrift dat eerst niet sloot, sluit ook nu niet.
- Codes blijven alleen staan als ze op een lijst van toegestane waarden per
  plek staan. Onbekende XML-elementen worden leeggemaakt, elementen uit een
  andere namespace en onbekende Amex-kolommen weggelaten.
- Daarna leest de parser van FinApp het resultaat, en vergelijkt het script
  dat met de invoer. Faalt een controle, dan schrijft het niets.

Grenzen:
- Woordlengtes, de grootte van bedragen, weekdagen, afstanden tussen datums,
  het aantal boekingen en de structuur blijven zichtbaar. Met kennis van
  buitenaf is soms iets te raden, vooral bij korte of zeldzame namen en
  opvallende bedragen.
- De herkenning van categorieën werkt niet op de uitvoer: de namen zijn
  vervangen.
- Samenhang tussen bestanden (dezelfde nepnaam, aansluitende saldi) bestaat
  alleen binnen één run, of tussen runs met hetzelfde sleutelbestand. Geef
  alle exports van een periode dus in één keer op. Deel het sleutelbestand
  nooit.
- Afschriften lopen na het verschuiven niet meer per kalendermaand.
- Alleen CAMT.053 en de Amex-CSV, de formaten die FinApp leest.

Opslag: het script schrijft nooit in een git-repository en overschrijft
nooit iets. Zonder --uit komt de uitvoer in een nieuwe tijdelijke map; de
bestanden heten anoniem-1.xml, anoniem-2.csv enzovoort, nooit naar het
invoerbestand. Na afloop meldt het script alleen aantallen.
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
from datetime import date, datetime, timedelta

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

# Elementen met kinderen die we kennen. Een onbekend element in de
# camt-namespace blijft leeg staan, zodat de structuur zichtbaar blijft.
CONTAINERS = {
    "Document", "BkToCstmrStmt", "GrpHdr", "MsgRcpt", "MsgPgntn", "Stmt", "FrToDt", "Acct", "Id", "Tp",
    "CdOrPrtry", "Ownr", "Svcr", "FinInstnId", "Othr", "SchmeNm", "PstlAdr", "Bal", "Dt", "CdtLine",
    "Ntry", "BookgDt", "ValDt", "BkTxCd", "Domn", "Fmly", "Prtry", "NtryDtls", "Btch", "TxDtls", "Refs",
    "AmtDtls", "InstdAmt", "TxAmt", "CntrValAmt", "AnncdPstngAmt", "PrtryAmt", "RltdPties", "InitgPty",
    "Dbtr", "DbtrAcct", "UltmtDbtr", "Cdtr", "CdtrAcct", "UltmtCdtr", "TradgPty", "RltdAgts", "DbtrAgt",
    "CdtrAgt", "IntrmyAgt1", "OrgId", "PrvtId", "Purp", "CtgyPurp", "RmtInf", "Strd", "CdtrRefInf",
    "RfrdDocInf", "RtrInf", "Rsn", "Orgtr", "Sts", "Amt", "TxsSummry", "TtlNtries", "TtlCdtNtries",
    "TtlDbtNtries", "TtlNetNtry", "Pty", "Agt",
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
SUMMARY_PARTS = {"TtlNtries", "TtlCdtNtries", "TtlDbtNtries"}

# Amex-kolommen. Een kolom die hier niet staat, valt helemaal weg.
AMEX_TEXT = {"Omschrijving", "Kaartlid", "Rekening #", "Aanvullende informatie",
             "Vermeld op uw rekeningoverzicht als", "Adres", "Plaats", "Postcode", "Referentie"}
AMEX_COLUMNS = AMEX_TEXT | {"Datum", "Bedrag", "Land"}
HOME_COUNTRY = "NETHERLANDS"

# Woorden die op hun plek blijven staan. Een vervanging wordt er nooit een
# van, zodat er niet per ongeluk een markering ontstaat; de lekcontrole slaat
# ze over.
MARKER_WORDS = {"BEA", "GEA", "NR", "DD", "FOREIGN", "SPEND", "AMOUNT", "COMMISSION", HOME_COUNTRY} | set(SLASH_LABELS)
RESERVED = {c.upper() for c in KEPT_CODES} | MARKER_WORDS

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
        self.words = {}          # hoofdletters van het origineel -> basis (kleine letters)
        self.used = set()        # basis die al in gebruik is
        self.forbidden = set()   # oorspronkelijke woorden vanaf 3 tekens, casefold
        self.ibans = {}
        self.used_ibans = set()
        self.amounts = {}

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

    def word(self, w):
        """Vast nepwoord voor w, met dezelfde hoofd- en kleine letters. Nooit
        gelijk aan het origineel of aan een bewaard woord; injectief zolang er
        ruimte is, en vanaf 3 tekens nooit een ander oorspronkelijk woord."""
        if not w:
            return w
        upper = w.upper()
        if len(upper) != len(w):    # zoals ß -> SS: dan op het woord zelf
            upper = w
        base = self.words.get(upper)
        if base is None:
            fallback = None
            for n in range(400):
                cand = self._base(upper, n)
                cf = cand.casefold()
                if cf == upper.casefold() or cand.upper() in RESERVED:
                    continue
                if fallback is None:
                    fallback = cand
                if cf in self.used or (len(cand) >= 3 and cf in self.forbidden):
                    continue
                if len(cand) >= 15 and privacy_check.find_ibans(cand.upper()):
                    continue    # toevallig de vorm en het controlegetal van een IBAN
                base = cand
                break
            if base is None:    # zeer korte woorden: de ruimte is op
                base = fallback
            self.words[upper] = base
            self.used.add(base.casefold())
        return "".join(b.upper() if c.isupper() else b for c, b in zip(w, base))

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
            new = (a * self.factor * (100000 + noise) + 5 * 10 ** 9) // 10 ** 10
            if new < 1:
                new = 1
            if new == a:
                new += 1
            self.amounts[a] = new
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
                body = []
                for c in key[4:]:
                    b = next(s)
                    if c.isdigit():
                        body.append(str(b % 10))
                    else:
                        body.append("ABCDEFGHIJKLMNOPQRSTUVWXYZ"[b % 26])
                fake = key[:2] + "00" + "".join(body)
                if fake == key or fake in self.used_ibans or privacy_check.valid_iban(fake):
                    continue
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
            fake = self.iban(compact)
            out = list(fake)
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
            if not free(m.start(), m.end()):
                continue
            try:
                d = date(2000 + int(m.group(3)), int(m.group(2)), int(m.group(1)))
            except ValueError:
                continue
            nd = self.shift(d)
            t = self._int("tijd", m.group(0), 24 * 60)
            spans.append((m.start(), m.end(), "%02d.%02d.%02d/%02d%s%02d"
                          % (nd.day, nd.month, nd.year % 100, t // 60, m.group(5), t % 60)))
        for m in _MARKER_RE.finditer(s):
            if free(m.start(), m.end()):
                spans.append((m.start(), m.end(), m.group(0)))
        for m in _SLASH_RE.finditer(s):
            if free(m.start(), m.end()):
                spans.append((m.start(), m.end(), m.group(0)))
        if amex:
            for m in _FOREIGN_RE.finditer(s):
                for g in (1, 2):
                    if free(m.start(g), m.end(g)):
                        spans.append((m.start(g), m.end(g), m.group(g)))
        spans.sort()
        out = []
        pos = 0
        for b, e, rep in spans:
            out.append(self._plain(s[pos:b]))
            out.append(rep)
            pos = e
        out.append(self._plain(s[pos:]))
        return "".join(out)

    def _plain(self, s):
        return re.sub(r"[^\W_]+", lambda m: self.word(m.group(0)), s)

    def code(self, value, allowed):
        """Een code: blijft als ze toegestaan is, anders vervangen."""
        v = value.strip()
        return v if v in allowed else self._plain(v)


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
        if "camt.053" not in self.ns:
            raise Weigering("is geen CAMT.053-afschrift")
        self.parent = {c: p for p in self.root.iter() for c in p}
        self.assigned = {}      # element -> nieuwe tekst
        self.summaries = {}     # TxsSummry -> lijst nieuwe waarden of None (weglaten)
        self.stats = {"afschriften": 0, "boekingen": 0, "leeggemaakt": 0, "weggelaten": 0,
                      "attributen": 0, "samenvattingen herberekend": 0, "samenvattingen weggelaten": 0}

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


def _entry_parts(c, ntry, pseudo):
    """(oorspronkelijk teken-bedrag, nieuw teken-bedrag) van een boeking, en
    de nieuwe bedragen van de onderdelen. Werkt de nieuwe teksten bij in
    c.assigned. Volgt de regels van parse_camt053 voor verzamelboekingen."""
    amt_el = c.find(ntry, "Amt")
    orig, minus = _read_amount(amt_el.text if amt_el is not None else "")
    sign = c.text(ntry, "CdtDbtInd")
    o_cents = -orig if sign == "DBIT" else orig
    dets = ntry.findall(c.q("NtryDtls/TxDtls"))

    def part_el(det):
        el = c.find(det, "AmtDtls/TxAmt/Amt")
        return el if el is not None else c.find(det, "Amt")

    def part_cents(det, el, value, entry_cents):
        if el is None or (el.get("Ccy") or "EUR").upper() != "EUR" or value is None:
            return None
        own = c.text(det, "CdtDbtInd")
        v = -value if own and own != sign else value
        return -v if entry_cents < 0 else v

    new_abs = pseudo.cents(abs(orig))
    if len(dets) > 1:
        els = [part_el(d) for d in dets]
        olds, news = [], []
        for d, el in zip(dets, els):
            try:
                v, _ = _read_amount(el.text) if el is not None else (None, False)
            except ValueError:
                v = None
            olds.append(part_cents(d, el, v, o_cents))
            news.append(part_cents(d, el, None if v is None else pseudo.signed(v), o_cents))
        if None not in olds and sum(olds) == o_cents:
            total = sum(news)
            mult = (-1 if minus else 1) * (-1 if sign == "DBIT" else 1)
            if total * mult > 0:
                new_abs = total * mult
            # anders: de verzameling valt niet te splitsen; de controle na afloop meldt dat
        elif None not in olds:
            # ongesplitst houden: het nieuwe totaal mag niet toevallig de som zijn
            mult = (-1 if minus else 1) * (-1 if sign == "DBIT" else 1)
            while None not in news and sum(news) == new_abs * mult:
                new_abs += 1
    if amt_el is not None:
        c.assigned[amt_el] = _fmt_xml(new_abs, minus)
    n_cents = new_abs * (-1 if minus else 1) * (-1 if sign == "DBIT" else 1)
    return o_cents, n_cents


def _booked(c, ntry):
    return (c.text(ntry, "Sts/Cd") or c.text(ntry, "Sts")) in ("", "BOOK")


def _balances(c, stmt):
    """[(element Bal, soort, centen met teken, datum)] van een afschrift."""
    out = []
    for bal in stmt.findall(c.q("Bal")):
        kind = c.text(bal, "Tp/CdOrPrtry/Cd")
        amt = c.find(bal, "Amt")
        try:
            cents, _ = _read_amount(amt.text if amt is not None else "")
        except ValueError:
            continue
        if amt is None or (amt.get("Ccy") or "EUR").upper() != "EUR":
            continue
        if c.text(bal, "CdtDbtInd") == "DBIT":
            cents = -cents
        day = c.text(bal, "Dt/Dt") or c.text(bal, "Dt/DtTm")[:10]
        out.append((bal, kind, cents, day))
    return out


def _set_balance(c, bal, cents):
    amt = c.find(bal, "Amt")
    ind = c.find(bal, "CdtDbtInd")
    if ind is not None:
        c.assigned[amt] = _fmt_xml(abs(cents), False)
        c.assigned[ind] = "DBIT" if cents < 0 else "CRDT"
    else:
        c.assigned[amt] = _fmt_xml(abs(cents), cents < 0)


def plan_amounts(camts, pseudo):
    """Nieuwe bedragen voor boekingen en saldi, over alle CAMT-bestanden samen,
    zodat afschriften sluiten en op elkaar aansluiten zoals in de invoer."""
    stmts = []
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
            acct = c.text(stmt, "Acct/Id/IBAN") or c.text(stmt, "Acct/Id/Othr/Id")
            first = min([b[3] for b in bals if b[3]] or ["9999"])
            stmts.append((acct, first, fi, si, c, stmt, entries, bals))
            _plan_summary(c, stmt, entries)
    stmts.sort(key=lambda s: (s[0], s[1], s[2], s[3]))
    prev = {}
    for acct, _, _, _, c, stmt, entries, bals in stmts:
        booked_o = sum(o for ntry, o, _ in entries if _booked(c, ntry))
        booked_n = sum(n for ntry, _, n in entries if _booked(c, ntry))
        opening = next((b for b in bals if b[1] == "OPBD"), None) or next((b for b in bals if b[1] == "PRCD"), None)
        closing = next((b for b in bals if b[1] == "CLBD"), None)
        new_open = new_close = None
        if opening is not None:
            if acct in prev:
                po, pn = prev[acct]
                new_open = pn + pseudo.signed(opening[2] - po)
            else:
                new_open = pseudo.signed(opening[2])
        if closing is not None:
            if opening is not None:
                diff = closing[2] - opening[2] - booked_o
                new_close = new_open + booked_n + pseudo.signed(diff)
            else:
                new_close = pseudo.signed(closing[2])
        for bal, kind, cents, _ in bals:
            if opening is not None and bal is opening[0]:
                new = new_open
            elif closing is not None and bal is closing[0]:
                new = new_close
            elif kind in ("OPBD", "PRCD", "OPAV") and opening is not None:
                new = new_open + pseudo.signed(cents - opening[2])
            elif closing is not None:
                new = new_close + pseudo.signed(cents - closing[2])
            else:
                new = pseudo.signed(cents)
            _set_balance(c, bal, new)
        if closing is not None:
            prev[acct] = (closing[2], new_close)
        else:
            prev.pop(acct, None)


def _plan_summary(c, stmt, entries):
    """TxsSummry herberekenen als het origineel klopte en eenvoudig is."""
    for summ in stmt.findall(c.q("TxsSummry")):
        o = {"n": len(entries), "sum": sum(abs(x) for _, x, _ in entries), "net": sum(x for _, x, _ in entries),
             "cn": sum(1 for _, x, _ in entries if x > 0), "cs": sum(x for _, x, _ in entries if x > 0),
             "dn": sum(1 for _, x, _ in entries if x < 0), "ds": sum(-x for _, x, _ in entries if x < 0)}
        n = {"n": o["n"], "sum": sum(abs(x) for _, _, x in entries), "net": sum(x for _, _, x in entries),
             "cn": o["cn"], "cs": sum(x for _, _, x in entries if x > 0),
             "dn": o["dn"], "ds": sum(-x for _, _, x in entries if x < 0)}
        plan = {}
        ok = True
        for part in summ:
            name = _local(part.tag)
            if _ns(part.tag) != c.ns or name not in SUMMARY_PARTS:
                ok = False
                break
            keys = {"TtlNtries": ("n", "sum"), "TtlCdtNtries": ("cn", "cs"), "TtlDbtNtries": ("dn", "ds")}[name]
            for leaf in part:
                ln = _local(leaf.tag)
                txt = (leaf.text or "").strip()
                try:
                    if ln == "NbOfNtries" and not list(leaf):
                        ok = ok and txt == str(o[keys[0]])
                        plan[leaf] = txt
                    elif ln == "Sum" and not list(leaf):
                        ok = ok and parsers._xml_amount(txt) == o[keys[1]]
                        plan[leaf] = _fmt_xml(n[keys[1]], False)
                    elif ln == "TtlNetNtry" and name == "TtlNtries":
                        amt = leaf.find(c.q("Amt"))
                        ind = leaf.find(c.q("CdtDbtInd"))
                        if amt is None or ind is None or len(leaf) != 2:
                            ok = False
                            continue
                        v = parsers._xml_amount(amt.text)
                        ok = ok and (v if (ind.text or "").strip() == "CRDT" else -v) == o["net"]
                        plan[amt] = _fmt_xml(abs(n["net"]), False)
                        plan[ind] = "CRDT" if n["net"] >= 0 else "DBIT"
                    else:
                        ok = False
                except ValueError:
                    ok = False
        if ok:
            c.assigned.update(plan)
            c.summaries[summ] = True
            c.stats["samenvattingen herberekend"] += 1
        else:
            c.summaries[summ] = False
            c.stats["samenvattingen weggelaten"] += 1


def _path(c, el):
    out = []
    while el is not None:
        out.append(_local(el.tag))
        el = c.parent.get(el)
    return tuple(reversed(out))


def _allowed_codes(path):
    for suffix, allowed in CODE_PATHS:
        if path[-len(suffix):] == suffix:
            return allowed
    return None


def transform_camt(c, pseudo, fields):
    """De nieuwe boom. fields krijgt (veldsoort, origineel, nieuw) per vervangen veld."""

    def attrs(el):
        out = {}
        for k, v in el.attrib.items():
            if k == "Ccy" and _local(el.tag) in ("Amt", "Sum"):
                out[k] = pseudo.code(v, CURRENCIES)
            else:
                c.stats["attributen"] += 1
        return out

    def walk(el):
        if _ns(el.tag) != c.ns:
            c.stats["weggelaten"] += 1
            return None
        name = _local(el.tag)
        if name == "TxsSummry" and not c.summaries.get(el, False):
            return None
        kids = list(el)
        new = ET.Element(el.tag)
        if kids:
            if name not in CONTAINERS:
                c.stats["leeggemaakt"] += 1
                c.stats["attributen"] += len(el.attrib)
            else:
                new.attrib.update(attrs(el))
            for k in kids:
                nk = walk(k)
                if nk is not None:
                    new.append(nk)
            return new
        txt = (el.text or "").strip()
        allowed = _allowed_codes(_path(c, el))
        if name in ("Amt", "Sum"):
            new.attrib.update(attrs(el))
        else:
            c.stats["attributen"] += len(el.attrib)
        if el in c.assigned:
            new.text = c.assigned[el]
        elif name in ("Amt", "Sum"):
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
            new.text = _shift_dttm(pseudo, txt)
            if new.text is None:
                new.text = ""
                c.stats["leeggemaakt"] += 1
        elif name == "IBAN":
            compact = txt.replace(" ", "")
            if re.fullmatch(r"[A-Za-z]{2}[0-9A-Za-z]{2,32}", compact):
                new.text = pseudo.iban(compact)
            else:
                new.text = pseudo.text(txt)
            fields.append(("iban", txt, new.text))
        elif name in SEQ_LEAVES:
            if re.fullmatch(r"[0-9]{1,15}", txt):
                new.text = str(int(txt) + pseudo.seq_offset)
            else:
                new.text = pseudo.text(txt)
                fields.append(("tekst", txt, new.text))
        elif name in TEXT_LEAVES:
            new.text = pseudo.text(txt)
            fields.append(("naam" if name in ("Nm",) else "tekst", txt, new.text))
        elif name in CONTAINERS:
            pass    # een leeg bekend element
        elif txt:
            c.stats["leeggemaakt"] += 1     # een onbekend blad: leeg
        return new

    root = walk(c.root)
    ET.register_namespace("", c.ns)
    tree = ET.ElementTree(root)
    ET.indent(tree)
    buf = io.BytesIO()
    tree.write(buf, encoding="utf-8", xml_declaration=True)
    return buf.getvalue() + b"\n"


def _shift_dttm(pseudo, txt):
    m = re.fullmatch(r"(\d{4}-\d{2}-\d{2})(T.*)?", txt)
    if not m:
        return None
    new = pseudo.shift_iso(m.group(1))
    if new is None:
        return None
    return new + (m.group(2) or "")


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


def _amex_date(pseudo, value, slash_format):
    v = value.strip()
    sep = "/" if "/" in v else "-"
    fmt = slash_format if sep == "/" else "%d-%m-%Y"
    d = datetime.strptime(v, fmt).date()
    nd = pseudo.shift(d)
    parts = v.split(sep)
    order = [p[1] for p in fmt.split(sep)]
    vals = {"d": nd.day, "m": nd.month, "Y": nd.year}
    out = []
    for p, o in zip(parts, order):
        out.append(("%0" + str(len(p)) + "d") % vals[o] if o != "Y" else "%04d" % vals[o])
    return sep.join(out)


def _amex_amount(pseudo, value):
    raw = value.strip()
    cents = parsers._amount(raw)
    new = pseudo.signed(cents)
    s = raw.replace("€", "").replace(" ", "").replace("\u00a0", "").lstrip("+-")
    last = max(s.rfind("."), s.rfind(","))
    dec = ","
    if last >= 0 and s.count(s[last]) == 1 and len(s) - last - 1 in (1, 2):
        dec = s[last]
    group = "." if dec == "," else ","
    whole = "%d" % (abs(new) // 100)
    if group in s:
        whole = "{:,}".format(abs(new) // 100).replace(",", group)
    out = "%s%s%02d" % (whole, dec, abs(new) % 100)
    if "€" in raw:
        out = "€" + out
    return ("-" if new < 0 else "") + out


def anonymize_amex(data, pseudo, fields, stats):
    try:
        text, enc = _decode(data)
    except UnicodeDecodeError:
        raise Weigering("heeft een onbekende tekencodering")
    term = "\r\n" if "\r\n" in text else "\n"
    try:
        rows = list(csv.reader(io.StringIO(text)))
    except csv.Error:
        raise Weigering("is geen leesbaar CSV-bestand")
    if not rows:
        raise Weigering("is leeg")
    header = [h.strip() for h in rows[0]]
    keep = [i for i, h in enumerate(header) if h in AMEX_COLUMNS]
    stats["kolommen weggelaten"] = len(header) - len(keep)
    stats["regels"] = len(rows) - 1
    di = header.index("Datum") if "Datum" in header else None
    values = [r[di].strip() for r in rows[1:] if di is not None and di < len(r) and r[di]]
    slash_format = parsers._amex_date_format(values)
    out = io.StringIO()
    w = csv.writer(out, lineterminator=term)
    w.writerow([rows[0][i] for i in keep])
    for r in rows[1:]:
        new = []
        for i in keep:
            if i >= len(r):
                continue
            col, v = header[i], r[i]
            if col == "Datum":
                nv = _amex_date(pseudo, v, slash_format) if v.strip() else v
            elif col == "Bedrag":
                nv = _amex_amount(pseudo, v) if v.replace("€", "").strip() else v
            elif col == "Land":
                u = v.strip().upper()
                if not u:
                    nv = ""
                elif u.startswith(HOME_COUNTRY):
                    nv = HOME_COUNTRY
                else:
                    nv = pseudo.text(u).upper()
                    fields.append(("tekst", v, nv))
            else:
                nv = pseudo.text(v, amex=(col == "Aanvullende informatie"))
                fields.append(("naam" if col == "Kaartlid" else "tekst", v, nv))
            new.append(nv)
        w.writerow(new)
    try:
        rows_out = list(csv.reader(io.StringIO(out.getvalue())))
        hi = [h.strip() for h in rows_out[0]].index("Datum")
        new_values = [r[hi].strip() for r in rows_out[1:] if hi < len(r) and r[hi]]
        if parsers._amex_date_format(new_values) != slash_format:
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
        if date.fromisoformat(b["date"]) != date.fromisoformat(a["date"]) - delta:
            raise DatumFout()
    for f in GROUP_FIELDS:
        fwd, back = {}, {}
        for a, b in zip(before, after):
            x, y = a.get(f), b.get(f)
            if f == "country" and (x or "").startswith(HOME_COUNTRY):
                x = HOME_COUNTRY    # "NETHERLANDS NL" wordt bewust precies NETHERLANDS
            if fwd.setdefault(x, y) != y or back.setdefault(y, x) != x:
                raise Weigering("controle 'groepering van %s' mislukt" % f)


def statement_report(data):
    """Per afschrift (rekening, sluit het, sluit het aan op het vorige van
    dezelfde rekening) in documentvolgorde. Voor het script en de tests."""
    c = Camt(data)
    out = []
    last = {}
    for stmt in c.statements():
        acct = c.text(stmt, "Acct/Id/IBAN") or c.text(stmt, "Acct/Id/Othr/Id")
        bals = {b[1]: b[2] for b in reversed(_balances(c, stmt))}
        opening = bals.get("OPBD", bals.get("PRCD"))
        closing = bals.get("CLBD")
        booked = 0
        for ntry in c.entries(stmt):
            if not _booked(c, ntry):
                continue
            v, _ = _read_amount(c.text(ntry, "Amt"))
            booked += -v if c.text(ntry, "CdtDbtInd") == "DBIT" else v
        closes = None if opening is None or closing is None else opening + booked == closing
        chained = None if opening is None or acct not in last else last[acct] == opening
        out.append((acct, closes, chained))
        if closing is not None:
            last[acct] = closing
    return out


def leak_check(fields, output_texts):
    """Telt de vervangen velden waarin nog iets van het origineel staat."""
    problems = 0
    long_words = set()
    for kind, orig, new in fields:
        o, n = (orig or "").strip(), (new or "")
        if not o:
            continue
        if len(o) >= 4 and o.casefold() in n.casefold():
            problems += 1
            continue
        nw = {w.casefold() for w in _words(n)}
        for w in _words(o):
            if w.upper() in MARKER_WORDS:
                continue
            cf = w.casefold()
            if ((len(w) >= 4 and any(ch.isalpha() for ch in w)) or (w.isdigit() and len(w) >= 5)) and cf in nw:
                problems += 1
                break
            if len(w) >= 6 and sum(ch.isalpha() for ch in w) >= 3:
                long_words.add(cf)
    seen = set()
    for t in output_texts:
        seen.update(w.casefold() for w in _words(t))
    problems += len(long_words & seen)
    return problems


def output_texts_xml(data):
    root = ET.fromstring(data)
    out = []
    for el in root.iter():
        if el.text and el.text.strip():
            out.append(el.text)
        out.extend(el.attrib.values())
    return out


def output_texts_csv(data, enc):
    rows = list(csv.reader(io.StringIO(data.decode(enc))))
    return [v for r in rows[1:] for v in r]


def iban_check(blobs):
    n = 0
    for b in blobs:
        for line in b.decode("utf-8", "replace").splitlines():
            n += len(privacy_check.find_ibans(line))
    return n


# ------------------------------------------------------------------ een run

def collect_words(datas):
    """Oorspronkelijke woorden vanaf 3 tekens."""
    words = set()
    for data in datas:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = data.decode("cp1252", "replace")
        for w in _words(text):
            if len(w) >= 3:
                words.add(w.casefold())
    return words


def kind_of(data):
    head = data[:600].lstrip()
    if head.startswith(b"<?xml") or head.startswith(b"<") or b"camt.053" in head:
        return "xml"
    return "csv"


def run(datas, key, weeks=None):
    """Pseudonimiseert alle invoer samen. Geeft [(bytes, extensie, tellingen)].
    Gooit Weigering met een melding zonder inhoud."""
    pseudo = Pseudo(key, weeks)
    pseudo.forbidden = collect_words(datas)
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
            out = transform_camt(camts[i], pseudo, fields)
            results.append((out, "xml", dict(camts[i].stats)))
        else:
            stats = {}
            try:
                out = anonymize_amex(d, pseudo, fields, stats)
            except parsers.ImportFout:
                raise Weigering("invoer %d is niet te lezen door FinApp" % (i + 1))
            results.append((out, "csv", stats))
    after = []
    for i, (out, ext, _) in enumerate(results):
        try:
            after.extend(parsers.detect_and_parse("x." + ext, out))
        except parsers.ImportFout:
            raise Weigering("uitvoer %d is niet te lezen door FinApp" % (i + 1))
    compare_parsed(before, after, pseudo.weeks)
    for i, (out, ext, _) in enumerate(results):
        if ext != "xml":
            continue
        a, b = statement_report(datas[i]), statement_report(out)
        if [x[1:] for x in a] != [x[1:] for x in b]:
            raise Weigering("controle 'afschrift sluit' mislukt in uitvoer %d" % (i + 1))
    if iban_check([r[0] for r in results]):
        raise Weigering("de uitvoer bevat iets dat op een geldige IBAN lijkt")
    texts = []
    for out, ext, _ in results:
        texts.extend(output_texts_xml(out) if ext == "xml" else output_texts_csv(out, _decode(out)[1]))
    if leak_check(fields, texts):
        raise Weigering("de lekcontrole vond oorspronkelijke tekst in de uitvoer")
    totals = {"namen": len({o.strip() for k, o, _ in fields if k == "naam" and o.strip()}),
              "IBAN's": len(pseudo.ibans), "woorden": len(pseudo.words)}
    return results, totals


def run_with_retry(datas, key):
    pseudo = Pseudo(key)
    weeks = pseudo.weeks
    for attempt in range(40):
        try:
            return run(datas, key, WEKEN_MIN + (weeks - WEKEN_MIN + attempt) % (WEKEN_MAX - WEKEN_MIN + 1))
        except DatumFout:
            continue
    raise Weigering("geen verschuiving van de datums gevonden die de parser hetzelfde laat lezen")


# ------------------------------------------------------------------ opslag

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
        d = tempfile.mkdtemp(prefix="finapp-anoniem-")
        os.chmod(d, 0o700)
        if in_git_repo(d):
            os.rmdir(d)
            raise Weigering("de tijdelijke map ligt in een git-repository; kies een map met --uit")
        return d
    uit = os.path.abspath(os.path.expanduser(uit))
    if in_git_repo(os.path.dirname(uit)) or in_git_repo(uit if os.path.exists(uit) else os.path.dirname(uit)):
        raise Weigering("de uitvoermap ligt in een git-repository; kies een map daarbuiten")
    try:
        st = os.lstat(uit)
    except FileNotFoundError:
        try:
            os.mkdir(uit, 0o700)
        except OSError as e:
            raise Weigering("de uitvoermap kon niet worden aangemaakt (%s)" % _errname(e))
        st = os.lstat(uit)
    if stat.S_ISLNK(st.st_mode):
        raise Weigering("de uitvoermap is een symbolische link")
    if not stat.S_ISDIR(st.st_mode):
        raise Weigering("de uitvoermap is geen map")
    if st.st_uid != os.getuid():
        raise Weigering("de uitvoermap is niet van jou")
    return uit


def write_new(path, data):
    """Schrijft een nieuw bestand met rechten 0600; weigert als het al bestaat."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o600)
    try:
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
    os.chmod(path, 0o600)


def read_keyfile(path):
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
        print("Nieuw sleutelbestand aangemaakt. Deel het nooit.")
        st = os.lstat(path)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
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
    ap = Parser(description="Pseudonimiseer een bankexport (CAMT.053 of Amex-CSV) om te delen.",
                allow_abbrev=False)
    ap.add_argument("bestanden", nargs="+", metavar="BESTAND", help="echte export(s); worden alleen gelezen")
    ap.add_argument("--uit", help="map voor de uitvoer (standaard: een nieuwe tijdelijke map)")
    ap.add_argument("--sleutelbestand", help="bestand met de geheime sleutel (rechten 0600), voor herhaalbare uitvoer")
    a = ap.parse_args(argv)
    try:
        return _main(a)
    except Weigering as e:
        sys.stderr.write("Gestopt: %s. Er is niets geschreven.\n" % e)
        return 1
    except KeyboardInterrupt:
        sys.stderr.write("Afgebroken. Er is niets geschreven.\n")
        return 1
    except Exception as e:  # noqa: BLE001  geen traceback: die kan inhoud tonen
        sys.stderr.write("Gestopt door een onverwachte fout (%s). Er is niets geschreven.\n" % type(e).__name__)
        return 1


def _main(a):
    key = read_keyfile(a.sleutelbestand) if a.sleutelbestand else secrets.token_bytes(32)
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
    except OSError as e:
        for p in written:
            os.unlink(p)
        if isinstance(e, FileExistsError):
            raise Weigering("er staat al een uitvoerbestand in de uitvoermap; kies een lege map")
        raise Weigering("de uitvoer kon niet worden geschreven (%s)" % _errname(e))
    for i, ((data, ext, stats), path) in enumerate(zip(results, written), 1):
        soort = "CAMT.053" if ext == "xml" else "Amex-CSV"
        tellingen = ", ".join("%s: %d" % (k, v) for k, v in sorted(stats.items()))
        print("Invoer %d (%s) -> %s" % (i, soort, path))
        print("  %s" % tellingen)
    print("Samen: " + ", ".join("%s vervangen: %d" % (k, v) for k, v in sorted(totals.items())))
    print("Datums zijn een geheim aantal weken verschoven, bedragen met een geheime factor.")
    print("Kijk de uitvoer zelf na voordat je haar deelt.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
