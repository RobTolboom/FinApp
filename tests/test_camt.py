"""Tests voor de CAMT.053-parser. Alle gegevens zijn verzonnen.

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))

import engine  # noqa: E402
import parsers  # noqa: E402
import rules  # noqa: E402

NS = "urn:iso:std:iso:20022:tech:xsd:camt.053.001.%s"
IBAN = "NL00DEMO0000000001"


def doc(ntrys, version="02"):
    """Een afschrift met de gegeven boekingen."""
    return ('<?xml version="1.0"?><Document xmlns="%s"><BkToCstmrStmt><Stmt>'
            "<Acct><Id><IBAN>%s</IBAN></Id></Acct>%s</Stmt></BkToCstmrStmt></Document>"
            % (NS % version, IBAN, "".join(ntrys))).encode()


def ntry(amount="10.00", ccy="EUR", sts="<Sts>BOOK</Sts>", date="<BookgDt><Dt>2026-03-05</Dt></BookgDt>",
         rmtinf="<RmtInf><Ustrd>Testbetaling</Ustrd></RmtInf>", ind="DBIT", extra="", details=None):
    """Eén boeking. 'details' vervangt de standaard NtryDtls."""
    if details is None:
        details = ("<NtryDtls><TxDtls><Refs><EndToEndId>E1</EndToEndId></Refs>"
                   "<RltdPties><Cdtr><Nm>Winkel Voorbeeld</Nm></Cdtr></RltdPties>%s</TxDtls></NtryDtls>" % rmtinf)
    return ('<Ntry><Amt Ccy="%s">%s</Amt><CdtDbtInd>%s</CdtDbtInd>%s%s%s%s</Ntry>'
            % (ccy, amount, ind, extra, sts, date, details))


def part(name, amount, e2e, form="amtdtls", ccy="EUR", ind="", dbtr=None):
    """Eén onderdeel (TxDtls) van een verzamelboeking. 'dbtr' is de naam van
    de betaler; standaard dezelfde als die van de ontvanger."""
    if form == "amtdtls":
        amt = '<AmtDtls><TxAmt><Amt Ccy="%s">%s</Amt></TxAmt></AmtDtls>' % (ccy, amount)
    elif form == "amt":
        amt = '<Amt Ccy="%s">%s</Amt>%s' % (ccy, amount, "<CdtDbtInd>%s</CdtDbtInd>" % ind if ind else "")
    else:
        amt = ""
    return ("<TxDtls><Refs><EndToEndId>%s</EndToEndId></Refs>%s"
            "<RltdPties><Cdtr><Nm>%s</Nm></Cdtr><Dbtr><Nm>%s</Nm></Dbtr></RltdPties>"
            "<RmtInf><Ustrd>Betaling %s</Ustrd></RmtInf></TxDtls>"
            % (e2e, amt, name, name if dbtr is None else dbtr, name))


def batch(total, parts, ind="DBIT", extra="", separate=False):
    """Een afschrift met één verzamelboeking."""
    if separate:
        details = "".join("<NtryDtls>%s</NtryDtls>" % p for p in parts)
    else:
        details = "<NtryDtls>%s</NtryDtls>" % "".join(parts)
    return doc([ntry(amount=total, ind=ind, extra=extra, details=details)])


def parse(data):
    return parsers.parse_camt053(data)


class Basis(unittest.TestCase):
    def test_gewone_boeking(self):
        (t,) = parse(doc([ntry()]))
        self.assertEqual(t["amount"], -1000)
        self.assertEqual(t["date"], "2026-03-05")
        self.assertEqual(t["account"], IBAN)
        self.assertEqual(t["counterparty"], "Winkel Voorbeeld")
        self.assertEqual(t["description"], "Testbetaling")
        self.assertEqual(t["source"], "bank")

    def test_bijschrijving_is_positief(self):
        (t,) = parse(doc([ntry(ind="CRDT")]))
        self.assertEqual(t["amount"], 1000)

    def test_uid_blijft_gelijk(self):
        # De uid is een hash van rekening, boekdatum, bedrag, naam, omschrijving
        # en kenmerk. Verandert deze waarde, dan ziet de app alle bestaande
        # transacties als nieuw: alleen aanpassen samen met een migratie.
        (t,) = parse(doc([ntry()]))
        self.assertEqual(t["uid"], "bank:" + parsers._hash(IBAN, "2026-03-05", -1000, "Winkel Voorbeeld",
                                                           "Testbetaling", "E1"))

    def test_twee_gelijke_boekingen_krijgen_elk_een_uid(self):
        a, b = parse(doc([ntry(), ntry()]))
        self.assertNotEqual(a["uid"], b["uid"])

    def test_geen_camt(self):
        with self.assertRaises(parsers.ImportFout):
            parse(b'<?xml version="1.0"?><Document xmlns="urn:iets:anders"/>')

    def test_kapotte_xml(self):
        with self.assertRaises(parsers.ImportFout):
            parse(b"<Document")


class Status(unittest.TestCase):
    """#30: de status staat in Sts of, in nieuwere versies, in Sts/Cd."""

    def test_sts_als_tekst(self):
        self.assertEqual(len(parse(doc([ntry()]))), 1)

    def test_sts_cd_book(self):
        self.assertEqual(len(parse(doc([ntry(sts="<Sts><Cd>BOOK</Cd></Sts>")], "08"))), 1)

    def test_sts_cd_reservering_overgeslagen(self):
        r = parse(doc([ntry(), ntry(amount="20.00", sts="<Sts><Cd>PDNG</Cd></Sts>")], "08"))
        self.assertEqual([t["amount"] for t in r], [-1000])

    def test_sts_tekst_reservering_overgeslagen(self):
        r = parse(doc([ntry(), ntry(amount="20.00", sts="<Sts>PDNG</Sts>")]))
        self.assertEqual([t["amount"] for t in r], [-1000])

    def test_alleen_reserveringen(self):
        with self.assertRaises(parsers.ImportFout):
            parse(doc([ntry(sts="<Sts><Cd>PDNG</Cd></Sts>")], "08"))


