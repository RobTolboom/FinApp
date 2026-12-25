"""Tests voor #135: standaardregels die midden in woorden pasten, en de
hypotheekregel die ook bijschrijvingen pakte. De voorbeelden gaan door de
volledige categorisering (Categorizer, en voor de hypotheek ook Store), niet
alleen door losse reguliere expressies. Alle gegevens zijn verzonnen.

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import json
import os
import re
import sqlite3
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app"))

import app  # noqa: E402
import engine  # noqa: E402
import rules  # noqa: E402

# (tegenpartij, omschrijving, soort boeking, bedrag in centen, verwachte categorie)
# Zonder passende regel geldt de terugval van de Categorizer: een pin- of
# iDEAL-betaling wordt Overig, een overboeking zonder zakelijk kenmerk
# Betalingen aan personen, een bijschrijving Overige inkomsten.
FOUND = [
    ("UNIVE SCHADE", "polis 123", "incasso", -2500, "Verzekeringen"),
    ("Univé Voorbeeld", "polis 123", "incasso", -2500, "Verzekeringen"),
    ("Voorbeeld Assuradeuren", "MOTORVOERTUIGEN WA polis 123", "incasso", -4100, "Verzekeringen"),
    ("Hypotheekbank Voorbeeld", "HYPOTHEEK TERMIJN 03", "incasso", -84321, "Huur & hypotheek"),
    ("BAKKERIJ VOORBEELD", "VOORBEELDSTAD", "pin", -650, "Boodschappen"),
    ("BLUE WATER DIVERS", "duikcursus", "pin", -9500, "Uitgaven op vakantie"),
    ("Vakantiepark Voorbeeld", "VAKANTIE 2026", "ideal", -45000, "Uitgaven op vakantie"),
    ("Action 1720", "ACTION 1720 VOORBEELDSTAD", "pin", -1299, "Winkelen"),
    ("ACTION1720", "VOORBEELDSTAD", "pin", -1299, "Winkelen"),
    ("HEMA 0231", "HEMA 0231 VOORBEELDSTAD", "pin", -899, "Winkelen"),
    ("HEMA0231", "VOORBEELDSTAD", "pin", -899, "Winkelen"),
    ("SUPERMARKET VOORBEELD", "VOORBEELDSTAD", "pin", -2345, "Boodschappen"),
    ("MINIMARKET VOORBEELD", "VOORBEELDSTAD", "pin", -345, "Boodschappen"),
    ("ALDI 123 VOORBEELDSTAD", "", "pin", -3456, "Boodschappen"),
    ("ALDI123", "VOORBEELDSTAD", "pin", -3456, "Boodschappen"),
    ("ENGEN VOORBEELD", "brandstof", "pin", -6000, "Laden & tanken"),
    ("ENGEN123", "VOORBEELDSTAD", "pin", -6000, "Laden & tanken"),
    ("ESSENT RETAIL ENERGIE BV", "termijnbedrag", "incasso", -12000, "Energie"),
    ("UBER *TRIP", "VOORBEELDSTAD", "online kaart", -1850, "Openbaar vervoer & taxi"),
    ("UBERTRIP", "VOORBEELDSTAD", "online kaart", -1850, "Openbaar vervoer & taxi"),
    ("UBER EATS", "VOORBEELDSTAD", "online kaart", -2450, "Bezorging & afhaal"),
    ("PLEX INC", "PLEX PASS", "online kaart", -499, "Streaming"),
    ("TRAKT.TV", "abonnement", "online kaart", -300, "Streaming"),
    ("TROUW ABONNEMENT", "", "incasso", -3200, "Kranten & tijdschriften"),
    ("BEVER 012 VOORBEELDSTAD", "", "pin", -7999, "Huis & tuin"),
    ("BEVER012", "VOORBEELDSTAD", "pin", -7999, "Huis & tuin"),
    ("ZUIVER VOORBEELD", "bestelling", "ideal", -19900, "Huis & tuin"),
    ("LUSH VOORBEELDSTAD", "", "pin", -1295, "Persoonlijke verzorging"),
    ("MELIA HOTELS VOORBEELD", "", "online kaart", -24000, "Overnachtingen"),
    ("Belastingdienst", "MOTORRIJTUIGENBELASTING 2026", "incasso", -9300, "Auto & onderhoud"),
    ("Belastingdienst", "MOTORVOERTUIGENBELASTING 2026", "incasso", -9300, "Auto & onderhoud"),
    ("Voorbeeld BV", "VAKANTIEGELD 2026", "overboeking", 150000, "Salaris"),
]

# Teksten die een regel vóór #135 ten onrechte vond.
NOT_FOUND = [
    ("Universiteit Voorbeeldstad", "collegegeld 2026", "ideal", -250000, "Overig"),
    ("UNIVERSAL MUSIC VOORBEELD", "", "ideal", -1500, "Overig"),
    ("Belastingdienst", "teruggaaf hypotheekrente 2026", "overboeking", 45000, "Belastingdienst & toeslagen"),
    ("Voorbeeld", "TERUGGAAF hypotheekrente 2026", "overboeking", 45000, "Overige inkomsten"),
    ("Hypotheekbank Voorbeeld", "restitutie rente", "overboeking", 5000, "Overige inkomsten"),
    ("Winkel Voorbeeld", "diverse boodschappen", "pin", -2000, "Overig"),
    ("Winkel Voorbeeld", "diversen", "pin", -2000, "Overig"),
    ("Webwinkel Voorbeeld", "FOREIGN TRANSACTION FEE", "online kaart", -150, "Overig"),
    ("THEMAPARK VOORBEELD", "VOORBEELDSTAD", "pin", -3500, "Overig"),
    ("Webwinkel Voorbeeld", "BETALINGSSCHEMA 3", "ideal", -5000, "Overig"),
    ("MARKETING VOORBEELD BV", "factuur 123", "overboeking", -50000, "Overig"),
    ("AMAZON MARKETPLACE", "bestelling", "online kaart", -2999, "Winkelen"),
    ("Voorbeeld Persoon", "terugbrengen geleend geld", "overboeking", -5000, "Betalingen aan personen"),
    ("AMAZON ESSENTIALS", "bestelling", "online kaart", -1999, "Winkelen"),
    ("Hubert Voorbeeld", "", "overboeking", -2500, "Betalingen aan personen"),
    ("AUBERGE VOORBEELD", "VOORBEELDSTAD", "pin", -6400, "Overig"),
    # alleen de begingrens van \bUBER ?EATS houdt deze tegen
    ("HUBEREATS VOORBEELD", "VOORBEELDSTAD", "ideal", -2450, "Overig"),
    ("SPORTCOMPLEX VOORBEELD", "VOORBEELDSTAD", "pin", -800, "Overig"),
    ("Voorbeeld Persoon", "traktatie klas", "overboeking", -1200, "Betalingen aan personen"),
    ("TROUWRINGEN VOORBEELD", "VOORBEELDSTAD", "pin", -89000, "Overig"),
    ("Scouting Voorbeeld", "contributie BEVERS", "ideal", -3000, "Overig"),
    ("HOOGHEEMRAADSCHAP VOORBEELD", "ZUIVERINGSHEFFING 2026", "incasso", -14000, "Overig"),
    ("BLUSH VOORBEELD", "VOORBEELDSTAD", "pin", -1500, "Overig"),
    ("Amelia Voorbeeld", "", "overboeking", -2500, "Betalingen aan personen"),
    # alleen de begingrens van \bMELIÁ (met accent) houdt deze tegen
    ("Ameliá Voorbeeld", "", "overboeking", -2500, "Betalingen aan personen"),
    ("Rinaldi Voorbeeld", "", "overboeking", -2500, "Betalingen aan personen"),
    ("Voorbeeld BV", "VAKANTIEGELD 2026", "overboeking", -150000, "Overig"),
]


def tx(uid, counterparty, description, tx_type, amount, source=None):
    if source is None:
        source = "amex" if tx_type == "creditcard" else "bank"
    return {"uid": uid, "source": source, "tx_type": tx_type, "date": "2026-03-10", "amount": amount,
            "counterparty": counterparty, "counterparty_iban": "", "merchant_key": counterparty.upper(),
            "description": description, "country": ""}


class BoundaryTest(unittest.TestCase):
    def categorize(self, cases):
        txs = [tx("b%d" % i, *c[:4]) for i, c in enumerate(cases)]
        cz = engine.Categorizer(rules.catalog(), {}, {}, [], [], [])
        cz.prepare(txs)
        return [cz.categorize(t) for t in txs]

    def test_found(self):
        for case, (cat, why) in zip(FOUND, self.categorize(FOUND)):
            self.assertEqual((cat, why), (case[4], "standaardregel"), case[:2])

    def test_not_found_by_the_old_match(self):
        for case, (cat, why) in zip(NOT_FOUND, self.categorize(NOT_FOUND)):
            self.assertEqual(cat, case[4], case[:2])

    def test_own_choice_still_wins(self):
        # een handmatige keuze verandert niet door de nieuwe regels
        t = tx("h1", "Belastingdienst", "teruggaaf hypotheekrente 2026", "overboeking", 45000)
        cz = engine.Categorizer(rules.catalog(), {"h1": "Huur & hypotheek"}, {}, [], [], [])
        cz.prepare([t])
        self.assertEqual(cz.categorize(t), ("Huur & hypotheek", "handmatig"))

    def test_rules_compile_and_point_to_categories(self):
        names = {c[0] for c in rules.CATEGORIES}
        for pat, cat, _ in rules.RULES:
            re.compile(pat, re.I)
            self.assertIn(cat, names, pat[:40])


class MortgageTest(unittest.TestCase):
    """De hypotheekregel geldt alleen voor afschrijvingen; de splitsing in
    rente en aflossing volgt het instelbare patroon (#104) en blijft werken."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.db = os.path.join(self.dir.name, "finapp.db")
        self.store = app.Store(self.db)
        self.sql("INSERT INTO mortgage_parts (name, principal, rate, term_months, start, kind) "
                 "VALUES ('Deel 1', 20000000, 3.0, 360, '2026-01-01', 'annuitair')")

    def sql(self, q, args=()):
        c = sqlite3.connect(self.db)
        try:
            r = c.execute(q, args).fetchall()
            c.commit()
            return r
        finally:
            c.close()

    def add(self, uid, date, amount, counterparty, description):
        self.sql("INSERT INTO transactions (uid, source, account, date, amount, counterparty, counterparty_iban, "
                 "description, tx_type, creditor_id, mandate_id, cardholder, foreign_amt, merchant_key, import_id) "
                 "VALUES (?,'bank','NL00DEMO0000000001',?,?,?,'',?,'overboeking','','','','',?,1)",
                 (uid, date, amount, counterparty, description, counterparty.upper()))

    def data(self):
        return {t["uid"]: t for t in self.store.data()["transactions"]}

    def add_month(self):
        self.add("h1", "2026-02-01", -84321, "Voorbeeldbank Hypotheken", "TERMIJN 02-2026")
        self.add("h2", "2026-02-03", -95000, "Woonstichting Voorbeeld", "HUUR februari")
        self.add("h3", "2026-02-10", 5000, "Voorbeeldbank Hypotheken", "restitutie rente")
        self.add("h4", "2026-02-15", 45000, "Belastingdienst", "teruggaaf hypotheekrente 2026")

    def check_refunds(self, txs):
        self.assertEqual(txs["h3"]["category"], "Overige inkomsten")
        self.assertEqual(txs["h4"]["category"], "Belastingdienst & toeslagen")
        self.assertNotIn("h3#aflossing", txs)
        self.assertNotIn("h4#aflossing", txs)

    def test_default_pattern(self):
        self.add_month()
        txs = self.data()
        self.assertEqual(txs["h1"]["category"], "Huur & hypotheek")
        self.assertEqual(txs["h2"]["category"], "Huur & hypotheek")
        self.assertIn("h1#aflossing", txs)
        self.assertNotIn("h2#aflossing", txs)
        self.check_refunds(txs)

    def test_own_pattern(self):
        # een eigen patroon dat niet op HYPOTHE leunt: de termijn valt via de
        # standaardregel onder Huur & hypotheek en wordt via het patroon gesplitst
        self.sql("INSERT OR REPLACE INTO settings VALUES (?,?)", ("mortgage_match", json.dumps("VOORBEELDBANK|ANDERE BANK")))
        self.add_month()
        txs = self.data()
        self.assertEqual(txs["h1"]["category"], "Huur & hypotheek")
        rep = txs.get("h1#aflossing")
        self.assertIsNotNone(rep)
        self.assertEqual(rep["category"], "Aflossing hypotheek")
        self.assertEqual(txs["h1"]["amount"] + rep["amount"], -84321)
        self.assertNotIn("h2#aflossing", txs)
        self.check_refunds(txs)


if __name__ == "__main__":
    unittest.main()
