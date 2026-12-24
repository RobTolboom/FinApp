"""Tests voor de bedragen per maand en per jaar van vaste lasten. Alle gegevens zijn verzonnen.

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import os
import sys
import unittest
from datetime import date, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))

import app  # noqa: E402
import engine  # noqa: E402

KIND = {"Huur & hypotheek": "expense"}


def monthly(amount, months, name="Verhuurder Voorbeeld", step=1, start=(2025, 1)):
    """Eén afschrijving per 'step' maanden, steeds op de eerste van de maand."""
    txs = []
    for i in range(months):
        m = start[1] - 1 + i * step
        txs.append({"uid": "%s-%d" % (name, i), "date": "%04d-%02d-01" % (start[0] + m // 12, m % 12 + 1),
                    "amount": -amount, "merchant_key": name.upper(), "counterparty": name,
                    "source": "bank", "account": ""})
    return txs


def every(days, amount, count, name="Verhuurder Voorbeeld"):
    """Eén afschrijving per vast aantal dagen."""
    first = date(2025, 1, 6)
    return [{"uid": "%s-%d" % (name, i), "date": (first + timedelta(days=days * i)).isoformat(),
             "amount": -amount, "merchant_key": name.upper(), "counterparty": name,
             "source": "bank", "account": ""} for i in range(count)]


def recurring(txs):
    cat_of = {t["uid"]: "Huur & hypotheek" for t in txs}
    results, _ = engine.find_recurring(txs, cat_of, KIND, {}, max(t["date"] for t in txs))
    return results


class BedragenTest(unittest.TestCase):
    def one(self, txs):
        results = recurring(txs)
        self.assertEqual(len(results), 1)
        return results[0]

    def check(self, txs, period, per_month, per_year):
        r = self.one(txs)
        self.assertEqual((r["period"], r["monthly"], r["yearly"]), (period, per_month, per_year))

    def test_maandelijks_is_twaalf_keer_per_jaar(self):
        self.check(monthly(115000, 12), "Maandelijks", 115000, 1380000)
        self.check(monthly(14215, 12), "Maandelijks", 14215, 170580)

    def test_tweemaandelijks(self):
        self.check(monthly(10000, 6, step=2), "Tweemaandelijks", 5000, 60000)

    def test_per_kwartaal(self):
        self.check(monthly(4560, 4, step=3), "Per kwartaal", 1520, 18240)

    def test_halfjaarlijks(self):
        self.check(monthly(10000, 4, step=6), "Halfjaarlijks", 1667, 20000)

    def test_jaarlijks(self):
        self.check(monthly(10000, 3, step=12), "Jaarlijks", 833, 10000)

    def test_wekelijks_en_tweewekelijks_gaan_via_dagen(self):
        # een jaar heeft 52,18 weken: 365,25 / 7
        self.check(every(7, 10000, 20), "Wekelijks", 43482, 521786)
        self.check(every(14, 10000, 12), "Tweewekelijks", 21741, 260893)

    def test_jaarbedrag_is_twaalf_keer_het_maandbedrag_bij_hele_centen(self):
        for amount in (115000, 5950, 1399, 1):
            r = self.one(monthly(amount, 12))
            self.assertEqual(r["yearly"], 12 * r["monthly"])

    def test_bedragen_zijn_hele_centen(self):
        r = self.one(monthly(3333, 4, step=3))
        self.assertIsInstance(r["monthly"], int)
        self.assertIsInstance(r["yearly"], int)
        self.assertEqual((r["monthly"], r["yearly"]), (1111, 13332))

    def test_keer_per_jaar(self):
        # #100: per_year uit de tabel met frequenties, en de sleutel van de tegenpartij
        for txs, per_year in ((monthly(1000, 12), 12), (monthly(1000, 6, step=2), 6),
                              (monthly(1000, 4, step=3), 4), (monthly(1000, 4, step=6), 2),
                              (monthly(1000, 3, step=12), 1), (every(7, 1000, 20), 365.25 / 7),
                              (every(14, 1000, 12), 365.25 / 14)):
            r = self.one(txs)
            self.assertAlmostEqual(r["per_year"], per_year)
            self.assertEqual(r["merchant_key"], "VERHUURDER VOORBEELD")


def year_end(txs, overrides=None, end_date=None, cats=None):
    """De vaste lasten per jaarultimo zoals GET /api/data ze geeft (#100)."""
    cat_of = {t["uid"]: (cats or {}).get(t["uid"], "Huur & hypotheek") for t in txs}
    return app.Store._recurring_year_end(txs, cat_of, KIND, overrides or {},
                                         end_date or max(t["date"] for t in txs))


def by_key(rows):
    return {r["key"]: r for r in rows}


class JaarultimoTest(unittest.TestCase):
    def test_jaren_voor_het_jaar_van_de_nieuwste_gegevens(self):
        res = year_end(monthly(1000, 30, start=(2023, 1)))     # t/m juni 2025
        self.assertEqual(sorted(res), ["2023", "2024"])

    def test_gestopt_en_nieuw(self):
        oud = monthly(1000, 18, name="Krant Voorbeeld", start=(2023, 1))       # t/m juni 2024
        nieuw = monthly(2000, 20, name="Muziekles Voorbeeld", start=(2024, 3))  # vanaf maart 2024
        res = year_end(oud + nieuw + monthly(500, 30, name="Huur Voorbeeld", start=(2023, 1)))
        y23, y24 = by_key(res["2023"]), by_key(res["2024"])
        self.assertTrue(y23["KRANT VOORBEELD"]["active"])
        self.assertFalse(y24["KRANT VOORBEELD"]["active"])
        self.assertNotIn("MUZIEKLES VOORBEELD", y23)
        self.assertTrue(y24["MUZIEKLES VOORBEELD"]["active"])
        self.assertEqual(y24["MUZIEKLES VOORBEELD"]["first"], "2024-03-01")

    def test_alleen_transacties_tot_de_peildatum(self):
        # een prijsstijging in 2025 telt niet mee in de stand van eind 2024
        txs = monthly(1000, 24, start=(2023, 1)) + monthly(1100, 6, start=(2025, 1))
        for i, t in enumerate(txs):
            t["uid"] = "t%d" % i
        r = by_key(year_end(txs)["2024"])["VERHUURDER VOORBEELD"]
        self.assertEqual((r["amount"], r["last"]), (1000, "2024-12-01"))

    def test_stille_rekening_houdt_een_last_niet_actief(self):
        # de laatste betaling op deze rekening was half oktober; zonder 31
        # december als peildatum zou de rekening 'nog lopen' en de last actief blijven
        stil = monthly(1000, 10, name="Sportschool Voorbeeld", start=(2024, 1))
        for t in stil:
            t["account"], t["date"] = "NL00STIL", t["date"][:8] + "15"
        loopt = monthly(500, 30, name="Huur Voorbeeld", start=(2023, 1))
        r = by_key(year_end(stil + loopt)["2024"])
        self.assertFalse(r["SPORTSCHOOL VOORBEELD"]["active"])
        self.assertTrue(r["HUUR VOORBEELD"]["active"])

    def test_maandlast_kort_na_de_laatste_betaling_nog_actief(self):
        # laatste betaling 10 november: op 31 december 51 dagen, binnen de termijn
        txs = monthly(1000, 11, start=(2024, 1))
        for t in txs:
            t["date"] = t["date"][:8] + "10"
        txs += monthly(500, 24, name="Huur Voorbeeld", start=(2024, 1))
        self.assertTrue(by_key(year_end(txs)["2024"])["VERHUURDER VOORBEELD"]["active"])

    def test_jaarlast_blijft_het_hele_jaar_actief(self):
        txs = monthly(12000, 2, step=12, name="Verzekering Voorbeeld", start=(2023, 3))   # mrt 2023 en mrt 2024
        txs += monthly(500, 30, name="Huur Voorbeeld", start=(2023, 1))
        r = by_key(year_end(txs)["2024"])["VERZEKERING VOORBEELD"]
        self.assertEqual((r["period"], r["active"], r["per_year"]), ("Jaarlijks", True, 1))

    def test_handmatige_keuze_geldt_ook_voor_eerdere_jaren(self):
        txs = monthly(1000, 30, start=(2023, 1))
        res = year_end(txs, overrides={"VERHUURDER VOORBEELD": "no"})
        self.assertEqual((res["2023"], res["2024"]), ([], []))

    def test_alleen_de_velden_voor_het_jaaroverzicht(self):
        r = year_end(monthly(1000, 30, start=(2023, 1)))["2024"][0]
        self.assertEqual(set(r), {"key", "merchant_key", "name", "category", "period", "amount", "monthly",
                                  "per_year", "active", "first", "last"})

    def test_opnieuw_actief(self):
        # een jaar niet betaald, daarna weer: actief, inactief, actief
        txs = monthly(1000, 12, start=(2022, 1)) + monthly(1000, 12, start=(2024, 1))
        for i, t in enumerate(txs):
            t["uid"] = "t%d" % i
        txs += monthly(500, 1, name="Huur Voorbeeld", start=(2025, 3))
        res = year_end(txs)
        self.assertEqual([by_key(res[y])["VERHUURDER VOORBEELD"]["active"] for y in ("2022", "2023", "2024")],
                         [True, False, True])

    def test_bedragclusters_houden_de_tegenpartij(self):
        # twee abonnementen bij dezelfde partij: twee sleutels, één merchant_key
        txs = monthly(999, 24, name="Apple Voorbeeld", start=(2023, 1)) + monthly(299, 24, name="Apple Voorbeeld", start=(2023, 1))
        for i, t in enumerate(txs):
            t["uid"] = "t%d" % i
        rows = year_end(txs + monthly(500, 1, name="Huur Voorbeeld", start=(2025, 3)))["2024"]
        apple = sorted((r["key"], r["merchant_key"]) for r in rows if r["merchant_key"] == "APPLE VOORBEELD")
        self.assertEqual(apple, [("APPLE VOORBEELD|2.99", "APPLE VOORBEELD"), ("APPLE VOORBEELD|9.99", "APPLE VOORBEELD")])

    def test_zonder_gegevens_leeg(self):
        self.assertEqual(app.Store._recurring_year_end([], {}, KIND, {}, None), {})


if __name__ == "__main__":
    unittest.main()
