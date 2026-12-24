"""Regressietest voor de volledige verwerking in Store.data (#50).

Bouwt een vaste situatie op met verzonnen gegevens en vergelijkt per
transactie de uitkomst van Store.data met een vastgelegde momentopname in
tests/fixtures/data_snapshot.json: categorie, reden, soort, uitsluiting,
bedrag (na de hypotheeksplitsing) en de vaste last waar de transactie bij
hoort, plus de lijst met vaste lasten.

De situatie raakt alle stappen die bij het categoriseren een rol spelen:
eigen rekening en eigen naam, een handmatige keuze, een tegenpartij-regel,
een vakantie met geleerde thuisplaatsen, de Amex-correctie, de
hypotheeksplitsing, een uitgesloten transactie en een categorie die
automatisch buiten de gemiddelden valt. Een paar extra transacties hebben
Unicode en dubbele witruimte in de omschrijving, zodat een verandering in
hoe de standaardregels de tekst lezen, opvalt.

Verandert de uitkomst bewust (bijvoorbeeld door een nieuwe standaardregel),
werk de momentopname dan bij en lees het verschil na in de diff:

    python3 tests/test_data_snapshot.py --bijwerken
"""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app"))

import app  # noqa: E402

SNAPSHOT = os.path.join(HERE, "fixtures", "data_snapshot.json")
DEMO = os.path.join(HERE, "..", "tools", "demo_data.py")

# uit tools/demo_data.py
IBAN_SPAAR = "NL00DEMO0000000002"
EIGEN_NAAM = "Demo Gebruiker"

# Extra banktransacties met Unicode en dubbele witruimte. De eerste lijkt op
# een standaardregel met een spatie erin, maar heeft er twee: die regel mag
# hier dus niet passen.
EXTRA = [
    ("x-ruimte", "2026-03-03", -2500, "Overboeking", "SENT  FROM N26 voorbeeld", "overboeking"),
    ("x-unicode", "2026-03-04", -1250, "Café Straße Voorbeeld", "Bestelling  Nr 12  İstanbul", "ideal"),
    ("x-tab", "2026-03-05", 4200, "Voorbeeld\tBV", "Terugbetaling\t\tfactuur", "overboeking"),
    # een Amex-aflossing van vóór de Amex-gegevens: valt onder de Amex-correctie
    ("x-amex", "2025-11-10", -5000, "American Express", "Aflossing creditcard", "overboeking"),
]


def _add_tx(db, uid, d, amount, counterparty, description, tx_type):
    c = sqlite3.connect(db)
    c.execute("INSERT INTO transactions (uid, source, account, date, amount, counterparty, counterparty_iban, "
              "description, tx_type, creditor_id, mandate_id, cardholder, foreign_amt, merchant_key, import_id, "
              "country) VALUES (?,?,?,?,?,?,'',?,?,'','','','',?,1,'')",
              (uid, "bank", "NL00DEMO0000000001", d, amount, counterparty, description, tx_type,
               counterparty.upper()))
    c.commit()
    c.close()


def build(tmp):
    """Maakt de vaste situatie in een nieuwe database en geeft de Store terug."""
    demo = os.path.join(tmp, "demo")
    subprocess.run([sys.executable, DEMO, "--uit", demo, "--eind", "2026-10-31", "--seed", "42"],
                   check=True, capture_output=True)
    db = os.path.join(tmp, "finapp.db")
    store = app.Store(db)
    for f in sorted(os.listdir(demo)):
        with open(os.path.join(demo, f), "rb") as fh:
            store.import_file(f, fh.read())
    for row in EXTRA:
        _add_tx(db, *row)

    store.save_settings({"own_ibans": [IBAN_SPAAR], "own_names": [EIGEN_NAAM]})
    store.vacation({"name": "Zomer", "start": "2026-07-04", "end": "2026-07-17"})
    store.mortgage_action({"action": "add_part", "name": "Deel 1", "principal": "250000",
                           "rate": "3,5", "years": "30", "start": "2025-11-01", "kind": "annuitair"})
    # de demogegevens betalen de woonlasten aan een woonstichting
    store.mortgage_action({"action": "settings", "split": True, "match": "WOONSTICHTING"})

    # Kies vaste transacties uit de demogegevens: de eerste in uid-volgorde
    # met een bepaalde tegenpartij, zodat de keuze niet van toeval afhangt.
    txs = sorted(store.data()["transactions"], key=lambda t: t["uid"])

    def first(pred):
        return next(t for t in txs if pred(t))

    # tegenpartij-regel op een streamingdienst
    t = first(lambda t: "NETFLIX" in (t["counterparty"] or "").upper())
    store.categorize(t["uid"], "Software & apps", "merchant")
    # handmatige keuze naar een categorie die buiten de gemiddelden valt
    t = first(lambda t: t["source"] == "bank" and t["amount"] < 0 and t["category"] == "Boodschappen")
    store.categorize(t["uid"], "Schenkingen & giften", "tx")
    # uitgesloten transactie
    t = first(lambda t: t["source"] == "amex" and t["amount"] < 0)
    store.set_exclude(t["uid"], True)
    # een label op twee transacties
    lid = store.label({"action": "add", "name": "Voorbeeld"})["id"]
    store.tx_labels({"label_id": lid, "action": "add", "uids": [txs[0]["uid"], txs[1]["uid"]]})
    return store


