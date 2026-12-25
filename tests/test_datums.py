"""Strikte datums op alle invoerpunten en Amex zonder bedrag (#124).

Een datum is precies JJJJ-MM-DD, bestaat echt en ligt tussen 1900 en 2200;
dezelfde regel als bij het terugzetten van een back-up. Op elke
Python-versie gelijk: vanaf 3.11 neemt fromisoformat ook 20261224 en
weekdatums aan. Alle gegevens zijn verzonnen.
"""
import os
import sys
import unittest
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "app"))

import parsers  # noqa: E402
from test_camt import doc, ntry  # noqa: E402
from test_invoer import PART, HttpBase  # noqa: E402

# Wat vóór #124 wel werd aangenomen (vanaf Python 3.11 of altijd), en nu niet
BAD_FORMS = ["20261224", "2026-W52-4", "2026-12-24T10:00", "2026-07-10T00:00:00+02:00", "2026-12-24 10:00",
             "2026-02-30", "2026-2-3", "gisteren", "\uff12\uff10\uff12\uff16-\uff11\uff12-\uff12\uff14"]
OUT_OF_RANGE = ["1899-12-31", "2201-01-01", "0099-01-01"]


class StrikteDatum(unittest.TestCase):
    def test_geldige_datums(self):
        for s in ("2026-12-24", "2024-02-29", "1900-01-01", "2200-12-31"):
            with self.subTest(s=s):
                self.assertEqual(parsers.strict_date(s), date.fromisoformat(s))
                self.assertTrue(parsers.valid_date(s))

    def test_andere_vormen_geweigerd(self):
        for s in BAD_FORMS + [" 2026-12-24", "2026-12-24\n", "", None, 20261224]:
            with self.subTest(s=s):
                self.assertIsNone(parsers.strict_date(s))
                self.assertFalse(parsers.valid_date(s))

    def test_grenzen(self):
        for s in OUT_OF_RANGE:
            with self.subTest(s=s):
                self.assertIsNotNone(parsers.strict_date(s))
                self.assertFalse(parsers.valid_date(s))


def parse(*ntrys):
    return parsers.parse_camt053(doc(list(ntrys)))


PIN = "<RmtInf><Ustrd>BEA Nr:AB12CD   Winkel Voorbeeld,PAS999 DD: %s</Ustrd></RmtInf>"


class CamtDatum(unittest.TestCase):
    # uid en datum zoals de parser van vóór #124 ze gaf: byte voor byte gelijk
    BEFORE = [
        ("<BookgDt><Dt>2026-03-05</Dt></BookgDt>", "", "bank:9658600c21b30ae732eb", "2026-03-05"),
        ("<BookgDt><Dt>2026-03-05+01:00</Dt></BookgDt>", "", "bank:9658600c21b30ae732eb", "2026-03-05"),
        ("<BookgDt><DtTm>2026-03-05T14:22:10+01:00</DtTm></BookgDt>", "", "bank:9658600c21b30ae732eb", "2026-03-05"),
        ("<ValDt><DtTm>2026-03-06T00:00:00</DtTm></ValDt>", "", "bank:77fabf29fef0825f731d", "2026-03-06"),
        # een boekdatum die niet op een datum lijkt: zoals altijd de valutadatum
        ("<BookgDt><Dt>5 maart</Dt></BookgDt><ValDt><Dt>2026-03-06</Dt></ValDt>", "",
         "bank:77fabf29fef0825f731d", "2026-03-06"),
        ("<BookgDt><Dt>2026-03-05</Dt></BookgDt>", PIN % "2026-03-02", "bank:c362587446b0a6194c18", "2026-03-02"),
    ]

    def test_uids_ongewijzigd(self):
        for when, rmt, uid, day in self.BEFORE:
            with self.subTest(when=when, rmt=rmt):
                (t,) = parse(ntry(date=when, rmtinf=rmt) if rmt else ntry(date=when))
                self.assertEqual((t["uid"], t["date"]), (uid, day))

    def test_onmogelijke_boekdatum_geweigerd(self):
        """Geen terugval op de valutadatum: dan zou de uid veranderen."""
        for d in ["2026-02-30", "1899-12-31", "\uff12\uff10\uff12\uff16-\uff10\uff13-\uff10\uff15"]:
            for when in ("<BookgDt><Dt>%s</Dt></BookgDt><ValDt><Dt>2026-03-06</Dt></ValDt>" % d,
                         "<BookgDt><DtTm>%sT10:00:00+01:00</DtTm></BookgDt>" % d,
                         "<ValDt><Dt>%s</Dt></ValDt>" % d):
                with self.subTest(when=when):
                    with self.assertRaises(parsers.ImportFout) as cm:
                        parse(ntry(), ntry(date=when))
                    self.assertIn("boekdatum", str(cm.exception))

    def test_onmogelijke_pindatum_wordt_de_boekdatum(self):
        (t,) = parse(ntry(rmtinf=PIN % "2026-02-30"))
        self.assertEqual((t["uid"], t["date"]), ("bank:594f0cd398b227db9f53", "2026-03-05"))

    BAL = ('<Bal><Tp><CdOrPrtry><Cd>CLBD</Cd></CdOrPrtry></Tp><Amt Ccy="EUR">10.00</Amt>'
           "<CdtDbtInd>CRDT</CdtDbtInd><Dt>%s</Dt></Bal>")

    def test_saldo_met_onmogelijke_datum_overgeslagen(self):
        bad = [self.BAL % "<Dt>2026-02-30</Dt>", self.BAL % "<DtTm>2026-02-30T23:59:59+01:00</DtTm>",
               self.BAL % "<Dt>2201-01-01</Dt>"]
        good = self.BAL % "<DtTm>2026-03-31T23:59:59+01:00</DtTm>"
        self.assertEqual([s["date"] for s in parsers.camt_balances(doc(bad + [good]))], ["2026-03-31"])


