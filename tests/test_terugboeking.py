"""Terugboekingen in de indeling (#153).

Een terugboeking (RvslInd in CAMT.053) krijgt de categorie alsof ze de
oorspronkelijke boeking was: regels met een richting, eigen regels en de
terugval zonder regel kijken naar de richting van het origineel. Het bedrag
zelf blijft zoals het is, zodat beide in de categorie tegen elkaar wegvallen.

De standaardregels staan hier vast (mock), zodat een wijziging in
app/rules.py deze tests niet raakt. Alle namen en teksten zijn verzonnen.

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app"))
sys.path.insert(0, HERE)

import app  # noqa: E402
import engine  # noqa: E402
import rules  # noqa: E402
from test_camt import IBAN, doc, ntry  # noqa: E402

CATS = rules.catalog()

# vaste standaardregels voor deze tests
FAKE_RULES = [
    (r"WATERBEDRIJF VOORBEELD", "Water", {"sign": "out"}),
    (r"WERKGEVER VOORBEELD", "Salaris", {"sign": "in"}),
    (r"STROOM VOORBEELD", "Energie", {}),
]


def tx(uid="t1", amount=-10000, counterparty="Waterbedrijf Voorbeeld", description="Termijn maart",
       tx_type="incasso", reversal=0, source="bank", date="2026-03-05", iban="", key=None):
    return {"uid": uid, "source": source, "tx_type": tx_type, "date": date, "amount": amount,
            "counterparty": counterparty, "counterparty_iban": iban, "description": description,
            "merchant_key": key or counterparty.upper(), "country": "", "reversal": reversal}


def reversal_of(t, uid="r1"):
    """De terugboeking van t: hetzelfde bedrag met het andere teken, met de vlag."""
    return dict(t, uid=uid, amount=-t["amount"], reversal=1)


def categorizer(own_rules=(), overrides=None, merchant=None, ibans=(), names=(), vacations=(), home=()):
    return engine.Categorizer(CATS, overrides or {}, merchant or {}, list(ibans), list(names), vacations,
                              home_places=list(home), own_rules=own_rules)


def own(rid, pattern, category, sign="", source=""):
    return {"id": rid, "pattern": pattern, "category": category, "source": source, "sign": sign}


class FixedRules(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(engine.default_rules, "RULES", FAKE_RULES)
        patch.start()
        self.addCleanup(patch.stop)


class Richting(unittest.TestCase):
    def test_rule_direction(self):
        self.assertEqual(engine.rule_direction(tx(amount=-500)), "out")
        self.assertEqual(engine.rule_direction(tx(amount=500)), "in")
        self.assertEqual(engine.rule_direction(tx(amount=500, reversal=1)), "out")
        self.assertEqual(engine.rule_direction(tx(amount=-500, reversal=1)), "in")
        self.assertEqual(engine.rule_direction(tx(amount=0, reversal=1)), "out")    # als direction
        t = tx(amount=500)
        del t["reversal"]                       # een transactie zonder het veld: geen terugboeking
        self.assertEqual(engine.rule_direction(t), "in")

    def test_kaartterugboeking_is_geen_terugboeking(self):
        # het type 'terugboeking kaart' (code 600) is een terugbetaling, geen RvslInd
        self.assertFalse(engine.is_reversal(tx(tx_type="terugboeking kaart")))
        self.assertTrue(engine.is_reversal(tx(tx_type="terugboeking kaart", reversal=1)))


class StandaardRegels(FixedRules):
    def test_regel_voor_afschrijvingen_past_op_de_terugboeking(self):
        heen = tx()
        terug = reversal_of(heen)
        cz = categorizer()
        self.assertEqual(cz.categorize(heen), ("Water", "standaardregel"))
        self.assertEqual(cz.categorize(terug), ("Water", "standaardregel"))
        self.assertEqual(heen["amount"] + terug["amount"], 0)

    def test_gewone_bijschrijving_blijft_buiten_de_regel(self):
        # dezelfde tekst, positief, zonder RvslInd: de richting uit geldt niet
        cz = categorizer()
        self.assertEqual(cz.categorize(tx(amount=10000)), ("Overige inkomsten", "geen regel"))
        # ook na een terugboeking met dezelfde tekst in dezelfde ronde (de memo kent de richting)
        cz.categorize(tx(uid="r1", amount=10000, reversal=1))
        self.assertEqual(cz.categorize(tx(uid="t2", amount=10000)), ("Overige inkomsten", "geen regel"))

    def test_regel_voor_bijschrijvingen(self):
        salaris = tx(amount=300000, counterparty="Werkgever Voorbeeld", description="Salaris maart",
                     tx_type="overboeking")
        cz = categorizer()
        self.assertEqual(cz.categorize(salaris), ("Salaris", "standaardregel"))
        # de negatieve terugboeking van een bijschrijving valt eronder ...
        self.assertEqual(cz.categorize(reversal_of(salaris)), ("Salaris", "standaardregel"))
        # ... de positieve terugboeking van een afschrijving niet meer
        betaling = dict(salaris, uid="t2", amount=-300000)
        terug = reversal_of(betaling, "r2")
        self.assertNotEqual(cz.categorize(terug)[0], "Salaris")
        self.assertEqual(cz.categorize(terug), cz.categorize(betaling))

    def test_regel_zonder_richting_blijft_gelijk(self):
        heen = tx(counterparty="Stroom Voorbeeld")
        cz = categorizer()
        for t in (heen, reversal_of(heen), tx(uid="t2", amount=10000, counterparty="Stroom Voorbeeld")):
            self.assertEqual(cz.categorize(t), ("Energie", "standaardregel"))


class EigenRegels(FixedRules):
    def test_eigen_regel_uit(self):
        heen = tx(counterparty="Bloemist Voorbeeld", description="Boeket", tx_type="pin")
        regels = [own(1, "bloemist voorbeeld", "Cadeaus & attenties", sign="out")]
        cz = categorizer(regels)
        self.assertEqual(cz.categorize(heen), ("Cadeaus & attenties", "eigen regel"))
        self.assertEqual(cz.categorize(reversal_of(heen)), ("Cadeaus & attenties", "eigen regel"))
        self.assertEqual(cz.decided["r1"], ("eigen", 1))
        # een gewone bijschrijving met dezelfde tekst niet
        self.assertEqual(cz.categorize(dict(heen, uid="t2", amount=10000)), ("Overige inkomsten", "geen regel"))

    def test_eigen_regel_bij(self):
        heen = tx(amount=5000, counterparty="Vereniging Voorbeeld", description="Teruggave", tx_type="overboeking")
        cz = categorizer([own(1, "vereniging voorbeeld", "Overige inkomsten", sign="in")])
        self.assertEqual(cz.categorize(heen), ("Overige inkomsten", "eigen regel"))
        self.assertEqual(cz.categorize(reversal_of(heen)), ("Overige inkomsten", "eigen regel"))
        self.assertEqual(cz.categorize(dict(heen, uid="t2", amount=-5000))[1], "geen regel")

    def test_own_rule_applies(self):
        r = engine.prepare_own_rules([own(1, "waterbedrijf", "Water", sign="out")])[0]
        self.assertTrue(engine.own_rule_applies(r, tx()))
        self.assertTrue(engine.own_rule_applies(r, tx(amount=10000, reversal=1)))
        self.assertFalse(engine.own_rule_applies(r, tx(amount=10000)))
        self.assertFalse(engine.own_rule_applies(r, tx(amount=-10000, reversal=1)))


class Voorrang(FixedRules):
    def test_tegenpartij_regel_en_handmatig_gaan_voor(self):
        terug = reversal_of(tx())
        self.assertEqual(categorizer(merchant={"WATERBEDRIJF VOORBEELD": "Overig"}).categorize(terug),
                         ("Overig", "tegenpartij-regel"))
        self.assertEqual(categorizer(overrides={"r1": "Zorgkosten"}).categorize(terug), ("Zorgkosten", "handmatig"))

    def test_eigen_rekening(self):
        heen = tx(amount=-50000, counterparty="Spaarrekening", description="Sparen", tx_type="overboeking",
                  iban="NL00DEMO0000000002")
        cz = categorizer(ibans=["NL00DEMO0000000002"])
        self.assertEqual(cz.categorize(reversal_of(heen)), ("Interne overboeking", "eigen rekening"))


class ZonderRegel(FixedRules):
    """Zonder regel valt de terugboeking zoals het origineel, met de
    bestaande logica per type."""

    def assertSameAsOriginal(self, heen, expected):
        cz = categorizer()
        self.assertEqual(cz.categorize(heen), expected)
        self.assertEqual(cz.categorize(reversal_of(heen)), expected)

    def test_afschrijvingen(self):
        cases = [
            ("incasso", "Onbekend Voorbeeld", "Termijn", ("Overig", "geen regel")),
            ("overboeking", "Persoon Voorbeeld", "Bedankt", ("Betalingen aan personen", "geen regel")),
            ("overboeking", "Leverancier Voorbeeld", "Factuur 12", ("Overig", "geen regel")),
            ("pin", "Winkel Voorbeeld", "Winkel Voorbeeld  THUISSTAD  BEA Nr 1AB234 05.03.26 12.00",
             ("Overig", "geen regel")),
            ("ideal", "Webwinkel Voorbeeld", "Bestelling", ("Overig", "geen regel")),
            ("", "Onbekend Voorbeeld", "", ("Overig", "geen regel")),    # leeg type
        ]
        for tx_type, cp, desc, expected in cases:
            with self.subTest(tx_type=tx_type, cp=cp):
                self.assertSameAsOriginal(tx(counterparty=cp, description=desc, tx_type=tx_type), expected)

    def test_negatieve_terugboeking_van_een_bijschrijving(self):
        for tx_type in ("overboeking", "ideal", ""):
            with self.subTest(tx_type=tx_type):
                self.assertSameAsOriginal(tx(amount=2500, counterparty="Klant Voorbeeld", description="Factuur 7",
                                             tx_type=tx_type), ("Overige inkomsten", "geen regel"))

    def test_kaartterugboekingen(self):
        # de terugbetaling van een kaartbetaling (code 600) en de terugboeking daarvan
        self.assertSameAsOriginal(tx(amount=2500, counterparty="Winkel Voorbeeld", description="Retour",
                                     tx_type="terugboeking kaart"), ("Overig", "terugbetaling"))
        self.assertSameAsOriginal(tx(amount=2500, source="amex", counterparty="Winkel Voorbeeld",
                                     description="Retour", tx_type="creditcard"), ("Overig", "terugbetaling"))


class Vakantie(FixedRules):
    def test_teruggeboekte_pinbetaling_op_vakantie(self):
        heen = tx(date="2026-07-11", counterparty="Restaurant Voorbeeld", tx_type="pin",
                  description="Restaurant Voorbeeld  VERWEGSTAD  BEA Nr 1AB234 11.07.26 20.00")
        cz = categorizer(vacations=[{"start": "2026-07-04", "end": "2026-07-17", "name": "Zomer"}],
                         home=["THUISSTAD"])
        self.assertEqual(cz.categorize(heen), ("Uitgaven op vakantie", "vakantie: Zomer"))
        self.assertEqual(cz.categorize(reversal_of(heen)), ("Uitgaven op vakantie", "vakantie: Zomer"))

    def test_terugboeking_maakt_geen_plaats_thuis(self):
        def pin(uid, d, reversal=0):
            return tx(uid=uid, date=d, tx_type="pin", counterparty="Bakker Voorbeeld", reversal=reversal,
                      amount=1250 if reversal else -1250,
                      description="Bakker Voorbeeld  ANDERSTAD  BEA Nr 1AB234 10.%s.26 09.00" % d[5:7])
        txs = [pin("p1", "2026-01-10"), pin("p2", "2026-02-10"), pin("r3", "2026-03-10", reversal=1)]
        cz = categorizer()
        cz.prepare(txs)
        self.assertEqual(cz.place_months, {"ANDERSTAD": 2})
        self.assertNotIn("ANDERSTAD", cz.learned_places)
        cz.prepare(txs[:2] + [pin("p3", "2026-03-10")])
        self.assertIn("ANDERSTAD", cz.learned_places)


class VasteLasten(unittest.TestCase):
    def test_negatieve_terugboeking_is_geen_termijn(self):
        months = ["2026-%02d-05" % m for m in range(1, 8)]
        txs = [tx(uid="t%d" % i, date=d, amount=-4000, counterparty="Club Voorbeeld", tx_type="incasso")
               for i, d in enumerate(months)]
        # de terugboeking van een bijschrijving van dezelfde tegenpartij, midden in de maand
        txs.append(tx(uid="r1", date="2026-04-18", amount=-4000, counterparty="Club Voorbeeld", reversal=1))
        txs.sort(key=lambda t: t["date"], reverse=True)
        cat_of = {t["uid"]: "Sport & wellness" for t in txs}
        kind_of = {"Sport & wellness": "expense"}
        recurring, member = engine.find_recurring(txs, cat_of, kind_of, {}, "2026-07-20")
        self.assertEqual([r["period"] for r in recurring], ["Maandelijks"])
        self.assertNotIn("r1", member)
        self.assertIn("t3", member)


class HypotheekRegel(unittest.TestCase):
    """Met de echte standaardregels: sinds #158 geldt de regel HYPOTHE alleen
    voor afschrijvingen. De terugboeking van een termijn valt er via
    rule_direction toch onder."""

    def test_teruggeboekte_hypotheektermijn(self):
        heen = tx(amount=-150000, counterparty="Hypotheekbank Voorbeeld", description="Hypotheek termijn maart")
        cz = categorizer()
        self.assertEqual(cz.categorize(heen), ("Huur & hypotheek", "standaardregel"))
        self.assertEqual(cz.categorize(reversal_of(heen)), ("Huur & hypotheek", "standaardregel"))
        # een gewone bijschrijving met dezelfde tekst niet
        self.assertNotEqual(cz.categorize(dict(heen, uid="t2", amount=150000))[0], "Huur & hypotheek")


class Bestaand(FixedRules):
    def test_eerder_ingelezen_terugboeking_verandert_niet(self):
        # een rij van vóór #153 heeft reversal 0: die valt zoals voorheen
        self.assertEqual(categorizer().categorize(tx(amount=10000)), ("Overige inkomsten", "geen regel"))


class ViaStore(FixedRules):
    """Van afschrift tot indeling: inlezen, opslaan, opnieuw inlezen en Testen."""

    def setUp(self):
        super().setUp()
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.db = os.path.join(d.name, "finapp.db")
        self.store = app.Store(self.db)

    @staticmethod
    def incasso(ind, extra=""):
        details = ("<NtryDtls><TxDtls><Refs><EndToEndId>E9</EndToEndId><MndtId>M-0001</MndtId></Refs>"
                   "<RltdPties><Dbtr><Nm>Rekeninghouder Demo</Nm></Dbtr>"
                   "<DbtrAcct><Id><IBAN>%s</IBAN></Id></DbtrAcct>"
                   "<Cdtr><Nm>Waterbedrijf Voorbeeld</Nm><Id><OrgId><Othr><Id>NL00ZZZ000000000001</Id>"
                   "</Othr></OrgId></Id></Cdtr>"
                   "<CdtrAcct><Id><IBAN>NL00DEMO0000000099</IBAN></Id></CdtrAcct></RltdPties>"
                   "<RmtInf><Ustrd>Termijn maart</Ustrd></RmtInf></TxDtls></NtryDtls>" % IBAN)
        return ntry(amount="100.00", ind=ind, extra=extra, details=details)

    def sql(self, q):
        c = sqlite3.connect(self.db)
        try:
            return c.execute(q).fetchall()
        finally:
            c.close()

    def test_inlezen_en_indelen(self):
        blob = doc([self.incasso("DBIT"), self.incasso("CRDT", "<RvslInd>true</RvslInd>")])
        self.assertEqual(self.store.import_file("demo.xml", blob)["added"], 2)
        self.assertEqual(self.sql("SELECT amount, reversal, tx_type FROM transactions ORDER BY amount"),
                         [(-10000, 0, "incasso"), (10000, 1, "incasso")])
        txs = self.store.data()["transactions"]
        self.assertEqual([(t["amount"], t["category"], t["reversal"]) for t in sorted(txs, key=lambda t: t["amount"])],
                         [(-10000, "Water", 0), (10000, "Water", 1)])
        # opnieuw inlezen: dubbel, en de vlag blijft
        res = self.store.import_file("demo.xml", blob)
        self.assertEqual((res["added"], res["duplicates"]), (0, 2))
        self.assertEqual(self.sql("SELECT reversal FROM transactions ORDER BY amount"), [(0,), (1,)])

    def rows(self):
        return self.sql("SELECT * FROM transactions ORDER BY amount")

    def test_opnieuw_inlezen_zet_de_vlag(self):
        # een terugboeking die vóór #153 is ingelezen: dezelfde rij, met reversal 0
        blob = doc([self.incasso("DBIT"), self.incasso("CRDT", "<RvslInd>true</RvslInd>")])
        self.store.import_file("demo.xml", blob)
        c = sqlite3.connect(self.db)
        c.execute("UPDATE transactions SET reversal=0")
        c.commit()
        c.close()
        cats = {t["amount"]: t["category"] for t in self.store.data()["transactions"]}
        self.assertEqual(cats, {-10000: "Water", 10000: "Overige inkomsten"})
        before, imports = self.rows(), self.sql("SELECT * FROM imports")
        res = self.store.import_file("demo.xml", blob)
        self.assertEqual((res["added"], res["duplicates"]), (0, 2))
        # alleen de vlag van de terugboeking verandert; de gewone dubbele boeking niet
        after = self.rows()
        self.assertEqual(after[0], before[0])
        self.assertEqual(tuple(after[1])[:-1], tuple(before[1])[:-1])
        self.assertEqual([r[-1] for r in after], [0, 1])
        self.assertEqual(self.sql("SELECT * FROM imports"), imports)
        cats = {t["amount"]: t["category"] for t in self.store.data()["transactions"]}
        self.assertEqual(cats, {-10000: "Water", 10000: "Water"})

    def test_vlag_gaat_nooit_terug_naar_0(self):
        # alleen een Cdtr: met en zonder RvslInd dezelfde naam, en dus dezelfde
        # uid (de vlag zit niet in de hash-invoer)
        self.store.import_file("demo.xml", doc([ntry(ind="CRDT", extra="<RvslInd>true</RvslInd>")]))
        res = self.store.import_file("demo.xml", doc([ntry(ind="CRDT")]))
        self.assertEqual((res["added"], res["duplicates"]), (0, 1))
        self.assertEqual(self.sql("SELECT reversal FROM transactions"), [(1,)])

    def test_testen_van_een_eigen_regel_telt_de_terugboeking(self):
        self.store.import_file("demo.xml", doc([self.incasso("DBIT"),
                                                self.incasso("CRDT", "<RvslInd>1</RvslInd>")]))
        res = self.store.rules_action({"action": "test", "rule": {"pattern": "waterbedrijf voorbeeld",
                                                                  "category": "Energie", "sign": "out"}})
        self.assertEqual((res["hits"], res["blocked"], res["changed"]), (2, 0, 2))

    def test_bestaande_rij_zonder_vlag(self):
        # een terugboeking die vóór #153 is ingelezen, is niet meer te herkennen
        c = sqlite3.connect(self.db)
        c.execute("INSERT INTO transactions (uid, source, account, date, amount, counterparty, counterparty_iban, "
                  "description, tx_type, creditor_id, mandate_id, cardholder, foreign_amt, merchant_key, import_id) "
                  "VALUES ('oud', 'bank', ?, '2026-03-05', 10000, 'Waterbedrijf Voorbeeld', '', 'Termijn maart', "
                  "'incasso', '', '', '', '', 'WATERBEDRIJF VOORBEELD', 1)", (IBAN,))
        c.commit()
        c.close()
        (t,) = self.store.data()["transactions"]
        self.assertEqual((t["reversal"], t["category"]), (0, "Overige inkomsten"))


if __name__ == "__main__":
    unittest.main()
