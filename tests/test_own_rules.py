"""Eigen herkenningsregels (#50): de Categorizer, de Store en de route.

Alle namen en teksten zijn verzonnen."""
import http.client
import json
import os
import socket
import sqlite3
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app"))

import app  # noqa: E402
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
    VAC = [{"name": "Zomer", "start": "2026-07-04", "end": "2026-07-17"}]

    def pin_abroad(self):
        return tx(counterparty="Restaurant Voorbeeld", tx_type="pin", date="2026-07-10",
                  description="Restaurant Voorbeeld  VERWEGSTAD  BEA Nr 1AB234 10.07.26 19.00")

    def run_cz(self, t, **kw):
        cz = categorizer(vacations=self.VAC, **kw)
        cz.prepare([t])
        return cz.categorize(t), cz.decided[t["uid"]]

    def test_vacation_beats_own_rule(self):
        t = self.pin_abroad()
        self.assertEqual(self.run_cz(t)[0], (engine.TRAVEL_CAT, "vakantie: Zomer"))
        res, ref = self.run_cz(t, own_rules=[rule(1, "restaurant voorbeeld", "Uit eten & drinken")])
        self.assertEqual(res, (engine.TRAVEL_CAT, "vakantie: Zomer"))
        self.assertIsNone(ref)   # de regel besliste niet: geen treffer

    def test_vacation_leaves_own_rule_outside_vacation_categories(self):
        # Alleen dagelijkse uitgaven ter plaatse gaan naar de vakantie
        res, ref = self.run_cz(self.pin_abroad(), own_rules=[rule(1, "restaurant voorbeeld", "Winkelen")])
        self.assertEqual(res, ("Winkelen", "eigen regel"))
        self.assertEqual(ref, ("eigen", 1))

    def test_vacation_leaves_own_rule_outside_vacation_dates(self):
        t = self.pin_abroad()
        t["date"] = "2026-08-10"
        res, ref = self.run_cz(t, own_rules=[rule(1, "restaurant voorbeeld", "Uit eten & drinken")])
        self.assertEqual(res, ("Uit eten & drinken", "eigen regel"))
        self.assertEqual(ref, ("eigen", 1))

    def test_merchant_rule_and_manual_beat_vacation(self):
        t = self.pin_abroad()
        res, ref = self.run_cz(t, merchant={t["merchant_key"]: "Uit eten & drinken"})
        self.assertEqual(res, ("Uit eten & drinken", "tegenpartij-regel"))
        self.assertEqual(ref, ("tegenpartij", t["merchant_key"]))
        res, _ = self.run_cz(t, overrides={t["uid"]: "Uit eten & drinken"})
        self.assertEqual(res, ("Uit eten & drinken", "handmatig"))

    def test_user_reasons(self):
        self.assertEqual(set(engine.USER_REASONS), {"handmatig", "tegenpartij-regel", "eigen regel"})



# ------------------------------------------------------------------ Store

def add_tx(db, uid, date, amount, counterparty, description, source="bank", tx_type="overboeking",
           iban="", key=None):
    c = sqlite3.connect(db)
    c.execute("INSERT INTO transactions (uid, source, account, date, amount, counterparty, counterparty_iban, "
              "description, tx_type, creditor_id, mandate_id, cardholder, foreign_amt, merchant_key, import_id, "
              "country) VALUES (?,?,?,?,?,?,?,?,?,'','','','',?,1,'')",
              (uid, source, "NL00DEMO0000000001", date, amount, counterparty, iban, description, tx_type,
               key or counterparty.upper()))
    c.commit()
    c.close()