def snapshot(store):
    d = store.data()
    txs = {}
    for t in d["transactions"]:
        txs[t["uid"]] = [t["date"], t["amount"], t["category"], t["reason"], t["kind"],
                         bool(t["excluded_by_category"]), bool(t["excluded"]), t.get("group"),
                         bool(t.get("has_merchant_rule")), t.get("labels") or [], t.get("split_repayment")]
    recurring = [[r["key"], r["category"], r["name"], r["period"], r["amount"], r["monthly"], r["count"],
                  r["first"], r["last"], r["active"], r["manual"]] for r in d["recurring"]]
    home = {"learn": d["home"]["learn"], "places": d["home"]["places"], "never_learn": d["home"]["never_learn"],
            "seen": [[s["name"], s["months"], s["learned"]] for s in d["home"]["seen"]]}
    return {"transactions": txs, "order": [t["uid"] for t in d["transactions"]],
            "recurring": recurring, "home": home}


class DataSnapshotTest(unittest.TestCase):
    maxDiff = None

    def test_store_data_matches_snapshot(self):
        with open(SNAPSHOT, encoding="utf-8") as fh:
            want = json.load(fh)
        with tempfile.TemporaryDirectory() as tmp:
            got = snapshot(build(tmp))
        self.assertGreater(len(got["transactions"]), 100)
        # elke uid één keer, in dezelfde volgorde
        self.assertEqual(len(got["order"]), len(set(got["order"])), "dubbele uid")
        self.assertEqual(got["order"], want["order"])
        # dan per transactie, met een leesbare melding
        self.assertEqual(sorted(got["transactions"]), sorted(want["transactions"]), "andere transacties")
        for uid, row in want["transactions"].items():
            self.assertEqual(got["transactions"][uid], row, uid)
        self.assertEqual(got["recurring"], want["recurring"])
        self.assertEqual(got["home"], want["home"])

    def test_scenario_covers_every_step(self):
        """De situatie moet alle stappen raken; anders bewijst de momentopname weinig."""
        with open(SNAPSHOT, encoding="utf-8") as fh:
            rows = json.load(fh)["transactions"].values()
        reasons = {r[3] for r in rows}
        for want in ("handmatig", "eigen rekening", "eigen naam", "standaardregel", "geen regel",
                     "geen Amex-gegevens voor deze periode", "aflossing volgens hypotheekschema"):
            self.assertIn(want, reasons)
        self.assertTrue(any(r.startswith("vakantie: ") for r in reasons))
        self.assertTrue(any(r[2] == "Aflossing hypotheek" for r in rows))
        self.assertTrue(any(r[5] for r in rows), "geen categorie buiten de gemiddelden")
        self.assertTrue(any(r[6] and not r[5] for r in rows), "geen uitgesloten transactie")
        self.assertTrue(any(r[7] for r in rows), "geen vaste lasten")
        self.assertTrue(any(r[8] for r in rows), "geen transactie met een tegenpartij-regel")
        self.assertTrue(any(r[9] for r in rows), "geen labels")
        self.assertTrue(any(r[10] for r in rows), "geen gesplitste hypotheektermijn")
        # een tegenpartij-regel heet sinds #50 zo; "eigen regel" is voor eigen regels
        self.assertIn("tegenpartij-regel", reasons)
        self.assertNotIn("eigen regel", reasons)
        with open(SNAPSHOT, encoding="utf-8") as fh:
            seen = json.load(fh)["home"]["seen"]
        self.assertTrue(any(learned for _, _, learned in seen), "geen geleerde thuisplaats")


if __name__ == "__main__":
    if "--bijwerken" in sys.argv:
        with tempfile.TemporaryDirectory() as tmp:
            data = snapshot(build(tmp))
        os.makedirs(os.path.dirname(SNAPSHOT), exist_ok=True)
        # eerst naar een tijdelijk bestand, zodat een onderbreking de oude
        # momentopname heel laat
        tmp_path = SNAPSHOT + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1, sort_keys=True)
            fh.write("\n")
        os.replace(tmp_path, SNAPSHOT)
        print("Bijgewerkt: %s (%d transacties)" % (SNAPSHOT, len(data["transactions"])))
    else:
        unittest.main()
