"""Tests voor de hypotheekberekening. Alle gegevens zijn verzonnen.

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import itertools
import json
import os
import random
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))

import app  # noqa: E402
import mortgage  # noqa: E402


def part(kind="annuitair", principal=20000000, rate=4.0, term=360, start="2024-01-15"):
    return {"principal": principal, "rate": rate, "term_months": term, "start": start, "kind": kind}


def corr(date, balance):
    return {"date": date, "balance": balance}


def row(sched, month):
    return next(r for r in sched if r["month"] == month)


class Schema(unittest.TestCase):
    def test_annuitair(self):
        s = mortgage.schedule(part())
        self.assertEqual(len(s), 360)
        self.assertEqual(s[0]["month"], "2024-02")            # eerste termijn in de maand na de ingangsdatum
        self.assertEqual(s[0]["interest"], 66667)             # 200.000 x 4% / 12
        self.assertEqual(s[-1]["balance"], 0)
        # de termijn (rente plus aflossing) is elke maand 954,83, op een cent
        # afronding na omdat rente en aflossing los worden afgerond
        payments = {r["interest"] + r["repayment"] for r in s}
        self.assertTrue(payments <= {95482, 95483, 95484}, payments)
        self.assertLess(s[0]["repayment"], s[-1]["repayment"])

    def test_lineair(self):
        s = mortgage.schedule(part("lineair", principal=12000000, term=120))
        self.assertEqual(len(s), 120)
        self.assertTrue(all(r["repayment"] == 100000 for r in s))
        self.assertEqual(s[0]["interest"], 40000)
        self.assertEqual(s[-1]["balance"], 0)

    def test_aflossingsvrij(self):
        s = mortgage.schedule(part("aflossingsvrij", principal=5000000, rate=3.0, term=24))
        self.assertEqual(len(s), 24)
        self.assertTrue(all(r["repayment"] == 0 and r["balance"] == 5000000 and r["interest"] == 12500 for r in s))

    def test_renteloos(self):
        s = mortgage.schedule(part(principal=1200000, rate=0.0, term=12))
        self.assertTrue(all(r["repayment"] == 100000 and r["interest"] == 0 for r in s))

    def test_rentewijziging_geldt_vanaf_die_maand(self):
        p = part("aflossingsvrij", principal=12000000, rate=4.0, term=24)
        s = mortgage.schedule(p, [{"date": "2024-07-01", "rate": 2.0}])
        self.assertEqual(row(s, "2024-06")["interest"], 40000)
        self.assertEqual(row(s, "2024-07")["interest"], 20000)

    def test_zonder_correctie_geen_extra(self):
        self.assertTrue(all(r["extra"] == 0 for r in mortgage.schedule(part())))

    def test_restschuld_per_maand(self):
        p = part()
        s = mortgage.schedule(p)
        self.assertIsNone(mortgage.balance_at(p, s, "2023-12"))            # voor de ingangsdatum
        self.assertEqual(mortgage.balance_at(p, s, "2024-01"), 20000000)   # startmaand: de hoofdsom
        self.assertEqual(mortgage.balance_at(p, s, "2024-02"), s[0]["balance"])
        self.assertEqual(mortgage.balance_at(p, s, "2060-01"), 0)          # na de looptijd


class KleineRente(unittest.TestCase):
    """Een heel kleine rente in de annuïteitenberekening (#65): onder een maandrente
    van 1e-9 telt hij als nulrente, daarboven geldt de gewone formule."""

    def test_net_boven_de_grens_van_een_deling_door_nul(self):
        # vlak boven 1 + i == 1 gaf de formule een restschuld van 2.430,82
        p = part(principal=10000000, rate=1.4e-13, term=360)
        self.assertEqual(mortgage.schedule(p)[-1]["balance"], 0)
        self.assertEqual(mortgage.schedule(p), mortgage.schedule(dict(p, rate=0.0)))
        s = mortgage.schedule(part(principal=10000000, rate=3.85, term=360), [{"date": "2026-01-01", "rate": 1.4e-13}])
        self.assertEqual(len(s), 360)
        self.assertEqual(s[-1]["balance"], 0)

    def test_kleinste_invoerbare_rente_volgt_de_formule(self):
        p = part(principal=10000000, rate=0.0001, term=360)
        self.assertGreater(0.0001 / 100 / 12, 1e-9)
        s = mortgage.schedule(p)
        self.assertEqual(len(s), 360)
        self.assertEqual(s[-1]["balance"], 0)
        self.assertEqual(mortgage.schedule(p, [{"date": "2026-01-01", "rate": 0.0001}])[-1]["balance"], 0)

    def test_gewone_rente_ongewijzigd(self):
        # vaste waarden van vóór de drempel
        s = mortgage.schedule(part(principal=10000000, rate=3.85, term=360))
        self.assertEqual(len(s), 360)
        expected = {
            0: {"month": "2024-02", "interest": 32083, "repayment": 14797, "extra": 0, "balance": 9985203},
            1: {"month": "2024-03", "interest": 32036, "repayment": 14845, "extra": 0, "balance": 9970358},
            59: {"month": "2029-01", "interest": 29005, "repayment": 17876, "extra": 0, "balance": 9022660},
            179: {"month": "2039-01", "interest": 20627, "repayment": 26254, "extra": 0, "balance": 6402791},
            358: {"month": "2053-12", "interest": 299, "repayment": 46581, "extra": 0, "balance": 46731},
            359: {"month": "2054-01", "interest": 150, "repayment": 46731, "extra": 0, "balance": 0},
        }
        for k, row in expected.items():
            self.assertEqual(s[k], row)
        self.assertEqual(sum(r["interest"] for r in s), 6877102)


class Correctie(unittest.TestCase):
    def test_correctie_halverwege(self):
        p = part()
        c = [corr("2026-06-30", 18000000)]
        s = mortgage.schedule(p, (), c)
        self.assertEqual(row(s, "2026-06")["balance"], 18000000)
        self.assertEqual(row(s, "2026-07")["interest"], 60000)             # 180.000 x 4% / 12
        self.assertEqual(s[-1]["balance"], 0)
        self.assertEqual(s[-1]["month"], "2054-01")                        # looptijd blijft gelijk

    def test_in_de_startmaand_is_de_beginstand(self):
        """#33"""
        p = part()
        expected = mortgage.schedule(part(principal=19000000))
        for date in ("2024-01-20", "2024-01-01", "2024-01-31"):
            with self.subTest(datum=date):
                c = [corr(date, 19000000)]
                s = mortgage.schedule(p, (), c)
                self.assertEqual(s, expected)
                self.assertEqual(s[0]["interest"], 63333)                  # 190.000 x 4% / 12
                self.assertEqual(mortgage.balance_at(p, s, "2024-01", c), 19000000)

    def test_voor_de_startmaand_telt_niet(self):
        # bijvoorbeeld 2014 getikt in plaats van 2024: de cijfers veranderen niet
        p = part()
        for date in ("2023-12-31", "2014-06-30"):
            with self.subTest(datum=date):
                c = [corr(date, 15000000)]
                s = mortgage.schedule(p, (), c)
                self.assertEqual(s, mortgage.schedule(p))
                self.assertEqual(mortgage.balance_at(p, s, "2024-01", c), 20000000)

    def test_voor_de_ingangsdatum_nog_geen_restschuld(self):
        self.assertIsNone(mortgage.balance_at(part(), [], "2023-12", [corr("2023-11-30", 19000000)]))

    def test_laatste_correctie_in_de_startmaand_telt(self):
        c = [corr("2023-10-01", 18000000), corr("2024-01-05", 19000000), corr("2024-01-10", 19500000)]
        self.assertEqual(mortgage.schedule(part(), (), c), mortgage.schedule(part(principal=19500000)))

    def test_lineair_stap_volgt_de_beginstand(self):
        s = mortgage.schedule(part("lineair", term=120), (), [corr("2024-01-20", 12000000)])
        self.assertEqual(s[0]["repayment"], 100000)
        self.assertEqual(len(s), 120)
        self.assertEqual(s[-1]["balance"], 0)

    def test_lineair_na_correctie(self):
        """#133: na een correctie wordt de restschuld gelijk verdeeld over de
        resterende termijnen. 12.000 euro, 6% (0,5% per maand), 12 maanden:
        1.000 euro aflossing per maand. Na de derde termijn (2024-04) zou de
        restschuld 9.000 zijn; de correctie zet die op 6.300, dus 2.700 extra.
        Daarna 6.300 / 9 resterende termijnen = 700 per maand."""
        s = mortgage.schedule(part("lineair", principal=1200000, rate=6.0, term=12), (), [corr("2024-04-30", 630000)])
        apr = row(s, "2024-04")
        self.assertEqual((apr["interest"], apr["repayment"], apr["extra"], apr["balance"]), (5000, 100000, 270000, 630000))
        may = row(s, "2024-05")
        self.assertEqual(may["interest"], 3150)                            # 6.300 x 0,5%
        self.assertEqual(may["repayment"], 70000)
        self.assertEqual(may["balance"], 560000)
        self.assertTrue(all(r["repayment"] == 70000 for r in s[3:]))
        self.assertEqual(len(s), 12)
        self.assertEqual((s[-1]["month"], s[-1]["balance"]), ("2025-01", 0))  # looptijd blijft gelijk

    def test_vroege_en_latere_correctie_samen(self):
        p = part()
        c = [corr("2024-01-20", 19000000), corr("2025-01-31", 18000000)]
        s = mortgage.schedule(p, (), c)
        self.assertEqual(mortgage.balance_at(p, s, "2024-01", c), 19000000)
        self.assertEqual(mortgage.balance_at(p, s, "2025-01", c), 18000000)

    def test_correctie_in_de_startmaand_is_geen_extra_aflossing(self):
        s = mortgage.schedule(part(), (), [corr("2024-01-20", 19000000)])
        self.assertTrue(all(r["extra"] == 0 for r in s))

    def test_na_de_looptijd(self):
        p = part(principal=1200000, rate=0.0, term=12)
        c = [corr("2025-06-30", 500000)]
        s = mortgage.schedule(p, (), c)
        self.assertEqual(mortgage.balance_at(p, s, "2025-05", c), 0)
        self.assertEqual(mortgage.balance_at(p, s, "2025-07", c), 500000)

    def test_na_volledig_aflossen_binnen_de_looptijd(self):
        p = part(principal=1200000, rate=0.0, term=12)
        c = [corr("2024-04-30", 0), corr("2024-08-31", 300000)]
        s = mortgage.schedule(p, (), c)
        self.assertEqual(mortgage.balance_at(p, s, "2024-06", c), 0)
        self.assertEqual(mortgage.balance_at(p, s, "2024-08", c), 300000)
        self.assertEqual((s[-1]["month"], s[-1]["balance"]), ("2025-01", 0))

    def test_einde_blijft_het_einde_van_de_looptijd(self):
        p = part(principal=1200000, term=12)
        s = mortgage.schedule(p, (), [corr("2026-06-30", 500000)])
        self.assertEqual(s[-1]["month"], "2026-06")                        # rij voor de correctie
        self.assertEqual(mortgage.end_month(p, s), "2025-01")              # contract loopt niet langer

    def test_einde_bij_eerder_aflossen(self):
        p = part(principal=1200000, rate=0.0, term=12)
        self.assertEqual(mortgage.end_month(p, mortgage.schedule(p, (), [corr("2024-04-30", 0)])), "2024-04")
        self.assertEqual(mortgage.end_month(p, mortgage.schedule(p)), "2025-01")
        self.assertIsNone(mortgage.end_month(p, []))

    def test_afgelost_zonder_latere_correctie_stopt_het_schema(self):
        p = part(principal=1200000, rate=0.0, term=12)
        s = mortgage.schedule(p, (), [corr("2024-04-30", 0)])
        self.assertEqual(s[-1]["month"], "2024-04")

    def test_aflossingsvrij_na_de_looptijd(self):
        p = part("aflossingsvrij", principal=5000000, term=24)
        c = [corr("2027-03-31", 2000000)]
        s = mortgage.schedule(p, (), c)
        self.assertEqual(mortgage.balance_at(p, s, "2027-02", c), 5000000)
        self.assertEqual(mortgage.balance_at(p, s, "2027-04", c), 2000000)


class CorrectieInvoer(unittest.TestCase):
    """Correcties via /api/mortgage, zoals de app ze opslaat en teruggeeft."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.store = app.Store(os.path.join(self.dir.name, "finapp.db"))
        self.store.mortgage_action({"action": "add_part", "name": "Leningdeel 1", "principal": "12000",
                                    "rate": "4", "years": "1", "start": "2024-01-15", "kind": "annuitair"})
        self.id = self.parts()[0]["id"]

    def parts(self):
        return self.store.data()["mortgage"]["parts"]

    def add(self, date, balance="5000"):
        self.store.mortgage_action({"action": "add_corr", "id": self.id, "date": date, "balance": balance})

    def test_voor_de_ingangsdatum_geweigerd(self):
        with self.assertRaises(ValueError) as ctx:
            self.add("2014-01-31")
        self.assertEqual(str(ctx.exception), "Een correctie kan niet vóór de ingangsdatum van het leningdeel liggen")
        self.assertEqual(self.parts()[0]["corrections"], [])

    def test_in_de_startmaand_toegestaan(self):
        self.add("2024-01-01", "11000")
        self.assertEqual(self.parts()[0]["corrections"], [{"date": "2024-01-01", "balance": 1100000}])

    def test_onbekend_leningdeel(self):
        with self.assertRaises(ValueError) as ctx:
            self.store.mortgage_action({"action": "add_corr", "id": self.id + 1, "date": "2024-06-30",
                                        "balance": "5000"})
        self.assertEqual(str(ctx.exception), "Dit leningdeel bestaat niet meer; ververs de pagina")

    def test_einddatum_na_correctie_na_de_looptijd(self):
        self.add("2026-06-30")
        self.assertEqual(self.parts()[0]["end_month"], "2025-01")


class ExtraAflossing(unittest.TestCase):
    """#34: het verschil door een correctie telt als aflossing in die maand."""

    def setUp(self):
        self.p = part()
        self.basis = mortgage.schedule(self.p)
        self.voor = row(self.basis, "2025-06")["balance"]

    def test_extra_in_de_maand_van_de_correctie(self):
        s = mortgage.schedule(self.p, (), [corr("2025-06-30", self.voor - 1000000)])
        r = row(s, "2025-06")
        self.assertEqual(r["extra"], 1000000)
        self.assertEqual(r["repayment"], row(self.basis, "2025-06")["repayment"])
        self.assertTrue(all(x["extra"] == 0 for x in s if x["month"] != "2025-06"))

    def test_jaartotaal_is_de_daling_van_de_restschuld(self):
        c = [corr("2025-06-30", self.voor - 1000000)]
        s = mortgage.schedule(self.p, (), c)
        total = sum(r["repayment"] + r["extra"] for r in s if r["month"][:4] == "2025")
        drop = mortgage.balance_at(self.p, s, "2024-12", c) - mortgage.balance_at(self.p, s, "2025-12", c)
        self.assertLessEqual(abs(total - drop), 12)            # hoogstens een cent afronding per maand

    def test_correctie_omhoog_is_negatief(self):
        s = mortgage.schedule(self.p, (), [corr("2025-06-30", self.voor + 250000)])
        self.assertEqual(row(s, "2025-06")["extra"], -250000)


class JaarVelden(unittest.TestCase):
    """#100: rente en aflossing per maand in GET /api/data, voor het
    Jaaroverzicht. Ze volgen het schema van alle leningdelen samen."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.store = app.Store(os.path.join(self.dir.name, "finapp.db"))

    def add_part(self, start, principal="200000", kind="annuitair"):
        self.store.mortgage_action({"action": "add_part", "name": "Deel", "principal": principal,
                                    "rate": "4", "years": "30", "start": start, "kind": kind})
        return self.store.data()["mortgage"]["parts"][-1]["id"]

    def test_zonder_leningdelen_lege_velden(self):
        m = self.store.data()["mortgage"]
        self.assertEqual((m["interest_by_month"], m["repaid_by_month"]), ({}, {}))

    def test_jaarsom_gelijk_aan_dit_jaar_van_de_leningdelen(self):
        self.add_part("2020-03-01")
        self.add_part("2023-09-15", principal="50000", kind="lineair")
        m = self.store.data()["mortgage"]
        yr = time.strftime("%Y")
        self.assertEqual(sum(v for k, v in m["interest_by_month"].items() if k[:4] == yr),
                         sum(p["interest_year"] for p in m["parts"]))
        self.assertEqual(sum(v for k, v in m["repaid_by_month"].items() if k[:4] == yr),
                         sum(p["repayment_year"] for p in m["parts"]))

    def test_rente_over_de_hele_looptijd(self):
        # ook maanden na vandaag: de rente over een heel lopend jaar
        self.add_part("2020-03-01")
        months = sorted(self.store.data()["mortgage"]["interest_by_month"])
        self.assertEqual((months[0], months[-1], len(months)), ("2020-04", "2050-03", 360))

    def test_aflossing_met_correcties_in_beide_richtingen(self):
        pid = self.add_part("2020-03-01")
        p = part(principal=20000000, rate=4.0, start="2020-03-01")
        basis = mortgage.schedule(p)
        lager = row(basis, "2021-06")["balance"] - 1000000     # extra aflossing van 10.000
        self.store.mortgage_action({"action": "add_corr", "id": pid, "date": "2021-06-30", "balance": str(lager / 100)})
        s = mortgage.schedule(p, (), [corr("2021-06-30", lager)])
        hoger = row(s, "2022-02")["balance"] + 300000           # restschuld 3.000 omhoog
        self.store.mortgage_action({"action": "add_corr", "id": pid, "date": "2022-02-28", "balance": str(hoger / 100)})
        rep = self.store.data()["mortgage"]["repaid_by_month"]
        s = mortgage.schedule(p, (), [corr("2021-06-30", lager), corr("2022-02-28", hoger)])
        self.assertEqual(rep["2021-06"], row(s, "2021-06")["repayment"] + 1000000)
        self.assertEqual(rep["2022-02"], row(s, "2022-02")["repayment"] - 300000)
        self.assertLess(rep["2022-02"], 0)                      # netto negatief: de restschuld steeg

    def test_twee_leningdelen_opgeteld(self):
        self.add_part("2020-03-01")
        self.add_part("2020-03-01", principal="100000")
        m = self.store.data()["mortgage"]
        a = mortgage.schedule(part(principal=20000000, rate=4.0, start="2020-03-01"))
        b = mortgage.schedule(part(principal=10000000, rate=4.0, start="2020-03-01"))
        self.assertEqual(m["interest_by_month"]["2024-01"], row(a, "2024-01")["interest"] + row(b, "2024-01")["interest"])


class JaarultimoMetSplitsing(unittest.TestCase):
    """#100: de vaste lasten per jaarultimo in GET /api/data, met de
    hypotheektermijn gesplitst in rente en aflossing (demogegevens)."""

    @classmethod
    def setUpClass(cls):
        import subprocess
        cls.dir = tempfile.TemporaryDirectory()
        demo = os.path.join(cls.dir.name, "demo")
        root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
        subprocess.run([sys.executable, os.path.join(root, "tools", "demo_data.py"), "--uit", demo,
                        "--maanden", "36", "--eind", "2026-11-30", "--seed", "42"], check=True, capture_output=True)
        cls.store = app.Store(os.path.join(cls.dir.name, "finapp.db"))
        for f in sorted(os.listdir(demo)):
            with open(os.path.join(demo, f), "rb") as fh:
                cls.store.import_file(f, fh.read())
        cls.store.mortgage_action({"action": "add_part", "name": "Deel 1", "principal": "250000",
                                   "rate": "3,5", "years": "30", "start": "2023-06-01", "kind": "annuitair"})

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def data(self, split):
        self.store.mortgage_action({"action": "settings", "split": split, "match": "WOONSTICHTING"})
        return self.store.data()

    def housing(self, d, year):
        return [r for r in d["recurring_year_end"][year] if "WOONSTICHTING" in r["merchant_key"].upper()]

    def test_geen_aflossing_als_vaste_last(self):
        d = self.data(True)
        for rows in d["recurring_year_end"].values():
            self.assertFalse([r for r in rows if r["category"] == "Aflossing hypotheek"])

    def test_met_splitsing_alleen_de_rente(self):
        aan, uit = self.housing(self.data(True), "2025"), self.housing(self.data(False), "2025")
        self.assertEqual(len(aan), 1)
        self.assertEqual(len(uit), 1)
        self.assertLess(aan[0]["amount"], uit[0]["amount"])
        self.assertEqual(aan[0]["key"], uit[0]["key"])

    def test_huidige_groepen_veranderen_niet(self):
        d = self.data(True)
        saved = app.Store.__dict__["_recurring_year_end"]
        app.Store._recurring_year_end = staticmethod(lambda *a: {})
        try:
            zonder = self.store.data()
        finally:
            app.Store._recurring_year_end = saved
        self.assertEqual({t["uid"]: t["group"] for t in d["transactions"]},
                         {t["uid"]: t["group"] for t in zonder["transactions"]})
        self.assertEqual(d["recurring"], zonder["recurring"])


# (termijn, aflossing) per leningdeel; C is aflossingsvrij
A, B, C = (60000, 20000), (40000, 15000), (50000, 0)
TERMS = {"2026-03": [A, B, C]}


def split(payments, terms=TERMS):
    return mortgage.split_repayments(payments, terms)


class Splitsing(unittest.TestCase):
    """#35: elke afschrijving krijgt de aflossing van haar eigen leningdelen."""

    def maart(self, payments, terms=TERMS):
        return split({"2026-03": payments}, terms)["2026-03"]

    def test_een_afschrijving_voor_alle_leningdelen(self):
        self.assertEqual(self.maart([150000]), [35000])

    def test_twee_geldverstrekkers(self):
        self.assertEqual(self.maart([100000, 50000]), [35000, 0])
        self.assertEqual(self.maart([50000, 100000]), [0, 35000])

    def test_drie_losse_afschrijvingen(self):
        self.assertEqual(self.maart([40000, 50000, 60000]), [15000, 0, 20000])

    def test_binnen_de_marge(self):
        self.assertEqual(self.maart([100300, 49800]), [35000, 0])

    def test_eenmalige_betaling_ernaast_krijgt_niets(self):
        self.assertEqual(self.maart([150000, 250000]), [35000, 0])
        self.assertEqual(self.maart([1000000, 150000]), [0, 35000])

    def test_niets_past_een_afschrijving(self):
        self.assertEqual(self.maart([175000]), [35000])

    def test_niets_past_twee_afschrijvingen_naar_rato(self):
        self.assertEqual(self.maart([130000, 75000]), [22195, 12805])

    def test_een_past_de_rest_gaat_naar_de_andere(self):
        self.assertEqual(self.maart([120000, 60000]), [15000, 20000])

    def test_premie_bij_de_ene_geldverstrekker(self):
        self.assertEqual(self.maart([104000, 50000]), [35000, 0])

    def test_premie_en_eenmalige_betaling(self):
        r = self.maart([104000, 50000, 250000])
        self.assertEqual(sum(r), 35000)
        self.assertEqual(r[1], 0)

    def test_aflossing_nooit_hoger_dan_de_afschrijving(self):
        self.assertEqual(self.maart([10000], {"2026-03": [(10000, 30000)]}), [10000])

    def test_maand_zonder_schema(self):
        self.assertEqual(split({"2020-01": [150000]}), {"2020-01": [0]})

    def test_geen_afschrijvingen(self):
        self.assertEqual(split({}), {})

    def test_twee_gelijke_bedragen(self):
        self.assertEqual(sum(self.maart([70000, 70000], {"2026-03": [(70000, 30000), (70000, 0)]})), 30000)

    def test_te_veel_combinaties_valt_terug_op_naar_rato(self):
        veel = {"2026-03": [(10000 + i, 1000) for i in range(12)]}
        self.assertEqual(sum(self.maart([50000] * 6, veel)), 12000)


# één geldverstrekker: termijn van 1.000 euro met oplopende aflossing
EEN = {"2026-%02d" % m: [(100000, 30000 + m * 100)] for m in range(1, 7)}
# twee geldverstrekkers: de tweede is aflossingsvrij
TWEE = {"2026-%02d" % m: [(100000, 30000 + m * 100), (50000, 0)] for m in range(1, 7)}


class VerschovenIncasso(unittest.TestCase):
    def test_naar_de_volgende_maand(self):
        r = split({"2026-01": [100000], "2026-03": [100000, 100000], "2026-04": [100000]}, EEN)
        self.assertEqual(r["2026-01"], [30100])
        self.assertEqual(sorted(r["2026-03"]), [30200, 30300])
        self.assertEqual(r["2026-04"], [30400])

    def test_naar_de_vorige_maand(self):
        r = split({"2026-01": [100000], "2026-02": [100000, 100000], "2026-04": [100000]}, EEN)
        self.assertEqual(sorted(r["2026-02"]), [30200, 30300])
        self.assertEqual(r["2026-04"], [30400])

    def test_overgeslagen_maand_zonder_extra_afschrijving(self):
        r = split({"2026-01": [100000], "2026-03": [100000], "2026-04": [100000]}, EEN)
        self.assertEqual(r, {"2026-01": [30100], "2026-03": [30300], "2026-04": [30400]})

    def test_extra_afschrijving_zonder_lege_buurmaand(self):
        r = split({"2026-01": [100000], "2026-02": [100000, 100000], "2026-03": [100000]}, EEN)
        self.assertEqual(sorted(r["2026-02"]), [0, 30200])

    def test_eerste_maand_met_twee_afschrijvingen(self):
        r = split({"2026-02": [100000, 100000]}, EEN)
        self.assertEqual(sorted(r["2026-02"]), [30100, 30200])

    def test_twee_geldverstrekkers_beide_verschoven(self):
        r = split({"2026-01": [100000, 50000], "2026-03": [100000, 50000, 100000, 50000],
                   "2026-04": [50000, 100000]}, TWEE)
        self.assertEqual(sorted(r["2026-03"]), [0, 0, 30200, 30300])
        self.assertEqual(r["2026-04"], [0, 30400])
        self.assertEqual(sum(sum(v) for v in r.values()), 30100 + 30200 + 30300 + 30400)

    def test_twee_geldverstrekkers_een_verschoven(self):
        r = split({"2026-01": [100000, 50000], "2026-02": [50000], "2026-03": [100000, 100000, 50000],
                   "2026-04": [100000, 50000]}, TWEE)
        self.assertEqual(r["2026-02"], [0])
        self.assertEqual(sorted(r["2026-03"]), [0, 30200, 30300])
        self.assertEqual(r["2026-04"], [30400, 0])

    def test_twee_geldverstrekkers_een_vervroegd(self):
        r = split({"2026-01": [100000, 50000], "2026-02": [100000, 100000, 50000], "2026-03": [50000],
                   "2026-04": [100000, 50000]}, TWEE)
        self.assertEqual(r["2026-03"], [0])
        self.assertEqual(sorted(r["2026-02"]), [0, 30200, 30300])


def assign_all(payments, terms):
    """Vergelijkingsmaat voor _assign: rekent elke verdeling door, zonder iets over te slaan."""
    k, n = len(payments), len(terms)
    best, best_score = None, None
    for choice in itertools.product(range(k + 1), repeat=n):
        choice = choice[::-1]          # de eerste termijn wisselt het snelst
        total = [0] * k
        for i, c in enumerate(choice):
            if c < k:
                total[c] += terms[i][0]
        used = set(c for c in choice if c < k)
        if used and all(mortgage._fits(payments[j], total[j]) for j in used):
            score = (len([c for c in choice if c < k]), -sum(abs(payments[j] - total[j]) for j in used))
            if best_score is None or score > best_score:
                best, best_score = choice, score
    return [c if c < k else None for c in best] if best else [None] * n


class Snelheid(unittest.TestCase):
    """De verdeling slaat takken over die niets kunnen opleveren; de uitkomst blijft gelijk."""

    def test_zelfde_uitkomst_als_alles_doorrekenen(self):
        r = random.Random(7)
        for _ in range(1500):
            n, k = r.randrange(1, 7), r.randrange(1, 4)
            terms = [(r.choice([10000, 25000, 25000, 40000, 61000, r.randrange(5000, 90000)]), 1)
                     for _ in range(n)]
            payments = []
            for _ in range(k):
                group = r.sample(terms, r.randrange(0, n + 1))
                payments.append(max(1, sum(t[0] for t in group) + r.choice([0, 0, 300, -300, 7000]))
                                if group else r.randrange(3000, 90000))
            self.assertEqual(mortgage._assign(payments, terms), assign_all(payments, terms), (payments, terms))

    def test_onthouden_uitkomst_is_een_kopie(self):
        memo = {}
        first = mortgage._assign([100000, 50000], [A, B, C], memo)
        first[0] = "gewijzigd"
        self.assertEqual(mortgage._assign([100000, 50000], [A, B, C], memo), [0, 0, 1])

    def test_acht_leningdelen_twintig_jaar(self):
        # twee geldverstrekkers met elk vier leningdelen en een maandelijkse premie
        base = [61000, 47000, 83000, 29000, 55000, 38000, 72000, 44000]
        payments, terms = {}, {}
        for i in range(240):
            month = "%04d-%02d" % (2005 + i // 12, i % 12 + 1)
            terms[month] = [(b, b // 3 + i * 50) for b in base]
            payments[month] = [sum(base[0::2]), sum(base[1::2]), 4500]
        start = time.time()
        r = mortgage.split_repayments(payments, terms)
        self.assertLess(time.time() - start, 2.0)          # was ruim tien seconden
        for month, ts in terms.items():
            self.assertEqual(r[month], [sum(t[1] for t in ts[0::2]), sum(t[1] for t in ts[1::2]), 0])


def add_tx(db, uid, date, amount, counterparty, description, source="bank"):
    """Een verzonnen transactie rechtstreeks in de database."""
    c = sqlite3.connect(db)
    c.execute("INSERT INTO transactions (uid, source, account, date, amount, counterparty, counterparty_iban, "
              "description, tx_type, creditor_id, mandate_id, cardholder, foreign_amt, merchant_key, import_id) "
              "VALUES (?,?,?,?,?,?,'',?,'overboeking','','','','',?,1)",
              (uid, source, "NL00DEMO0000000001", date, amount, counterparty, description,
               (counterparty or "").upper()))
    c.commit()
    c.close()


PART = {"action": "add_part", "name": "Deel 1", "principal": "250000", "rate": "3,5", "years": "30",
        "start": "2025-12-01", "kind": "annuitair"}
# de eerste termijn (januari 2026) van PART: rente en aflossing
JAN = mortgage.schedule({"principal": 25000000, "rate": 3.5, "term_months": 360, "start": "2025-12-01",
                         "kind": "annuitair"})[0]
TERM = JAN["interest"] + JAN["repayment"]


class HypotheekpatroonLetterlijk(unittest.TestCase):
    """#104: het hypotheekpatroon zoekt letterlijk en zonder verschil tussen
    hoofd- en kleine letters in tegenpartij en omschrijving; | betekent 'of'.
    Geen regex meer, dus een patroon kan de server niet laten vastlopen."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.db = os.path.join(self.dir.name, "finapp.db")
        self.store = app.Store(self.db)
        self.store.mortgage_action(dict(PART))

    def tx(self, uid, counterparty, description, amount=-TERM, source="bank", date="2026-01-02"):
        add_tx(self.db, uid, date, amount, counterparty, description, source)

    def sql(self, q, args=()):
        c = sqlite3.connect(self.db)
        try:
            r = c.execute(q, args).fetchall()
            c.commit()
            return r
        finally:
            c.close()

    def save(self, match, split=True):
        return self.store.mortgage_action({"action": "settings", "split": split, "match": match})

    def stored(self):
        return self.store.settings()["mortgage_match"]

    def split(self, match):
        """De uids van de transacties die met dit patroon gesplitst worden."""
        self.save(match)
        return {t["uid"][:-len("#aflossing")] for t in self.store.data()["transactions"]
                if t["uid"].endswith("#aflossing")}

    # -- de zoekteksten

    def test_mortgage_terms(self):
        self.assertEqual(app.mortgage_terms("HYPOTHE"), ["hypothe"])
        self.assertEqual(app.mortgage_terms(" A||B "), ["a", "b"])
        self.assertEqual(app.mortgage_terms(" Hypotheek   termijn | Lening "), ["hypotheek termijn", "lening"])
        self.assertEqual(app.mortgage_terms("(a+)+$"), ["(a+)+$"])
        for leeg in ("", " ", "|", " | ", "||", None):
            self.assertEqual(app.mortgage_terms(leeg), [], repr(leeg))

    # -- opslaan

    def test_opslaan(self):
        for typed, want in (("", "HYPOTHE"), (" | ", "HYPOTHE"), ("Hypothe", "Hypothe"),
                            (" A||B ", "A||B"), ("(a+", "(a+"), (None, "HYPOTHE")):
            self.save(typed)
            self.assertEqual(self.stored(), want, repr(typed))

    def test_lengtegrens(self):
        self.save("x" * app.MORTGAGE_MATCH_MAX)
        self.assertEqual(self.stored(), "x" * app.MORTGAGE_MATCH_MAX)
        self.save(" Hypothe ", split=False)
        with self.assertRaises(ValueError) as e:
            self.save("x" * (app.MORTGAGE_MATCH_MAX + 1), split=True)
        self.assertIn(str(app.MORTGAGE_MATCH_MAX), str(e.exception))
        # niets opgeslagen, ook de splitsing niet
        st = self.store.settings()
        self.assertEqual((st["mortgage_match"], st["mortgage_split"]), ("Hypothe", False))

    def test_opgeslagen_waarde_blijft_staan(self):
        # een oud regexpatroon of een losse | staat al in de database: bij het
        # lezen geen omzetting en niets ingekort; | valt terug op hypothe
        self.tx("h1", "Woonbank Voorbeeld", "hypotheek termijn")
        for old in ("HYPOTHE.*BANK", "|", "x" * (app.MORTGAGE_MATCH_MAX + 10)):
            self.sql("INSERT OR REPLACE INTO settings VALUES ('mortgage_match', ?)", (json.dumps(old),))
            self.sql("INSERT OR REPLACE INTO settings VALUES ('mortgage_split', 'true')")
            got = {t["uid"] for t in self.store.data()["transactions"] if t["uid"].endswith("#aflossing")}
            self.assertEqual(got, {"h1#aflossing"} if old == "|" else set(), old[:20])
            self.assertEqual(self.stored(), old)

    # -- herkennen

    def test_standaard_hypothe(self):
        self.tx("h1", "Woonbank Voorbeeld", "HYPOTHEEK TERMIJN")
        self.assertEqual(self.split("HYPOTHE"), {"h1"})
        self.assertEqual(self.split(""), {"h1"})

    def test_juiste_splitsing(self):
        self.tx("h1", "Woonbank Voorbeeld", "hypotheek termijn")
        self.save("woonbank")
        d = self.store.data()
        orig = next(t for t in d["transactions"] if t["uid"] == "h1")
        rep = next(t for t in d["transactions"] if t["uid"] == "h1#aflossing")
        self.assertEqual(orig["orig_amount"], -TERM)
        self.assertEqual(orig["split_repayment"], JAN["repayment"])
        self.assertEqual(orig["amount"], -JAN["interest"])
        self.assertEqual(orig["category"], "Huur & hypotheek")
        self.assertEqual((rep["amount"], rep["category"], rep["kind"], rep["synthetic"]),
                         (-JAN["repayment"], "Aflossing hypotheek", "transfer", True))

    def test_of(self):
        self.tx("a", "Geldverstrekker Alfa", "hypotheek termijn")
        self.tx("b", "Geldverstrekker Beta", "hypotheek termijn", date="2026-01-03")
        self.tx("c", "Geldverstrekker Gamma", "hypotheek termijn", date="2026-01-04")
        self.assertEqual(self.split("ALFA|BETA"), {"a", "b"})
        self.assertEqual(self.split("alfa | beta"), {"a", "b"})
        self.assertEqual(self.split("ALFA||BETA"), {"a", "b"})      # lege term vangt niet alles
        self.assertEqual(self.split("DELTA|BETA"), {"b"})

    def test_of_tegen_iets_anders(self):
        self.tx("c", "Geldverstrekker Gamma", "hypotheek termijn")
        self.assertEqual(self.split("ALFA||BETA"), set())

    def test_hoofdletters_en_unicode(self):
        self.tx("h1", "Straße Hypotheken", "termijn")
        self.assertEqual(self.split("strasse"), {"h1"})
        self.assertEqual(self.split("STRASSE HYPOTHEKEN"), {"h1"})

    def test_witruimte(self):
        self.tx("h1", "Woonbank Voorbeeld", "HYPOTHEEK   TERMIJN")
        self.assertEqual(self.split("  Hypotheek termijn "), {"h1"})
        self.assertEqual(self.split("hypotheek\ttermijn"), {"h1"})      # een tab is ook witruimte
        self.assertEqual(self.split(r"hypotheek\stermijn"), set())    # een backslash is een gewoon teken

    def test_regextekens_letterlijk(self):
        self.tx("x", "Woonbank Voorbeeld", "hypotheek AXB")
        self.tx("p", "Woonbank Voorbeeld", "hypotheek A.B", date="2026-01-03")
        self.assertEqual(self.split("A.B"), {"p"})
        self.assertEqual(self.split("hypothe.*"), set())
        self.tx("r", "Woonbank Voorbeeld", "hypotheek (a+)+$", date="2026-01-04")
        self.assertEqual(self.split("(a+)+$"), {"r"})

    def test_tegenpartij_en_omschrijving(self):
        # gezocht wordt in "tegenpartij omschrijving", met een spatie ertussen;
        # een term mag over die grens lopen
        self.tx("h1", "Woonbank", "hypotheek termijn")
        self.assertEqual(self.split("woonbank"), {"h1"})
        self.assertEqual(self.split("termijn"), {"h1"})
        self.assertEqual(self.split("woonbank hypotheek"), {"h1"})
        self.assertEqual(self.split("woonbankhypotheek"), set())

    def test_ontbrekende_velden(self):
        self.tx("h1", None, "hypotheek termijn")
        self.assertEqual(self.split("hypotheek"), {"h1"})
        self.assertEqual(self.split("none"), set())          # geen woord None in de zoektekst
        self.sql("UPDATE transactions SET description=NULL WHERE uid='h1'")
        self.sql("INSERT INTO tx_overrides (uid, category) VALUES ('h1', 'Huur & hypotheek')")
        self.assertEqual(self.split("none"), set())
        self.assertEqual(self.split("hypotheek"), set())

    def test_alleen_bankafschriften_in_huur_en_hypotheek(self):
        self.tx("h1", "Woonbank Voorbeeld", "hypotheek termijn")
        self.assertEqual(self.split("woonbank"), {"h1"})
        # positief bedrag
        self.sql("UPDATE transactions SET amount=? WHERE uid='h1'", (TERM,))
        self.assertEqual(self.split("woonbank"), set())
        self.sql("UPDATE transactions SET amount=? WHERE uid='h1'", (-TERM,))
        self.assertEqual(self.split("woonbank"), {"h1"})
        # andere bron
        self.sql("UPDATE transactions SET source='amex' WHERE uid='h1'")
        self.assertEqual(self.split("woonbank"), set())
        self.sql("UPDATE transactions SET source='bank' WHERE uid='h1'")
        self.assertEqual(self.split("woonbank"), {"h1"})
        # andere categorie
        self.store.categorize("h1", "Boodschappen", "tx")
        self.assertEqual(self.split("woonbank"), set())
        self.store.categorize("h1", "", "tx")
        self.assertEqual(self.split("woonbank"), {"h1"})


# Draait in een apart proces met een tijdslimiet: komt de regex ooit terug,
# dan loopt de test vast op de tijdslimiet in plaats van de hele testreeks.
TRAAG = r"""
import json, os, sqlite3, sys, tempfile
sys.path.insert(0, sys.argv[1])
import app
with tempfile.TemporaryDirectory() as d:
    db = os.path.join(d, "finapp.db")
    store = app.Store(db)
    store.mortgage_action(json.loads(sys.argv[2]))
    c = sqlite3.connect(db)
    for uid, desc in (("lang", "hypotheek " + "a" * 5000 + "!"), ("letterlijk", "hypotheek (a+)+$")):
        c.execute("INSERT INTO transactions (uid, source, account, date, amount, counterparty, counterparty_iban, "
                  "description, tx_type, creditor_id, mandate_id, cardholder, foreign_amt, merchant_key, import_id) "
                  "VALUES (?, 'bank', 'NL00DEMO0000000001', '2026-01-02', ?, 'Woonbank', '', ?, 'overboeking', "
                  "'', '', '', '', 'WOONBANK', 1)", (uid, int(sys.argv[3]), desc))
    c.commit()
    c.close()
    store.mortgage_action({"action": "settings", "split": True, "match": "(a+)+$"})
    print(json.dumps(sorted(t["uid"] for t in store.data()["transactions"] if t["uid"].endswith("#aflossing"))))
"""


class TraagPatroon(unittest.TestCase):
    def test_backtracking_patroon_is_direct_klaar(self):
        appdir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app")
        r = subprocess.run([sys.executable, "-c", TRAAG, appdir, json.dumps(PART), str(-TERM)],
                           capture_output=True, text=True, timeout=5)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), ["letterlijk#aflossing"])


if __name__ == "__main__":
    unittest.main()
