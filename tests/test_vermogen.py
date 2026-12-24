"""Tests voor de maandstanden van het vermogen (Store._networth, #45).

_networth rekent sinds #45 in één doorloop. Deze tests vergelijken de
uitkomst met de oude berekening (hieronder als referentie overgenomen), die
per maand opnieuw door alle boekingen liep: eerst een paar gevallen met de
hand, daarna veel willekeurige gevallen met een vaste seed. Alle gegevens
zijn verzonnen.

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import copy
import os
import random
import sys
import unittest
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app"))

import app  # noqa: E402

A1, A2, A3 = "NL00DEMO0000000001", "NL00DEMO0000000002", "NL00DEMO0000000003"


def reference(txs, balances, assets, vals, today):
    """De berekening van vóór #45: per maand opnieuw door alle boekingen."""
    accounts = []
    by_acct = {}
    for t in txs:
        if t["source"] == "bank" and t["account"] and not t.get("synthetic"):
            by_acct.setdefault(t["account"], []).append(t)
    for acct, rows in by_acct.items():
        anchors = [b for b in balances if b["account"] == acct and b["kind"] == "CLBD"]
        if not anchors:
            continue
        anchor = max(anchors, key=lambda b: b["date"])
        months = app._months(min(t["date"] for t in rows)[:7], today[:7])
        series = {}
        for mk in months:
            end = min(app._month_end(mk), today)
            bal = anchor["amount"]
            for t in rows:
                amt = t.get("orig_amount", t["amount"])
                if end < t["date"] <= anchor["date"]:
                    bal -= amt
                elif anchor["date"] < t["date"] <= end:
                    bal += amt
            series[mk] = bal
        accounts.append({"account": acct, "anchor_date": anchor["date"], "anchor": anchor["amount"],
                         "monthly": series})
    for a in assets:
        a["valuations"] = [{"date": v["date"], "value": v["value"]} for v in vals if v["asset_id"] == a["id"]]
    return {"accounts": accounts, "assets": assets}


def networth(txs, balances, assets, vals, today):
    return app.Store._networth(None, txs, balances, assets, vals, today)


def tx(d, amount, account=A1, source="bank", **kw):
    t = {"date": d, "amount": amount, "account": account, "source": source}
    t.update(kw)
    return t


def bal(account, d, amount, kind="CLBD"):
    return {"account": account, "date": d, "kind": kind, "amount": amount}


