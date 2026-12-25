"""Vergelijkingstest voor de versnellingen van #45 (PR 2).

Bouwt met tools/demo_data.py tien jaar aan verzonnen gegevens op (seed 42,
tot 30 november 2026), met eigen rekening en naam, een vakantie (die van de
demogegevens, juli 2017, zodat de vakantiecorrectie meedoet), een
hypotheekdeel met de hypotheeksplitsing, een woning met waarderingen, een
tegenpartij-regel, een eigen regel, een handmatige keuze, een uitgesloten
transactie en een label. Daarna rekent Store.data() met een vaste peildatum
(15 december 2026), en wordt per onderdeel een vingerafdruk (sha256 over de
JSON, in de volgorde waarin de app hem opbouwt) vergeleken met
tests/fixtures/data_vergelijking.json.

De vingerafdrukken zijn vastgelegd op de code van vóór de versnellingen, zodat
die aantoonbaar precies hetzelfde opleveren: alle transactievelden en hun
volgorde, vaste lasten (nu en per jaareinde), vermogen, hypotheek en
woongebied. Velden die per installatie of run verschillen (code_hash, db_path,
versie, build en de importtijden), tellen niet mee.

Verandert de uitkomst bewust, werk de vingerafdrukken dan bij:

    python3 tests/test_data_vergelijking.py --bijwerken
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app"))

import app  # noqa: E402

FIXTURE = os.path.join(HERE, "fixtures", "data_vergelijking.json")
DEMO = os.path.join(HERE, "..", "tools", "demo_data.py")
PEILDATUM = date(2026, 12, 15)

# uit tools/demo_data.py
IBAN_SPAAR = "NL00DEMO0000000002"
EIGEN_NAAM = "Demo Gebruiker"

# per run of installatie verschillend
VOLATILE = {"code_hash", "db_path", "version", "build", "generation"}


class FakeDate(date):
    @classmethod
    def today(cls):
        return PEILDATUM


def build(tmp):
    """De vaste situatie met tien jaar demogegevens; geeft de Store terug."""
    demo = os.path.join(tmp, "demo")
    subprocess.run([sys.executable, DEMO, "--uit", demo, "--maanden", "120", "--eind", "2026-11-30",
                    "--seed", "42"], check=True, capture_output=True)
    store = app.Store(os.path.join(tmp, "finapp.db"))
    for f in sorted(os.listdir(demo)):
        with open(os.path.join(demo, f), "rb") as fh:
            store.import_file(f, fh.read())
    store.save_settings({"own_ibans": [IBAN_SPAAR], "own_names": [EIGEN_NAAM]})
    # tools/demo_data.py: twee weken vanaf de eerste zaterdag van juli in de periode
    store.vacation({"name": "Lissabon", "start": "2017-07-01", "end": "2017-07-14"})
    store.vacation({"name": "Zomer", "start": "2026-07-04", "end": "2026-07-17"})
    store.mortgage_action({"action": "add_part", "name": "Deel 1", "principal": "250000", "rate": "3,5",
                           "years": "30", "start": "2023-06-01", "kind": "annuitair"})
    store.mortgage_action({"action": "settings", "split": True, "match": "WOONSTICHTING"})
    aid = store.asset({"action": "add", "name": "Woning", "side": "bezit", "value": "385000",
                       "date": "2025-01-01"})["id"]
    store.asset({"action": "value", "id": aid, "value": "402000", "date": "2026-06-01"})

    # vaste keuzes: de eerste transactie in uid-volgorde die aan de voorwaarde voldoet
    with mock.patch.object(app, "date", FakeDate):
        txs = sorted(store.data()["transactions"], key=lambda t: t["uid"])

    def first(pred):
        return next(t for t in txs if pred(t))

    t = first(lambda t: "NETFLIX" in (t["counterparty"] or "").upper())
    store.categorize(t["uid"], "Software & apps", "merchant")
    t = first(lambda t: t["source"] == "bank" and t["amount"] < 0 and t["category"] == "Boodschappen")
    store.categorize(t["uid"], "Schenkingen & giften", "tx")
    t = first(lambda t: t["source"] == "amex" and t["amount"] < 0)
    store.set_exclude(t["uid"], True)
    lid = store.label({"action": "add", "name": "Voorbeeld"})["id"]
    store.tx_labels({"label_id": lid, "action": "add", "uids": [txs[0]["uid"], txs[1]["uid"]]})
    t = first(lambda t: t["amount"] < 0 and t["category"] == "Boodschappen" and t["counterparty"])
    store.rules_action({"action": "add", "rule": {"pattern": t["counterparty"].split()[0],
                                                  "category": "Hobby & spellen"}})
    return store


def fingerprints(store):
    """sha256 per onderdeel van Store.data() met de vaste peildatum."""
    with mock.patch.object(app, "date", FakeDate):
        d = store.data()
    for imp in d["imports"]:
        imp.pop("imported_at", None)
    out = {}
    for k, v in d.items():
        if k in VOLATILE:
            continue
        raw = json.dumps(v, ensure_ascii=False).encode("utf-8")
        out[k] = hashlib.sha256(raw).hexdigest()
    out["_aantal_transacties"] = len(d["transactions"])
    out["_redenen"] = sorted({t["reason"].split(":")[0] for t in d["transactions"]})
    out["_jaareinden"] = sorted(d["recurring_year_end"])
    return out


class DataVergelijkingTest(unittest.TestCase):
    maxDiff = None

    def test_uitkomst_ongewijzigd(self):
        with open(FIXTURE, encoding="utf-8") as fh:
            want = json.load(fh)
        with tempfile.TemporaryDirectory() as tmp:
            got = fingerprints(build(tmp))
        self.assertGreater(got["_aantal_transacties"], 4000)
        # de situatie raakt alle stappen van het categoriseren
        for reason in ("standaardregel", "eigen regel", "eigen rekening", "eigen naam", "tegenpartij-regel",
                       "handmatig", "vakantie", "aflossing volgens hypotheekschema"):
            self.assertIn(reason, got["_redenen"])
        self.assertEqual(sorted(got), sorted(want), "andere onderdelen")
        # per onderdeel, zodat de melding zegt wat er veranderd is
        for k in sorted(want):
            self.assertEqual(got[k], want[k], k)


if __name__ == "__main__":
    if "--bijwerken" in sys.argv:
        with tempfile.TemporaryDirectory() as tmp:
            data = fingerprints(build(tmp))
        tmp_path = FIXTURE + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1, sort_keys=True)
            fh.write("\n")
        os.replace(tmp_path, FIXTURE)
        print("Bijgewerkt: %s (%d transacties)" % (FIXTURE, data["_aantal_transacties"]))
    else:
        unittest.main()
