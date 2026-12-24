"""Eigen herkenningsregels (#50): de Categorizer.

Alle namen en teksten zijn verzonnen."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app"))

import engine  # noqa: E402
import rules  # noqa: E402

CATS = rules.catalog()


def tx(uid="t1", counterparty="Voorbeeld BV", description="Factuur 12", amount=-1000, source="bank",
       tx_type="overboeking", date="2026-03-10", iban="", key=None):
    return {"uid": uid, "source": source, "tx_type": tx_type, "date": date, "amount": amount,
            "counterparty": counterparty, "counterparty_iban": iban, "description": description,
            "merchant_key": key or counterparty.upper(), "country": ""}


def rule(rid, pattern, category, source="", sign=""):
    return {"id": rid, "pattern": pattern, "category": category, "source": source, "sign": sign}


def categorizer(own_rules=(), overrides=None, merchant=None, ibans=(), names=(), vacations=()):
    return engine.Categorizer(CATS, overrides or {}, merchant or {}, list(ibans), list(names), vacations,
                              own_rules=own_rules)


class OrderTest(unittest.TestCase):
    def test_own_rule_beats_standard_rule(self):
        t = tx(counterparty="Netflix", description="Abonnement")
        self.assertEqual(categorizer().categorize(t), ("Streaming", "standaardregel"))
        cz = categorizer([rule(1, "netflix", "Software & apps")])
        self.assertEqual(cz.categorize(t), ("Software & apps", "eigen regel"))
        self.assertEqual(cz.decided["t1"], ("eigen", 1))

    def test_choices_before_own_rule(self):
        own = [rule(1, "voorbeeld", "Winkelen")]
        t = tx(iban="NL00DEMO0000000002")
        self.assertEqual(categorizer(own, overrides={"t1": "Overig"}).categorize(t), ("Overig", "handmatig"))
        cz = categorizer(own, merchant={"VOORBEELD BV": "Huis & tuin"})
        self.assertEqual(cz.categorize(t), ("Huis & tuin", "tegenpartij-regel"))
        self.assertEqual(cz.decided["t1"], ("tegenpartij", "VOORBEELD BV"))
        self.assertEqual(categorizer(own, ibans=["NL00DEMO0000000002"]).categorize(t),
                         ("Interne overboeking", "eigen rekening"))
        self.assertEqual(categorizer(own, names=["Voorbeeld"]).categorize(t),
                         ("Interne overboeking", "eigen naam"))
        self.assertEqual(categorizer(own).categorize(t), ("Winkelen", "eigen regel"))

    def test_manual_before_merchant_before_own_account(self):
        t = tx(iban="NL00DEMO0000000002")
        merchant = {"VOORBEELD BV": "Huis & tuin"}
        cz = categorizer(overrides={"t1": "Overig"}, merchant=merchant, ibans=["NL00DEMO0000000002"])
        self.assertEqual(cz.categorize(t), ("Overig", "handmatig"))
        self.assertIsNone(cz.decided["t1"])
        cz = categorizer(merchant=merchant, ibans=["NL00DEMO0000000002"])
        self.assertEqual(cz.categorize(t), ("Huis & tuin", "tegenpartij-regel"))

    def test_top_rule_wins(self):
        cz = categorizer([rule(7, "voorbeeld", "Winkelen"), rule(3, "voorbeeld", "Huis & tuin")])
        self.assertEqual(cz.categorize(tx()), ("Winkelen", "eigen regel"))
        self.assertEqual(cz.decided["t1"], ("eigen", 7))

    def test_no_rule_decided(self):
        cz = categorizer([rule(1, "iets anders", "Winkelen")])
        cz.categorize(tx())
        self.assertIsNone(cz.decided["t1"])


class MatchTest(unittest.TestCase):
    def check(self, pattern, t, expect=True):
        got = categorizer([rule(1, pattern, "Winkelen")]).categorize(t)[0] == "Winkelen"
        self.assertEqual(got, expect, (pattern, t["counterparty"], t["description"]))

    def test_case_and_whitespace_do_not_matter(self):
        self.check("voorbeeld bv", tx(counterparty="VOORBEELD   BV"))
        self.check("  Voorbeeld\tBV ", tx(counterparty="voorbeeld bv"))
        self.check("STRASSE", tx(counterparty="Café Straße"))

    def test_special_characters_are_literal(self):
        self.check("a.b", tx(counterparty="AXB"), False)
        self.check("a.b", tx(counterparty="A.B Voorbeeld"))
        self.check("(12)+", tx(description="Factuur (12)+ 2026"))
        self.check("\\d", tx(description="Factuur 12"), False)
        self.check("c:\\map", tx(description="Pad C:\\map"))

    def test_match_across_counterparty_and_description(self):
        self.check("bv factuur", tx(counterparty="Voorbeeld BV", description="Factuur 12"))

    def test_source_and_sign(self):
        own = [rule(1, "voorbeeld", "Winkelen", source="amex"), rule(2, "voorbeeld", "Huis & tuin", sign="in")]
        cz = categorizer(own)
        self.assertEqual(cz.categorize(tx(source="amex"))[0], "Winkelen")
        self.assertEqual(cz.categorize(tx(amount=500))[0], "Huis & tuin")
        # bank en een afschrijving: geen van beide past
        self.assertNotIn(cz.categorize(tx())[0], ("Winkelen", "Huis & tuin"))

    def test_zero_amount_is_out(self):
        cz = categorizer([rule(1, "voorbeeld", "Winkelen", sign="out")])
        self.assertEqual(cz.categorize(tx(amount=0))[0], "Winkelen")

    def test_empty_pattern_is_skipped(self):
        self.assertEqual(engine.prepare_own_rules([rule(1, "  \t ", "Winkelen")]), [])

    def test_standard_rules_keep_the_original_text(self):
        # SENT FROM N26 is een standaardregel met één spatie; met twee past hij
        # niet. Dat blijft zo als er eigen regels zijn (die niet passen).
        double = tx(counterparty="Overboeking", description="SENT  FROM N26")
        single = tx(counterparty="Overboeking", description="SENT FROM N26")
        for own in ((), [rule(1, "past nergens op", "Winkelen")]):
            self.assertNotEqual(categorizer(own).categorize(double)[0], "Interne overboeking", own)
            self.assertEqual(categorizer(own).categorize(single)[0], "Interne overboeking", own)

    def test_missing_fields_are_empty_text(self):
        # een ontbrekende tegenpartij of omschrijving is geen tekst "None"
        own = [rule(1, "none", "Winkelen")]
        for cp, desc in ((None, "Factuur 12"), ("Voorbeeld BV", None), (None, None)):
            t = tx(counterparty="x", description="y")
            t["counterparty"], t["description"] = cp, desc
            self.assertNotEqual(categorizer(own).categorize(t)[0], "Winkelen", (cp, desc))
        t = tx()
        t["counterparty"] = None
        self.assertEqual(categorizer([rule(1, "factuur", "Winkelen")]).categorize(t)[0], "Winkelen")

    def test_applies_ignores_order(self):
        r = engine.prepare_own_rules([rule(1, "voorbeeld", "Winkelen", source="bank", sign="out")])[0]
        self.assertTrue(engine.own_rule_applies(r, tx()))
        self.assertFalse(engine.own_rule_applies(r, tx(source="amex")))
        self.assertFalse(engine.own_rule_applies(r, tx(amount=1)))


class VacationTest(unittest.TestCase):
    def test_vacation_leaves_own_rule(self):
        vac = [{"name": "Zomer", "start": "2026-07-04", "end": "2026-07-17"}]
        t = tx(counterparty="Restaurant Voorbeeld", tx_type="pin", date="2026-07-10",
               description="Restaurant Voorbeeld  VERWEGSTAD  BEA Nr 1AB234 10.07.26 19.00")
        cz = categorizer(vacations=vac)
        cz.prepare([t])
        self.assertEqual(cz.categorize(t), (engine.TRAVEL_CAT, "vakantie: Zomer"))
        cz = categorizer([rule(1, "restaurant voorbeeld", "Uit eten & drinken")], vacations=vac)
        cz.prepare([t])
        self.assertEqual(cz.categorize(t), ("Uit eten & drinken", "eigen regel"))

    def test_user_reasons(self):
        self.assertEqual(set(engine.USER_REASONS), {"handmatig", "tegenpartij-regel", "eigen regel"})


if __name__ == "__main__":
    unittest.main()
