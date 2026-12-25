"""Tests voor tools/anonimiseer.py (#63). Alle gegevens zijn verzonnen.

De testbestanden komen uit tools/demo_data.py en uit de bouwstenen
hieronder. Een geldige IBAN staat nergens letterlijk in deze repository: de
test rekent het controlegetal pas tijdens het draaien uit.

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import importlib.util
import io
import os
import random
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools" / "anonimiseer.py"
sys.path.insert(0, str(ROOT / "app"))

import engine  # noqa: E402
import parsers  # noqa: E402


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


anon = _load("anonimiseer", SCRIPT)
demo = _load("demo_data", ROOT / "tools" / "demo_data.py")
privacy_check = anon.privacy_check

KEY = b"testsleutel-alleen-voor-de-tests-0123456789"
NS = "urn:iso:std:iso:20022:tech:xsd:camt.053.001.02"


def make_iban(country, bban):
    """Een IBAN met een kloppend controlegetal, pas tijdens de test gemaakt."""
    digits = "".join(str(int(c, 36)) for c in (bban + country + "00").upper())
    return "%s%02d%s" % (country, 98 - int(digits) % 97, bban)


def grouped(iban, sep=" "):
    return sep.join(iban[i:i + 4] for i in range(0, len(iban), 4))


OWN = make_iban("NL", "TEST0123456789")
SAVINGS = make_iban("NL", "TEST0987654321")
OTHER = make_iban("NL", "FICT0555666777")
IN_TEXT = make_iban("NL", "FICT0111222333")
IN_TEXT_DOTS = make_iban("DE", "123456781234567890")

# Herkenbare, verzonnen strings die nergens in de uitvoer mogen staan
PLANTED = [
    OWN, SAVINGS, OTHER, IN_TEXT, grouped(IN_TEXT), IN_TEXT.lower(), IN_TEXT_DOTS, grouped(IN_TEXT_DOTS, "."),
    "GRONINGEN", "BAKKERIJ", "Energiebedrijf Fictief", "MANDAAT-778899", "E2E-REF-445566", "SVCREF-990011",
    "NL98ZZZ999999990000", "Pietje Fictief", "Pietje", "Fictief", "factuur 12345678", "12345678",
    "Verborgen Persoon", "Persoonsgeheim", "Geheimcontainer", "Extra Naam", "AttribuutWaarde", "CommentaarTekst", "Extensie Naam", "Verzonnenstraat",
    "Fantasiestad", "1234 ZZ", "Zoë Ångström", "Ångström", "VoorbeeldBank", "FICTNL2A", "voorbeeld.nl",
    "Verjaardagscadeau", "STMT-ID-4711", "BERICHT-0815", "Spaarpot",
]


def txdtls(name="", iban="", rmt="", e2e="", mndt="", cid="", extra="", role="Cdtr", amt=None, ind=""):
    refs = "<Refs>%s%s</Refs>" % ("<EndToEndId>%s</EndToEndId>" % e2e if e2e else "",
                                  "<MndtId>%s</MndtId>" % mndt if mndt else "")
    amount = ('<AmtDtls><TxAmt><Amt Ccy="EUR">%s</Amt></TxAmt></AmtDtls>' % amt) if amt else ""
    own = "<CdtDbtInd>%s</CdtDbtInd>" % ind if ind else ""
    party = ""
    if name or cid:
        party = "<%s>%s%s</%s>" % (role, "<Nm>%s</Nm>" % name if name else "",
                                   "<Id><OrgId><Othr><Id>%s</Id></Othr></OrgId></Id>" % cid if cid else "", role)
    acct = "<%sAcct><Id><IBAN>%s</IBAN></Id></%sAcct>" % (role, iban, role) if iban else ""
    pties = "<RltdPties>%s%s</RltdPties>" % (party, acct) if party or acct else ""
    return "<TxDtls>%s%s%s%s%s<RmtInf><Ustrd>%s</Ustrd></RmtInf></TxDtls>" % (refs, amount, own, pties, extra, rmt)


def ntry(amount, ind, day, details, code="44", sts="BOOK", extra=""):
    return ('<Ntry><Amt Ccy="EUR">%s</Amt><CdtDbtInd>%s</CdtDbtInd>%s<Sts>%s</Sts>'
            "<BookgDt><Dt>%s</Dt></BookgDt><ValDt><Dt>%s</Dt></ValDt>"
            "<BkTxCd><Prtry><Cd>%s</Cd><Issr>VoorbeeldBank</Issr></Prtry></BkTxCd>"
            "<NtryDtls>%s</NtryDtls></Ntry>" % (amount, ind, extra, sts, day, day, code, "".join(details)))


def bal(kind, cents, day):
    return ('<Bal><Tp><CdOrPrtry><Cd>%s</Cd></CdOrPrtry></Tp><Amt Ccy="EUR">%d.%02d</Amt>'
            "<CdtDbtInd>%s</CdtDbtInd><Dt><Dt>%s</Dt></Dt></Bal>"
            % (kind, abs(cents) // 100, abs(cents) % 100, "DBIT" if cents < 0 else "CRDT", day))


def stmt(seq, opening, closing, day1, day2, entries, summary=""):
    return ("<Stmt><Id>STMT-ID-4711-%d</Id><ElctrncSeqNb>%d</ElctrncSeqNb>"
            "<Acct><Id><IBAN>%s</IBAN></Id><Ownr><Nm>Pietje Fictief</Nm></Ownr>"
            "<Svcr><FinInstnId><BIC>FICTNL2A</BIC></FinInstnId></Svcr></Acct>%s%s%s%s</Stmt>"
            % (seq, seq, OWN, bal("OPBD", opening, day1), bal("CLBD", closing, day2), summary, "".join(entries)))


def tricky_camt():
    """Een afschrift vol lastige gevallen, met drie afschriften van één rekening."""
    e1 = [
        # pin: de bank zet de plaats in het naamveld (card_merchant)
        ntry("12.50", "DBIT", "2026-03-05", [txdtls(
            name="GRONINGEN", rmt="BAKKERIJ 12  GRONINGEN  BEA Nr:AB12CD  05.03.26/14.22", e2e="E2E-REF-445566")],
            code="101"),
        # incasso met incassant en machtiging, en een kenmerk van de bank
        ntry("135.00", "DBIT", "2026-03-06", [txdtls(
            name="Energiebedrijf Fictief", cid="NL98ZZZ999999990000", mndt="MANDAAT-778899",
            iban=OTHER, rmt="Termijnbedrag maart")], code="10", extra="<AcctSvcrRef>SVCREF-990011</AcctSvcrRef>"),
        ntry("135.00", "DBIT", "2026-03-20", [txdtls(
            name="Energiebedrijf Fictief", cid="NL98ZZZ999999990000", mndt="MANDAAT-778899",
            iban=OTHER, rmt="Termijnbedrag maart")], code="10"),
        # IBAN's in vrije tekst, en een gestructureerde omschrijving
        ntry("25.00", "CRDT", "2026-03-07", [txdtls(
            name="Pietje Fictief", role="Dbtr",
            rmt="Van %s en %s en %s via www.voorbeeld.nl" % (grouped(IN_TEXT), IN_TEXT.lower(),
                                                              grouped(IN_TEXT_DOTS, ".")))]),
        ntry("40.00", "DBIT", "2026-03-08", [txdtls(
            rmt="/TRTP/SEPA OVERBOEKING/IBAN/%s/BIC/FICTNL2A/NAME/Pietje Fictief/REMI/factuur 12345678/EREF/NOTPROVIDED"
                % OTHER)]),
        # naar de eigen spaarrekening
        ntry("300.00", "DBIT", "2026-03-09", [txdtls(name="Pietje Fictief", iban=SAVINGS, rmt="Spaarpot")]),
        # verzamelboeking die klopt (wordt gesplitst) en een die niet klopt
        ntry("30.00", "DBIT", "2026-03-10", [
            txdtls(name="Zoë Ångström", amt="10.00", e2e="B1", rmt="Verjaardagscadeau een"),
            txdtls(name="Pietje Fictief", amt="20.00", e2e="B2", rmt="Verjaardagscadeau twee")]),
        ntry("31.00", "DBIT", "2026-03-10", [
            txdtls(name="Zoë Ångström", amt="10.00", e2e="B3"),
            txdtls(name="Pietje Fictief", amt="20.00", e2e="B4")]),
        # nog niet geboekt: de parser slaat haar over
        ntry("99.00", "DBIT", "2026-03-11", [txdtls(name="Pietje Fictief", rmt="Verjaardagscadeau")], sts="PDNG"),
        # terugboeking met reden, en een DD-datum
        ntry("135.00", "CRDT", "2026-03-12", [txdtls(
            name="Energiebedrijf Fictief", cid="NL98ZZZ999999990000", mndt="MANDAAT-778899",
            rmt="Terugboeking DD:2026-03-06",
            extra="<RtrInf><Rsn><Cd>MD06</Cd></Rsn></RtrInf>")], code="10", extra="<RvslInd>true</RvslInd>"),
        # onbekende elementen, attributen, een extensie en een adres
        ntry("5.00", "DBIT", "2026-03-13", [txdtls(
            name="Pietje Fictief", rmt="Kort ab cd",
            extra=('<Persoonsgeheim soort="AttribuutWaarde">Verborgen Persoon</Persoonsgeheim>'
                   "<Geheimcontainer><Nm>Extra Naam</Nm></Geheimcontainer>"
                   '<x:Ext xmlns:x="urn:voorbeeld:extensie"><x:Nm>Extensie Naam</x:Nm></x:Ext>'
                   "<Purp><Cd>ZZZZ</Cd></Purp>"))], code="999"),
    ]
    booked1 = -1250 - 13500 - 13500 + 2500 - 4000 - 30000 - 3000 - 3100 + 13500 - 500
    s1 = stmt(7, 100000, 100000 + booked1, "2026-03-01", "2026-03-31", e1)
    # tweede afschrift: sluit aan, maar sluit zelf niet (5,00 verschil)
    open2 = 100000 + booked1
    e2 = [ntry("135.00", "DBIT", "2026-04-06", [txdtls(
        name="Energiebedrijf Fictief", cid="NL98ZZZ999999990000", mndt="MANDAAT-778899", iban=OTHER,
        rmt="Termijnbedrag april")], code="10"),
        ntry("20.00", "DBIT", "2026-04-07", [txdtls(
            name="Fantasiestad", iban=OTHER,
            rmt="Adres", extra=("<PstlAdr><StrtNm>Verzonnenstraat</StrtNm><PstCd>1234 ZZ</PstCd>"
                                "<TwnNm>Fantasiestad</TwnNm></PstlAdr>"))])]
    s2 = stmt(8, open2, open2 - 13500 - 2000 - 500, "2026-04-01", "2026-04-30", e2)
    # derde afschrift: een gat (beginsaldo past niet op het vorige eindsaldo)
    open3 = open2 - 16000 + 1234
    e3 = [ntry("135.00", "DBIT", "2026-05-06", [txdtls(
        name="Energiebedrijf Fictief", cid="NL98ZZZ999999990000", mndt="MANDAAT-778899", iban=OTHER,
        rmt="Termijnbedrag mei")], code="10")]
    s3 = stmt(10, open3, open3 - 13500, "2026-05-01", "2026-05-31", e3)
    body = ('<?xml version="1.0" encoding="UTF-8"?>\n<!-- CommentaarTekst -->\n<?verwerk CommentaarTekst?>\n'
            '<Document xmlns="%s" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
            'xsi:schemaLocation="AttribuutWaarde"><BkToCstmrStmt><GrpHdr><MsgId>BERICHT-0815</MsgId>'
            "<CreDtTm>2026-06-01T09:30:00+01:00</CreDtTm></GrpHdr>%s%s%s</BkToCstmrStmt></Document>"
            % (NS, s1, s2, s3))
    return body.encode("utf-8")


def summary_camt(correct):
    """Eén afschrift met een TxsSummry die wel of niet klopt."""
    e = [ntry("10.00", "DBIT", "2026-03-05", [txdtls(name="Winkel Een", rmt="Een")]),
         ntry("25.00", "CRDT", "2026-03-06", [txdtls(name="Winkel Twee", role="Dbtr", rmt="Twee")])]
    summ = ("<TxsSummry><TtlNtries><NbOfNtries>2</NbOfNtries><Sum>%s</Sum>"
            "<TtlNetNtry><Amt>15.00</Amt><CdtDbtInd>CRDT</CdtDbtInd></TtlNetNtry></TtlNtries>"
            "<TtlCdtNtries><NbOfNtries>1</NbOfNtries><Sum>25.00</Sum></TtlCdtNtries>"
            "<TtlDbtNtries><NbOfNtries>1</NbOfNtries><Sum>10.00</Sum></TtlDbtNtries></TxsSummry>"
            % ("35.00" if correct else "36.00"))
    s = stmt(1, 5000, 6500, "2026-03-01", "2026-03-31", e, summary=summ)
    return ('<?xml version="1.0"?><Document xmlns="%s"><BkToCstmrStmt>%s</BkToCstmrStmt></Document>'
            % (NS, s)).encode()


AMEX_HEADER = ("Datum,Omschrijving,Kaartlid,Rekening #,Bedrag,Aanvullende informatie,Land,Referentie,"
               "Geheime Kolom\n")


def amex_csv(rows=None, header=AMEX_HEADER, encoding="utf-8"):
    rows = rows or [
        ("03/15/2026", "%-23s %s" % ("CAFE ZOE", "FANTASIESTAD"), "1.234,56", "", "NETHERLANDS", "REF0001"),
        ("03/16/2026", "%-23s %s" % ("RESTAURANTE FICTIVO", "LISBOA"), "45,00",
         "Foreign Spend Amount: 52.10 US Dollars Commission Amount: 0.00", "PORTUGAL", "REF0002"),
        ("03/17/2026", "%-23s %s" % ("CAFE ZOE", "FANTASIESTAD"), "12,50", "", "NETHERLANDS NL", "REF0003"),
        ("03/20/2026", "HARTELIJK BEDANKT VOOR UW BETALING", "-1.292,06", "", "", "REF0004"),
    ]
    out = [header]
    for d, desc, amt, extra, land, ref in rows:
        out.append('%s,%s,PIETJE FICTIEF,XXXX-XXXXX1-23456,"%s",%s,%s,\'%s\',Geheime Waarde\n'
                   % (d, desc, amt, extra, land, ref))
    return "".join(out).encode(encoding)


def parse_all(datas, results):
    before = [t for d in datas for t in parsers.detect_and_parse("x." + anon.kind_of(d), d)]
    after = [t for out, ext, _ in results for t in parsers.detect_and_parse("x." + ext, out)]
    return before, after


def bijection(before, after, field):
    fwd, back = {}, {}
    for a, b in zip(before, after):
        x = a.get(field)
        if field == "country" and (x or "").startswith("NETHERLANDS"):
            x = "NETHERLANDS"
        if fwd.setdefault(x, b.get(field)) != b.get(field):
            return False
        if back.setdefault(b.get(field), x) != x:
            return False
    return True


class Basis(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.camt = tricky_camt()
        cls.amex = amex_csv()
        cls.datas = [cls.camt, cls.amex]
        cls.results, cls.totals = anon.run_with_retry(cls.datas, KEY)
        cls.out_xml = cls.results[0][0]
        cls.out_csv = cls.results[1][0]
        cls.before, cls.after = parse_all(cls.datas, cls.results)

    def test_geen_oorspronkelijke_tekst(self):
        blob = (self.out_xml + self.out_csv).decode("utf-8").casefold()
        for s in PLANTED + ["PIETJE FICTIEF", "XXXXX1-23456", "REF0001", "Geheime", "LISBOA", "PORTUGAL",
                            "RESTAURANTE", "FICTIVO", "US Dollars", "www."]:
            self.assertNotIn(s.casefold(), blob, s)

    def test_door_de_parser_met_dezelfde_groepering(self):
        self.assertEqual(len(self.before), len(self.after))
        for f in anon.GROUP_FIELDS + ("tx_type", "source"):
            self.assertTrue(bijection(self.before, self.after, f), f)
        # de PDNG-boeking blijft overgeslagen; de goede verzamelboeking is gesplitst
        bank = [t for t in self.after if t["source"] == "bank"]
        self.assertEqual(len(bank), 10 + 1 + 2 + 1)

    def test_status_blijft(self):
        root = ET.fromstring(self.out_xml)
        sts = [e.text for e in root.iter("{%s}Sts" % NS)]
        self.assertEqual(sts.count("PDNG"), 1)
        self.assertEqual(sts.count("BOOK"), len(sts) - 1)

    def test_afschriften_sluiten_ketens_en_gaten_blijven(self):
        rep_in = anon.statement_report([self.camt])
        rep_out = anon.statement_report([self.out_xml])
        self.assertEqual(rep_in, [(True, None), (False, True), (True, False)])
        self.assertEqual(rep_out, rep_in)

    def test_verzamelboeking(self):
        idx = [i for i, t in enumerate(self.before) if t["date"] == "2026-03-10"]
        self.assertEqual(len(idx), 3)       # twee delen en een ongesplitste
        self.assertEqual(len({self.after[i]["uid"] for i in idx}), 3)
        # in de uitvoer is het totaal van de gesplitste de som van de nieuwe delen
        root = ET.fromstring(self.out_xml)
        sums = []
        for n in root.iter("{%s}Ntry" % NS):
            parts = n.findall(".//{%s}TxAmt/{%s}Amt" % (NS, NS))
            if len(parts) == 2:
                total = parsers._xml_amount(n.find("{%s}Amt" % NS).text)
                sums.append(total == sum(parsers._xml_amount(x.text) for x in parts))
        self.assertEqual(sums, [True, False])

    def test_ibans_ongeldig_en_vast(self):
        root = ET.fromstring(self.out_xml)
        ibans = [e.text for e in root.iter("{%s}IBAN" % NS)]
        self.assertTrue(ibans)
        for i in ibans:
            self.assertEqual(i[:4], "NL00")
            self.assertFalse(privacy_check.valid_iban(i))
        for line in (self.out_xml + self.out_csv).decode("utf-8").splitlines():
            self.assertEqual(privacy_check.find_ibans(line), [])
        # dezelfde IBAN geeft overal dezelfde nep-IBAN; de eigen rekening ook als tegenrekening
        p = anon.Pseudo(KEY)
        self.assertEqual(p.iban(OWN), p.iban(OWN))
        acct = {t["account"] for t in self.after if t["source"] == "bank"}
        self.assertEqual(len(acct), 1)

    def test_iban_in_tekst_wordt_dezelfde_nep(self):
        pseudo = anon.Pseudo(KEY)
        a = pseudo.text("x %s y" % IN_TEXT)
        b = pseudo.text("x %s y" % grouped(IN_TEXT))
        self.assertEqual(a.replace(" ", ""), b.replace(" ", ""))

    def test_vaste_vervanging_en_herhaalbaar(self):
        again, _ = anon.run_with_retry(self.datas, KEY)
        self.assertEqual([r[0] for r in again], [r[0] for r in self.results])
        other, _ = anon.run_with_retry(self.datas, b"een-andere-sleutel-voor-de-test")
        self.assertNotEqual(other[0][0], self.out_xml)
        # dezelfde naam in CAMT en in Amex (kaartlid) geeft hetzelfde nepwoord
        p = anon.Pseudo(KEY)
        self.assertEqual(p.text("Pietje Fictief").upper(), p.text("PIETJE FICTIEF"))
        names = {t["counterparty"] for t in self.after if t["mandate_id"]}
        self.assertEqual(len(names), 1)

    def test_kenmerken_vast_vervangen(self):
        incasso = [(a, b) for a, b in zip(self.before, self.after) if a["mandate_id"]]
        self.assertGreaterEqual(len(incasso), 4)
        for a, b in incasso:
            self.assertNotEqual(a["mandate_id"], b["mandate_id"])
            self.assertNotEqual(a["creditor_id"], b["creditor_id"])
        self.assertEqual(len({b["merchant_key"] for _, b in incasso}), 1)

    def test_markeringen_op_hun_plek(self):
        pin = next(b for a, b in zip(self.before, self.after) if a["tx_type"] == "pin")
        before_pin = next(a for a in self.before if a["tx_type"] == "pin")
        self.assertEqual(before_pin["counterparty"], "BAKKERIJ 12")
        self.assertIn("BEA Nr:", pin["description"])
        # card_merchant werkt nog: de winkel komt uit de omschrijving, niet uit het naamveld
        self.assertEqual(pin["counterparty"], re.split(r"\s{2,}", pin["description"])[0])
        text = self.out_xml.decode("utf-8")
        for label in ("/TRTP/", "/IBAN/", "/BIC/", "/NAME/", "/REMI/", "/EREF/"):
            self.assertIn(label, text)
        self.assertIn("DD:", text)
        # de DD-datum schuift evenveel als de boekdatum
        rev = [b for a, b in zip(self.before, self.after) if "Terugboeking" in a["description"]][0]
        m = re.search(r"DD:(\d{4}-\d{2}-\d{2})", rev["description"])
        weeks = (date(2026, 3, 6) - date.fromisoformat(m.group(1))).days
        self.assertEqual(weeks % 7, 0)
        self.assertEqual(rev["date"], m.group(1))

    def test_markering_alleen_in_context(self):
        p = anon.Pseudo(KEY)
        out = p.text("BEA en DD en TRTP en www.nl en GEA Nr en DD:2026-03-04 en /TRTP/")
        self.assertFalse(out.startswith("BEA "))
        self.assertIn("GEA Nr", out)
        self.assertIn("DD:", out)
        self.assertIn("/TRTP/", out)
        self.assertNotIn("www.", out)
        self.assertEqual(len(out.split()), 14)

    def test_korte_woorden(self):
        p = anon.Pseudo(KEY)
        for w in ("a", "B", "de", "Jo", "van", "BV", "1", "42"):
            self.assertNotEqual(p.word(w).casefold(), w.casefold(), w)
            self.assertEqual(len(p.word(w)), len(w))
        self.assertEqual((p.word("a"), p.word("A")), (p.word("A").lower(), p.word("a").upper()))
        # elke tabel is een permutatie zonder vaste punten
        tables = {"letter": [chr(65 + n) for n in range(26)]}
        tables.update({"cijfers %d" % n: ["%0*d" % (n, i) for i in range(10 ** n)] for n in (1, 2, 3)})
        for name, vals in tables.items():
            with self.subTest(name):
                new = [p.word(v) for v in vals]
                self.assertEqual(sorted(new), vals)
                self.assertEqual([v for v, n in zip(vals, new) if v == n], [])

    def test_telefoonnummer_in_groepjes(self):
        # Een verschuiving bewaart de afstanden: wie één groepje kent, rekent de rest terug.
        data = tricky_camt().replace(b"Verjaardagscadeau", b"Verjaardagscadeau bel 06-12-34-56-78")
        outs = [anon.run_with_retry([data], KEY)[0][0][0] for _ in range(2)]
        self.assertEqual(outs[0], outs[1])
        found = re.findall(rb"(?<![\d-])(\d\d)-(\d\d)-(\d\d)-(\d\d)-(\d\d)(?![\d-])", outs[0])
        self.assertEqual(len(set(found)), 1)
        m = re.search(rb"(?<![\d-])(\d\d)-(\d\d)-(\d\d)-(\d\d)-(\d\d)(?![\d-])", outs[0])
        orig, new = [6, 12, 34, 56, 78], [int(g) for g in m.groups()]
        self.assertEqual([a for a, b in zip(orig, new) if a == b], [])
        diffs = {b - a for a, b in zip(orig, new)}
        self.assertGreater(len(diffs), 1)

    def test_onbekende_elementen_en_attributen(self):
        text = self.out_xml.decode("utf-8")
        root = ET.fromstring(self.out_xml)
        # onbekende elementen vallen helemaal weg, met hun naam en wat erin staat
        self.assertEqual({e.tag for e in root.iter()} - {"{%s}%s" % (NS, n) for n in anon.CONTAINERS
                                                         | anon.TEXT_LEAVES | anon.DATE_LEAVES | anon.SEQ_LEAVES
                                                         | {"IBAN"}}, set())
        self.assertNotIn("urn:voorbeeld:extensie", text)
        self.assertNotIn("schemaLocation", text)
        for el in root.iter():
            self.assertTrue(set(el.attrib) <= {"Ccy"})
        purp = [e.text for e in root.iter("{%s}Cd" % NS) if e.text == "ZZZZ"]
        self.assertEqual(purp, [])
        prtry = [e.text for e in root.iter("{%s}Cd" % NS) if e.text == "999"]
        self.assertEqual(prtry, [])

    def test_datums_hele_weken(self):
        shifts = set()
        for a, b in zip(self.before, self.after):
            da, db = date.fromisoformat(a["date"]), date.fromisoformat(b["date"])
            self.assertEqual(da.weekday(), db.weekday())
            shifts.add((da - db).days)
        self.assertEqual(len(shifts), 1)
        self.assertEqual(shifts.pop() % 7, 0)

    def test_bedragen(self):
        pairs = {}
        for a, b in zip(self.before, self.after):
            self.assertEqual(a["amount"] < 0, b["amount"] < 0)
            self.assertNotEqual(a["amount"], b["amount"])
            self.assertIsInstance(b["amount"], int)
            pairs.setdefault(a["amount"], set()).add(b["amount"])
        for v in pairs.values():
            self.assertEqual(len(v), 1)     # gelijk bedrag, gelijk nieuw bedrag
        p = anon.Pseudo(KEY)
        self.assertEqual(p.cents(0), 0)
        for a in range(1, 3000):
            n = p.cents(a)
            self.assertNotEqual(n, a)
            self.assertGreater(n, 0)
            # geheime factor met hooguit 3% afwijking (plus afronding)
            self.assertLessEqual(abs(n * 100000 * 1000 - a * p.factor * 1000), a * p.factor * 31 + 10 ** 8)

    def test_volgnummers_en_kenmerken_van_afschriften(self):
        root = ET.fromstring(self.out_xml)
        seq = [int(e.text) for e in root.iter("{%s}ElctrncSeqNb" % NS)]
        self.assertEqual([s - seq[0] for s in seq], [0, 1, 3])
        self.assertNotEqual(seq[0], 7)

    def test_amex(self):
        text = self.out_csv.decode("utf-8")
        rows = [r.split(",") for r in text.splitlines()]
        self.assertNotIn("Geheime Kolom", rows[0])
        self.assertEqual(text.splitlines()[0], AMEX_HEADER.strip().rsplit(",", 1)[0])
        out = [t for t in self.after if t["source"] == "amex"]
        self.assertEqual([t["country"] for t in out][0], "NETHERLANDS")
        self.assertEqual(out[2]["country"], "NETHERLANDS")
        self.assertTrue(out[1]["country"])
        self.assertNotEqual(out[1]["country"], "NETHERLANDS")
        self.assertTrue(out[1]["foreign"])
        # de breedte van de winkelnaam blijft
        import csv
        import io
        parsed = list(csv.DictReader(io.StringIO(text)))
        self.assertEqual(parsed[0]["Omschrijving"][23], " ")
        self.assertEqual(len(parsed[0]["Omschrijving"]), len(amex_csv().decode().splitlines()[1].split(",")[1]))


class Afzonderlijk(unittest.TestCase):
    def test_samenvatting_valt_weg(self):
        for correct in (True, False):
            (out, _, stats), = anon.run_with_retry([summary_camt(correct)], KEY)[0]
            self.assertNotIn(b"TxsSummry", out)
            self.assertEqual(len(parsers.parse_camt053(out)), 2)

    def test_geen_afgeleid_bedrag_gelijk_aan_het_origineel(self):
        # Sleutels uit de review van #159: met 2865 bleef de som in TxsSummry
        # gelijk (die valt nu weg), met 7507 het eindsaldo van 65,00.
        def amounts(data, path):
            return [e.text for e in ET.fromstring(data).iterfind(path, {"c": NS})]
        cases = [(summary_camt(True), b"fixture-test-key-2865", None), (summary_camt(True), b"fixture-test-key-7507", None),
                 (tricky_camt(), KEY, None),
                 # een verzameling waarvan de nieuwe delen samen precies het oude totaal zijn
                 (tricky_camt(), KEY, lambda self, a: {1000: 1500, 2000: 1500}.get(a, a + 1 if a else 0))]
        for data, key, cents in cases:
            with self.subTest(key=key, verzameling=bool(cents)), \
                    mock.patch.object(anon.Pseudo, "cents", cents or anon.Pseudo.cents):
                (out, _, _), = anon.run_with_retry([data], key)[0]
                for path in (".//c:Ntry/c:Amt", ".//c:Bal/c:Amt"):
                    pairs = list(zip(amounts(data, path), amounts(out, path)))
                    self.assertTrue(pairs)
                    self.assertEqual([a for a, b in pairs if a == b and a != "0.00"], [])
                if cents:   # de verzameling wordt nog gesplitst
                    self.assertEqual(len(parsers.parse_camt053(out)), len(parsers.parse_camt053(data)))

    def test_amex_cp1252_blijft_cp1252(self):
        rows = [("03/15/2026", "%-23s %s" % ("CAFÉ ZOË", "FANTASIESTAD"), "12,50", "", "NETHERLANDS", "R1"),
                ("03/18/2026", "%-23s %s" % ("CAFÉ ZOË", "FANTASIESTAD"), "13,50", "", "NETHERLANDS", "R2")]
        data = amex_csv(rows, encoding="cp1252")
        (out, _, _), = anon.run_with_retry([data], KEY)[0]
        with self.assertRaises(UnicodeDecodeError):
            out.decode("utf-8")
        txs = parsers.parse_amex_csv(out)
        self.assertEqual(len(txs), 2)
        self.assertEqual(txs[0]["merchant_key"], txs[1]["merchant_key"])
        self.assertNotIn("ZOË", out.decode("cp1252"))

    def test_amex_dag_maand(self):
        rows = [("15/03/2026", "WINKEL EEN", "12,50", "", "NETHERLANDS", "R1"),
                ("02/04/2026", "WINKEL EEN", "12,50", "", "NETHERLANDS", "R2")]
        data = amex_csv(rows)
        (out, _, _), = anon.run_with_retry([data], KEY)[0]
        a, b = parsers.parse_amex_csv(data), parsers.parse_amex_csv(out)
        delta = {(date.fromisoformat(x["date"]) - date.fromisoformat(y["date"])).days for x, y in zip(a, b)}
        self.assertEqual(len(delta), 1)
        self.assertEqual(delta.pop() % 7, 0)

    def test_amex_dag_maand_zonder_herkenning_wordt_opnieuw_geprobeerd(self):
        # Eén datum dag/maand met dag 13: na sommige verschuivingen valt de dag
        # onder 13 en leest de parser maand/dag. Dan kiest het script een andere.
        rows = [("13/01/2026", "WINKEL EEN", "12,50", "", "NETHERLANDS", "R1")]
        data = amex_csv(rows)
        for i in range(8):
            key = b"sleutel-voor-de-dag-maand-test-%d" % i
            (out, _, _), = anon.run_with_retry([data], key)[0]
            a, b = parsers.parse_amex_csv(data), parsers.parse_amex_csv(out)
            self.assertEqual((date.fromisoformat(a[0]["date"]) - date.fromisoformat(b[0]["date"])).days % 7, 0)

    def test_iban_nooit_geldig(self):
        rng = random.Random(1)
        p = anon.Pseudo(KEY)
        for _ in range(3000):
            bban = "".join(rng.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ") for _ in range(4)) + \
                "".join(rng.choice("0123456789") for _ in range(10))
            fake = p.iban(make_iban("NL", bban))
            self.assertEqual(fake[:4], "NL00")
            self.assertFalse(privacy_check.valid_iban(fake))

    def test_iban_met_andere_scheidingstekens(self):
        p = anon.Pseudo(KEY)
        for sep in (" ", ".", "-"):
            out = p.text("rekening %s graag" % grouped(OTHER, sep))
            self.assertNotIn(OTHER[4:8], out)
            self.assertEqual(privacy_check.find_ibans(out), [])
            self.assertIn("NL00", out)

    def test_herkenning_van_vaste_lasten_blijft(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        g = demo.Generator(random.Random(42), date(2025, 11, 1), date(2026, 10, 31))
        g.maak()
        pad = os.path.join(tmp, "b.xml")
        demo.schrijf_camt(pad, [(demo.IBAN_BETAAL, 250000, g.bank), (demo.IBAN_SPAAR, 800000, g.spaar)],
                          date(2025, 11, 1), date(2026, 10, 31))
        with open(pad, "rb") as f:
            data = f.read()
        (out, _, _), = anon.run_with_retry([data], KEY)[0]

        def count(txs):
            cat_of = {t["uid"]: "Huur & hypotheek" for t in txs}
            results, _ = engine.find_recurring(txs, cat_of, {"Huur & hypotheek": "expense"}, {},
                                               max(t["date"] for t in txs))
            return len(results)
        a, b = parsers.parse_camt053(data), parsers.parse_camt053(out)
        self.assertGreater(count(a), 5)
        self.assertEqual(count(a), count(b))
        for x, y in zip(anon.statement_report([data]), anon.statement_report([out])):
            self.assertEqual(x, y)


class Controles(unittest.TestCase):
    def test_lekcontrole(self):
        def csv_out(*cells):
            return [(("Kol,Datum,Bedrag\n" + ",".join(cells) + "\n").encode(), "csv", {})]
        lekken = [
            ([("naam", "Pietje Fictief", "Pietje Kobaxe")], []),
            ([("tekst", "klant 1234567", "hubo 1234567")], []),
            # een lang woord of een pasnummer uit een vervangen veld staat elders in de uitvoer
            ([("naam", "Fantasiestad", "Kobasebutama")], csv_out("in Fantasiestad", "", "")),
            ([("tekst", "pas XY123456", "kob QW837261")], csv_out("ref 123456", "", "")),
        ]
        for fields, results in lekken:
            with self.subTest(fields=fields):
                self.assertGreater(anon.leak_check(fields, results), 0)
        # getallen en datums die toevallig gelijk zijn, en bedragen, geven geen vals alarm
        fields = [("tekst", "Termijn 2026-03-04 bedrag 12,50 pas 123456 BEA Nr /TRTP/",
                   "Kobexe 2023-05-06 hubeka 12,50 kob 837261 BEA Nr /TRTP/")]
        self.assertEqual(anon.leak_check(fields, csv_out("x 2026", "2026-03-04", "123456,00")), 0)
        # een veld met alleen bewaarde markeringen blijft gelijk, en dat is geen lek
        self.assertEqual(anon.leak_check([("tekst", "BEA Nr", "BEA Nr"), ("tekst", "/TRTP/", "/TRTP/")], []), 0)

    def test_iban_controle_ook_met_punten_en_streepjes(self):
        for sep in (" ", ".", "-"):
            with self.subTest(sep=sep):
                line = "<Ustrd>naar %s</Ustrd>" % grouped(OTHER, sep)
                self.assertGreater(anon.iban_check([(line.encode(), "xml", {})]), 0)

    def test_weigert(self):
        bad_ns = tricky_camt().replace(NS.encode(), b"urn:iso:std:iso:20022:tech:xsd:camt.053.001.02x")
        bad_time = tricky_camt().replace(b"2026-06-01T09:30:00+01:00", b"2026-06-01T25:99:00")
        utf16 = tricky_camt().decode("utf-8").replace('encoding="UTF-8"', 'encoding="UTF-16"').encode("utf-16")
        for name, data in (("namespace", bad_ns), ("tijd", bad_time), ("utf-16", utf16)):
            with self.subTest(name), self.assertRaises(anon.Weigering):
                anon.run_with_retry([data], KEY)

    def test_nieuwere_camt_versie(self):
        ns = "urn:iso:std:iso:20022:tech:xsd:camt.053.001.08"
        doc = ('<?xml version="1.0"?><Document xmlns="%s"><BkToCstmrStmt><Stmt><Acct><Id><IBAN>%s</IBAN></Id></Acct>'
               '<Ntry><Amt Ccy="EUR">7.25</Amt><CdtDbtInd>DBIT</CdtDbtInd><Sts><Cd>BOOK</Cd></Sts>'
               "<BookgDt><DtTm>2026-03-07T10:15:00+01:00</DtTm></BookgDt>"
               "<BkTxCd><Domn><Cd>PMNT</Cd><Fmly><Cd>CCRD</Cd><SubFmlyCd>POSD</SubFmlyCd></Fmly></Domn></BkTxCd>"
               "<NtryDtls><TxDtls><RltdPties><Cdtr><Pty><Nm>Pietje Fictief</Nm></Pty></Cdtr></RltdPties>"
               "<RmtInf><Ustrd>Verjaardagscadeau</Ustrd></RmtInf></TxDtls></NtryDtls></Ntry>"
               "<Ntry><Amt Ccy=\"EUR\">1.00</Amt><CdtDbtInd>DBIT</CdtDbtInd><Sts><Cd>PDNG</Cd></Sts>"
               "<BookgDt><Dt>2026-03-08</Dt></BookgDt></Ntry>"
               "</Stmt></BkToCstmrStmt></Document>" % (ns, OWN)).encode()
        (out, _, stats), = anon.run_with_retry([doc], KEY)[0]
        self.assertEqual(len(parsers.parse_camt053(out)), 1)
        text = out.decode()
        for code in ("PMNT", "CCRD", "POSD", "PDNG", "camt.053.001.08", "<DtTm>2023-07-15T00:00:00</DtTm>"):
            self.assertIn(code, text)
        for s in ("Pietje", "Verjaardagscadeau", OWN, "10:15", "+01:00"):
            self.assertNotIn(s, text)
        self.assertEqual(stats["leeggemaakt"], 0)


class Opdrachtregel(unittest.TestCase):
    """Het script als programma: opslag, sleutelbestand en meldingen."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        # een invoernaam met verzonnen herkenbare tekst erin
        self.inp = os.path.join(self.tmp, "Pietje-Fictief-%s.xml" % OWN)
        with open(self.inp, "wb") as f:
            f.write(tricky_camt())

    def cli(self, *args):
        p = subprocess.run([sys.executable, str(SCRIPT)] + list(args), stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, cwd=self.tmp)
        out = (p.stdout + p.stderr).decode("utf-8")
        for s in PLANTED + [self.inp, os.path.basename(self.inp)]:
            self.assertNotIn(s.casefold(), out.casefold(), s)
        return p.returncode, out

    def test_standaard_tijdelijke_map(self):
        with open(self.inp, "rb") as f:
            before = f.read()
        code, out = self.cli(self.inp)
        self.assertEqual(code, 0, out)
        path = re.search(r"-> (\S+anoniem-1\.xml)", out).group(1)
        self.addCleanup(shutil.rmtree, os.path.dirname(path))
        self.assertTrue(os.path.basename(os.path.dirname(path)).startswith("finapp-anoniem-"))
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(path)).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        with open(self.inp, "rb") as f:
            self.assertEqual(f.read(), before)

    def test_weigert_git_repository(self):
        repo = os.path.join(self.tmp, "repo")
        os.mkdir(repo)
        subprocess.run(["git", "init", "-q", repo], check=True)
        code, out = self.cli(self.inp, "--uit", os.path.join(repo, "uit"))
        self.assertEqual(code, 1)
        self.assertFalse(os.path.exists(os.path.join(repo, "uit")))
        code, _ = self.cli(self.inp, "--uit", str(ROOT / "uit-test"))
        self.assertEqual(code, 1)
        self.assertFalse((ROOT / "uit-test").exists())

    def test_weigert_symlink_en_bestaand_bestand(self):
        echt = os.path.join(self.tmp, "echt")
        os.mkdir(echt)
        link = os.path.join(self.tmp, "link")
        os.symlink(echt, link)
        code, _ = self.cli(self.inp, "--uit", link)
        self.assertEqual(code, 1)
        self.assertEqual(os.listdir(echt), [])
        bestaand = os.path.join(echt, "anoniem-1.xml")
        with open(bestaand, "w") as f:
            f.write("niet overschrijven")
        code, _ = self.cli(self.inp, "--uit", echt)
        self.assertEqual(code, 1)
        with open(bestaand) as f:
            self.assertEqual(f.read(), "niet overschrijven")

    def test_eigen_map(self):
        uit = os.path.join(self.tmp, "nieuw")
        code, out = self.cli(self.inp, "--uit", uit)
        self.assertEqual(code, 0, out)
        self.assertEqual(stat.S_IMODE(os.stat(uit).st_mode), 0o700)
        self.assertEqual(os.listdir(uit), ["anoniem-1.xml"])

    def test_sleutelbestand(self):
        sleutel = os.path.join(self.tmp, "sleutel")
        a, b = os.path.join(self.tmp, "a"), os.path.join(self.tmp, "b")
        code, out = self.cli(self.inp, "--uit", a, "--sleutelbestand", sleutel)
        self.assertEqual(code, 0, out)
        self.assertEqual(stat.S_IMODE(os.stat(sleutel).st_mode), 0o600)
        code, out = self.cli(self.inp, "--uit", b, "--sleutelbestand", sleutel)
        self.assertEqual(code, 0, out)
        with open(os.path.join(a, "anoniem-1.xml"), "rb") as f1, open(os.path.join(b, "anoniem-1.xml"), "rb") as f2:
            self.assertEqual(f1.read(), f2.read())
        os.chmod(sleutel, 0o644)
        code, out = self.cli(self.inp, "--uit", os.path.join(self.tmp, "c"), "--sleutelbestand", sleutel)
        self.assertEqual(code, 1)
        self.assertIn("0600", out)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "c")))
        # een nieuw sleutelbestand, en daarna een fout: de melding zegt dat er wel iets is aangemaakt
        code, out = self.cli(os.path.join(self.tmp, "bestaat-niet.xml"), "--sleutelbestand",
                             os.path.join(self.tmp, "nieuwe-sleutel"))
        self.assertEqual(code, 1)
        self.assertIn("alleen een nieuw sleutelbestand", out)
        self.assertNotIn("niets geschreven", out)

    def test_weigert_onveilige_opslag(self):
        open_map = os.path.join(self.tmp, "open")
        os.mkdir(open_map)
        os.chmod(open_map, 0o755)
        sleutel = os.path.join(self.tmp, "sleutel-met-link")
        with open(sleutel, "w") as f:
            f.write("x" * 40)
        os.chmod(sleutel, 0o600)
        os.link(sleutel, os.path.join(self.tmp, "tweede-naam"))
        uit = os.path.join(self.tmp, "uit")
        eigen = os.path.join(self.tmp, "eigen")
        os.mkdir(eigen, 0o700)
        os.chmod(eigen, 0o700)
        cases = [
            ("map niet 0700", ["--uit", open_map], "0700"),
            ("sleutel met twee namen", ["--uit", uit, "--sleutelbestand", sleutel], "geen link"),
            ("sleutel in de uitvoermap", ["--uit", eigen, "--sleutelbestand", os.path.join(eigen, "sleutel")],
             "niet in de uitvoermap"),
        ]
        for name, args, melding in cases:
            with self.subTest(name):
                code, out = self.cli(self.inp, *args)
                self.assertEqual(code, 1, out)
                self.assertIn(melding, out)
                self.assertIn("niets geschreven", out)
                self.assertFalse(os.path.exists(uit))
                self.assertEqual(os.listdir(open_map), [])
                self.assertEqual(os.listdir(eigen), [])

    def test_fout_na_het_schrijven(self):
        uit = os.path.join(self.tmp, "uit")
        err = io.StringIO()
        with mock.patch("builtins.print", side_effect=BrokenPipeError), mock.patch("sys.stderr", err):
            self.assertEqual(anon.main([self.inp, "--uit", uit]), 1)
        self.assertEqual(os.listdir(uit), ["anoniem-1.xml"])
        self.assertIn("al geschreven", err.getvalue())
        self.assertNotIn("niets geschreven", err.getvalue())

    def test_geen_sleutel_op_de_opdrachtregel(self):
        code, out = self.cli(self.inp, "--sleutel", "Pietje Fictief")
        self.assertEqual(code, 2)

    def test_meldingen_zonder_inhoud(self):
        # argparse met een onbekende optie met inhoud
        code, _ = self.cli(self.inp, "--geheim", "Pietje Fictief")
        self.assertEqual(code, 2)
        # een pad dat niet bestaat
        code, _ = self.cli(os.path.join(self.tmp, "Verborgen Persoon", "Pietje Fictief.xml"))
        self.assertEqual(code, 1)
        # een kapot bestand met inhoud in het bedrag (ImportFout noemt die)
        kapot = os.path.join(self.tmp, "kapot.xml")
        with open(kapot, "wb") as f:
            f.write(tricky_camt().replace(b"12.50", OTHER.encode() + b" Pietje Fictief"))
        code, _ = self.cli(kapot)
        self.assertEqual(code, 1)
        # geen XML en geen CSV
        rommel = os.path.join(self.tmp, "rommel.csv")
        with open(rommel, "wb") as f:
            f.write(b"Pietje Fictief," + OWN.encode() + b"\n")
        code, _ = self.cli(rommel)
        self.assertEqual(code, 1)

    def test_eindcontroles_weigeren_en_schrijven_niets(self):
        # Elke eindcontrole is nodig: laat de uitvoer expres lekken of afwijken,
        # dan weigert de run en blijft de uitvoermap leeg.
        def inject(text):
            return lambda out: out.replace(b"</Document>", ("<!-- %s --></Document>" % text).encode())

        def bump_clbd(out):
            return re.sub(rb"(<Cd>CLBD</Cd>.*?<Amt Ccy=\"EUR\">\d+\.)(\d)(\d)",
                          lambda m: m.group(1) + m.group(2) + str((int(m.group(3)) + 1) % 10).encode(),
                          out, count=1, flags=re.S)

        nieuw = make_iban("NL", "MUTA0123456789")
        mutaties = {
            "iban": (inject(nieuw), "IBAN"),
            "iban met punten": (inject(grouped(nieuw, ".")), "IBAN"),
            "groepering": (lambda out: re.sub(rb"<MndtId>[^<]*</MndtId>", b"<MndtId>Zuxa9999</MndtId>", out, count=1),
                           "groepering"),
            "afschrift": (bump_clbd, "afschriften"),
            "lek": (inject("Energiebedrijf Fictief"), "lekcontrole"),
        }
        echt = anon.transform_camt
        for name, (mutate, melding) in mutaties.items():
            uit = os.path.join(self.tmp, "uit-" + name.replace(" ", "-"))
            err = io.StringIO()
            with self.subTest(name), mock.patch.object(anon, "transform_camt", lambda *a: mutate(echt(*a))), \
                    mock.patch("sys.stderr", err), mock.patch("sys.stdout"):
                self.assertEqual(anon.main([self.inp, "--uit", uit]), 1)
                self.assertIn(melding, err.getvalue())
                self.assertFalse(os.path.exists(uit))

    def test_onderbreking_ruimt_op(self):
        uit = os.path.join(self.tmp, "uit")
        echt = anon.write_new
        calls = []

        def write(path, data):
            calls.append(path)
            if len(calls) == 2:
                raise KeyboardInterrupt
            echt(path, data)
        with mock.patch.object(anon, "write_new", write), mock.patch("sys.stderr"), mock.patch("sys.stdout"):
            self.assertEqual(anon.main([self.inp, self.inp, "--uit", uit]), 1)
        self.assertEqual(os.listdir(uit), [])


if __name__ == "__main__":
    unittest.main()
