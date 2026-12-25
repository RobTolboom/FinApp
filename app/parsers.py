"""Parsers voor bankexports.

Ondersteund:
- Van Lanschot (en andere banken) CAMT.053 XML
- American Express NL activity.csv

Elke parser levert een lijst dicts met vaste velden (zie _tx()).
Bedragen zijn in centen (int), negatief = uitgaand.
"""
import csv
import hashlib
import io
import re
import xml.etree.ElementTree as ET
from datetime import date, datetime


class ImportFout(Exception):
    pass


# Datums (#124): precies JJJJ-MM-DD met de cijfers 0-9, een datum die bestaat
# en tussen DATE_MIN en DATE_MAX ligt. Dezelfde regel als bij het terugzetten
# van een back-up; ook de hypotheek gebruikt deze grenzen.
DATE_MIN, DATE_MAX = date(1900, 1, 1), date(2200, 12, 31)
_STRICT_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def strict_date(s):
    """s als date bij precies JJJJ-MM-DD die echt bestaat, anders None. Op elke
    Python-versie gelijk: vanaf 3.11 neemt fromisoformat ook 20261224 en
    weekdatums aan. De grenzen controleert de aanroeper (zie valid_date)."""
    if not isinstance(s, str) or not _STRICT_DATE_RE.fullmatch(s):
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def valid_date(s):
    """Of s een datum is volgens strict_date, tussen DATE_MIN en DATE_MAX."""
    d = strict_date(s)
    return d is not None and DATE_MIN <= d <= DATE_MAX


def _tx(**kw):
    base = {
        "uid": None,            # unieke sleutel voor deduplicatie
        "source": None,         # 'bank' of 'amex'
        "account": None,        # IBAN of Amex-rekeningnummer
        "date": None,           # ISO datum (YYYY-MM-DD)
        "amount": 0,            # centen, negatief = uitgaand
        "counterparty": "",     # naam tegenpartij / winkel
        "counterparty_iban": "",
        "description": "",      # omschrijving / remittance
        "tx_type": "",          # pin, incasso, overboeking, ideal, creditcard, ...
        "creditor_id": "",
        "mandate_id": "",
        "cardholder": "",
        "foreign": "",
        "merchant_key": "",     # genormaliseerde sleutel voor groeperen
        "country": "",          # land (alleen bekend bij Amex)
        "reversal": 0,          # 1 bij een terugboeking (RvslInd in CAMT.053, #153)
    }
    base.update(kw)
    return base


def _hash(*parts):
    h = hashlib.sha1("\x1f".join(str(p) for p in parts).encode("utf-8"))
    return h.hexdigest()[:20]


# Bovengrens voor een bedrag in centen: tien biljoen euro. Ruim boven elk
# echt bedrag en ruim binnen een INTEGER van SQLite, dat anders overloopt.
CENTS_MAX = 10 ** 15


def _xml_amount(text):
    """Bedrag uit CAMT.053 (xs:decimal, zoals '1234.56') naar centen, zonder
    float. Nullen na de tweede decimaal mogen ('12.340'); een ander cijfer
    daar is een fractie van een cent en wordt geweigerd in plaats van stil
    afgerond. Het schema kent alleen bedragen zonder teken, maar een min
    wordt gelezen zoals vóór #64. Wat niet te lezen is, geeft ValueError
    met de reden; de aanroeper zet er de rekening bij (_entry_amount)."""
    s = (text or "").strip()
    m = re.fullmatch(r"([+-]?)(\d*)(?:\.(\d*))?", s)
    if not m or not (m.group(2) or m.group(3)):
        raise ValueError("bedrag '%s' is geen getal" % s)
    sign, whole, dec = m.group(1), m.group(2) or "0", m.group(3) or ""
    if dec[2:].strip("0"):
        raise ValueError("bedrag '%s' heeft meer dan twee decimalen" % s)
    whole = whole.lstrip("0") or "0"    # eerst normaliseren: int() weigert heel lange reeksen zelf (#65)
    if len(whole) > 15:
        raise ValueError("bedrag '%s' is te groot" % s)
    cents = int(whole) * 100 + int((dec + "00")[:2])
    if cents >= CENTS_MAX:
        raise ValueError("bedrag '%s' is te groot" % s)
    return -cents if sign == "-" else cents


def _entry_amount(text, iban):
    """Bedrag van een boeking; wat niet te lezen is, is een importfout met de
    rekening erbij, zoals bij de andere importfouten."""
    try:
        return _xml_amount(text)
    except ValueError as e:
        raise ImportFout("Rekening %s: %s; dit afschrift is niet geïmporteerd."
                         % (iban or "zonder IBAN", e))