class Valuta(unittest.TestCase):
    """#26: een geboekt bedrag in een andere valuta dan euro wordt geweigerd."""

    def test_dollar_geweigerd_met_melding(self):
        with self.assertRaises(parsers.ImportFout) as cm:
            parse(doc([ntry(ccy="USD", amount="100.00")]))
        self.assertIn("USD", str(cm.exception))
        self.assertIn(IBAN, str(cm.exception))

    def test_reservering_in_dollar_blokkeert_niet(self):
        r = parse(doc([ntry(), ntry(ccy="USD", sts="<Sts>PDNG</Sts>")]))
        self.assertEqual(len(r), 1)

    def test_ontbrekende_valuta_blijft_werken(self):
        r = parse(doc([ntry().replace(' Ccy="EUR"', "")]))
        self.assertEqual(len(r), 1)


class Datum(unittest.TestCase):
    """#27: een boekdatum met tijdstip (DtTm) wordt ook gelezen."""

    def test_dttm(self):
        (t,) = parse(doc([ntry(date="<BookgDt><DtTm>2026-03-05T14:22:10+01:00</DtTm></BookgDt>")]))
        self.assertEqual(t["date"], "2026-03-05")

    def test_dttm_geeft_dezelfde_uid_als_dt(self):
        (a,) = parse(doc([ntry()]))
        (b,) = parse(doc([ntry(date="<BookgDt><DtTm>2026-03-05T14:22:10+01:00</DtTm></BookgDt>")]))
        self.assertEqual(a["uid"], b["uid"])

    def test_valutadatum_als_terugval(self):
        (t,) = parse(doc([ntry(date="<ValDt><DtTm>2026-03-06T00:00:00</DtTm></ValDt>")]))
        self.assertEqual(t["date"], "2026-03-06")

    def test_zonder_datum_geweigerd(self):
        with self.assertRaises(parsers.ImportFout) as cm:
            parse(doc([ntry(date="")]))
        self.assertIn("boekdatum", str(cm.exception))

    def test_onleesbare_datum_geweigerd(self):
        with self.assertRaises(parsers.ImportFout):
            parse(doc([ntry(date="<BookgDt><Dt>5 maart</Dt></BookgDt>")]))

    def test_pinbetaling_krijgt_datum_uit_omschrijving(self):
        """#133: bij een pinbetaling geldt de datum na 'DD:' in de omschrijving,
        niet de boekdatum."""
        rmt = "<RmtInf><Ustrd>BEA Nr:AB12CD   Winkel Voorbeeld,PAS999 DD: 2026-03-02</Ustrd></RmtInf>"
        (t,) = parse(doc([ntry(rmtinf=rmt)]))
        self.assertEqual(t["date"], "2026-03-02")                # boekdatum is 2026-03-05
        self.assertEqual(t["tx_type"], "pin")


