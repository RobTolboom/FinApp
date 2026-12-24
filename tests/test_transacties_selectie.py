"""Tests voor de selectie en het labelmenu bij Transacties (#78, #80):

- het gekozen label in de balk boven de lijst blijft staan als je
  transacties aan- of uitvinkt (#78);
- een selectie bevat alleen transacties die in de tabel staan: "alles
  selecteren" neemt alleen de zichtbare rijen, en wat door een ander filter,
  een andere periode of de limiet uit beeld raakt, valt uit de selectie (#80).

De test draait renderTx en de handlers uit app/static/app.js met node, via
jsdriver.py, en kijkt welk verzoek de bulkactie naar de server stuurt. Alle
gegevens zijn verzonnen.

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from jsdriver import JSTestCase  # noqa: E402


def tx(i, month="2026-11", amount=-1000, synthetic=False):
    return {"uid": "bank:t%04d" % i, "date": "%s-%02d" % (month, 1 + i % 28), "amount": amount, "kind": "expense",
            "category": "Boodschappen", "counterparty": "Winkel %d" % i, "description": "", "cardholder": "",
            "source": "bank", "tx_type": "", "labels": [], "synthetic": synthetic, "excluded": False,
            "reason": "regel", "group": None, "account": ""}


def data(txs):
    txs = sorted(txs, key=lambda t: t["date"], reverse=True)
    return {"end_date": txs[0]["date"], "transactions": txs,
            "sources": {"bank": {"count": len(txs), "from": txs[-1]["date"], "to": txs[0]["date"]}},
            "accounts": [], "categories": [{"name": "Boodschappen", "kind": "expense", "section": "Huishouden"}],
            "sections": [{"name": "Huishouden", "kind": "expense", "color": "#00889E"}],
            "labels": [{"id": 1, "name": "Verbouwing"}, {"id": 2, "name": "Zakelijk"}],
            "settings": {"own_ibans": []}}


# Zet de app in een begintoestand: Transacties, standaardfilter, lege selectie.
RESET = ("S.sel = new Set(); S.bulkLabel = undefined; __fetches.length = 0;"
         "Object.assign(S.txFilter, { q: '', cat: '', source: '', flow: '', fixedOnly: false, label: '', limit: 300 });"
         "renderTx();")


class SelectieTest(JSTestCase):
    def run1(self, d, steps, period="12"):
        return self.run_js([{"data": d, "period": period, "expr": "(() => {" + RESET + steps + "})()"}])[0]

    def test_label_choice_survives_ticking(self):
        # #78: label 2 kiezen, dan een transactie aanvinken en toekennen
        out = self.run1(data([tx(1), tx(2)]), """
          __fire("change", { id: "bulk-label", value: "2" });
          __fire("change", { dataset: { sel: "bank:t0001" }, checked: true });
          const html = __el("#tab-tx");
          __fire("click", { dataset: { bulklabel: "add" } });
          return [html.includes('<option value="2" selected>'), __fetches.map((f) => f.body)];""")
        self.assertTrue(out[0], "het menu staat na het aanvinken niet meer op het gekozen label")
        self.assertEqual(out[1], [{"label_id": 2, "uids": ["bank:t0001"], "action": "add"}])

    def test_first_label_by_default(self):
        out = self.run1(data([tx(1)]), """
          __fire("change", { dataset: { sel: "bank:t0001" }, checked: true });
          const html = __el("#tab-tx");
          __fire("click", { dataset: { bulklabel: "remove" } });
          return [html.includes('<option value="1" selected>'), __fetches.map((f) => f.body.label_id)];""")
        self.assertEqual(out, [True, [1]])

    def test_select_all_takes_only_visible_rows(self):
        # #80: 350 transacties, de tabel toont er 300
        out = self.run1(data([tx(i) for i in range(350)]), """
          __fire("change", { id: "sel-all", checked: true });
          const n = S.sel.size, html = __el("#tab-tx");
          __fire("click", { dataset: { bulklabel: "add" } });
          return [n, html.includes("Alle 300 zichtbare transacties selecteren"), __fetches[0].body.uids.length];""")
        self.assertEqual(out, [300, True, 300])

    def test_more_rows_then_select_all(self):
        out = self.run1(data([tx(i) for i in range(350)]), """
          S.txFilter.limit += 500; renderTx();
          __fire("change", { id: "sel-all", checked: true });
          return S.sel.size;""")
        self.assertEqual(out, 350)

    def test_filter_change_drops_hidden_selection(self):
        # het voorbeeld uit #80: in de ene maand alles selecteren, dan naar
        # een andere selectie, daar één aanvinken en toekennen
        d = data([tx(i, "2026-10") for i in range(1, 6)] + [tx(i, "2026-11") for i in range(11, 14)])
        for t in d["transactions"]:
            t["counterparty"] = "Oktober" if t["date"].startswith("2026-10") else "November"
        out = self.run1(d, """
          S.txFilter.q = "oktober"; renderTx();
          __fire("change", { id: "sel-all", checked: true });
          const before = S.sel.size;
          __fire("change", { id: "f-cat", value: "" });     // een ander filter: opnieuw opbouwen
          S.txFilter.q = "november"; renderTx();
          __fire("change", { dataset: { sel: "bank:t0011" }, checked: true });
          __fire("click", { dataset: { bulklabel: "add" } });
          return [before, __fetches[0].body.uids];""")
        self.assertEqual(out, [5, ["bank:t0011"]])

    def test_period_change_drops_hidden_selection(self):
        d = data([tx(1, "2025-06"), tx(2, "2026-11")])
        out = self.run1(d, """
          S.period = "all"; renderTx();
          __fire("change", { id: "sel-all", checked: true });
          const before = S.sel.size;
          S.period = "3"; renderTx();
          return [before, [...S.sel]];""", period="all")
        self.assertEqual(out, [2, ["bank:t0002"]])

    def test_pending_search_is_applied_before_bulk_action(self):
        # zoeken wacht 200 ms; een klik in die tijd mag de oude selectie niet
        # gebruiken
        d = data([tx(1), tx(2)])
        d["transactions"][0]["counterparty"] = "Bouwmarkt"
        out = self.run1(d, """
          __fire("change", { id: "sel-all", checked: true });
          const before = S.sel.size;
          __fire("input", { id: "f-q", value: "bouwmarkt" });
          __fire("click", { dataset: { bulklabel: "add" } });
          return [before, __fetches.map((f) => f.body.uids)];""")
        self.assertEqual(out[0], 2)
        self.assertEqual(len(out[1]), 1)
        self.assertEqual(len(out[1][0]), 1)

    def test_nothing_selected_sends_nothing(self):
        out = self.run1(data([tx(1)]), """
          __fire("click", { dataset: { bulklabel: "add" } });
          return __fetches.length;""")
        self.assertEqual(out, 0)

    def test_filter_on_deleted_label_is_dropped(self):
        d = data([tx(1), tx(2)])
        d["transactions"][0]["labels"] = [2]
        out = self.run1(d, """
          S.txFilter.label = "2"; renderTx();
          const filtered = S.txList.length;
          S.data.labels = S.data.labels.filter((l) => l.id !== 2); renderTx();
          return [filtered, S.txFilter.label, S.txList.length];""")
        self.assertEqual(out, [1, "", 2])

    def test_no_labels_left_clears_selection(self):
        out = self.run1(data([tx(1), tx(2)]), """
          __fire("change", { id: "sel-all", checked: true });
          S.data.labels = []; renderTx();
          return S.sel.size;""")
        self.assertEqual(out, 0)

    def test_computed_rows_are_not_selected(self):
        out = self.run1(data([tx(1), tx(2, synthetic=True)]), """
          __fire("change", { id: "sel-all", checked: true });
          return [...S.sel];""")
        self.assertEqual(out, ["bank:t0001"])


if __name__ == "__main__":
    unittest.main()
