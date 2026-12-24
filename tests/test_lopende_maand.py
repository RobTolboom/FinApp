"""Tests voor de lopende maand in het Overzicht (#105): tot wanneer de
gegevens compleet zijn (coverageEnd), welke maanden meetellen en welke
onvolledig in de grafiek staan (periodRange), het label per onvolledige maand
(partialInfo) en de grens van Per kalenderjaar (lastFullMonth).

De functies staan in app/static/app.js. De test draait ze met node in een
afgeschermde vm-context, met lege stand-ins voor document en fetch; zonder
node slaat hij zichzelf over. Alle gegevens zijn verzonnen.

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import json
import os
import shutil
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
APP_JS = os.path.join(HERE, "..", "app", "static", "app.js")
NODE = shutil.which("node")

# Laadt app.js zonder browser en voert per geval een uitdrukking uit.
DRIVER = r"""
const fs = require("fs"), vm = require("vm");
const ctx = vm.createContext({
  console, Intl, Date, Math, JSON, Set, Map, Object, Array, String, Number,
  document: { addEventListener() {}, querySelector() { return null; }, querySelectorAll() { return []; } },
  fetch: () => new Promise(() => {}),   // reload() wacht dan voor altijd; dat is goed
  setTimeout, clearTimeout,
});
vm.runInContext(fs.readFileSync(process.env.FINAPP_APP_JS, "utf8"), ctx, { filename: "app.js" });
const cases = JSON.parse(fs.readFileSync(0, "utf8"));
const out = cases.map((c) => {
  ctx.__case = c;
  return vm.runInContext("S.data = __case.data; S.period = __case.period || '12';" + c.expr, ctx);
});
process.stdout.write(JSON.stringify(out));
"""


def data(bank=None, amex=None, closed=(), first="2025-01-02", accounts=None):
    """Een minimale dataset: per bron de eerste en laatste datum, de
    rekeningen (afgesloten volgens 'closed') en twee transacties zodat de
    eerste en laatste maand vastliggen."""
    sources, accts = {}, []
    for name, to in (("bank", bank), ("amex", amex)):
        if to:
            sources[name] = {"count": 10, "from": first, "to": to}
            accts.append({"source": name, "account": "", "from": first, "to": to, "closed": name in closed})
    end = max(t for t in (bank, amex) if t)
    return {"end_date": end, "sources": sources, "accounts": accounts if accounts is not None else accts,
            "transactions": [{"date": end}, {"date": first}]}


@unittest.skipUnless(NODE, "node is niet geïnstalleerd")
class LopendeMaandTest(unittest.TestCase):
    def run_js(self, cases):
        res = subprocess.run([NODE, "-e", DRIVER], input=json.dumps(cases), capture_output=True, text=True,
                             timeout=60, env=dict(os.environ, FINAPP_APP_JS=APP_JS))
        self.assertEqual(res.returncode, 0, res.stderr)
        return json.loads(res.stdout)

    def rng(self, d, period="12"):
        expr = "(() => { const r = periodRange(); return [r.from, r.to, r.partial, r.cov.through]; })()"
        return self.run_js([{"data": d, "period": period, "expr": expr}])[0]

    def test_complete_month(self):
        # bank en Amex tot (bijna) het eind van november: geen onvolledige maand
        self.assertEqual(self.rng(data(bank="2026-11-30", amex="2026-11-29")),
                         ["2025-12", "2026-11", [], "2026-11-29"])

    def test_running_month(self):
        self.assertEqual(self.rng(data(bank="2026-12-17", amex="2026-12-16")),
                         ["2025-12", "2026-11", ["2026-12"], "2026-12-16"])

    def test_amex_behind_makes_previous_month_incomplete(self):
        # de bank loopt tot 2 december, Amex tot 20 november: november mist
        # nog Amex-uitgaven en telt niet mee, december ook niet
        self.assertEqual(self.rng(data(bank="2026-12-02", amex="2026-11-20")),
                         ["2025-11", "2026-10", ["2026-11", "2026-12"], "2026-11-20"])

    def test_closed_source_does_not_count(self):
        self.assertEqual(self.rng(data(bank="2026-11-30", amex="2026-08-14", closed=("amex",))),
                         ["2025-12", "2026-11", [], "2026-11-30"])

    def test_source_far_behind_does_not_count(self):
        # meer dan 45 dagen achter: dan staat er al een melding
        self.assertEqual(self.rng(data(bank="2026-11-30", amex="2026-10-10")),
                         ["2025-12", "2026-11", [], "2026-11-30"])

    def test_source_within_45_days_counts(self):
        self.assertEqual(self.rng(data(bank="2026-11-30", amex="2026-10-20")),
                         ["2025-10", "2026-09", ["2026-10", "2026-11"], "2026-10-20"])

    def test_per_source_not_per_account(self):
        # een spaarrekening met één overboeking per maand (laatste datum 25
        # november) maakt november niet onvolledig: alleen de bron telt
        d = data(bank="2026-11-30")
        d["accounts"].append({"source": "bank", "account": "NL00DEMO0000000002", "from": "2025-01-25",
                              "to": "2026-11-25", "closed": False})
        self.assertEqual(self.rng(d), ["2025-12", "2026-11", [], "2026-11-30"])

    def test_one_closed_account_keeps_source(self):
        d = data(bank="2026-12-10")
        d["accounts"].append({"source": "bank", "account": "NL00DEMO0000000003", "from": "2025-01-02",
                              "to": "2025-06-30", "closed": True})
        self.assertEqual(self.rng(d), ["2025-12", "2026-11", ["2026-12"], "2026-12-10"])

    def test_year_periods(self):
        d = data(bank="2026-12-17", amex="2026-12-16")
        self.assertEqual(self.rng(d, "y2026"), ["2026-01", "2026-11", ["2026-12"], "2026-12-16"])
        self.assertEqual(self.rng(d, "y2025"), ["2025-01", "2025-12", [], "2026-12-16"])

    def test_year_containing_lagging_month(self):
        # Jaar 2025 terwijl Amex december 2025 nog niet afdekt
        d = data(bank="2026-01-05", amex="2025-12-10")
        self.assertEqual(self.rng(d, "y2025"), ["2025-01", "2025-11", ["2025-12"], "2025-12-10"])

    def test_all(self):
        self.assertEqual(self.rng(data(bank="2026-12-17", amex="2026-12-16"), "all"),
                         ["2025-01", "2026-11", ["2026-12"], "2026-12-16"])

    def test_only_one_source(self):
        self.assertEqual(self.rng(data(bank="2026-12-17")), ["2025-12", "2026-11", ["2026-12"], "2026-12-17"])

    def test_partial_info_labels(self):
        expr = "(() => { const c = coverageEnd(); return [partialInfo('2026-11', c), partialInfo('2026-12', c)]; })()"
        two = self.run_js([{"data": data(bank="2026-12-02", amex="2026-11-20"), "expr": expr}])[0]
        self.assertEqual(two[0]["label"], "t/m 20 nov")
        self.assertIn("Amex t/m 20 nov 2026", two[0]["tip"])
        self.assertNotIn("bank", two[0]["tip"])          # de bank dekt november al af
        self.assertEqual(two[1]["label"], "zonder Amex")
        self.assertIn("bank t/m 2 dec 2026", two[1]["tip"])
        self.assertIn("Amex nog zonder gegevens", two[1]["tip"])
        self.assertIn("telt niet mee in de gemiddelden", two[1]["tip"])
        expr1 = "partialInfo('2026-12', coverageEnd())"
        one = self.run_js([{"data": data(bank="2026-12-17", amex="2026-12-16"), "expr": expr1}])[0]
        self.assertEqual(one["label"], "t/m 16 dec")
        self.assertIn("bank t/m 17 dec 2026, Amex t/m 16 dec 2026", one["tip"])

    def test_last_full_month(self):
        exprs = ["lastFullMonth('2026-11-28')", "lastFullMonth('2026-11-27')", "lastFullMonth('2026-02-26')",
                 "lastFullMonth('2026-12-31')"]
        out = self.run_js([{"data": data(bank="2026-12-17"), "expr": e} for e in exprs])
        self.assertEqual(out, ["2026-11", "2026-10", "2026-02", "2026-12"])

    def test_year_table_uses_same_boundary(self):
        # Per kalenderjaar telt november niet mee als Amex daar nog achterloopt
        d = data(bank="2026-12-02", amex="2026-11-20")
        d["transactions"] = [{"date": "2026-12-02", "kind": "expense", "amount": -1000, "group": None, "excluded": False},
                             {"date": "2026-11-15", "kind": "expense", "amount": -2000, "group": None, "excluded": False},
                             {"date": "2026-10-15", "kind": "expense", "amount": -4000, "group": None, "excluded": False}]
        html = self.run_js([{"data": d, "expr": "yearTable()"}])[0]
        self.assertIn("2026 <span", html)
        self.assertIn("(1 mnd)", html)        # alleen oktober
        self.assertIn("<strong>€\xa040</strong>", html)   # oktober, zonder november en december


if __name__ == "__main__":
    unittest.main()