class Betalingskenmerk(unittest.TestCase):
    """#28: een gestructureerd kenmerk komt in de omschrijving, niet in de uid."""

    STRD = "<RmtInf><Strd><CdtrRefInf><Ref>1234567890123456</Ref></CdtrRefInf></Strd></RmtInf>"
    BEIDE = ("<RmtInf><Ustrd>Factuur maart</Ustrd>"
             "<Strd><CdtrRefInf><Ref>RF00539007547034</Ref></CdtrRefInf></Strd></RmtInf>")

    def test_alleen_kenmerk(self):
        (t,) = parse(doc([ntry(rmtinf=self.STRD)]))
        self.assertEqual(t["description"], "Betalingskenmerk 1234567890123456")

    def test_uid_gebruikt_het_kenmerk_niet(self):
        (met,) = parse(doc([ntry(rmtinf=self.STRD)]))
        (zonder,) = parse(doc([ntry(rmtinf="")]))
        self.assertEqual(met["uid"], zonder["uid"])

    def test_omschrijving_en_kenmerk(self):
        (t,) = parse(doc([ntry(rmtinf=self.BEIDE)]))
        self.assertEqual(t["description"], "Factuur maart  Betalingskenmerk RF00539007547034")

    def test_uid_gelijk_met_en_zonder_kenmerk_naast_omschrijving(self):
        (met,) = parse(doc([ntry(rmtinf=self.BEIDE)]))
        (zonder,) = parse(doc([ntry(rmtinf="<RmtInf><Ustrd>Factuur maart</Ustrd></RmtInf>")]))
        self.assertEqual(met["uid"], zonder["uid"])

    def test_kenmerk_niet_dubbel(self):
        rmt = ("<RmtInf><Ustrd>Kenmerk 1234567890123456</Ustrd>"
               "<Strd><CdtrRefInf><Ref>1234567890123456</Ref></CdtrRefInf></Strd></RmtInf>")
        (t,) = parse(doc([ntry(rmtinf=rmt)]))
        self.assertEqual(t["description"], "Kenmerk 1234567890123456")


class Verzamelboeking(unittest.TestCase):
    """#29: elk onderdeel met een eigen bedrag wordt een eigen transactie."""

    def drie(self, **kw):
        return batch("60.00", [part("Winkel A", "10.00", "E1"), part("Winkel B", "20.00", "E2"),
                               part("Winkel C", "30.00", "E3")], **kw)

    def test_drie_onderdelen(self):
        r = parse(self.drie())
        self.assertEqual([(t["counterparty"], t["amount"]) for t in r],
                         [("Winkel A", -1000), ("Winkel B", -2000), ("Winkel C", -3000)])
        self.assertEqual([t["description"] for t in r],
                         ["Betaling Winkel A", "Betaling Winkel B", "Betaling Winkel C"])
        self.assertEqual(len({t["uid"] for t in r}), 3)

    def test_onderdelen_in_losse_ntrydtls(self):
        self.assertEqual(len(parse(self.drie(separate=True))), 3)

    def test_bijschrijving_met_bedrag_direct_in_txdtls(self):
        r = parse(batch("30.00", [part("Klant A", "10.00", "E1", "amt", ind="CRDT"),
                                  part("Klant B", "20.00", "E2", "amt", ind="CRDT")], ind="CRDT"))
        self.assertEqual([(t["counterparty"], t["amount"]) for t in r], [("Klant A", 1000), ("Klant B", 2000)])

    def test_onderdeel_met_tegengesteld_teken(self):
        r = parse(batch("10.00", [part("Winkel A", "30.00", "E1", "amt", ind="DBIT"),
                                  part("Winkel B", "20.00", "E2", "amt", ind="CRDT")]))
        self.assertEqual([t["amount"] for t in r], [-3000, 2000])

    def test_terugboeking(self):
        # CdtDbtInd is de werkelijke richting, ook bij een terugboeking (#127)
        r = parse(batch("30.00", [part("Winkel A", "10.00", "E1"), part("Winkel B", "20.00", "E2")],
                        extra="<RvslInd>true</RvslInd>"))
        self.assertEqual([t["amount"] for t in r], [-1000, -2000])

    def test_twee_gelijke_onderdelen(self):
        r = parse(batch("10.00", [part("Winkel A", "5.00", "E1"), part("Winkel A", "5.00", "E1")]))
        self.assertEqual(len(r), 2)
        self.assertEqual(len({t["uid"] for t in r}), 2)

    def assert_niet_gesplitst(self, data, total):
        (t,) = parse(data)
        self.assertEqual(t["amount"], total)
        self.assertEqual(t["counterparty"], "Winkel A")

    def test_som_klopt_niet(self):
        self.assert_niet_gesplitst(batch("60.00", [part("Winkel A", "10.00", "E1"),
                                                   part("Winkel B", "20.00", "E2")]), -6000)

    def test_onderdeel_zonder_bedrag(self):
        self.assert_niet_gesplitst(batch("30.00", [part("Winkel A", "10.00", "E1"),
                                                   part("Winkel B", "", "E2", "geen")]), -3000)

    def test_onderdeel_in_vreemde_valuta(self):
        self.assert_niet_gesplitst(batch("30.00", [part("Winkel A", "10.00", "E1"),
                                                   part("Winkel B", "22.00", "E2", ccy="USD")]), -3000)

    def test_een_onderdeel_houdt_de_uid_van_een_gewone_boeking(self):
        (los,) = parse(doc([ntry(rmtinf="<RmtInf><Ustrd>Betaling Winkel A</Ustrd></RmtInf>")
                            .replace("Winkel Voorbeeld", "Winkel A")]))
        (een,) = parse(batch("10.00", [part("Winkel A", "10.00", "E1")]))
        self.assertEqual(los["uid"], een["uid"])


