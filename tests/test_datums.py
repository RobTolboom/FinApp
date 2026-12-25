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


if __name__ == "__main__":
    unittest.main()