class NetworthTest(unittest.TestCase):
    maxDiff = None

    def same(self, txs, balances, today, assets=(), vals=()):
        """Nieuw en oud geven hetzelfde, ook in de volgorde van rekeningen en
        maanden; geeft de nieuwe uitkomst terug."""
        a1, a2 = [dict(a) for a in assets], [dict(a) for a in assets]
        got = networth(copy.deepcopy(txs), balances, a1, list(vals), today)
        want = reference(copy.deepcopy(txs), balances, a2, list(vals), today)
        self.assertEqual(got, want)
        self.assertEqual([a["account"] for a in got["accounts"]], [a["account"] for a in want["accounts"]])
        for g, w in zip(got["accounts"], want["accounts"]):
            self.assertEqual(list(g["monthly"]), list(w["monthly"]))
        return got

    def test_met_de_hand(self):
        # anker midden in de maand; boekingen ervoor, op de ankerdag, erna en in de toekomst
        txs = [tx("2026-01-05", -1000), tx("2026-01-05", 2500), tx("2026-02-15", -300),
               tx("2026-02-20", -200), tx("2026-03-02", 700), tx("2026-05-01", -50)]
        got = self.same(txs, [bal(A1, "2026-02-15", 10000)], "2026-03-20")
        m = got["accounts"][0]["monthly"]
        # eind januari: 10000 - (-300) = 10300; eind februari: 10300 - 300 - 200 = 9800
        self.assertEqual(m, {"2026-01": 10300, "2026-02": 9800, "2026-03": 10500})

    def test_lege_maanden_en_schrikkeljaar(self):
        txs = [tx("2023-12-31", -100), tx("2024-02-29", -200), tx("2024-03-01", 50), tx("2024-07-10", 25)]
        got = self.same(txs, [bal(A1, "2024-03-01", 5000)], "2024-08-31")
        m = got["accounts"][0]["monthly"]
        self.assertEqual(m["2024-02"], 4950)          # 29 februari telt mee in februari
        self.assertEqual(m["2024-04"], m["2024-05"])  # lege maanden houden de stand
        self.assertEqual(len(m), 9)

    def test_gesplitste_termijn_synthetisch_en_ander_bron(self):
        txs = [tx("2026-01-28", -60000, orig_amount=-150000),       # gesplitste hypotheektermijn
               tx("2026-01-28", -90000, synthetic=True),           # het afgesplitste deel telt niet
               tx("2026-01-10", -999, source="amex"),               # geen bankrekening
               tx("2026-01-11", -999, account=""),                  # geen rekening
               tx("2026-02-03", 1000)]
        got = self.same(txs, [bal(A1, "2026-02-28", 200000)], "2026-02-28")
        self.assertEqual(got["accounts"][0]["monthly"], {"2026-01": 199000, "2026-02": 200000})

    def test_ankers(self):
        txs = [tx("2026-01-03", -100, A1), tx("2026-01-04", -100, A2), tx("2026-01-05", -100, A3)]
        balances = [bal(A1, "2025-12-31", 900), bal(A1, "2026-01-31", 800),   # het nieuwste anker telt
                    bal(A2, "2026-01-31", 400, kind="OPBD"),                    # geen eindsaldo: geen reeks
                    bal(A3, "2026-06-30", 1000)]                                # anker in de toekomst
        got = self.same(txs, balances, "2026-02-10")
        self.assertEqual([a["account"] for a in got["accounts"]], [A1, A3])
        self.assertEqual(got["accounts"][0]["anchor"], 800)

    def test_peildatum_voor_de_eerste_boeking(self):
        self.same([tx("2026-05-01", -100)], [bal(A1, "2026-05-31", 0)], "2026-04-15")
        # ook met een beschadigd anker zonder datum: een lege reeks, zoals vroeger
        self.same([tx("2026-05-01", -100)], [bal(A1, None, 0)], "2026-04-15")

    def test_waarderingen(self):
        assets = [{"id": 1, "name": "Woning", "side": "bezit", "sort": 0}, {"id": 2, "name": "Lening", "side": "schuld", "sort": 1}]
        vals = [{"asset_id": 1, "date": "2025-01-01", "value": 38500000}, {"asset_id": 2, "date": "2025-02-01", "value": 100000},
                {"asset_id": 1, "date": "2026-06-01", "value": 40200000}]
        got = self.same([tx("2026-01-01", -1)], [bal(A1, "2026-01-31", 0)], "2026-07-01", assets, vals)
        self.assertEqual([len(a["valuations"]) for a in got["assets"]], [2, 1])

    def test_willekeurig(self):
        rnd = random.Random(45)
        start = date(2019, 1, 1)
        for case in range(300):
            txs, balances = [], []
            for acct in (A1, A2, A3)[:rnd.randint(1, 3)]:
                for _ in range(rnd.randint(0, 40)):
                    d = (start + timedelta(days=rnd.randint(0, 2500))).isoformat()
                    t = tx(d, rnd.randint(-50000, 50000), acct, source=rnd.choice(["bank"] * 5 + ["amex"]))
                    if rnd.random() < 0.1:
                        t["orig_amount"] = t["amount"] * 3
                    if rnd.random() < 0.05:
                        t["synthetic"] = True
                    txs.append(t)
                for _ in range(rnd.randint(0, 3)):
                    d = (start + timedelta(days=rnd.randint(0, 2600))).isoformat()
                    balances.append(bal(acct, d, rnd.randint(-10 ** 6, 10 ** 6), rnd.choice(["CLBD", "CLBD", "OPBD"])))
            rnd.shuffle(txs)
            today = (start + timedelta(days=rnd.randint(0, 2700))).isoformat()
            with self.subTest(case=case):
                self.same(txs, balances, today)


if __name__ == "__main__":
    unittest.main()