class Terugboeking(unittest.TestCase):
    """#127: CdtDbtInd geeft de werkelijke richting van de boeking; RvslInd
    zegt alleen dat het een terugboeking is. De tegenpartij is die van de
    oorspronkelijke boeking, zodat de terugboeking dezelfde categorie krijgt."""

    RVSL = "<RvslInd>true</RvslInd>"

    def incasso(self, ind="DBIT", extra=""):
        """Een incasso van Waterbedrijf Voorbeeld van onze rekening, of de
        terugboeking ervan."""
        details = ("<NtryDtls><TxDtls><Refs><EndToEndId>E9</EndToEndId><MndtId>M-0001</MndtId></Refs>"
                   "<RltdPties><Dbtr><Nm>Rekeninghouder Demo</Nm></Dbtr>"
                   "<DbtrAcct><Id><IBAN>%s</IBAN></Id></DbtrAcct>"
                   "<Cdtr><Nm>Waterbedrijf Voorbeeld</Nm><Id><OrgId><Othr><Id>NL00ZZZ000000000001</Id>"
                   "</Othr></OrgId></Id></Cdtr>"
                   "<CdtrAcct><Id><IBAN>NL00DEMO0000000099</IBAN></Id></CdtrAcct></RltdPties>"
                   "<RmtInf><Ustrd>Termijn maart</Ustrd></RmtInf></TxDtls></NtryDtls>" % IBAN)
        return ntry(amount="100.00", ind=ind, extra=extra, details=details)

    def test_bijschrijving_met_terugboeking_is_positief(self):
        (t,) = parse(doc([self.incasso("CRDT", self.RVSL)]))
        self.assertEqual(t["amount"], 10000)

    def test_rvslind_1_is_een_terugboeking(self):
        # xs:boolean kent naast true en false ook 1 en 0
        (t,) = parse(doc([self.incasso("CRDT", "<RvslInd>1</RvslInd>")]))
        self.assertEqual((t["amount"], t["counterparty"]), (10000, "Waterbedrijf Voorbeeld"))

    def test_rvslind_0_is_geen_terugboeking(self):
        (t,) = parse(doc([self.incasso("CRDT", "<RvslInd>0</RvslInd>")]))
        self.assertEqual((t["amount"], t["counterparty"]), (10000, "Rekeninghouder Demo"))

    def test_terugboeking_krijgt_de_vlag(self):
        # #153: RvslInd true of 1 geeft reversal 1; het type blijft dat van de boeking
        for extra, flag in ((self.RVSL, 1), ("<RvslInd>1</RvslInd>", 1), ("<RvslInd>false</RvslInd>", 0),
                            ("<RvslInd>0</RvslInd>", 0), ("", 0)):
            with self.subTest(extra=extra):
                (t,) = parse(doc([self.incasso("CRDT", extra)]))
                self.assertEqual((t["reversal"], t["tx_type"]), (flag, "incasso"))

    def test_vlag_zit_niet_in_de_uid(self):
        # #153: de vlag verandert de hash-invoer niet; incasso en terugboeking
        # houden de uid die ze sinds #127 hebben
        heen, terug = parse(doc([self.incasso("DBIT"), self.incasso("CRDT", self.RVSL)]))
        base = (IBAN, "2026-03-05")
        self.assertEqual(heen["uid"], "bank:" + parsers._hash(*base + (-10000, "Waterbedrijf Voorbeeld",
                                                                      "Termijn maart", "E9")))
        self.assertEqual(terug["uid"], "bank:" + parsers._hash(*base + (10000, "Waterbedrijf Voorbeeld",
                                                                       "Termijn maart", "E9")))
        self.assertEqual((heen["reversal"], terug["reversal"]), (0, 1))

    def test_afschrijving_met_terugboeking_is_negatief(self):
        (t,) = parse(doc([ntry(ind="DBIT", extra=self.RVSL)]))
        self.assertEqual(t["amount"], -1000)

    def test_tegenpartij_van_teruggeboekte_incasso_is_de_incassant(self):
        (t,) = parse(doc([self.incasso("CRDT", self.RVSL)]))
        self.assertEqual(t["counterparty"], "Waterbedrijf Voorbeeld")
        self.assertEqual(t["counterparty_iban"], "NL00DEMO0000000099")
        self.assertEqual(t["creditor_id"], "NL00ZZZ000000000001")
        self.assertEqual(t["tx_type"], "incasso")

    def test_tegenpartij_van_teruggeboekte_bijschrijving_is_de_betaler(self):
        details = ("<NtryDtls><TxDtls><Refs><EndToEndId>E8</EndToEndId></Refs>"
                   "<RltdPties><Dbtr><Nm>Klant Voorbeeld</Nm></Dbtr>"
                   "<DbtrAcct><Id><IBAN>NL00DEMO0000000088</IBAN></Id></DbtrAcct>"
                   "<Cdtr><Nm>Rekeninghouder Demo</Nm></Cdtr></RltdPties>"
                   "<RmtInf><Ustrd>Factuur 7</Ustrd></RmtInf></TxDtls></NtryDtls>")
        heen, terug = parse(doc([ntry(ind="CRDT", details=details),
                                 ntry(ind="DBIT", extra=self.RVSL, details=details)]))
        self.assertEqual([heen["amount"], terug["amount"]], [1000, -1000])
        self.assertEqual(terug["counterparty"], "Klant Voorbeeld")
        self.assertEqual(terug["counterparty_iban"], "NL00DEMO0000000088")

    def test_uid_van_terugboeking(self):
        # Alleen het bedrag in de uid verandert ten opzichte van vóór #127;
        # naam, omschrijving en kenmerk blijven dezelfde invoer.
        (t,) = parse(doc([self.incasso("CRDT", self.RVSL)]))
        self.assertEqual(t["uid"], "bank:" + parsers._hash(IBAN, "2026-03-05", 10000, "Waterbedrijf Voorbeeld",
                                                           "Termijn maart", "E9"))

    def test_uid_van_incasso_na_een_eerdere_terugboeking(self):
        # Eenmalig gevolg van #127. Vóór de reparatie had een terugboeking
        # hetzelfde negatieve bedrag als de incasso, en dus dezelfde
        # hash-invoer: de tweede in het bestand kreeg een volgnummer. Staat de
        # terugboeking vóór de incasso, dan kreeg de incasso de uid met
        # volgnummer 2. Nu verschilt het bedrag en krijgt elk de gewone uid;
        # de uid van de incasso verandert daardoor ook.
        terug, heen = parse(doc([self.incasso("CRDT", self.RVSL), self.incasso("DBIT")]))
        k = parsers._hash(IBAN, "2026-03-05", -10000, "Waterbedrijf Voorbeeld", "Termijn maart", "E9")
        self.assertEqual(heen["uid"], "bank:" + k)
        self.assertNotEqual(heen["uid"], "bank:" + parsers._hash(k, 2))   # de uid van vóór #127
        self.assertEqual(terug["uid"], "bank:" + parsers._hash(IBAN, "2026-03-05", 10000, "Waterbedrijf Voorbeeld",
                                                               "Termijn maart", "E9"))

    def test_incasso_en_terugboeking_vallen_tegen_elkaar_weg(self):
        heen, terug = parse(doc([self.incasso("DBIT"), self.incasso("CRDT", self.RVSL)]))
        self.assertEqual(heen["amount"] + terug["amount"], 0)
        for veld in ("counterparty", "counterparty_iban", "creditor_id", "mandate_id", "merchant_key"):
            self.assertEqual(heen[veld], terug[veld], veld)
        self.assertNotEqual(heen["uid"], terug["uid"])
        cz = engine.Categorizer(rules.catalog(), {}, {}, [IBAN], [])
        self.assertEqual(cz.categorize(heen), ("Water", "standaardregel"))
        self.assertEqual(cz.categorize(terug), ("Water", "standaardregel"))

    def test_verzamelboeking_met_terugboeking(self):
        onderdelen = [part("Winkel A", "10.00", "E1", dbtr="Rekeninghouder Demo"),
                      part("Winkel B", "20.00", "E2", dbtr="Rekeninghouder Demo")]
        heen = parse(batch("30.00", onderdelen))
        terug = parse(batch("30.00", onderdelen, ind="CRDT", extra=self.RVSL))
        self.assertEqual([(t["counterparty"], t["amount"]) for t in terug],
                         [("Winkel A", 1000), ("Winkel B", 2000)])
        self.assertEqual([a["amount"] + b["amount"] for a, b in zip(heen, terug)], [0, 0])
        self.assertEqual([t["merchant_key"] for t in heen], [t["merchant_key"] for t in terug])
        self.assertEqual([t["reversal"] for t in heen + terug], [0, 0, 1, 1])     # #153: elk onderdeel

    def test_verzamelboeking_met_terugboeking_en_onderdeel_met_eigen_teken(self):
        # Oorspronkelijk: per saldo € 10 af, waarvan € 30 af aan Winkel A en
        # € 20 bij van Klant B. De terugboeking draait elk onderdeel om.
        heen = parse(batch("10.00", [part("Winkel A", "30.00", "E1", "amt", ind="DBIT", dbtr="Rekeninghouder Demo"),
                                     part("Rekeninghouder Demo", "20.00", "E2", "amt", ind="CRDT", dbtr="Klant B")]))
        terug = parse(batch("10.00", [part("Winkel A", "30.00", "E1", "amt", ind="CRDT", dbtr="Rekeninghouder Demo"),
                                      part("Rekeninghouder Demo", "20.00", "E2", "amt", ind="DBIT", dbtr="Klant B")],
                            ind="CRDT", extra=self.RVSL))
        self.assertEqual([(t["counterparty"], t["amount"]) for t in heen], [("Winkel A", -3000), ("Klant B", 2000)])
        self.assertEqual([(t["counterparty"], t["amount"]) for t in terug], [("Winkel A", 3000), ("Klant B", -2000)])