# ---------------------------------------------------------------- normalisatie

_SPLIT2 = re.compile(r"\s{2,}")


def normalize_name(s):
    """Maak een stabiele winkelsleutel: hoofdletters, zonder filiaal- en
    referentienummers ('Albert Heijn 1184' -> 'ALBERT HEIJN',
    'AMZNPRIMENL*3Q8411ZZ5' -> 'AMZNPRIMENL')."""
    if not s:
        return ""
    s = s.upper().replace("*", " ").replace("=", " ")
    out = []
    for tok in s.split():
        tok = tok.strip(".,;:-/#()")
        if not tok:
            continue
        digits = sum(c.isdigit() for c in tok)
        if digits >= 2 or tok.isdigit():
            continue
        out.append(tok)
    return " ".join(out)


def card_merchant(name, rmt):
    """Bij kaartbetalingen zet de bank soms de plaats in het naamveld
    ('GRONINGEN' in plaats van 'KRUIDVAT 6318'). Geeft dan de echte
    winkelnaam uit de omschrijving terug, anders None."""
    if not rmt or not re.search(r"[BG]EA Nr", rmt):
        return None
    chunks = [c.strip() for c in _SPLIT2.split(re.split(r"[BG]EA Nr", rmt)[0].strip()) if c.strip()]
    if len(chunks) < 2:
        return None
    first, city = chunks[0], chunks[1]
    nn = normalize_name(name)
    if nn and nn == normalize_name(city) and normalize_name(first) and normalize_name(first) != nn:
        return first
    return None


def _looks_like_code(name):
    """OVpay e.d. gebruiken een willekeurige code als naam."""
    return bool(re.fullmatch(r"[A-Z0-9]{12,}", (name or "").replace(" ", ""))) and \
        sum(c.isdigit() for c in name) >= 3


# ---------------------------------------------------------------- CAMT.053

# Van Lanschot eigen transactiecodes (BkTxCd/Prtry/Cd), afgeleid uit exports
_VL_CODES = {
    "10": "incasso",
    "4": "ideal",
    "44": "overboeking",
    "101": "pin",
    "111": "pin",
    "120": "pin",
    "121": "online kaart",
    "420": "overboeking",
    "501": "overboeking",
    "540": "overboeking",
    "600": "terugboeking kaart",
}

