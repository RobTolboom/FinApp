"""Tests voor de lopende maand in het Overzicht (#105): tot wanneer de
gegevens compleet zijn (coverageEnd), welke maanden meetellen en welke
onvolledig in de grafiek staan (periodRange), de uitleg per onvolledige maand
(partialTip) en de grens van Per kalenderjaar (lastFullMonth).

De functies staan in app/static/app.js. De test draait ze met node, via
de gedeelde opzet in jsdriver.py; zonder node slaat hij zichzelf over.
Alle gegevens zijn verzonnen.

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from jsdriver import JSTestCase  # noqa: E402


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


class LopendeMaandTest(JSTestCase):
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

    def test_n_months(self):
        d = data(bank="2026-12-17", amex="2026-12-16", first="2023-01-02")
        for period, frm in (("3", "2026-09"), ("6", "2026-06"), ("24", "2024-12")):
            self.assertEqual(self.rng(d, period), [frm, "2026-11", ["2026-12"], "2026-12-16"], period)

    def test_no_full_month_yet(self):
        # de eerste weken na de eerste import: geen volledige maand, de
        # onvolledige maand telt niet als volledig mee
        d = data(bank="2026-12-17", amex="2026-12-16", first="2026-12-02")
        expr = "(() => { const r = periodRange(); return [r.months, r.partial, r.from, r.to]; })()"
        for period in ("12", "all", "y2026"):
            out = self.run_js([{"data": d, "period": period, "expr": expr}])[0]
            self.assertEqual(out[0], [], period)
            self.assertEqual(out[1], ["2026-12"], period)

    def test_year_starts_at_first_data(self):
        # gegevens vanaf maart: Jaar 2026 begint in maart, niet in januari
        d = data(bank="2026-12-17", first="2026-03-04")
        self.assertEqual(self.rng(d, "y2026"), ["2026-03", "2026-11", ["2026-12"], "2026-12-17"])

    def test_year_without_full_month_keeps_january(self):
        # begin februari, Amex nog in december: in Jaar 2026 valt januari
        # niet weg, en beide maanden zijn onvolledig
        d = data(bank="2026-02-02", amex="2025-12-23")
        expr = "(() => { const r = periodRange(); return [r.months, r.partial, r.from, r.txTo]; })()"
        out = self.run_js([{"data": d, "period": "y2026", "expr": expr}])[0]
        self.assertEqual(out, [[], ["2026-01", "2026-02"], "2026-01", "2026-02"])
        self.assertEqual(self.rng(d, "y2025"), ["2025-01", "2025-11", ["2025-12"], "2025-12-23"])

    def test_stale_boundary_45_days(self):
        # 2026-11-30 min 45 dagen = 2026-10-16: telt nog mee; een dag eerder niet
        self.assertEqual(self.rng(data(bank="2026-11-30", amex="2026-10-16"))[3], "2026-10-16")
        self.assertEqual(self.rng(data(bank="2026-11-30", amex="2026-10-15"))[3], "2026-11-30")

    def test_closed_account_does_not_extend_source(self):
        # een afgesloten bankrekening tot 30 november, de open tot 15 november:
        # de open rekening bepaalt de grens
        d = data(bank="2026-11-30")
        d["accounts"] = [{"source": "bank", "account": "NL00DEMO0000000004", "from": "2025-01-02", "to": "2026-11-30", "closed": True},
                         {"source": "bank", "account": "NL00DEMO0000000005", "from": "2025-01-02", "to": "2026-11-15", "closed": False}]
        self.assertEqual(self.rng(d)[2:], [["2026-11"], "2026-11-15"])

    def test_without_account_info_uses_source(self):
        self.assertEqual(self.rng(data(bank="2026-12-10", accounts=[]))[3], "2026-12-10")

    def test_all_sources_closed(self):
        d = data(bank="2026-12-10", amex="2026-12-08", closed=("bank", "amex"))
        expr = "(() => { const c = coverageEnd(); return [c.through, c.per.length, partialTip('2026-12', c)]; })()"
        out = self.run_js([{"data": d, "expr": expr}])[0]
        self.assertEqual(out[:2], ["2026-12-10", 0])
        self.assertIn("t/m 10 dec 2026", out[2])

    def test_no_data(self):
        d = {"end_date": None, "sources": {}, "accounts": [], "transactions": []}
        self.assertIsNone(self.run_js([{"data": d, "expr": "periodRange()"}])[0])

    def overview(self, d, period="12"):
        """Rendert het Overzicht en geeft de HTML terug."""
        d = dict(d, categories=[{"name": "Huur", "kind": "expense", "section": "Wonen"},
                                {"name": "Salaris", "kind": "income", "section": "Inkomsten"}], sections=[{"name": "Wonen", "kind": "expense", "color": "#007798"},
                                           {"name": "Inkomsten", "kind": "income", "color": "#111"}],
                 recurring=[])
        return self.run_js([{"data": d, "period": period, "expr": "(renderOverview(), __el('#tab-overview'))"}])[0]

    @staticmethod
    def tx(date, amount, kind="expense", excluded=False):
        cat = {"expense": "Huur", "income": "Salaris"}.get(kind, "Overboeking")
        return {"date": date, "amount": amount, "kind": kind, "category": cat, "excluded": excluded, "group": None,
                "labels": []}

    @staticmethod
    def kpi(html, label):
        """De waarde in het KPI-vak met dit label, met gewone spaties."""
        m = re.search(r'<div class="l">' + re.escape(label) + r'</div>\s*<div class="v[^"]*">([^<]*)</div>', html)
        return re.sub(r"\s", " ", m.group(1)) if m else None

    def test_overview_partial_not_in_kpis(self):
        # een extreem bedrag in de onvolledige maand verandert de gemiddelden niet
        d = data(bank="2026-12-17", first="2026-10-01")
        d["transactions"] = [self.tx("2026-12-10", -9999900), self.tx("2026-11-10", -20000), self.tx("2026-10-10", -40000),
                             self.tx("2026-11-25", 100000, "income"), self.tx("2026-10-25", 100000, "income")]
        html = self.overview(d)
        self.assertEqual(self.kpi(html, "Gem. uitgaven per maand"), "€ 300")     # (200 + 400) / 2
        self.assertEqual(self.kpi(html, "Gem. inkomsten per maand"), "€ 1.000")
        self.assertEqual(self.kpi(html, "Gem. overschot per maand"), "€ 700")
        # de onvolledige maand staat wel in de grafiek, met haar echte bedrag,
        # een gevulde staaf en zonder tekort of overschot in de tooltip
        part = re.search(r'<g class="hover partial"[^>]*><title>([^<]*)</title>(.*?)</g>', html, re.S)
        self.assertIsNotNone(part)
        tip = re.sub(r"\s", " ", part.group(1))
        self.assertIn("uitgaven € 99.999,00", tip)
        self.assertNotIn("tekort", tip)
        self.assertNotIn("overschot", tip)
        self.assertRegex(part.group(2), r'<rect [^>]*style="fill:#007798"')
        self.assertIn("De lopende maand staat licht", html)
        self.assertIn("onvolledig: dec &#39;26", html)   # in de aria-label

    def test_overview_without_full_month(self):
        d = data(bank="2026-12-17", first="2026-12-02")
        d["transactions"] = [self.tx("2026-12-10", -5000), self.tx("2026-12-02", -1000)]
        html = self.overview(d)
        self.assertIn("Nog geen volledige maand in deze periode", html)
        self.assertNotIn("NaN", html)
        self.assertNotIn("Infinity", html)
        self.assertIn('class="hover partial"', html)    # de grafiek staat er wel

    def test_overview_chart_with_only_partial_data(self):
        # november heeft alleen een overboeking, december gewone uitgaven
        d = data(bank="2026-12-17", first="2026-11-01")
        d["transactions"] = [self.tx("2026-12-10", -5000), self.tx("2026-11-10", -5000, "transfer")]
        html = self.overview(d)
        self.assertNotIn("Geen gegevens in deze periode", html)
        self.assertIn('class="hover partial"', html)

    def test_overview_two_partial_months(self):
        d = data(bank="2026-12-02", amex="2026-11-20", first="2026-09-01")
        d["transactions"] = [self.tx(k + "-10", -1000) for k in ("2026-09", "2026-10", "2026-11", "2026-12")] + \
                            [self.tx(k + "-25", 5000, "income") for k in ("2026-09", "2026-10", "2026-11")]
        html = self.overview(d)
        self.assertEqual(html.count('class="hover partial"'), 2)
        self.assertEqual(html.count('class="incdot open"'), 2)
        self.assertEqual(html.count('class="incline partial"'), 1)
        self.assertIn("De onvolledige maanden (nov &#39;26, dec &#39;26) staan licht", html)

    def test_overview_partial_not_running_month(self):
        # Jaar 2025 terwijl Amex december 2025 nog niet afdekt: geen 'lopende maand'
        d = data(bank="2026-01-05", amex="2025-12-10", first="2025-10-01")
        d["transactions"] = [self.tx("2025-12-05", -1000), self.tx("2025-11-05", -1000), self.tx("2025-10-05", -1000)]
        html = self.overview(d, "y2025")
        self.assertIn("De maand dec &#39;25 is onvolledig en staat licht", html)

    def test_partial_tip(self):
        expr = "(() => { const c = coverageEnd(); return [partialTip('2026-11', c), partialTip('2026-12', c)]; })()"
        nov, dec = self.run_js([{"data": data(bank="2026-12-02", amex="2026-11-20"), "expr": expr}])[0]
        self.assertIn("Amex t/m 20 nov 2026", nov)
        self.assertNotIn("bank", nov)          # de bank dekt november al af
        self.assertIn("bank t/m 2 dec 2026", dec)
        self.assertIn("Amex nog zonder gegevens", dec)
        self.assertIn("telt niet mee in de gemiddelden", dec)
        one = self.run_js([{"data": data(bank="2026-12-17", amex="2026-12-16"),
                            "expr": "partialTip('2026-12', coverageEnd())"}])[0]
        self.assertEqual(one, "onvolledig (bank t/m 17 dec 2026, Amex t/m 16 dec 2026), telt niet mee in de gemiddelden")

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
        self.assertRegex(html, r"<strong>€\s40</strong>")   # oktober, zonder november en december

    def test_overview_excluded_not_in_kpis(self):
        """#133: een uitgesloten post telt niet mee in de gemiddelden en niet in
        de onvolledige maand van de grafiek."""
        d = data(bank="2026-12-17", first="2026-10-01")
        d["transactions"] = [self.tx("2026-12-10", -5000), self.tx("2026-12-11", -9999900, excluded=True),
                             self.tx("2026-11-10", -20000), self.tx("2026-11-12", -500000, excluded=True),
                             self.tx("2026-10-10", -40000),
                             self.tx("2026-11-25", 100000, "income"), self.tx("2026-11-26", 300000, "income", excluded=True),
                             self.tx("2026-10-25", 100000, "income")]
        html = self.overview(d)
        self.assertIn("uitgesloten van deze cijfers", html)
        self.assertEqual(self.kpi(html, "Gem. uitgaven per maand"), "€ 300")     # (200 + 400) / 2
        self.assertEqual(self.kpi(html, "Gem. inkomsten per maand"), "€ 1.000")
        self.assertEqual(self.kpi(html, "Gem. overschot per maand"), "€ 700")
        part = re.search(r'<g class="hover partial"[^>]*><title>([^<]*)</title>', html)
        self.assertIsNotNone(part)
        self.assertIn("uitgaven € 50,00", re.sub(r"\s", " ", part.group(1)))

    def test_year_table_without_excluded(self):
        """#133: Per kalenderjaar telt een uitgesloten post niet mee."""
        d = data(bank="2026-12-02", first="2026-10-01")
        d["transactions"] = [self.tx("2026-11-15", -2000), self.tx("2026-11-16", -100000, excluded=True),
                             self.tx("2026-10-15", -4000),
                             self.tx("2026-11-25", 10000, "income"), self.tx("2026-11-26", 50000, "income", excluded=True)]
        html = self.run_js([{"data": d, "expr": "yearTable()"}])[0]
        self.assertIn("(2 mnd)", html)
        self.assertRegex(html, r"<strong>€\s60</strong>")   # 20 + 40, zonder de uitgesloten 1.000
        self.assertRegex(html, r'<td class="num">€\s100</td>\s*<td class="num surplus">€\s40</td>')


if __name__ == "__main__":
    unittest.main()