class Amounts(unittest.TestCase):
    """#64: bedragen zonder float; meer dan twee decimalen wordt geweigerd."""

    BAL = ('<Bal><Tp><CdOrPrtry><Cd>CLBD</Cd></CdOrPrtry></Tp><Amt Ccy="EUR">%s</Amt>'
           "<CdtDbtInd>%s</CdtDbtInd><Dt><Dt>2026-03-31</Dt></Dt></Bal>")

    def test_xml_amount(self):
        for text, cents in [("10.00", 1000), ("10", 1000), ("10.5", 1050), ("0.01", 1),
                            ("1234.56", 123456), ("12.340", 1234), ("+5.00", 500), (".5", 50),
                            (" 7.25 ", 725), ("99999999.99", 9999999999), ("-250.00", -25000)]:
            self.assertEqual(parsers._xml_amount(text), cents, text)

    def test_xml_amount_without_rounding(self):
        # float(0.285) * 100 = 28.499...; zo ging het mis vóór #64
        for text in ("0.285", "1.005", "12.341", "0.0001", "-0.285"):
            with self.assertRaises(ValueError, msg=text) as ctx:
                parsers._xml_amount(text)
            self.assertIn("twee decimalen", str(ctx.exception))

    def test_xml_amount_too_large(self):
        with self.assertRaises(ValueError):
            parsers._xml_amount("99999999999999999999.00")

    def test_xml_amount_unreadable(self):
        for text in ("", None, ".", "1,00", "1.2.3", "abc", "--5.00", "1e3"):
            with self.assertRaises(ValueError, msg=repr(text)):
                parsers._xml_amount(text)

    def test_entry_with_three_decimals_refused(self):
        with self.assertRaises(parsers.ImportFout) as ctx:
            parse(doc([ntry(amount="10.005")]))
        self.assertIn(IBAN, str(ctx.exception))
        self.assertIn("twee decimalen", str(ctx.exception))

    def test_entry_too_large_refused(self):
        with self.assertRaises(parsers.ImportFout):
            parse(doc([ntry(amount="99999999999999999999.00")]))

    def test_entry_with_zero_as_third_decimal(self):
        (t,) = parse(doc([ntry(amount="10.250")]))
        self.assertEqual(t["amount"], -1025)

    def test_negative_entry_amount_reads_as_before(self):
        # Het schema kent geen minteken, maar main las het via float wel.
        (t,) = parse(doc([ntry(amount="-10.00", ind="CRDT")]))
        self.assertEqual(t["amount"], -1000)

    def test_unreadable_entry_amount_names_the_account(self):
        with self.assertRaises(parsers.ImportFout) as ctx:
            parse(doc([ntry(amount="")]))
        self.assertIn(IBAN, str(ctx.exception))

    def test_part_with_three_decimals_keeps_the_entry_whole(self):
        # Het totaal van de boeking klopt; alleen splitsen kan niet.
        (t,) = parse(batch("30.00", [part("Winkel A", "10.005", "E1"), part("Winkel B", "19.995", "E2")]))
        self.assertEqual(t["amount"], -3000)
        self.assertEqual(t["counterparty"], "Winkel A")

    def test_balance(self):
        (s,) = parsers.camt_balances(doc([self.BAL % ("1234.50", "DBIT")]))
        self.assertEqual(s["amount"], -123450)

    def test_negative_balance_reads_as_before(self):
        (s,) = parsers.camt_balances(doc([self.BAL % ("-250.00", "CRDT")]))
        self.assertEqual(s["amount"], -25000)

    def test_unreadable_balance_is_skipped(self):
        # Een saldo is een ijkpunt; de boekingen moeten gewoon door.
        good = self.BAL % ("10.00", "CRDT")
        for amount in ("100.005", "", "abc"):
            (s,) = parsers.camt_balances(doc([self.BAL % (amount, "CRDT"), good]))
            self.assertEqual(s["amount"], 1000, amount)

    def test_balance_debit_with_whitespace(self):
        (s,) = parsers.camt_balances(doc([self.BAL % ("10.00", "\n  DBIT\n")]))
        self.assertEqual(s["amount"], -1000)

    def test_balance_date_without_timezone(self):
        with_tz = self.BAL.replace("2026-03-31</Dt>", "2026-03-31+01:00</Dt>") % ("10.00", "CRDT")
        (s,) = parsers.camt_balances(doc([with_tz]))
        self.assertEqual(s["date"], "2026-03-31")

    def test_balance_date_from_dttm(self):
        dttm = self.BAL.replace("<Dt><Dt>2026-03-31</Dt></Dt>",
                                "<Dt><DtTm>2026-03-31T23:59:59+01:00</DtTm></Dt>") % ("10.00", "CRDT")
        (s,) = parsers.camt_balances(doc([dttm]))
        self.assertEqual(s["date"], "2026-03-31")

    def test_balance_in_other_currency_is_skipped(self):
        usd = self.BAL.replace('Ccy="EUR"', 'Ccy="USD"') % ("10.00", "CRDT")
        self.assertEqual(parsers.camt_balances(doc([usd])), [])

    def test_balance_with_empty_date_or_code_is_skipped(self):
        empty_date = self.BAL.replace("<Dt><Dt>2026-03-31</Dt></Dt>", "<Dt><Dt/></Dt>") % ("5.00", "CRDT")
        empty_code = self.BAL.replace("<Cd>CLBD</Cd>", "<Cd/>") % ("5.00", "CRDT")
        self.assertEqual(parsers.camt_balances(doc([empty_date, empty_code])), [])

if __name__ == "__main__":
    unittest.main()
