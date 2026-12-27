"""Tests voor de selectie en het labelmenu bij Transacties (#78, #80), en
voor het foutenlog en een mislukte start (#65, onderaan; hier omdat dit
bestand al in de JavaScript-job draait):

- het gekozen label in de balk boven de lijst blijft staan als je
  transacties aan- of uitvinkt (#78);
- een selectie bevat alleen transacties die in de tabel staan: "alles
  selecteren" neemt alleen de zichtbare rijen, en wat door een ander filter,
  een andere periode of de limiet uit beeld raakt, valt uit de selectie (#80);
- het maandfilter (#165): de keuzelijst toont de maanden van de lijst, de
  nieuwste bovenaan, met "(lopend)" of "(onvolledig)"; met een maand gekozen
  toont de lijst alleen die maand; buiten de periode, bij een labelfilter en
  na doorklikken (showTx) staat het weer op Alle maanden.
- label per regel (#168): de knop "+ project" staat alleen op gewone regels
  als er labels zijn; het blok toont per label of het al is toegekend, een
  keuze stuurt één uid naar /api/tx_labels en laat filters en selectie staan.
- afgeronde projecten (#174): alleen open labels in "+ project", de
  bulkactie en de vinkjes; het filter toont de afgeronde onder "Afgerond";
  weigert de server, dan een melding en meteen herladen.

De test draait renderTx en de handlers uit app/static/app.js met node, via
jsdriver.py, en kijkt welk verzoek de bulkactie naar de server stuurt. Alle
gegevens zijn verzonnen.

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import json
import os
import re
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
         "Object.assign(S.txFilter, { q: '', cat: '', source: '', flow: '', fixedOnly: false, label: '', month: '', limit: 300 });"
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


class LabelPerRegelTest(JSTestCase):
    """#168. Escape, Tab, een klik buiten het blok en de focus kent de
    nep-DOM niet; die zijn in de browser nagelopen."""

    def run1(self, d, steps):
        reset = RESET + "S.labelMenu = null; S.labelBusy = false; const toastText = () => document.querySelector('#toast').textContent;"
        return self.run_js([{"data": d, "expr": "(async () => {" + reset + steps + "})()"}])[0]

    def test_button_and_menu(self):
        d = data([tx(1), tx(3, synthetic=True)])
        d["transactions"][1]["labels"] = [1]                # tx(1); tx(3) staat bovenaan (nieuwer)
        out = self.run1(d, """
          const plain = __el("#tab-tx");
          __fire("click", { dataset: { labelmenu: "bank:t0001" } });
          const open = __el("#tab-tx"), opened = S.labelMenu;
          __fire("click", { dataset: { labelmenu: "bank:t0001" } });          // nogmaals: dicht
          const closed = S.labelMenu;
          __fire("input", { id: "f-q", value: "winkel 3" });                  // zoekt nog: regel 1 valt straks weg
          __fire("click", { dataset: { labelmenu: "bank:t0001" } });
          const afterSearch = S.labelMenu;
          S.txFilter.q = ""; S.labelMenu = "bank:t0001"; S.data.labels = []; renderTx();
          return [plain, open, opened, closed, afterSearch, S.labelMenu, __el("#tab-tx")];""")
        plain, open_, opened, closed, after_search, no_labels_menu, no_labels = out
        self.assertEqual(plain.count("data-labelmenu="), 1, "een knop op de berekende regel")
        self.assertIn('data-labelmenu="bank:t0001" aria-expanded="false"', plain)
        self.assertIn('aria-label="Project kiezen voor Winkel 1 op 2 nov 2026"', plain)
        self.assertNotIn('class="labelmenu"', plain)
        self.assertEqual(opened, "bank:t0001")
        self.assertIn('aria-expanded="true" aria-controls="lm-1"', open_)
        self.assertIn('id="lm-1" role="group" aria-label="Projecten van Winkel 1 op 2 nov 2026"', open_)
        self.assertEqual(re.findall(r'data-labeltoggle="(\d)" data-labeltx="bank:t0001" aria-pressed="(\w+)"', open_),
                         [("1", "true"), ("2", "false")])
        self.assertEqual([closed, after_search, no_labels_menu], [None, None, None])
        self.assertNotIn("data-labelmenu=", no_labels)

    def test_toggle_keeps_filters_and_selection(self):
        d = data([tx(1), tx(2)])
        d["transactions"][1]["labels"] = [1]
        d["labels"][1]["color"] = "#336699"
        out = self.run1(d, """
          S.sel.add("bank:t0002"); S.txFilter.source = "bank"; renderTx();
          const updated = JSON.parse(JSON.stringify(__case.data));
          updated.transactions.find((t) => t.uid === "bank:t0001").labels = [1, 2];
          __replies["/api/tx_labels"] = [{ status: 200, body: { ok: true, count: 1 } }, { status: 200, body: { ok: true, count: 0 } }];
          __replies["/api/data"] = [{ status: 200, body: updated }, { status: 200, body: updated }];
          const toasts = [];
          __fire("click", { dataset: { labelmenu: "bank:t0001" } });
          await __fire("click", { dataset: { labeltoggle: "2", labeltx: "bank:t0001" } });
          toasts.push(toastText(), S.labelMenu);
          __fire("click", { dataset: { labelmenu: "bank:t0001" } });
          await __fire("click", { dataset: { labeltoggle: "1", labeltx: "bank:t0001" } });
          toasts.push(toastText());
          return [__fetches.filter((f) => f.path === "/api/tx_labels").map((f) => f.body), toasts,
                  [...S.sel], S.txFilter.source, __el("#tab-tx").includes('style="--lc:#336699" data-labelfilter="2"')];""")
        bodies, toasts, sel, source, chip = out
        self.assertEqual(bodies, [{"label_id": 2, "uids": ["bank:t0001"], "action": "add"},
                                  {"label_id": 1, "uids": ["bank:t0001"], "action": "remove"}])
        self.assertEqual(toasts, ["Project Zakelijk toegekend", None,
                                  "Niets gewijzigd: deze transactie had project Verbouwing al niet meer"])
        self.assertEqual([sel, source, chip], [["bank:t0002"], "bank", True])

    def test_second_choice_waits_and_bulk_still_works(self):
        out = self.run1(data([tx(1), tx(2)]), """
          __fire("change", { dataset: { sel: "bank:t0002" }, checked: true });
          __fire("click", { dataset: { labelmenu: "bank:t0001" } });
          __fire("click", { dataset: { labeltoggle: "1", labeltx: "bank:t0001" } });     // antwoord blijft uit
          __fire("click", { dataset: { labeltoggle: "2", labeltx: "bank:t0002" } });     // tweede keuze, andere regel
          const busy = toastText();
          __fire("click", { dataset: { bulklabel: "add" } });
          return [busy, __fetches.map((f) => f.body)];""")
        self.assertEqual(out, ["Even wachten: de vorige projectwijziging is nog bezig",
                               [{"label_id": 1, "uids": ["bank:t0001"], "action": "add"},
                                {"label_id": 1, "uids": ["bank:t0002"], "action": "add"}]])


class AfgerondTest(JSTestCase):
    """#174: een afgerond label (archived_at) kun je niet toekennen of
    afhalen, maar wel als filter kiezen; de chips blijven staan."""

    def run1(self, d, steps):
        reset = (RESET + "S.labelMenu = null; S.labelBusy = false; for (const k in __replies) delete __replies[k];"
                 "document.querySelector('#toast').textContent = '';"
                 "const toastText = () => document.querySelector('#toast').textContent;")
        return self.run_js([{"data": d, "expr": "(async () => {" + reset + steps + "})()"}])[0]

    def archived_data(self):
        d = data([tx(1), tx(2)])
        d["labels"].append({"id": 3, "name": "Fietsreis", "color": "#336699", "archived_at": "2026-10-01"})
        d["transactions"][1]["labels"] = [3]             # tx(1)
        return d

    def test_menu_bulk_and_filter(self):
        out = self.run1(self.archived_data(), """
          __fire("click", { dataset: { labelmenu: "bank:t0001" } });
          return __el("#tab-tx");""")
        menu = re.search(r'<div class="labelmenu".*?</div>', out, re.S).group(0)
        self.assertEqual(re.findall(r'data-labeltoggle="(\d)"', menu), ["1", "2"])
        bulk = re.search(r'<select id="bulk-label"[^>]*>(.*?)</select>', out, re.S).group(1)
        self.assertNotIn("Fietsreis", bulk)
        flt = re.search(r'<select id="f-label"[^>]*>(.*?)</select>', out, re.S).group(1)
        self.assertEqual(flt, '<option value="">Alle projecten</option><option value="1" >Verbouwing</option>'
                              '<option value="2" >Zakelijk</option><optgroup label="Afgerond">'
                              '<option value="3" >Fietsreis</option></optgroup>')
        # de chip van het afgeronde project blijft, met zijn eigen kleur, klikbaar als filter
        self.assertIn('style="--lc:#336699" data-labelfilter="3"', out)

    def test_filter_on_archived_label(self):
        out = self.run1(self.archived_data(), """
          __fire("change", { id: "f-label", value: "3" });
          return [S.txList.map((t) => t.uid), __el("#tab-tx")];""")
        self.assertEqual(out[0], ["bank:t0001"])
        self.assertIn("Transacties van project <strong>Fietsreis</strong> (afgerond), over alle periodes.", out[1])
        self.assertIn('<option value="3" selected>Fietsreis</option>', out[1])

    def test_active_filter_and_bulk_choice_get_archived(self):
        # het actieve filter blijft staan; de bulkkeuze gaat naar het eerste open label
        out = self.run1(data([tx(1), tx(2)]), """
          __fire("change", { id: "bulk-label", value: "2" });
          __fire("change", { id: "f-label", value: "2" });
          S.data.labels[1].archived_at = "2026-12-01"; renderTx();
          return [S.txFilter.label, S.bulkLabel, __el("#tab-tx").includes("(afgerond), over alle periodes")];""")
        self.assertEqual(out, ["2", 1, True])

    def test_all_archived(self):
        out = self.run1(data([tx(1), tx(2)]), """
          __fire("change", { id: "sel-all", checked: true });
          S.labelMenu = "bank:t0001";
          S.data.labels.forEach((l) => (l.archived_at = "2026-12-01")); renderTx();
          const html = __el("#tab-tx"), state = [S.sel.size, S.bulkLabel, S.labelMenu];
          // weer een open project: de oude selectie komt niet terug
          S.data.labels[0].archived_at = null; renderTx();
          return [state, html, S.sel.size, S.bulkLabel];""")
        state, html, sel_after, bulk_after = out
        self.assertEqual(state, [0, None, None])
        for gone in ('id="sel-all"', 'class="selbox"', "data-labelmenu=", 'class="bulkbar'):
            self.assertNotIn(gone, html)
        self.assertIn('<optgroup label="Afgerond">', html)
        self.assertIn("Tip: alle projecten zijn afgerond.", html)
        self.assertEqual([sel_after, bulk_after], [0, 1])

    def test_all_archived_while_on_projects(self):
        # Codex-review: de selectie vervalt ook als Transacties niet in beeld
        # is, en komt niet terug na Weer openen
        out = self.run1(data([tx(1), tx(2)]), """
          __fire("change", { id: "sel-all", checked: true });
          const before = S.sel.size;
          S.tab = "projects";
          const done = JSON.parse(JSON.stringify(__case.data));
          done.labels.forEach((l) => (l.archived_at = "2026-12-01"));
          applyData(S.reloadSeq = (S.reloadSeq || 0) + 1, done);
          const after = [S.sel.size, S.bulkLabel, S.labelMenu];
          applyData(S.reloadSeq = S.reloadSeq + 1, JSON.parse(JSON.stringify(__case.data)));
          S.tab = "tx"; renderTx();
          return [before, after, S.sel.size];""")
        self.assertEqual(out, [2, [0, None, None], 0])

    def test_failed_reload_after_refusal(self):
        out = self.run1(data([tx(1), tx(2)]), """
          __replies["/api/tx_labels"] = [{ status: 400, body: { error: "Dit project is afgerond. Open het eerst weer op Projecten." } }];
          __replies["/api/data"] = [{ status: 500, body: { error: "Er ging iets mis" } }];
          __fire("click", { dataset: { labelmenu: "bank:t0001" } });
          await __fire("click", { dataset: { labeltoggle: "2", labeltx: "bank:t0001" } });
          return toastText();""")
        self.assertEqual(out, "Dit project is afgerond. Open het eerst weer op Projecten. "
                              "Vernieuwen lukte niet; laad de pagina opnieuw.")

    def test_names_are_escaped(self):
        d = self.archived_data()
        d["labels"][2]["name"] = '<b>Reis</b> "x"'
        out = self.run1(d, """
          __fire("change", { id: "f-label", value: "3" });
          return __el("#tab-tx");""")
        self.assertNotIn("<b>Reis", out)
        self.assertIn('<optgroup label="Afgerond"><option value="3" selected>&lt;b&gt;Reis&lt;/b&gt; &quot;x&quot;</option>', out)
        self.assertIn("project <strong>&lt;b&gt;Reis&lt;/b&gt; &quot;x&quot;</strong> (afgerond)", out)

    def test_deleted_label_that_was_the_filter(self):
        out = self.run1(self.archived_data(), """
          __fire("change", { id: "f-label", value: "3" });
          S.data.labels = S.data.labels.filter((l) => l.id !== 3); renderTx();
          return [S.txFilter.label, S.txList.length];""")
        self.assertEqual(out, ["", 2])

    def test_refused_in_other_tab_reloads(self):
        # een ander tabblad rondde Zakelijk af: de server weigert, de app
        # meldt het en herlaadt, waarna Zakelijk niet meer te kiezen is
        out = self.run1(data([tx(1), tx(2)]), """
          S.tab = "tx";
          const updated = JSON.parse(JSON.stringify(__case.data));
          updated.labels[1].archived_at = "2026-12-01";
          const refused = { status: 400, body: { error: "Dit project is afgerond. Open het eerst weer op Projecten." } };
          __replies["/api/tx_labels"] = [refused, refused];
          __replies["/api/data"] = [{ status: 200, body: updated }, { status: 200, body: updated }];
          __fire("click", { dataset: { labelmenu: "bank:t0001" } });
          await __fire("click", { dataset: { labeltoggle: "2", labeltx: "bank:t0001" } });
          const one = [toastText(), S.data.labels[1].archived_at];
          __fire("click", { dataset: { labelmenu: "bank:t0001" } });
          const menu = __el("#tab-tx");
          closeLabelMenu(false);
          // de bulkactie: eerst weer de oude gegevens, met Zakelijk gekozen
          S.data = JSON.parse(JSON.stringify(__case.data)); S.sel = new Set(["bank:t0002"]); S.bulkLabel = 2; renderTx();
          document.querySelector('#toast').textContent = '';
          await __fire("click", { dataset: { bulklabel: "add" } });
          return [one, menu, toastText(), [...S.sel], S.bulkLabel,
                  __fetches.filter((f) => f.path !== "/api/data").map((f) => f.body.label_id),
                  __fetches.filter((f) => f.path === "/api/data").length];""")
        one, menu, bulk_toast, sel, bulk_label, sent, reloads = out
        self.assertEqual(one, ["Dit project is afgerond. Open het eerst weer op Projecten.", "2026-12-01"])
        self.assertEqual(re.findall(r'data-labeltoggle="(\d)"', menu), ["1"])
        self.assertEqual(bulk_toast, "Dit project is afgerond. Open het eerst weer op Projecten.")
        self.assertEqual([sel, bulk_label, sent, reloads], [["bank:t0002"], 1, [2, 2], 2])


def months(first, last):
    """De maanden van 'first' t/m 'last' ("JJJJ-MM")."""
    out, (y, m) = [], map(int, first.split("-"))
    while "%d-%02d" % (y, m) <= last:
        out.append("%d-%02d" % (y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def year_data(end="2026-12-15", first="2025-01"):
    """Per maand van 'first' t/m de maand van 'end' drie transacties (twee
    uitgaven, één inkomst), de laatste op 'end' zelf."""
    txs, i = [], 0
    for k in months(first, end[:7]):
        for amount in (-1000, -2500, 5000):
            i += 1
            txs.append(tx(i, k, amount))
    txs.append(dict(tx(i + 1, end[:7], -700), date=end))
    return data(txs)


def option_values(html):
    """De opties van het maandfilter als (waarde, tekst)."""
    sel = re.search(r'<select id="f-month"[^>]*>(.*?)</select>', html, re.S)
    return re.findall(r'<option value="([^"]*)"[^>]*>([^<]*)</option>', sel.group(1)) if sel else None


class MaandfilterTest(JSTestCase):
    def run1(self, d, steps, period="12"):
        return self.run_js([{"data": d, "period": period, "expr": "(() => {" + RESET + steps + "})()"}])[0]

    def test_options_newest_first_with_running_month(self):
        # gegevens tot half december: december is lopend, de periode van
        # 12 maanden loopt van december 2025 t/m november, plus december
        html = self.run1(year_data(), 'return __el("#tab-tx");')
        opts = option_values(html)
        self.assertEqual(opts[0], ("", "Alle maanden"))
        self.assertEqual(opts[1], ("2026-12", "december 2026 (lopend)"))
        self.assertEqual(opts[2], ("2026-11", "november 2026"))
        self.assertEqual(opts[-1], ("2025-12", "december 2025"))
        self.assertEqual([v for v, _ in opts[1:]], list(reversed(months("2025-12", "2026-12"))))

    def test_full_last_month_has_no_suffix(self):
        opts = option_values(self.run1(year_data(end="2026-11-30"), 'return __el("#tab-tx");'))
        self.assertEqual(opts[1], ("2026-11", "november 2026"))
        self.assertEqual(opts[-1], ("2025-12", "december 2025"))
        self.assertFalse(any("(" in label for _, label in opts))

    def test_lagging_source_is_incomplete(self):
        # de bank loopt t/m 31 december, Amex t/m 15 december: december is
        # niet lopend maar onvolledig
        d = year_data(end="2026-12-31")
        d["sources"]["amex"] = {"count": 1, "from": "2025-01-05", "to": "2026-12-15"}
        opts = option_values(self.run1(d, 'return __el("#tab-tx");'))
        self.assertEqual(opts[1], ("2026-12", "december 2026 (onvolledig)"))
        # Amex t/m 20 november: november onvolledig, december lopend
        d = year_data()
        d["sources"]["amex"] = {"count": 1, "from": "2025-01-05", "to": "2026-11-20"}
        opts = option_values(self.run1(d, 'return __el("#tab-tx");'))
        self.assertEqual(opts[1:3], [("2026-12", "december 2026 (lopend)"), ("2026-11", "november 2026 (onvolledig)")])
        self.assertEqual(opts[3], ("2026-10", "oktober 2026"))

    def test_closed_year(self):
        # een afgesloten jaar terwijl er nieuwere gegevens zijn: januari t/m
        # december van dat jaar, zonder achtervoegsel
        opts = option_values(self.run1(year_data(), 'return __el("#tab-tx");', period="y2025"))
        self.assertEqual([v for v, _ in opts[1:]], list(reversed(months("2025-01", "2025-12"))))
        self.assertFalse(any("(" in label for _, label in opts))

    def test_month_filters_list_count_and_balance(self):
        out = self.run1(year_data(), """
          __fire("change", { id: "f-month", value: "2026-11" });
          const html = __el("#tab-tx"), months = [...new Set(S.txList.map((t) => t.date.slice(0, 7)))], n = S.txList.length;
          __fire("change", { id: "f-flow", value: "out" });
          return [months, n, html, S.txList.length, __el("#tab-tx")];""")
        months_, n, html, n_out, html_out = out
        self.assertEqual(months_, ["2026-11"])
        self.assertEqual(n, 3)
        self.assertRegex(html, r"3 transacties · saldo €\s?15,00</span>")
        self.assertIn('<option value="2026-11" selected>november 2026</option>', html)
        self.assertEqual(n_out, 2)
        self.assertRegex(html_out, r"2 transacties · saldo €\s?-35,00</span>")

    def test_month_without_transactions(self):
        d = data([tx(1, "2026-10"), tx(2, "2026-12")])
        out = self.run1(d, """
          __fire("change", { id: "f-month", value: "2026-11" });
          __fire("change", { id: "sel-all", checked: true });
          return [S.txList.length, S.sel.size, __el("#tab-tx")];""")
        self.assertEqual(out[:2], [0, 0])
        self.assertRegex(out[2], r"0 transacties · saldo €\s?0,00</span>")
        self.assertNotIn("data-more", out[2])

    def test_period_change_outside_resets_month(self):
        # op een ander tabblad de periode wisselen: de maand valt buiten de
        # nieuwe periode en gaat terug naar Alle maanden, met de gewone limiet
        out = self.run1(year_data(), """
          S.txFilter.month = "2025-12"; S.txFilter.limit = 800; S.tab = "fixed";
          __fire("change", { id: "period", value: "3" });
          const outside = [S.txFilter.month, S.txFilter.limit];
          S.txFilter.month = "2026-10";
          __fire("change", { id: "period", value: "6" });
          const inside = S.txFilter.month;
          S.tab = "tx";
          __fire("change", { id: "period", value: "3" });
          return [outside, inside, S.txFilter.month, __el("#tab-tx")];""")
        self.assertEqual(out[0], ["", 300])
        self.assertEqual(out[1], "2026-10")
        self.assertEqual(out[2], "2026-10")
        self.assertIn('<option value="2026-10" selected>oktober 2026</option>', out[3])

    def test_reload_outside_period_resets_month(self):
        # na een import op een ander tabblad valt de maand bij terugkeer buiten
        # de periode van 12 maanden
        newer = year_data(end="2027-03-10")
        out = self.run1(year_data(), """
          __fire("change", { id: "f-month", value: "2025-12" });
          S.txFilter.limit = 800; S.tab = "import"; S.data = __case.newer;
          renderTx();
          return [S.txFilter.month, S.txFilter.limit, S.txList.length,
                  S.txList.some((t) => t.date < "2026-03")];""".replace("__case.newer", repr_js(newer)))
        # 13 maanden (maart 2026 t/m maart 2027) van drie transacties, plus één op de einddatum
        self.assertEqual(out, ["", 300, 40, False])

    def test_label_filter_turns_month_off(self):
        d = year_data()
        d["transactions"][-1]["labels"] = [1]            # januari 2025, buiten de periode
        d["transactions"][0]["labels"] = [1]
        out = self.run1(d, """
          __fire("change", { id: "f-month", value: "2026-11" });
          __fire("change", { id: "f-label", value: "1" });
          const viaMenu = [S.txFilter.month, S.txList.length, __el("#tab-tx")];
          __fire("click", { dataset: { clearlabel: "1" } });
          const cleared = [S.txFilter.month, option_values(__el("#tab-tx")).length];
          __fire("change", { id: "f-month", value: "2026-11" });
          __fire("click", { dataset: { labelfilter: "1" } });
          return [viaMenu, cleared, S.txFilter.month, S.txFilter.label];
          function option_values(h) { return h.match(/<select id="f-month"[^>]*>.*?<\\/select>/s)[0].match(/<option/g); }""")
        via_menu, cleared, month_after_click, label = out
        self.assertEqual(via_menu[:2], ["", 2])
        self.assertEqual(option_values(via_menu[2]), [("", "Alle maanden")])
        self.assertIn('<select id="f-month" aria-label="Maand" disabled title="Een projectfilter geldt voor alle periodes">',
                      via_menu[2])
        self.assertEqual(cleared, ["", 14])
        self.assertEqual([month_after_click, label], ["", "1"])

    def test_show_tx_resets_month(self):
        out = self.run1(year_data(), """
          __fire("change", { id: "f-month", value: "2026-11" });
          showTx({ flow: "out" });
          return [S.txFilter.month, __el("#tab-tx")];""")
        self.assertEqual(out[0], "")
        sel = re.search(r'<select id="f-month"[^>]*>(.*?)</select>', out[1], re.S).group(1)
        self.assertNotIn("selected", sel)

    def test_selection_follows_month(self):
        # #80: alles in november selecteren, dan oktober: de selectie is leeg,
        # en een bulkactie neemt alleen de rij uit oktober
        out = self.run1(year_data(), """
          __fire("change", { id: "f-month", value: "2026-11" });
          __fire("change", { id: "sel-all", checked: true });
          const before = S.sel.size;
          __fire("change", { id: "f-month", value: "2026-10" });
          const after = S.sel.size, uid = S.txList[0].uid;
          __fire("change", { dataset: { sel: uid }, checked: true });
          __fire("click", { dataset: { bulklabel: "add" } });
          return [before, after, __fetches[0].body.uids, uid, S.txList[0].date.slice(0, 7)];""")
        self.assertEqual(out[:2], [3, 0])
        self.assertEqual(out[2], [out[3]])
        self.assertEqual(out[4], "2026-10")

    def test_limit_and_selection_back_to_all_months(self):
        # 350 transacties in november, 5 in december: in november met Toon meer
        # alles selecteren, dan Alle maanden: limiet 300, alleen zichtbare rijen
        d = data([tx(i, "2026-11") for i in range(350)] + [tx(i, "2026-12") for i in range(400, 405)])
        out = self.run1(d, """
          __fire("change", { id: "f-month", value: "2026-11" });
          const first = S.txFilter.limit;
          __fire("click", { dataset: { more: "1" } });
          __fire("change", { id: "sel-all", checked: true });
          const all = S.sel.size;
          __fire("change", { id: "f-month", value: "" });
          const shown = new Set(S.txList.map((t) => t.uid));
          return [first, all, S.txFilter.limit, S.txList.length, S.sel.size, [...S.sel].every((u) => shown.has(u))];""")
        self.assertEqual(out, [300, 350, 300, 300, 295, True])


def repr_js(value):
    """Een Python-waarde als JavaScript-uitdrukking (JSON)."""
    return json.dumps(value)


# Foutenlog en mislukte start (#65). De start bij het laden van app.js wacht
# voor altijd op /api/data; daarom zet ERR_RESET de starttoestand terug.
ERR_RESET = ("S.booting = false; S.bootError = null; S.errorLog = undefined; __fetches.length = 0;"
             "for (const k in __replies) delete __replies[k];"
             "const ms = []; setTimeout = (fn, m) => { ms.push(m); return 0; };"
             "const toastText = () => document.querySelector('#toast').textContent;"
             "const later = () => { let done; const p = new Promise((r) => { done = r; }); p.done = done; return p; };"
             "const ok = (body) => ({ status: 200, body });"
             "const fail = (code) => ({ status: 500, body: { error: 'Er ging iets mis op de server (foutcode ' + code"
             " + '). Kijk voor meer informatie onder Instellingen → Foutenlog.', code } });"
             "const entry = (code, extra) => Object.assign({ id: 1, at: '2026-12-24T13:05:09Z', code, method: 'POST',"
             " route: '/api/exclude', error_type: 'RuntimeError', message: '', version: '1.2.0 · 3f2a9c1b7d4e',"
             " traceback: 'RuntimeError\\n  File \"app.py\", line 12, in _post' }, extra);"
             "const log = (...codes) => ok({ errors: codes.map((c) => entry(c)), max: 200 });"
             "S.tab = 'settings'; S.settingsTab = 'errors';")


class FoutenlogTest(JSTestCase):
    def run1(self, steps):
        d = data([tx(1)])
        d["settings"]["own_names"] = []
        d["generation"] = "g0"                  # het generatietoken (#17)
        return self.run_js([{"data": d, "expr": "(async () => {" + ERR_RESET + steps + "})()"}])[0]

    def test_error_log_html(self):
        out = self.run1("""
          const list = errorLogHtml({ errors: [
            entry("K7Q2MX"),
            entry("P3WN8A", { method: "GET", route: "<b>/api/data</b>", error_type: "OperationalError",
                              message: "De database was bezet" }),
            entry("HC4T2R", { method: "", route: "achtergrond: opwarmen" })], max: 200 });
          return [list, errorLogHtml({ errors: [], max: 200 }), errorLogHtml(undefined),
                  errorLogHtml({ error: "Er ging <iets> mis" }), fmtStamp("2026-12-24T13:05:09Z")];""")
        lst, empty, loading, error, stamp = out
        for part in ("3 fouten vastgelegd", '<td class="mono">K7Q2MX</td>', "POST /api/exclude",
                     "<strong>OperationalError</strong>: De database was bezet", "GET &lt;b&gt;/api/data&lt;/b&gt;",
                     '<td class="mono">achtergrond: opwarmen</td>', "<details>",
                     'Versie 1.2.0 · 3f2a9c1b7d4e\nRuntimeError\n  File &quot;app.py&quot;', 'data-errlog="clear"'):
            self.assertIn(part, lst)
        self.assertNotIn("<b>", lst)
        self.assertIn("Geen fouten vastgelegd", empty)
        self.assertNotIn('data-errlog="clear"', empty)
        self.assertIn("Foutenlog laden…", loading)
        self.assertIn('role="alert">Er ging &lt;iets&gt; mis</div>', error)
        self.assertRegex(stamp, r"^2[45] dec 2026 \d\d:\d5:09$")

    def test_older_answer_is_not_shown(self):
        # Vernieuwen, Wissen en een ander subtabblad maken een lopend antwoord oud
        out = self.run1("""
          const res = [];
          for (const step of ["refresh", "clear", "settab"]) {
            const old = later();
            __replies["/api/errors"] = [old];
            const first = __fire("click", { dataset: { errlog: "refresh" } });
            confirm = () => true;
            if (step === "refresh") __replies["/api/errors"].push(log("NIEUW2"));
            if (step === "clear") __replies["/api/errors"].push(ok({ ok: true }), log());
            await __fire("click", { dataset: step === "settab" ? { settab: "accounts" } : { errlog: step } });
            old.done(log("OUD234")); await first;
            res.push([S.errorLog.loading ? "laden" : S.errorLog.errors.map((e) => e.code),
                      __el("#tab-settings").includes("OUD234")]);
            S.settingsTab = "errors";
          }
          return res;""")
        self.assertEqual(out, [[["NIEUW2"], False], [[], False], ["laden", False]])

    def test_clear(self):
        out = self.run1("""
          const res = [];
          for (const [answer, reply] of [[false, null], [true, ok({ ok: true })], [true, fail("WIS234")]]) {
            __fetches.length = 0; ms.length = 0; document.querySelector("#toast").textContent = "";
            confirm = () => answer;
            __replies["/api/errors"] = reply ? [reply, log("NOGDA2")] : [];
            await __fire("click", { dataset: { errlog: "clear" } });
            res.push([__fetches.map((f) => f.body), toastText(), [...ms]]);
          }
          return res;""")
        nee, ja, mislukt = out
        self.assertEqual(nee, [[], "", []])
        self.assertEqual(ja, [[{"action": "clear"}, None], "Foutenlog gewist", [2600]])
        self.assertEqual(mislukt[0], [{"action": "clear"}, None])        # daarna toch opnieuw geladen
        self.assertIn("foutcode WIS234", mislukt[1])
        self.assertEqual(mislukt[2], [10000])

    def test_toast_error(self):
        out = self.run1("""
          toastError(Object.assign(new Error("Met code"), { code: "ABC234" }));
          toastError(new Error("Zonder code"));
          return [ms, toastText()];""")
        self.assertEqual(out, [[10000, 2600], "Zonder code"])

    def test_generation_token(self):
        # elke POST draagt het token uit de geladen gegevens (#17); een GET niet,
        # en zonder gegevens (bij het starten) gaat er geen kop mee
        out = self.run1("""
          S.data.generation = "a1b2c3d4e5f60718";
          const refused = { status: 409, body: { error: "Er is intussen een back-up teruggezet; ververs de pagina.",
                                                 reason: "restored_meanwhile" } };
          __replies["/api/exclude"] = [ok({ ok: true }), refused];
          await api("/api/exclude", { uid: "t1", exclude: true });
          let err; try { await api("/api/exclude", { uid: "t1", exclude: true }); } catch (e) { err = e; }
          toastError(err);
          __replies["/api/import"] = [ok({})];
          await api("/api/import", new Blob(["x"]), { "X-Filename": "a.xml" });
          api("/api/data");
          S.data = null; api("/api/settings", {});
          return [__fetches.map((f) => f.headers["X-FinApp-Generation"] || null), ms, toastText()];""")
        self.assertEqual(out, [["a1b2c3d4e5f60718"] * 3 + [None, None], [10000],
                               "Er is intussen een back-up teruggezet; ververs de pagina."])

    def test_clear_after_failed_start(self):
        # #17: zonder S.data gaat het token van /api/errors mee; zonder token
        # staat Wissen uit en gaat er niets weg
        out = self.run1("""
          S.data = null; confirm = () => true;
          const res = [errorLogHtml({ errors: [entry("ZONDER")], max: 200 }).includes('data-errlog="clear" disabled')];
          S.errorLog = undefined;
          await clearErrorLog();
          res.push(__fetches.length);
          S.errorLog = { errors: [entry("MET234")], max: 200, generation: "g1" };
          res.push(errorLogHtml(S.errorLog).includes('data-errlog="clear">Wissen'));
          __replies["/api/errors"] = [ok({ ok: true }), log()];
          await clearErrorLog();
          res.push(__fetches.map((f) => [f.path, f.headers["X-FinApp-Generation"] || null]));
          return res;""")
        self.assertEqual(out, [True, 0, True, [["/api/errors", "g1"], ["/api/errors", None]]])

    def test_clear_uses_the_token_of_the_log(self):
        # twee geldige tokens: het wissen hoort bij de getoonde lijst, dus dat van S.errorLog
        out = self.run1("""
          confirm = () => true; S.data.generation = "uit-data";
          S.errorLog = { errors: [entry("MET234")], max: 200, generation: "uit-log" };
          __replies["/api/errors"] = [ok({ ok: true }), log()];
          await clearErrorLog();
          return __fetches.map((f) => f.headers["X-FinApp-Generation"] || null);""")
        self.assertEqual(out, ["uit-log", None])

    def test_failed_start(self):
        # mislukt, mislukt, gelukt: elke keer een nieuwe code, de knop uit
        # tijdens een poging, en #boot-error pas weg na het toepassen
        out = self.run1("""
          const box = document.querySelector("#boot-error"), res = [];
          const data = S.data; S.data = null;
          __replies["/api/errors"] = [log("EERST2"), log("EERST2", "TWEEDE"), log()];
          __replies["/api/data"] = [fail("EERST2")];
          await boot();
          res.push([box.hidden, __el("#boot-error")]);
          for (const reply of [fail("TWEEDE"), ok(data)]) {
            const p = later(); __replies["/api/data"].push(p);
            // vóór de klik vervangen: reload() leest applyData vóór het wachten
            let hiddenAtApply = null;
            const apply = applyData;
            applyData = (seq, d) => { hiddenAtApply = box.hidden; return apply(seq, d); };
            const run = __fire("click", { dataset: { boot: "retry" } });
            res.push(__el("#boot-error").includes('data-boot="retry" disabled'));
            p.done(reply); await run;
            applyData = apply;
            res.push([box.hidden, hiddenAtApply, __el("#boot-error")]);
          }
          return [res, S.data === data];""")
        res, applied = out
        first, busy1, second, busy2, third = res
        self.assertFalse(first[0])
        for part in ("Kan de gegevens niet laden",
                     "foutcode EERST2). Kijk voor meer informatie in het foutenlog hieronder.",
                     '<button data-boot="retry">Opnieuw proberen</button>', "1 fout vastgelegd"):
            self.assertIn(part, first[1])
        self.assertTrue(busy1 and busy2)
        self.assertEqual(second[:2], [False, None])
        self.assertIn("foutcode TWEEDE", second[2])
        self.assertIn("2 fouten vastgelegd", second[2])
        self.assertEqual(third, [True, False, ""])      # bij het toepassen stond de melding nog
        self.assertTrue(applied)

    def test_driver_fails_on_unhandled_rejection(self):
        # een afgewezen belofte die niemand afwacht, mag niet stil voorbijgaan
        with self.assertRaises(AssertionError) as cm:
            self.run_js([{"data": None, "expr": "Promise.reject(new Error('niet afgewacht')); 42"}])
        self.assertIn("niet afgewacht", str(cm.exception))

    def test_import_results_stay(self):
        out = self.run1("""
          S.tab = "import";
          __replies["/api/import"] = [{ status: 400, body: { error: "Onbekend bestandsformaat" } }, fail("IMP234"),
            ok({ added: 2, duplicates: 1, source: "bank", from: "2026-01-01", to: "2026-01-31" })];
          __replies["/api/data"] = [fail("DAT234")];
          const files = ["a.xml", "b.xml", "c.xml"].map((name) => Object.assign(new Blob(["x"]), { name }));
          await importFiles(files);
          return __el("#import-result");""")
        for part in ("<strong>a.xml</strong>: Onbekend bestandsformaat",
                     "<strong>b.xml</strong>: Er ging iets mis op de server (foutcode IMP234)", "<strong>c.xml</strong>: 2 nieuw, 1 al aanwezig",
                     "Het overzicht kon niet worden bijgewerkt: Er ging iets mis op de server (foutcode DAT234)"):
            self.assertIn(part, out)



class EigenRekeningVoorstellenTest(JSTestCase):
    """#153: een terugboeking telt bij de voorstellen voor eigen rekeningen
    (ownAccountSuggestions) niet als tweede overboeking. Hier omdat dit
    bestand al in de JavaScript-job draait."""

    def test_terugboeking_telt_niet_dubbel(self):
        iban = "NL00DEMO0000000077"
        heen = dict(tx(1, amount=-250000), counterparty_iban=iban, tx_type="overboeking", reversal=0)
        terug = dict(tx(2, amount=250000), counterparty_iban=iban, tx_type="overboeking", reversal=1)
        out = self.run_js([{"data": data([heen, terug]), "period": "12",
                            "expr": "ownAccountSuggestions().map((a) => [a.iban, a.total])"}])[0]
        self.assertEqual(out, [[iban, 250000]])


if __name__ == "__main__":
    unittest.main()
