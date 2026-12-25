"""Tests voor de American Express CSV-parser. Alle gegevens zijn verzonnen.

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))

import parsers  # noqa: E402


def csv_of(rows, ref=True):
    """Een export met de gegeven (datum, bedrag)-regels."""
    out = ["Datum,Omschrijving,Kaartlid,Rekening #,Bedrag,Referentie,Land\n"]
    for i, (date, amount) in enumerate(rows):
        out.append('%s,WINKEL VOORBEELD        UTRECHT,DEMO GEBRUIKER,XXXX-XXXXX0-00000,"%s",%s,NETHERLANDS\n'
                   % (date, amount, "'REF%04d'" % i if ref else ""))
    return "".join(out).encode()


def parse(rows, **kw):
    return parsers.parse_amex_csv(csv_of(rows, **kw))


class Basis(unittest.TestCase):
    def test_gewone_regel(self):
        (t,) = parse([("03/15/2026", "12,50")])
        self.assertEqual(t["amount"], -1250)          # Amex: positief is een uitgave
        self.assertEqual(t["date"], "2026-03-15")
        self.assertEqual(t["source"], "amex")
        self.assertEqual(t["counterparty"], "Winkel Voorbeeld")
        self.assertEqual(t["cardholder"], "Demo Gebruiker")
        self.assertEqual(t["country"], "NETHERLANDS")
        self.assertEqual(t["uid"], "amex:REF0000")

    def test_betaling_is_positief(self):
        (t,) = parse([("03/15/2026", "-100,00")])
        self.assertEqual(t["amount"], 10000)

    def test_zonder_referentie_krijgt_elke_regel_een_uid(self):
        a, b = parse([("03/15/2026", "12,50"), ("03/15/2026", "12,50")], ref=False)
        # letterlijk vastgelegd met de parser van vóór #130: deze uid's mogen
        # nooit veranderen, anders komen bestaande transacties opnieuw binnen
        self.assertEqual([a["uid"], b["uid"]], ["amex:42beb42c0076ee04a561", "amex:88d2ea8b64d94b39cba7"])

    def test_onbekend_formaat(self):
        with self.assertRaises(parsers.ImportFout):
            parsers.parse_amex_csv(b"a,b,c\n1,2,3\n")

    def test_leeg_bestand(self):
        with self.assertRaises(parsers.ImportFout):
            parsers.parse_amex_csv(b"Datum,Omschrijving,Bedrag\n")


def regels(*rows):
    """Een export met (bedrag, referentie)-regels op dezelfde dag."""
    return ("Datum,Omschrijving,Bedrag,Referentie\n" + "".join(
        "01/05/2026,CAFE VOORBEELD,\"%s\",'%s'\n" % row for row in rows)).encode()


class Referentie(unittest.TestCase):
    """#130: een referentie die twee keer voorkomt, laat geen bedrag wegvallen."""

    VOORBEELD = regels(("10,00", "REF1"), ("25,00", "REF1"))

    def setUp(self):
        import tempfile
        import app as finapp
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "test.db")
        self.store = finapp.Store(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def importeer(self, data):
        r = self.store.import_file("amex.csv", data)
        return r["added"], r["duplicates"]

    def database(self):
        import sqlite3
        c = sqlite3.connect(self.path)
        try:
            return dict(c.execute("SELECT uid, amount FROM transactions"))
        finally:
            c.close()

    def test_gedeelde_referentie_krijgt_uid_uit_inhoud(self):
        a, b = parsers.parse_amex_csv(self.VOORBEELD)
        self.assertNotEqual(a["uid"], b["uid"])
        self.assertNotIn("amex:REF1", (a["uid"], b["uid"]))
        self.assertEqual((a["ref_uid"], b["ref_uid"]), ("amex:REF1", "amex:REF1"))
        self.assertEqual([a["amount"], b["amount"]], [-1000, -2500])
        again = parsers.parse_amex_csv(self.VOORBEELD)
        self.assertEqual([t["uid"] for t in again], [a["uid"], b["uid"]])

    def test_unieke_referentie_houdt_haar_uid(self):
        txs = parse([("03/15/2026", "12,50"), ("03/16/2026", "7,00"), ("03/17/2026", "1,00")])
        self.assertEqual([t["uid"] for t in txs], ["amex:REF0000", "amex:REF0001", "amex:REF0002"])
        self.assertEqual([t["ref_uid"] for t in txs], [t["uid"] for t in txs])

    def test_voorbeeld_uit_het_issue(self):
        self.assertEqual(self.importeer(self.VOORBEELD), (2, 0))
        self.assertEqual(self.importeer(self.VOORBEELD), (0, 2))
        db = self.database()
        self.assertEqual(sorted(db.values()), [-2500, -1000])
        self.assertEqual(db["amex:REF1"], -1000)     # de eerste regel in het bestand

    def test_gelijke_regels_tellen_elk_een_keer(self):
        data = regels(*[("10,00", "REF1")] * 3)
        self.assertEqual(self.importeer(data), (3, 0))
        self.assertEqual(self.importeer(data), (0, 3))
        self.assertEqual(sorted(self.database().values()), [-1000] * 3)
        self.assertIn("amex:REF1", self.database())

    def test_oude_uid_en_daarna_een_andere_volgorde(self):
        # de database heeft € 10 als amex:REF1, zoals van vóór #130
        self.importeer(regels(("10,00", "REF1")))
        self.assertEqual(self.importeer(regels(("25,00", "REF1"), ("10,00", "REF1"))), (1, 1))
        db = self.database()
        self.assertEqual(sorted(db.values()), [-2500, -1000])
        self.assertEqual(db["amex:REF1"], -1000)

    def test_twee_exports_in_andere_volgorde(self):
        self.importeer(regels(("10,00", "REF1"), ("25,00", "REF1")))
        self.assertEqual(self.importeer(regels(("25,00", "REF1"), ("10,00", "REF1"))), (0, 2))
        db = self.database()
        self.assertEqual(sorted(db.values()), [-2500, -1000])
        self.assertEqual(sum(db.values()), -3500)

    def test_gedeeltelijk_overlappende_export(self):
        self.importeer(regels(("10,00", "REF1"), ("25,00", "REF1")))
        # € 10 staat niet meer in de nieuwe export, € 40 is nieuw
        self.assertEqual(self.importeer(regels(("40,00", "REF1"), ("25,00", "REF1"))), (1, 1))
        self.assertEqual(sorted(self.database().values()), [-4000, -2500, -1000])

    def test_andere_volgorde_met_alleen_een_ander_kaartlid(self):
        def export(*kaartleden):
            return ("Datum,Omschrijving,Kaartlid,Bedrag,Referentie\n" + "".join(
                "01/05/2026,CAFE VOORBEELD,%s,\"10,00\",'REF1'\n" % k for k in kaartleden)).encode()
        self.assertEqual(self.importeer(export("DEMO EEN", "DEMO TWEE")), (2, 0))
        self.assertEqual(self.importeer(export("DEMO TWEE", "DEMO EEN")), (0, 2))
        self.assertEqual(sorted(self.database().values()), [-1000, -1000])

    def test_eerder_gedeelde_referentie_nu_uniek_met_nieuw_bedrag(self):
        self.importeer(regels(("10,00", "REF1"), ("25,00", "REF1")))
        self.assertEqual(self.importeer(regels(("40,00", "REF1"))), (1, 0))
        self.assertEqual(sorted(self.database().values()), [-4000, -2500, -1000])

    def test_oude_beschadigde_omschrijving_wordt_herkend(self):
        import sqlite3
        def export(*bedragen):
            return ("Datum,Omschrijving,Bedrag,Referentie\n" + "".join(
                "01/05/2026,CAFÉ VOORBEELD,\"%s\",'REF1'\n" % b for b in bedragen)).encode("cp1252")
        # zoals de parser van vóór #130 het opsloeg: amex:REF1 met CAF +
        # vervangteken; de regel van € 10 wordt aan het bedrag herkend
        self.importeer(export("10,00"))
        c = sqlite3.connect(self.path)
        c.execute("UPDATE transactions SET description=? WHERE uid='amex:REF1'", ("CAF\ufffd VOORBEELD",))
        c.commit()
        c.close()
        self.assertEqual(self.importeer(export("25,00", "10,00")), (1, 1))
        db = self.database()
        self.assertEqual(sorted(db.values()), [-2500, -1000])
        self.assertEqual(db["amex:REF1"], -1000)

    def test_zelfde_referentie_en_bedrag_met_andere_datum_of_omschrijving_is_dubbel(self):
        # een anders gelezen datum (#32) of gewijzigde omschrijving geeft geen dubbele boeking
        self.importeer(regels(("10,00", "REF1")))
        anders = [
            b"Datum,Omschrijving,Bedrag,Referentie\n05/01/2026,CAFE VOORBEELD,\"10,00\",'REF1'\n",
            b"Datum,Omschrijving,Bedrag,Referentie\n01/05/2026,CAFE VOORBEELD AMSTERDAM,\"10,00\",'REF1'\n",
        ]
        for data in anders:
            with self.subTest(data=data):
                self.assertEqual(self.importeer(data), (0, 1))
        self.assertEqual(list(self.database().values()), [-1000])

    def test_zelfde_referentie_met_ander_bedrag_komt_binnen(self):
        self.importeer(regels(("10,00", "REF1")))
        self.assertEqual(self.importeer(regels(("40,00", "REF1"))), (1, 0))
        self.assertEqual(sorted(self.database().values()), [-4000, -1000])

    def test_zelfde_bestand_als_windows_1252_en_als_utf8(self):
        tekst = ("Datum,Omschrijving,Kaartlid,Bedrag,Referentie\n"
                 "01/05/2026,WINKEL VOORBEELD,DEMO GEBRUIKER,\"10,00\",'REF1'\n"
                 "01/05/2026,CAFÉ VOORBEELD,DÉMO GEBRUIKER,\"25,00\",'REF1'\n")
        self.assertEqual(self.importeer(tekst.encode("cp1252")), (2, 0))
        self.assertEqual(self.importeer(tekst.encode("utf-8")), (0, 2))
        self.assertEqual(sorted(self.database().values()), [-2500, -1000])

    def test_content_uid_hangt_niet_af_van_de_codering(self):
        # ook bij tekens die de oude lezing samenvoegt: é€ wordt daar één
        # vervangteken, en Ã© naast een É in een cp1252-bestand wordt é
        for naam in ("CAFÉ", "Café", "Brücke", "€ BAR", "é€ WINKEL", "Ã© CAFÉ", "ÉÉN"):
            tekst = ("Datum,Omschrijving,Bedrag,Referentie\n01/05/2026,%s,\"10,00\",'REF1'\n"
                     "01/05/2026,%s,\"25,00\",'REF1'\n") % (naam, naam)
            with self.subTest(naam=naam):
                a = [t["content_uid"] for t in parsers.parse_amex_csv(tekst.encode("cp1252"))]
                b = [t["content_uid"] for t in parsers.parse_amex_csv(tekst.encode("utf-8"))]
                self.assertEqual(a, b)

    def test_cp1252_dat_ook_geldige_utf8_is_wordt_als_utf8_gelezen(self):
        # bekende beperking: Ã© als cp1252 is precies de UTF-8 van é
        data = "Datum,Omschrijving,Bedrag,Referentie\n01/05/2026,Ã© WINKEL,\"10,00\",'REF1'\n"
        (t,) = parsers.parse_amex_csv(data.encode("cp1252"))
        self.assertEqual(t["description"], "é WINKEL")

    def test_verschillende_niet_ascii_tekens_blijven_verschillend(self):
        def export(*regels):
            return ("Datum,Omschrijving,Bedrag,Referentie\n" + "".join(
                "01/05/2026,%s,\"%s\",'REF1'\n" % r for r in regels)).encode("utf-8")
        self.importeer(export(("WINKEL VOORBEELD", "10,00"), ("ÜBER VOORBEELD", "25,00")))
        self.assertEqual(self.importeer(export(("ØBER VOORBEELD", "25,00"), ("WINKEL VOORBEELD", "10,00"))),
                         (1, 1))
        self.assertEqual(sum(self.database().values()), -6000)

    def test_herimport_van_windows_1252_bestand(self):
        import sqlite3
        data = ("Datum,Omschrijving,Kaartlid,Bedrag,Referentie\n"
                "01/05/2026,CAFÉ VOORBEELD,DÉMO GEBRUIKER,\"10,00\",\n"
                "01/05/2026,CAFÉ VOORBEELD,DÉMO GEBRUIKER,\"10,00\",\n"
                "02/05/2026,CRÈME VOORBEELD,DÉMO GEBRUIKER,\"7,50\",'REF2'\n"
                "03/05/2026,CAFÉ VOORBEELD,DÉMO GEBRUIKER,\"4,00\",'REF3'\n"
                "03/05/2026,CAFÉ VOORBEELD,DÉMO GEBRUIKER,\"6,00\",'REF3'\n").encode("cp1252")
        self.assertEqual(self.importeer(data), (5, 0))
        self.assertEqual(self.importeer(data), (0, 5))
        c = sqlite3.connect(self.path)
        teksten = c.execute("SELECT description || counterparty || cardholder FROM transactions").fetchall()
        c.close()
        self.assertFalse(any("\ufffd" in t for (t,) in teksten))


class Codering(unittest.TestCase):
    """#130: geen stil vervangen van tekens die niet als UTF-8 te lezen zijn."""

    def bestand(self, naam):
        return "Datum,Omschrijving,Bedrag,Referentie\n01/05/2026,%s,\"10,00\",'REF1'\n" % naam

    def test_utf8(self):
        (t,) = parsers.parse_amex_csv(self.bestand("CAFÉ VOORBEELD").encode("utf-8"))
        self.assertEqual(t["description"], "CAFÉ VOORBEELD")

    def test_utf8_met_bom(self):
        (t,) = parsers.parse_amex_csv(self.bestand("CAFÉ VOORBEELD").encode("utf-8-sig"))
        self.assertEqual(t["description"], "CAFÉ VOORBEELD")
        self.assertEqual(t["uid"], "amex:REF1")

    def test_windows_1252(self):
        (t,) = parsers.parse_amex_csv(self.bestand("CAFÉ VOORBEELD").encode("cp1252"))
        self.assertEqual(t["description"], "CAFÉ VOORBEELD")
        self.assertEqual(t["counterparty"], "Café Voorbeeld")

    def test_windows_1252_houdt_de_oude_uid(self):
        # letterlijk vastgelegd met de parser van vóór #130, die É als
        # vervangteken las: de uid blijft gelijk, de opgeslagen tekst klopt nu
        data = ("Datum,Omschrijving,Kaartlid,Bedrag\n"
                "01/05/2026,CAFÉ VOORBEELD,DÉMO GEBRUIKER,\"10,00\"\n").encode("cp1252")
        (t,) = parsers.parse_amex_csv(data)
        self.assertEqual(t["uid"], "amex:bac977afe7209c66efaa")
        self.assertEqual((t["description"], t["cardholder"]), ("CAFÉ VOORBEELD", "Démo Gebruiker"))

    def test_windows_1252_referentie_houdt_de_oude_uid(self):
        # een referentie met een niet-ASCII-teken (bij Amex niet gezien) houdt
        # om dezelfde reden de uid die de oude parser gaf, met het vervangteken
        data = self.bestand("CAFÉ VOORBEELD").replace("REF1", "RÉF1").encode("cp1252")
        (t,) = parsers.parse_amex_csv(data)
        self.assertEqual(t["uid"], "amex:R\ufffdF1")
        self.assertEqual(t["description"], "CAFÉ VOORBEELD")

    def test_onleesbare_bytes_geven_importfout(self):
        # 0x81 bestaat niet in Windows-1252 en is geen geldige UTF-8
        data = self.bestand("CAFE").encode("ascii").replace(b"CAFE", b"CAF\x81")
        with self.assertRaises(parsers.ImportFout) as cm:
            parsers.parse_amex_csv(data)
        self.assertIn("tekencodering", str(cm.exception))

    def test_vervangteken_in_bestand_geweigerd(self):
        data = self.bestand("CAF\ufffd VOORBEELD").encode("utf-8")
        with self.assertRaises(parsers.ImportFout):
            parsers.parse_amex_csv(data)


class Bedrag(unittest.TestCase):
    """#31: Nederlandse en Engelse notatie; bij twijfel weigeren."""

    GOED = [
        ("12,50", 1250), ("-12,50", -1250), ("1.234,56", 123456), ("1,234.56", 123456),
        ("1234,56", 123456), ("1234.56", 123456), ("1.234", 123400), ("1,234", 123400),
        ("1.234.567", 123456700), ("1,234,567.89", 123456789), ("1.234.567,8", 123456780),
        ("0,5", 50), ("7", 700), ("€ 12,50", 1250), ("0.99", 99), ("-0,01", -1),
        ("1234", 123400), ("", 0), ("19,99", 1999), ("4.10", 410),
    ]
    FOUT = ["1,2345", "12.3456", "1.234,567", "1,23,45", "1.2.3", "12,34.5,6", "abc", "1,234.567",
            "1..2", ",50", "1.23,45", "1234,567.89", "12,3456.78"]

    def test_leesbare_bedragen(self):
        for text, cents in self.GOED:
            with self.subTest(bedrag=text):
                self.assertEqual(parsers._amount(text), cents)

    def test_onleesbare_bedragen_geweigerd(self):
        for text in self.FOUT:
            with self.subTest(bedrag=text):
                with self.assertRaises(parsers.ImportFout):
                    parsers._amount(text)

    def test_elk_bedrag_in_nederlandse_notatie(self):
        # elk aantal centen heen en terug, zonder afrondingsverschil
        for cents in range(0, 300000, 7):
            text = "%d,%02d" % (cents // 100, cents % 100)
            if parsers._amount(text) != cents:
                self.fail("%s werd %s" % (text, parsers._amount(text)))

    def test_engelse_notatie_in_bestand(self):
        (t,) = parse([("03/15/2026", "1,234.56")])
        self.assertEqual(t["amount"], -123456)

    def test_onleesbaar_bedrag_breekt_import_af(self):
        with self.assertRaises(parsers.ImportFout) as cm:
            parse([("03/15/2026", "1,2345")])
        self.assertIn("1,2345", str(cm.exception))


class Datum(unittest.TestCase):
    """#32: de volgorde van dag en maand volgt uit het hele bestand."""

    def dates(self, rows):
        return [t["date"] for t in parse([(d, "1,00") for d in rows])]

    def test_maand_dag_vastgelegd_door_andere_regel(self):
        self.assertEqual(self.dates(["05/01/2026", "03/15/2026"]), ["2026-05-01", "2026-03-15"])

    def test_dag_maand_vastgelegd_door_andere_regel(self):
        self.assertEqual(self.dates(["05/01/2026", "15/03/2026"]), ["2026-01-05", "2026-03-15"])

    def test_zonder_waarde_boven_twaalf_geldt_maand_dag(self):
        self.assertEqual(self.dates(["05/01/2026", "02/03/2026"]), ["2026-05-01", "2026-02-03"])

    def test_beide_volgordes_door_elkaar_geweigerd(self):
        with self.assertRaises(parsers.ImportFout) as cm:
            self.dates(["15/03/2026", "03/15/2026"])
        self.assertIn("door elkaar", str(cm.exception))

    def test_streepjes_zijn_dag_maand(self):
        self.assertEqual(self.dates(["05-01-2026", "25-12-2025"]), ["2026-01-05", "2025-12-25"])

    def test_onleesbare_datum_geeft_melding(self):
        with self.assertRaises(parsers.ImportFout) as cm:
            self.dates(["2026-01-05"])
        self.assertIn("2026-01-05", str(cm.exception))

    def test_niet_bestaande_datum_geeft_melding(self):
        with self.assertRaises(parsers.ImportFout):
            self.dates(["02/30/2026"])


if __name__ == "__main__":
    unittest.main()