_DD_RE = re.compile(r"DD:\s*(\d{4}-\d{2}-\d{2})")
_ISO_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def parse_camt053(data):
    try:
        root = ET.fromstring(data)
    except ET.ParseError as e:
        raise ImportFout("XML kon niet worden gelezen: %s" % e)
    except (LookupError, ValueError):   # een onbekende of niet ondersteunde codering, zoals shift_jis (#65)
        raise ImportFout("XML kon niet worden gelezen: onbekende of niet ondersteunde tekencodering.")

    m = re.match(r"\{(.*)\}", root.tag)
    ns = {"c": m.group(1)} if m else {"c": ""}
    if "camt.053" not in ns["c"]:
        raise ImportFout("Dit XML-bestand is geen CAMT.053-afschrift.")

    def t(el, path):
        if el is None:
            return ""
        x = el.find(path, ns)
        return (x.text or "").strip() if x is not None and x.text else ""

    def camt_date(el, path):
        """Datum uit Dt, of het datumdeel van DtTm als de bank een tijdstip
        meelevert. "" als er niets in de vorm van een datum staat; None als het
        datumdeel die vorm heeft maar geen geldige datum is (#124)."""
        d = t(el, path + "/c:Dt") or t(el, path + "/c:DtTm")[:10]
        if not _ISO_DATE_RE.match(d):
            return ""
        return d[:10] if valid_date(d[:10]) else None

    def part_cents(det, entry_sign, entry_cents):
        """Eigen bedrag in centen van één onderdeel van een verzamelboeking, met
        het teken van de boeking. None als het onderdeel geen eigen bedrag in
        euro heeft."""
        el = det.find("c:AmtDtls/c:TxAmt/c:Amt", ns)
        if el is None:
            el = det.find("c:Amt", ns)
        if el is None or (el.get("Ccy") or "EUR").upper() != "EUR":
            return None
        try:
            c = _xml_amount(el.text)
        except ValueError:
            # geen bruikbaar eigen bedrag: de boeking blijft één geheel,
            # met het totaal van de boeking zelf
            return None
        own_sign = t(det, "c:CdtDbtInd")
        if own_sign and own_sign != entry_sign:
            c = -c
        return -c if entry_cents < 0 else c

    txs = []
    seen = {}
    for stmt in root.iter("{%s}Stmt" % ns["c"]):
        iban = t(stmt, "c:Acct/c:Id/c:IBAN")
        for ntry in stmt.findall("c:Ntry", ns):
            # Status staat in oudere versies direct in Sts, in nieuwere in Sts/Cd
            if (t(ntry, "c:Sts/c:Cd") or t(ntry, "c:Sts")) not in ("", "BOOK"):
                continue
            amt_el = ntry.find("c:Amt", ns)
            ccy = (amt_el.get("Ccy") or "").upper() if amt_el is not None else ""
            if ccy and ccy != "EUR":
                raise ImportFout("Rekening %s bevat boekingen in %s. FinApp rekent alleen in euro; "
                                 "dit afschrift is niet geïmporteerd." % (iban or "zonder IBAN", ccy))
            amt = t(ntry, "c:Amt")
            cents = _entry_amount(amt, iban)
            sign = t(ntry, "c:CdtDbtInd")
            # CdtDbtInd is de werkelijke richting van de boeking, ook bij een
            # terugboeking; RvslInd zegt alleen dat het een terugboeking is (#127).
            if sign == "DBIT":
                cents = -cents
            reversal = t(ntry, "c:RvslInd") in ("true", "1")   # xs:boolean
            # Alleen zonder boekdatum de valutadatum: een onmogelijke boekdatum
            # weigeren we, zodat de uid (met bookdate) niet ongemerkt verandert (#124).
            bookdate = camt_date(ntry, "c:BookgDt")
            if bookdate == "":
                bookdate = camt_date(ntry, "c:ValDt")
            if not bookdate:
                raise ImportFout("Een boeking op rekening %s heeft geen leesbare boekdatum; "
                                 "dit afschrift is niet geïmporteerd." % (iban or "zonder IBAN"))
            code = t(ntry, "c:BkTxCd/c:Prtry/c:Cd") or t(ntry, "c:BkTxCd/c:Domn/c:Fmly/c:SubFmlyCd")

            # Verzamelboeking: elk onderdeel met een eigen bedrag wordt een eigen
            # transactie, mits de onderdelen samen het boekingsbedrag vormen.
            dets = ntry.findall("c:NtryDtls/c:TxDtls", ns)
            parts = [(dets[0] if dets else None, cents)]
            if len(dets) > 1:
                amounts = [part_cents(d, sign, cents) for d in dets]
                if None not in amounts and sum(amounts) == cents:
                    parts = list(zip(dets, amounts))

            for det, cents in parts:
                e2e = t(det, "c:Refs/c:EndToEndId")
                mndt = t(det, "c:Refs/c:MndtId")
                # De tegenpartij is die van de oorspronkelijke boeking: bij een
                # afschrijving de ontvanger (Cdtr), bij een bijschrijving de
                # betaler (Dbtr). Een terugboeking draait de richting om, dus
                # ook de kant waar de tegenpartij staat (#127).
                if (cents < 0) != reversal:
                    name = t(det, "c:RltdPties/c:Cdtr/c:Nm")
                    cp_iban = t(det, "c:RltdPties/c:CdtrAcct/c:Id/c:IBAN")
                    cid = t(det, "c:RltdPties/c:Cdtr/c:Id/c:PrvtId/c:Othr/c:Id") or \
                        t(det, "c:RltdPties/c:Cdtr/c:Id/c:OrgId/c:Othr/c:Id")
                else:
                    name = t(det, "c:RltdPties/c:Dbtr/c:Nm") or t(det, "c:RltdPties/c:Cdtr/c:Nm")
                    cp_iban = t(det, "c:RltdPties/c:DbtrAcct/c:Id/c:IBAN")
                    cid = ""
                rmt = t(det, "c:RmtInf/c:Ustrd") or t(ntry, "c:AddtlNtryInf")
                # Gestructureerd betalingskenmerk alleen in de getoonde omschrijving:
                # rmt zit in de hash voor de uid en moet daarom gelijk blijven.
                ref = t(det, "c:RmtInf/c:Strd/c:CdtrRefInf/c:Ref")
                description = rmt
                if ref and ref not in rmt:
                    description = ("%s  Betalingskenmerk %s" % (rmt, ref)).strip()

                # Werkelijke transactiedatum bij pinbetalingen
                # (niet in de uid); een onmogelijke DD:-datum wordt de boekdatum (#124)
                dd = _DD_RE.search(rmt)
                date = dd.group(1) if dd and valid_date(dd.group(1)) else bookdate

                tx_type = _VL_CODES.get(code, "")
                if not tx_type:
                    if mndt:
                        tx_type = "incasso"
                    elif "BEA Nr" in rmt:
                        tx_type = "pin"
                    else:
                        tx_type = "overboeking"

                # Winkelsleutel
                if mndt and cid:
                    key = "INC|%s|%s" % (cid, mndt)
                    display = name
                else:
                    nm = card_merchant(name, rmt) or name
                    if _looks_like_code(nm) or not normalize_name(nm):
                        # val terug op de omschrijving (bijv. 'www.ovpay.nl')
                        for chunk in _SPLIT2.split(rmt.split("BEA Nr")[0]):
                            if normalize_name(chunk) and not _looks_like_code(chunk):
                                nm = chunk
                                break
                    display = nm.strip()
                    key = normalize_name(nm) or (cp_iban or "ONBEKEND")

                base = (iban, bookdate, cents, name, rmt, e2e)
                k = _hash(*base)
                seen[k] = seen.get(k, 0) + 1
                uid = "bank:" + (k if seen[k] == 1 else _hash(k, seen[k]))

                txs.append(_tx(
                    uid=uid, source="bank", account=iban, date=date, amount=cents,
                    counterparty=display, counterparty_iban=cp_iban, description=description,
                    tx_type=tx_type, creditor_id=cid, mandate_id=mndt, merchant_key=key,
                    reversal=1 if reversal else 0,
                ))
    if not txs:
        raise ImportFout("Geen geboekte transacties gevonden in dit afschrift.")
    return txs