def dump(db):
    c = sqlite3.connect(db)
    try:
        return list(c.iterdump())
    finally:
        c.close()


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.db = os.path.join(self.dir.name, "finapp.db")
        self.store = app.Store(self.db)

    def sql(self, q, args=()):
        c = sqlite3.connect(self.db)
        try:
            r = c.execute(q, args).fetchall()
            c.commit()
            return r
        finally:
            c.close()

    def act(self, **body):
        return self.store.rules_action(body)

    def add(self, pattern, category, **kw):
        return self.act(action="add", rule=dict(kw, pattern=pattern, category=category))["id"]

    def cats(self):
        return {t["uid"]: (t["category"], t["reason"]) for t in self.store.data()["transactions"]}

    def order(self):
        return [r["pattern"] for r in self.store.data()["own_rules"]]

    def check_prediction(self, test_body, save):
        """Testen voorspelt per uid wat Store.data na opslaan geeft, en slaat
        zelf niets op. Werkt voor situaties met hooguit 10 wijzigingen."""
        before = self.cats()
        db_before = dump(self.db)
        res = self.act(action="test", **test_body)
        self.assertEqual(dump(self.db), db_before)
        self.assertLessEqual(res["changed"], app.CHANGED_EXAMPLES)
        save()
        after = self.cats()
        want = {u: after[u] for u in after if after[u][0] != before[u][0]}
        got = {e["uid"]: (e["after"], e["after_reason"]) for e in res["examples"]}
        self.assertEqual(got, want)
        for e in res["examples"]:
            self.assertEqual((e["before"], e["before_reason"]), before[e["uid"]])
        return res

    # ------------------------------------------------------------ validatie
    def test_validation(self):
        bad = [
            ({"pattern": "", "category": "Winkelen"}, "minstens"),
            ({"pattern": " a ", "category": "Winkelen"}, "minstens"),
            ({"pattern": "x" * 101, "category": "Winkelen"}, "hooguit"),
            ({"pattern": "voorbeeld", "category": "Bestaat niet"}, "Onbekende categorie"),
            ({"pattern": "voorbeeld", "category": "Declaraties werkgever"}, "per transactie"),
            ({"pattern": "voorbeeld", "category": "Winkelen", "mode": "regex"}, "tekst"),
            ({"pattern": "voorbeeld", "category": "Winkelen", "source": "kas"}, "bron"),
            ({"pattern": "voorbeeld", "category": "Winkelen", "sign": "plus"}, "richting"),
            ({"pattern": 12, "category": "Winkelen"}, "Ongeldige waarde"),
            ({"pattern": "voorbeeld", "category": ["Winkelen"]}, "Ongeldige waarde"),
            ({"pattern": "voorbeeld", "category": "Winkelen", "source": None}, "Ongeldige waarde"),
            ({"pattern": "voorbeeld", "category": "Winkelen", "sign": None}, "Ongeldige waarde"),
            ({"pattern": "voorbeeld", "category": "Winkelen", "mode": None}, "Ongeldige waarde"),
            ({"pattern": "ß" * 51, "category": "Winkelen"}, "hooguit"),   # 102 tekens na casefold
            ({"pattern": "a" + " " * 400 + "b", "category": "Winkelen"}, "hooguit"),
            ("voorbeeld", "Ongeldige regel"),
        ]
        for rule, msg in bad:
            with self.assertRaises(ValueError, msg=rule) as ctx:
                self.act(action="add", rule=rule)
            self.assertIn(msg, str(ctx.exception))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM own_rules"), [(0,)])
        # precies op de grenzen mag het wel
        self.add("ab", "Winkelen")
        self.add("x" * 100, "Winkelen")
        self.add("  voorbeeld  ", "Winkelen", source="amex", sign="out")
        self.assertEqual(self.sql("SELECT pattern, source, sign FROM own_rules ORDER BY sort")[2],
                         ("voorbeeld", "amex", "out"))
        # witruimte binnenin telt bij de grens als één spatie en blijft bewaard
        self.add("a" + " " * 100 + "b", "Winkelen")
        self.assertEqual(self.sql("SELECT pattern FROM own_rules ORDER BY sort")[3][0], "a" + " " * 100 + "b")

    def test_unknown_action_and_id(self):
        rid = self.add("voorbeeld", "Winkelen")
        for body, msg in (({"action": "wis"}, "Onbekende actie"),
                          ({"action": "delete", "id": 999}, "Onbekende regel"),
                          ({"action": "delete", "id": True}, "Ongeldige regel"),
                          ({"action": "delete", "id": str(rid)}, "Ongeldige regel"),
                          ({"action": "delete", "id": 0}, "Ongeldige regel"),
                          ({"action": "delete", "id": 2 ** 63}, "Ongeldige regel"),
                          ({"action": "delete", "id": 2 ** 63 - 1}, "Onbekende regel"),
                          ({"action": "test", "id": None, "rule": {"pattern": "voorbeeld", "category": "Winkelen"}},
                           "Ongeldige regel"),
                          ({"action": "move", "id": rid, "to": "boven"}, "Onbekende richting"),
                          ({"action": "update", "id": rid, "rule": {"pattern": "", "category": "Winkelen"}},
                           "minstens")):
            with self.assertRaises(ValueError, msg=body) as ctx:
                self.store.rules_action(body)
            self.assertIn(msg, str(ctx.exception))
        with self.assertRaises(ValueError):
            self.store.rules_action(["add"])
        self.assertEqual(self.order(), ["voorbeeld"])

    # ------------------------------------------------------------ toepassen en volgorde
    def test_add_update_delete_restores(self):
        add_tx(self.db, "t1", "2026-03-01", -500, "Winkel Voorbeeld", "aankoop")
        add_tx(self.db, "t2", "2026-03-02", -700, "Andere Zaak", "aankoop")
        before = self.cats()
        rid = self.add("winkel voorbeeld", "Huis & tuin")
        self.assertEqual(self.cats()["t1"], ("Huis & tuin", "eigen regel"))
        self.assertEqual(self.cats()["t2"], before["t2"])
        d = self.store.data()
        self.assertEqual([(r["id"], r["hits"], r["valid"]) for r in d["own_rules"]], [(rid, 1, True)])
        self.act(action="update", id=rid, rule={"pattern": "andere zaak", "category": "Winkelen"})
        self.assertEqual(self.cats()["t1"], before["t1"])
        self.assertEqual(self.cats()["t2"], ("Winkelen", "eigen regel"))
        self.act(action="delete", id=rid)
        self.assertEqual(self.cats(), before)

    def test_move_and_renumber(self):
        ids = {p: self.add(p, "Winkelen") for p in ("aa", "bb", "cc")}
        self.act(action="move", id=ids["cc"], to="up")
        self.assertEqual(self.order(), ["aa", "cc", "bb"])
        self.act(action="move", id=ids["aa"], to="up")          # al bovenaan
        self.act(action="move", id=ids["bb"], to="down")        # al onderaan
        self.assertEqual(self.order(), ["aa", "cc", "bb"])
        self.act(action="move", id=ids["bb"], to="first")
        self.assertEqual(self.order(), ["bb", "aa", "cc"])
        self.act(action="move", id=ids["bb"], to="last")
        self.assertEqual(self.order(), ["aa", "cc", "bb"])
        self.act(action="move", id=ids["aa"], to="down")
        self.assertEqual(self.order(), ["cc", "aa", "bb"])
        self.act(action="update", id=ids["aa"], rule={"pattern": "aa2", "category": "Overig"})
        self.assertEqual(self.order(), ["cc", "aa2", "bb"])
        self.act(action="delete", id=ids["cc"])
        self.assertEqual(self.sql("SELECT pattern, sort FROM own_rules ORDER BY sort"), [("aa2", 0), ("bb", 1)])
        self.assertEqual(self.add("dd", "Winkelen") > ids["cc"], True)
        self.assertEqual(self.order(), ["aa2", "bb", "dd"])

    def test_top_rule_gets_the_hits(self):
        add_tx(self.db, "t1", "2026-03-01", -500, "Winkel Voorbeeld", "aankoop")
        a = self.add("voorbeeld", "Winkelen")
        b = self.add("voorbeeld", "Huis & tuin")
        hits = {r["id"]: r["hits"] for r in self.store.data()["own_rules"]}
        self.assertEqual(hits, {a: 1, b: 0})

    def test_invalid_stored_rule(self):
        add_tx(self.db, "t1", "2026-03-01", -500, "Winkel Voorbeeld", "aankoop")
        before = self.cats()
        self.sql("INSERT INTO own_rules (mode, pattern, category, source, sign, sort) "
                 "VALUES ('contains', 'winkel', 'Bestaat niet', '', '', 0)")
        d = self.store.data()
        rule = d["own_rules"][0]
        self.assertFalse(rule["valid"])
        self.assertIn("Onbekende categorie", rule["error"])
        self.assertEqual(self.cats(), before)
        # herstellen kan: bewerken maakt hem geldig
        self.act(action="update", id=rule["id"], rule={"pattern": "winkel", "category": "Winkelen"})
        self.assertEqual(self.cats()["t1"], ("Winkelen", "eigen regel"))
        self.act(action="delete", id=rule["id"])
        self.assertEqual(self.store.data()["own_rules"], [])

    def test_rule_categories(self):
        allowed = self.store.data()["rule_categories"]
        self.assertIn("Winkelen", allowed)
        self.assertNotIn("Declaraties werkgever", allowed)

    # ------------------------------------------------------------ afgeleide stappen
    def test_amex_correction_leaves_own_rule(self):
        add_tx(self.db, "a1", "2026-05-03", -2000, "Winkel Voorbeeld", "aankoop", source="amex", tx_type="")
        # cutoff is 31 dagen na de eerste Amex-transactie: 2026-06-03
        for uid, d in (("b1", "2026-06-02"), ("b2", "2026-06-03"), ("b3", "2026-06-20")):
            add_tx(self.db, uid, d, -3000, "Kaartmaatschappij Voorbeeld", "aflossing kaart")
        self.add("kaartmaatschappij voorbeeld", "Creditcard aflossing", source="bank")
        cats = self.cats()
        for uid in ("b1", "b2", "b3"):
            self.assertEqual(cats[uid], ("Creditcard aflossing", "eigen regel"), uid)
        # zonder eigen regel, met de standaardregel, wordt b1 wel omgezet
        self.sql("DELETE FROM own_rules")
        for uid in ("b1", "b2", "b3"):
            self.sql("UPDATE transactions SET counterparty='American Express', merchant_key='AMERICAN EXPRESS' "
                     "WHERE uid=?", (uid,))
        cats = self.cats()
        self.assertEqual(cats["b1"][0], "Creditcard (ongespecificeerd)")
        self.assertEqual(cats["b2"][0], "Creditcard aflossing")

    def test_mortgage_split_follows_own_rule(self):
        for m in ("01", "02", "03"):
            add_tx(self.db, "h" + m, "2026-%s-01" % m, -150000, "Woningfonds Voorbeeld", "termijn " + m)
        self.store.mortgage_action({"action": "add_part", "name": "Deel 1", "principal": "250000",
                                    "rate": "3,5", "years": "30", "start": "2025-12-01", "kind": "annuitair"})
        self.store.mortgage_action({"action": "settings", "split": True, "match": "WONINGFONDS"})
        txs = self.store.data()["transactions"]
        self.assertFalse(any(t["uid"].endswith("#aflossing") for t in txs))
        rid = self.add("woningfonds voorbeeld", "Huur & hypotheek")
        d = self.store.data()
        self.assertEqual(sum(1 for t in d["transactions"] if t["uid"].endswith("#aflossing")), 3)
        self.assertEqual({r["id"]: r["hits"] for r in d["own_rules"]}, {rid: 3})
        # de testactie toont het oorspronkelijke bedrag en telt de aflossingen niet mee
        self.act(action="delete", id=rid)
        res = self.act(action="test", rule={"pattern": "woningfonds voorbeeld", "category": "Huur & hypotheek"})
        self.assertEqual((res["hits"], res["changed"]), (3, 3))
        self.assertEqual({e["amount"] for e in res["examples"]}, {-150000})

    def test_own_rule_removes_recurring(self):
        for i, m in enumerate(("01", "02", "03", "04", "05")):
            add_tx(self.db, "r%d" % i, "2026-%s-05" % m, -1999, "Sportclub Voorbeeld", "contributie",
                   tx_type="incasso", key="INC|NL00ZZZ000000000009|MDT-000009")
        keys = lambda: [r["key"] for r in self.store.data()["recurring"]]  # noqa: E731
        self.assertEqual(keys(), ["INC|NL00ZZZ000000000009|MDT-000009"])
        rid = self.add("sportclub voorbeeld", "Interne overboeking")
        self.assertEqual(keys(), [])
        self.act(action="delete", id=rid)
        self.assertEqual(keys(), ["INC|NL00ZZZ000000000009|MDT-000009"])

    # ------------------------------------------------------------ testen
    def test_prediction_add_and_update(self):
        add_tx(self.db, "t1", "2026-03-01", -500, "Winkel Voorbeeld Noord", "aankoop")
        add_tx(self.db, "t2", "2026-03-02", -500, "Winkel Voorbeeld Zuid", "aankoop")
        add_tx(self.db, "t3", "2026-03-03", 900, "Winkel Voorbeeld Zuid", "retour")
        add_tx(self.db, "t4", "2026-03-04", -500, "Netflix", "abonnement")
        rule = {"pattern": "winkel voorbeeld", "category": "Huis & tuin", "sign": "out"}
        res = self.check_prediction({"rule": rule}, lambda: self.add(**rule))
        self.assertEqual(res["changed"], 2)
        rid = self.store.data()["own_rules"][0]["id"]
        new = {"pattern": "voorbeeld zuid", "category": "Winkelen"}
        res = self.check_prediction({"id": rid, "rule": new},
                                    lambda: self.act(action="update", id=rid, rule=new))
        self.assertEqual(res["changed"], 3)   # t1 valt terug, t2 en t3 worden Winkelen

    def test_prediction_with_learned_home_and_vacation(self):
        # Thuisstad wordt geleerd uit pinbetalingen buiten de vakantie; een betaling
        # daar tijdens de vakantie is dus geen vakantie-uitgave
        for i, m in enumerate(("01", "02", "03", "04")):
            add_tx(self.db, "p%d" % i, "2026-%s-10" % m, -800, "Bakker Voorbeeld",
                   "Bakker Voorbeeld  THUISSTAD  BEA Nr 1AB234 10.%s.26 09.00" % m, tx_type="pin")
        add_tx(self.db, "v1", "2026-07-10", -900, "Bakker Voorbeeld",
               "Bakker Voorbeeld  THUISSTAD  BEA Nr 1AB234 10.07.26 09.00", tx_type="pin")
        add_tx(self.db, "v2", "2026-07-11", -1500, "Restaurant Voorbeeld",
               "Restaurant Voorbeeld  VERWEGSTAD  BEA Nr 1AB234 11.07.26 20.00", tx_type="pin")
        self.store.vacation({"name": "Zomer", "start": "2026-07-04", "end": "2026-07-17"})
        self.assertTrue(self.cats()["v2"][1].startswith("vakantie"))
        self.assertFalse(self.cats()["v1"][1].startswith("vakantie"))
        rule = {"pattern": "voorbeeld", "category": "Winkelen"}
        res = self.check_prediction({"rule": rule}, lambda: self.add(**rule))
        self.assertEqual(self.cats()["v2"], ("Winkelen", "eigen regel"))
        self.assertGreater(res["changed"], 0)

    def test_vacation_blocks_own_rule_in_test_and_hits(self):
        add_tx(self.db, "v1", "2026-07-11", -1500, "Restaurant Voorbeeld",
               "Restaurant Voorbeeld  VERWEGSTAD  BEA Nr 1AB234 11.07.26 20.00", tx_type="pin")
        add_tx(self.db, "t1", "2026-08-11", -1200, "Restaurant Voorbeeld",
               "Restaurant Voorbeeld  VERWEGSTAD  BEA Nr 1AB234 11.08.26 20.00", tx_type="pin")
        self.store.vacation({"name": "Zomer", "start": "2026-07-04", "end": "2026-07-17"})
        rule = {"pattern": "restaurant voorbeeld", "category": "Uit eten & drinken"}
        res = self.check_prediction({"rule": rule}, lambda: self.add(**rule))
        self.assertEqual((res["hits"], res["blocked"]), (1, 1))
        self.assertEqual(self.cats()["v1"], (engine.TRAVEL_CAT, "vakantie: Zomer"))
        self.assertEqual(self.cats()["t1"], ("Uit eten & drinken", "eigen regel"))
        self.assertEqual(self.store.data()["own_rules"][0]["hits"], 1)

    def test_prediction_for_invalid_stored_rule(self):
        add_tx(self.db, "t1", "2026-03-01", -500, "Winkel Voorbeeld", "aankoop")
        self.sql("INSERT INTO own_rules (mode, pattern, category, source, sign, sort) "
                 "VALUES ('contains', 'winkel', 'Bestaat niet', '', '', 0)")
        rid = self.store.data()["own_rules"][0]["id"]
        new = {"pattern": "winkel", "category": "Huis & tuin"}
        res = self.check_prediction({"id": rid, "rule": new},
                                    lambda: self.act(action="update", id=rid, rule=new))
        self.assertEqual((res["hits"], res["changed"]), (1, 1))

    def test_test_action_add(self):
        add_tx(self.db, "t1", "2026-03-01", -500, "Winkel Voorbeeld", "aankoop")
        add_tx(self.db, "t2", "2026-03-02", -500, "Winkel Voorbeeld", "aankoop", iban="NL00DEMO0000000002")
        add_tx(self.db, "t3", "2026-03-03", -500, "Winkel Voorbeeld Twee", "aankoop", key="ANDER")
        add_tx(self.db, "t4", "2026-03-04", -500, "Iets Anders", "aankoop")
        self.store.save_settings({"own_ibans": ["NL00DEMO0000000002"], "own_names": []})
        self.store.categorize("t3", "Huis & tuin", "merchant")
        before_db = dump(self.db)
        before = self.cats()
        res = self.act(action="test", rule={"pattern": "winkel voorbeeld", "category": "Winkelen"})
        # t1 wint, t2 (eigen rekening) en t3 (tegenpartij-regel) zijn geblokkeerd
        self.assertEqual((res["hits"], res["blocked"]), (1, 2))
        self.assertEqual(res["changed"], 1 if before["t1"][0] != "Winkelen" else 0)
        self.assertEqual(dump(self.db), before_db)
        # na opslaan klopt de voorspelling
        self.add("winkel voorbeeld", "Winkelen")
        after = self.cats()
        changed = sorted(u for u in after if after[u][0] != before[u][0])
        self.assertEqual(len(changed), res["changed"])
        for e in res["examples"]:
            self.assertEqual((e["after"], e["after_reason"]), ("Winkelen", "eigen regel"))

    def test_test_action_same_category_is_hit_not_change(self):
        add_tx(self.db, "t1", "2026-03-01", -500, "Netflix", "abonnement")
        self.assertEqual(self.cats()["t1"][0], "Streaming")
        res = self.act(action="test", rule={"pattern": "netflix", "category": "Streaming"})
        self.assertEqual((res["hits"], res["blocked"], res["changed"]), (1, 0, 0))

    def test_test_action_update_with_smaller_scope(self):
        add_tx(self.db, "t1", "2026-03-01", -500, "Winkel Voorbeeld Noord", "aankoop")
        add_tx(self.db, "t2", "2026-03-02", -500, "Winkel Voorbeeld Zuid", "aankoop")
        rid = self.add("winkel voorbeeld", "Huis & tuin")
        res = self.act(action="test", id=rid, rule={"pattern": "voorbeeld noord", "category": "Huis & tuin"})
        # t1 blijft gelijk (treffer, geen wijziging); t2 valt terug en verandert
        self.assertEqual((res["hits"], res["changed"]), (1, 1))
        self.assertEqual(res["examples"][0]["before"], "Huis & tuin")
        self.assertNotEqual(res["examples"][0]["after"], "Huis & tuin")
        with self.assertRaises(ValueError):
            self.act(action="test", id=999, rule={"pattern": "voorbeeld", "category": "Winkelen"})

    def test_test_action_examples(self):
        for i in range(12):
            add_tx(self.db, "t%02d" % i, "2026-03-%02d" % (i + 1), -500 - i, "Winkel Voorbeeld", "aankoop")
        add_tx(self.db, "u1", "2026-03-12", -400, "Winkel Voorbeeld", "aankoop")
        res = self.act(action="test", rule={"pattern": "winkel voorbeeld", "category": "Huis & tuin"})
        self.assertEqual(res["changed"], 13)
        self.assertEqual(len(res["examples"]), app.CHANGED_EXAMPLES)
        got = [(e["date"], e["amount"]) for e in res["examples"]]
        self.assertEqual(got[:3], [("2026-03-12", -511), ("2026-03-12", -400), ("2026-03-11", -510)])
        self.assertEqual(got, sorted(got, key=lambda x: x[0], reverse=True))

    def test_damaged_stored_rule_keeps_data_working(self):
        # Een BLOB in een tekstkolom ontstaat niet via de app, wel bij een
        # beschadigde of met de hand bewerkte database
        add_tx(self.db, "t1", "2026-03-01", -500, "Winkel Voorbeeld", "aankoop")
        self.sql("INSERT INTO own_rules (mode, pattern, category, source, sign, sort) "
                 "VALUES ('contains', X'C3A9', X'00', 'kas', '', 0)")
        d = self.store.data()
        json.dumps(d)
        r = d["own_rules"][0]
        self.assertFalse(r["valid"])
        self.assertEqual((r["pattern"], r["category"], r["source"]), ("", "", "kas"))
        self.assertEqual(self.cats()["t1"][1], "geen regel")   # de regel doet niets
        self.act(action="delete", id=r["id"])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM own_rules"), [(0,)])

    # ------------------------------------------------------------ tegenpartij-regels
    def test_editor_never_shows_merchant_key(self):
        # De sleutel kan een incassant-ID met machtigingskenmerk of een IBAN
        # zijn: de editor gebruikt hem alleen voor de API, nooit in beeld
        js = open(os.path.join(os.path.dirname(__file__), "..", "app", "static", "app.js"), encoding="utf-8").read()
        body = js[js.index("function settingsRules()"):js.index("// De velden van het open regelformulier")]
        self.assertNotIn("esc(m.key)", body)
        self.assertNotIn("|| m.key", body)
        self.assertIn("key: m.key", js[js.index("async function ruleChange"):])

    def test_delete_merchant_keeps_manual_choice(self):
        add_tx(self.db, "t1", "2026-03-01", -500, "Winkel Voorbeeld", "aankoop")
        add_tx(self.db, "t2", "2026-03-02", -500, "Winkel Voorbeeld", "aankoop")
        self.store.categorize("t1", "Huis & tuin", "merchant")
        self.store.categorize("t2", "Overig", "tx")
        self.sql("INSERT INTO merchant_rules VALUES ('VERDWENEN', 'Winkelen')")
        lst = {m["key"]: m for m in self.store.data()["merchant_rules"]}
        self.assertEqual((lst["WINKEL VOORBEELD"]["hits"], lst["WINKEL VOORBEELD"]["name"]), (1, "Winkel Voorbeeld"))
        self.assertEqual((lst["VERDWENEN"]["hits"], lst["VERDWENEN"]["name"]), (0, ""))
        self.act(action="delete_merchant", key="WINKEL VOORBEELD")
        self.assertEqual(self.sql("SELECT key FROM merchant_rules"), [("VERDWENEN",)])
        self.assertEqual(self.sql("SELECT uid, category FROM tx_overrides"), [("t2", "Overig")])
        for key in ("WINKEL VOORBEELD", "", None, 12):
            with self.assertRaises(ValueError):
                self.act(action="delete_merchant", key=key)