def amex(*rows):
    return ("Datum,Omschrijving,Bedrag\n" + "".join(r + "\n" for r in rows)).encode()


class AmexZonderBedrag(unittest.TestCase):
    def test_regel_zonder_bedrag_geweigerd(self):
        for row in ("01/05/2026,WINKEL VOORBEELD,", "01/05/2026,WINKEL VOORBEELD", '01/05/2026,WINKEL VOORBEELD," "',
                    '01/05/2026,WINKEL VOORBEELD,"\u20ac"', '01/05/2026,WINKEL VOORBEELD,"\u20ac\u00a0"'):
            with self.subTest(row=row):
                with self.assertRaises(parsers.ImportFout) as cm:
                    parsers.parse_amex_csv(amex('01/04/2026,CAFE VOORBEELD,"12,50"', row))
                self.assertEqual(str(cm.exception), "Regel 3 heeft geen bedrag; het bestand is niet geïmporteerd.")

    def test_bedrag_nul_mag(self):
        (t,) = parsers.parse_amex_csv(amex('01/05/2026,WINKEL VOORBEELD,"0,00"'))
        self.assertEqual(t["amount"], 0)

    def test_regel_zonder_datum_blijft_overgeslagen(self):
        (t,) = parsers.parse_amex_csv(amex(",LEGE REGEL,", '01/05/2026,WINKEL VOORBEELD,"1,00"'))
        self.assertEqual(t["date"], "2026-01-05")

    def test_jaartal_buiten_de_grenzen(self):
        with self.assertRaises(parsers.ImportFout) as cm:
            parsers.parse_amex_csv(amex('01/05/0099,WINKEL VOORBEELD,"1,00"'))
        self.assertIn("ligt niet tussen 1900 en 2200", str(cm.exception))


class Invoer(HttpBase):
    """Via de API: een 400 met een melding, en er verandert niets."""

    def test_vakantie(self):
        # het geval uit #124: met en zonder tijdzone gaf een TypeError, dus een 500
        cases = [("2026-07-01", "2026-07-10T00:00:00+02:00")]
        cases += [(s, "2026-07-10") for s in BAD_FORMS + OUT_OF_RANGE + [""]]
        cases += [("2026-07-01", s) for s in BAD_FORMS + OUT_OF_RANGE]
        for start, end in cases:
            with self.subTest(start=start, end=end):
                self.assertRegex(self.bad("/api/vacations", {"name": "Zomer", "start": start, "end": end}),
                                 r"^De (begin|eind)datum (is geen geldige datum|ligt tussen .+)$")
        self.assertEqual(self.bad("/api/vacations", {"start": "2026-07-10", "end": "2026-07-01"}),
                         "Geef een geldige begin- en einddatum op")
        self.assertEqual(self.table("vacations")["vacations"], [])
        self.ok("/api/vacations", {"name": "Zomer", "start": " 2026-07-01 ", "end": "2026-07-01"})
        self.assertEqual([v[2:] for v in self.table("vacations")["vacations"]], [("2026-07-01", "2026-07-01")])

    def test_vermogen(self):
        for d in BAD_FORMS + OUT_OF_RANGE:
            with self.subTest(d=d):
                self.assertIn("De datum", self.bad("/api/assets", {"action": "add", "name": "Spaarpot",
                                                                  "side": "bezit", "value": "10", "date": d}))
                self.assertIn("De datum", self.bad("/api/assets", {"action": "add", "name": "Spaarpot",
                                                                  "side": "bezit", "value": "", "date": d}))
        self.assertEqual(self.table("assets", "valuations"), {"assets": [], "valuations": []})
        aid = self.ok("/api/assets", {"action": "add", "name": "Spaarpot", "side": "bezit", "value": "10",
                                      "date": ""})["id"]
        before = self.table("valuations")
        self.assertEqual(before["valuations"], [(aid, date.today().isoformat(), 1000)])
        for d in BAD_FORMS + OUT_OF_RANGE:
            with self.subTest(d=d):
                self.assertIn("De datum", self.bad("/api/assets", {"action": "value", "id": aid,
                                                                  "value": "20", "date": d}))
        self.assertEqual(self.table("valuations"), before)

    def test_hypotheek(self):
        self.ok("/api/mortgage", PART)
        pid = self.table("mortgage_parts")["mortgage_parts"][0][0]
        before = self.table("mortgage_parts", "mortgage_rates", "mortgage_corrections")
        for d in BAD_FORMS:
            for body in (dict(PART, start=d), dict(PART, action="update_part", id=pid, start=d),
                         {"action": "add_rate", "id": pid, "date": d, "rate": "4"},
                         {"action": "add_corr", "id": pid, "date": d, "balance": "900"}):
                with self.subTest(body=body):
                    self.assertTrue(self.bad("/api/mortgage", body).endswith("is geen geldige datum"))
        self.assertEqual(self.table("mortgage_parts", "mortgage_rates", "mortgage_corrections"), before)

    def test_import_slaat_niets_op(self):
        for raw, msg in ((amex('01/04/2026,CAFE VOORBEELD,"12,50"', "01/05/2026,WINKEL VOORBEELD,"),
                          "Regel 3 heeft geen bedrag"),
                         (doc([ntry(), ntry(date="<BookgDt><Dt>2026-02-30</Dt></BookgDt>")]), "boekdatum")):
            with self.subTest(msg=msg):
                self.assertIn(msg, self.bad("/api/import", raw=raw))
        self.assertEqual(self.table("imports", "balances")["imports"], [])
        self.assertEqual([t[0] for t in self.table("transactions")["transactions"]], ["t1"])


if __name__ == "__main__":
    unittest.main()