# ---------------------------------------------------------------- Amex CSV

_GROUPED_RE = re.compile(r"\d{1,3}(?:[.,]\d{3})+")


def _amount(s):
    """Bedrag als tekst naar centen, in Nederlandse ('1.234,56') of Engelse
    ('1,234.56') notatie. Een scheidingsteken met drie cijfers erachter
    scheidt duizendtallen, met één of twee cijfers de decimalen. Wat daar
    niet in past wordt geweigerd in plaats van gegokt."""
    raw = (s or "").strip()
    s = raw.replace("€", "").replace(" ", "").replace(" ", "")
    if not s:
        return 0
    neg = s.startswith("-")
    s = s.lstrip("+-")
    whole, dec = s, ""
    last = max(s.rfind("."), s.rfind(","))
    if last >= 0:
        sep = s[last]
        other = "," if sep == "." else "."
        tail = s[last + 1:]
        # decimaalteken: komt één keer voor, met één of twee cijfers erachter
        if s.count(sep) == 1 and len(tail) in (1, 2) and tail.isdigit():
            whole, dec = s[:last], tail
            if sep in whole or (other in whole and not _GROUPED_RE.fullmatch(whole)):
                whole = ""
        elif other in s or not _GROUPED_RE.fullmatch(s):
            whole = ""
    digits = whole.replace(".", "").replace(",", "")
    # alleen 0-9: isdigit() laat ook bijvoorbeeld '²' door, en dat weigert int() (#65)
    if not re.fullmatch(r"[0-9]+", digits) or not re.fullmatch(r"[0-9]*", dec):
        raise ImportFout("Bedrag '%s' is niet eenduidig te lezen; het bestand is niet geïmporteerd." % raw)
    # eerst normaliseren: int() weigert zelf heel lange reeksen. Dezelfde grens
    # als bij CAMT; zonder grens loopt een INTEGER van SQLite over (#65)
    digits = digits.lstrip("0") or "0"
    cents = int(digits) * 100 + int((dec + "00")[:2]) if len(digits) <= 15 else CENTS_MAX
    if cents >= CENTS_MAX:
        raise ImportFout("Bedrag '%s' is te groot; het bestand is niet geïmporteerd." % raw)
    return -cents if neg else cents


def _amex_date_format(values):
    """Volgorde van dag en maand in datums met schuine strepen, afgeleid uit
    het hele bestand: een waarde boven de 12 kan alleen een dag zijn. Zonder
    zo'n waarde geldt maand/dag/jaar, zoals Amex Nederland exporteert."""
    first_big = second_big = False
    for v in values:
        m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/\d{4}", v)
        if m:
            first_big = first_big or int(m.group(1)) > 12
            second_big = second_big or int(m.group(2)) > 12
    if first_big and second_big:
        raise ImportFout("De datums in dit CSV-bestand gebruiken dag/maand en maand/dag door elkaar; "
                         "het bestand is niet geïmporteerd.")
    return "%d/%m/%Y" if first_big else "%m/%d/%Y"