# ------------------------------------------------------------------ route

def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class RouteTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.store = app.Store(os.path.join(self.dir.name, "finapp.db"))
        self.port = _free_port()
        srv = app.Server(("127.0.0.1", self.port), app.make_handler(self.store, self.port))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)

    def send(self, path, raw, length=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        self.addCleanup(c.close)
        c.putrequest("POST", path, skip_host=True, skip_accept_encoding=True)
        c.putheader("Host", "127.0.0.1:%d" % self.port)
        c.putheader("X-FinApp", "1")
        c.putheader("X-FinApp-Generation", self.store.gen_token)
        c.putheader("Content-Type", "application/json")
        c.putheader("Content-Length", str(len(raw)) if length is None else length)
        c.endheaders()
        if length is None:
            c.send(raw)
        r = c.getresponse()
        return r.status, json.loads(r.read().decode("utf-8"))

    def padded(self, size):
        """Een geldig verzoek van precies 'size' bytes."""
        base = json.dumps({"action": "add", "rule": {"pattern": "voorbeeld", "category": "Winkelen"}})
        raw = base[:-1] + " " * (size - len(base)) + "}"
        self.assertEqual(len(raw), size)
        return raw.encode("utf-8")

    def test_route(self):
        st, body = self.send("/api/rules", json.dumps({"action": "add", "rule": {
            "pattern": "<b>Voorbeeld & \"zoon\" \\</b>", "category": "Winkelen"}}).encode("utf-8"))
        self.assertEqual(st, 200)
        rule = self.store.data()["own_rules"][0]
        self.assertEqual(rule["pattern"], '<b>Voorbeeld & "zoon" \\</b>')
        self.assertEqual(self.send("/api/rules", b'{"action": "wis"}')[0], 400)
        self.assertEqual(self.send("/api/rules", b"[1, 2]")[0], 400)
        self.assertEqual(self.send("/api/rules", b"{niet json")[0], 400)

    def test_size_limit(self):
        self.assertEqual(self.send("/api/rules", self.padded(app.RULES_MAX_BODY))[0], 200)
        self.assertEqual(self.send("/api/rules", self.padded(app.RULES_MAX_BODY + 1))[0], 413)
        for bad in ("-1", "abc", "1e3", "+5", "", "9" * 5000):
            self.assertEqual(self.send("/api/rules", b"", length=bad)[0], 400, bad[:10])
        self.assertEqual(len(self.store.data()["own_rules"]), 1)

    def test_missing_or_double_length(self):
        for lengths in ([], ["2", "2"]):
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
            self.addCleanup(c.close)
            c.putrequest("POST", "/api/rules", skip_host=True, skip_accept_encoding=True)
            c.putheader("Host", "127.0.0.1:%d" % self.port)
            c.putheader("X-FinApp", "1")
            for n in lengths:
                c.putheader("Content-Length", n)
            c.endheaders()
            r = c.getresponse()
            self.assertEqual(r.status, 400, lengths)
            r.read()

    def test_bad_json_gives_dutch_message(self):
        for raw in (b"{", b"\xff\xfe", b"[" * 60000):
            st, body = self.send("/api/rules", raw)
            self.assertEqual(st, 400, raw[:5])
            self.assertIn("geen geldige JSON", body["error"])

    def test_other_routes_keep_their_limit(self):
        # bulklabels sturen lange lijsten met uid's mee
        lid = self.store.label({"action": "add", "name": "Voorbeeld"})["id"]
        raw = json.dumps({"label_id": lid, "action": "add",
                          "uids": ["bank:%040d" % i for i in range(3000)]}).encode("utf-8")
        self.assertGreater(len(raw), app.RULES_MAX_BODY)
        self.assertEqual(self.send("/api/tx_labels", raw)[0], 200)


if __name__ == "__main__":
    unittest.main()
