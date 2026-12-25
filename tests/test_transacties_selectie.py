"""Tests voor de selectie en het labelmenu bij Transacties (#78, #80), en
voor het foutenlog en een mislukte start (#65, onderaan; hier omdat dit
bestand al in de JavaScript-job draait):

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