def _split_amex_desc(desc):
    """Amex zet de winkelnaam in een vaste breedte van 23 tekens, gevolgd
    door de plaats."""
    d = desc.rstrip()
    if len(d) > 24 and d[23] == " ":
        return d[:23].strip(), d[24:].strip()
    parts = _SPLIT2.split(d, maxsplit=1)
    return parts[0].strip(), (parts[1].strip() if len(parts) > 1 else "")


def parse_amex_csv(data):
    """Een kapot CSV-bestand (zoals een te lang veld) is een ImportFout, geen fout in de app (#65)."""
    try:
        return _parse_amex_csv(data)
    except csv.Error:
        raise ImportFout("Dit CSV-bestand kon niet worden gelezen; het bestand is niet geïmporteerd.")


def _decode_csv(data):
    """Strikt UTF-8, anders Windows-1252: Excel bewaart een CSV vaak zo (#130).
    Lukt geen van beide, dan een melding in plaats van stil vervangen tekens."""
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ImportFout("Dit CSV-bestand heeft een onbekende tekencodering; bewaar het als UTF-8 "
                         "en probeer het opnieuw. Het bestand is niet geïmporteerd.")
    if "\ufffd" in text:
        raise ImportFout("Dit CSV-bestand bevat beschadigde tekens (�); het bestand is niet geïmporteerd.")
    return text


def _parse_amex_csv(data):
    text = _decode_csv(data)
    reader = csv.DictReader(io.StringIO(text))
    fields = [f.strip() for f in (reader.fieldnames or [])]
    reader.fieldnames = fields
    need = {"Datum", "Omschrijving", "Bedrag"}
    if not need.issubset(fields):
        raise ImportFout("Onbekend CSV-formaat; verwacht een American Express-export "
                         "met de kolommen Datum, Omschrijving en Bedrag.")
    # De uid komt uit de tekst zoals FinApp die vóór #130 las, zodat bestaande
    # uid's niet veranderen; opgeslagen wordt de strikt gelezen tekst. De
    # scheidingstekens zijn ASCII, dus beide geven dezelfde rijen en kolommen.
    legacy = csv.DictReader(io.StringIO(data.decode("utf-8-sig", errors="replace")), fieldnames=fields)
    next(legacy, None)  # de kopregel
    rows, old_rows = list(reader), list(legacy)
    if len(rows) != len(old_rows):
        raise ImportFout("Dit CSV-bestand kon niet worden gelezen; het bestand is niet geïmporteerd.")
    # met het regelnummer voor meldingen: de kopregel is regel 1
    pairs = [(n, row, old) for n, (row, old) in enumerate(zip(rows, old_rows), 2) if row.get("Datum")]
    slash_format = _amex_date_format(row["Datum"].strip() for _, row, _ in pairs)
    refs = {}
    for _, _, old in pairs:
        r = (old.get("Referentie") or "").strip().strip("'\"")
        refs[r] = refs.get(r, 0) + 1
    txs = []
    seen = {}
    for n, row, old in pairs:
        datum = row["Datum"].strip()
        try:
            day = datetime.strptime(datum, slash_format if "/" in datum else "%d-%m-%Y").date()
        except ValueError:
            raise ImportFout("Datum '%s' is niet te lezen; het bestand is niet geïmporteerd." % datum)
        if not DATE_MIN <= day <= DATE_MAX:
            raise ImportFout("Datum '%s' ligt niet tussen %s en %s; het bestand is niet geïmporteerd."
                             % (datum, DATE_MIN.year, DATE_MAX.year))
        date = day.isoformat()
        # Een regel zonder bedrag is geen € 0 (#124); een expliciet 0,00 mag wel.
        if not (row.get("Bedrag") or "").replace("€", "").strip():
            raise ImportFout("Regel %d heeft geen bedrag; het bestand is niet geïmporteerd." % n)
        # Amex: positief = uitgave, negatief = betaling/creditering
        cents = -_amount(row.get("Bedrag"))
        desc = (row.get("Omschrijving") or "").strip()
        merchant, city = _split_amex_desc(desc)
        extra = (row.get("Aanvullende informatie") or "").strip()
        foreign = ""
        fm = re.search(r"Foreign Spend Amount:\s*([\d.,]+)\s+([A-Za-z ]+?)\s+Commission", extra)
        if fm:
            foreign = "%s %s" % (fm.group(1), fm.group(2).strip())
        old_ref = (old.get("Referentie") or "").strip().strip("'\"")
        old_desc = (old.get("Omschrijving") or "").strip()
        # Een uid uit de inhoud, met een volgnummer bij een helemaal gelijke
        # regel. Met een referentie geldt die als content_uid; welke uid de
        # regel krijgt, beslist Store.import_file aan de hand van de database
        # (#130). Hier: amex:REF als de referentie in dit bestand uniek is.
        if old_ref:
            # content_uid is nieuw en hoeft niet bij oude uid's te passen: uit
            # de strikt gelezen tekst, zodat hetzelfde bestand als cp1252 en
            # als UTF-8 dezelfde uid geeft
            k = _hash((row.get("Referentie") or "").strip().strip("'\""), date, cents, desc,
                      row.get("Kaartlid"))
        else:
            k = _hash(date, cents, old_desc, old.get("Kaartlid"))
        seen[k] = seen.get(k, 0) + 1
        uid = "amex:" + (k if seen[k] == 1 else _hash(k, seen[k]))
        extra_keys = {}
        if old_ref:
            extra_keys = {"ref_uid": "amex:" + old_ref, "content_uid": uid}
            if refs[old_ref] == 1:
                uid = "amex:" + old_ref
        txs.append(_tx(
            uid=uid, source="amex", account=(row.get("Rekening #") or "").strip(),
            date=date, amount=cents, counterparty=(normalize_name(merchant) or merchant).title(),
            description=desc,
            tx_type="creditcard", cardholder=(row.get("Kaartlid") or "").strip().title(),
            foreign=foreign, merchant_key=normalize_name(merchant) or "ONBEKEND",
            country=(row.get("Land") or "").strip().upper(),
        ))
        txs[-1].update(extra_keys)
    if not txs:
        raise ImportFout("Geen transacties gevonden in dit CSV-bestand.")
    return txs


def camt_balances(data):
    """Openings- en eindsaldi (OPBD/CLBD) uit een CAMT.053-afschrift."""
    try:
        root = ET.fromstring(data)
    except (ET.ParseError, LookupError, ValueError):
        return []
    m = re.match(r"\{(.*)\}", root.tag)
    ns = {"c": m.group(1)} if m else {"c": ""}
    out = []
    for stmt in root.iter("{%s}Stmt" % ns["c"]):
        acct = stmt.find("c:Acct/c:Id/c:IBAN", ns)
        iban = (acct.text or "").strip() if acct is not None else ""
        for bal in stmt.findall("c:Bal", ns):
            code = bal.find("c:Tp/c:CdOrPrtry/c:Cd", ns)
            amt = bal.find("c:Amt", ns)
            sign = bal.find("c:CdtDbtInd", ns)
            kind = (code.text or "").strip() if code is not None else ""
            # datum zoals bij boekingen: Dt, of het datumdeel van DtTm, en
            # alleen de eerste tien tekens (zonder tijdzone)
            day = ""
            for path in ("c:Dt/c:Dt", "c:Dt/c:DtTm"):
                el = bal.find(path, ns)
                if el is not None and _ISO_DATE_RE.match((el.text or "").strip()):
                    day = el.text.strip()[:10]
                    break
            if not valid_date(day):     # ook een onmogelijke datum (#124)
                day = ""
            # Een saldo is alleen een ijkpunt: is het niet te lezen of niet in
            # euro, dan slaan we het over en gaan de boekingen gewoon door.
            if not kind or not day or amt is None or (amt.get("Ccy") or "EUR").upper() != "EUR":
                continue
            try:
                cents = _xml_amount(amt.text)
            except ValueError:
                continue
            if sign is not None and (sign.text or "").strip() == "DBIT":
                cents = -cents
            out.append({"account": iban, "date": day, "kind": kind, "amount": cents})
    return out


def detect_and_parse(filename, data):
    name = (filename or "").lower()
    head = data[:600].lstrip()
    if name.endswith(".xml") or head.startswith(b"<?xml") or b"camt.053" in head:
        return parse_camt053(data)
    if name.endswith(".csv") or b"Omschrijving" in head:
        return parse_amex_csv(data)
    raise ImportFout("Bestandstype niet herkend. Gebruik een CAMT.053 (.xml) van de bank "
                     "of een American Express .csv-export.")
