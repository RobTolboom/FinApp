"""Tests voor Trends (#99): het gemiddelde per maand over 12 maanden
(trendSeries, rolling), het spaarpercentage (savingsRate), de kerncijfers
(trendKpis), de kaartjes per hoofdgroep (groupCards), de bronmeldingen
(trendWarnings), de horizon en de render met de horizon in de kop. Verder de
maandlabels van de vermogensgrafiek (lineChart, #72) en het paneel Back-up
onder Instellingen › Opslag (BackupUITests, #17), omdat dit bestand al in de
job JavaScript van controle.yml draait.

De rekenregels staan in docs/plans/2026-12-24-jaaroverzicht-en-trends.md
(Ontwerp #99, keuze 10). De functies staan in app/static/app.js; de test
draait ze met node via jsdriver.py. Alle gegevens zijn verzonnen.

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import calendar
import json
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from jsdriver import JSTestCase  # noqa: E402
from test_jaaroverzicht import data, tx  # noqa: E402  (alleen de hulpfuncties)


def month_end(k):
    y, m = int(k[:4]), int(k[5:7])
    return "%s-%02d" % (k, calendar.monthrange(y, m)[1])


def series(n, last="2026-11", exp=lambda i: 1000 * (i + 1), inc=lambda i: 300000, cat="Boodschappen"):
    """n maanden tot en met 'last': per maand één uitgave en één inkomen met
    bekende bedragen, zodat het gemiddelde met de hand na te rekenen is."""
    y, m = int(last[:4]), int(last[5:7])
    m0 = y * 12 + m - 1 - (n - 1)
    ks = ["%04d-%02d" % divmod(m0 + i, 12) for i in range(n)]
    ks = ["%s-%02d" % (k[:4], int(k[5:]) + 1) for k in ks]
    out = []
    for i, k in enumerate(ks):
        if exp(i):
            out.append(tx(k + "-10", -exp(i), cat, "Supermarkt"))
        if inc(i):
            out.append(tx(k + "-25", inc(i), "Salaris", "Werkgever"))
    return ks, out


def dataset(n, **kw):
    ks, txs = series(n, **{k: v for k, v in kw.items() if k in ("last", "exp", "inc", "cat")})
    extra = {k: v for k, v in kw.items() if k not in ("last", "exp", "inc", "cat")}
    return ks, data(txs, end=month_end(ks[-1]), **extra)


SERIES = "(() => { const t = trendSeries(); return t && { months: t.months, rollExp: t.rollExp, rate: t.rate }; })()"


class Gemiddelde(JSTestCase):
    def test_tegen_handberekening(self):
        cases, expect = [], []
        for n in (1, 11, 12, 13, 23, 24, 25):
            ks, d = dataset(n)
            cases.append({"data": d, "expr": SERIES})
            exp = [1000 * (i + 1) for i in range(n)]
            expect.append([None if i < 11 else sum(exp[i - 11:i + 1]) / 12 for i in range(n)])
        for n, got, want in zip((1, 11, 12, 13, 23, 24, 25), self.run_js(cases), expect):
            self.assertEqual(len(got["months"]), n)
            for g, w in zip(got["rollExp"], want):
                if w is None:
                    self.assertIsNone(g, n)
                else:
                    self.assertAlmostEqual(g, w, places=6, msg=n)

    def test_geen_gegevens(self):
        d = data([tx("2026-01-10", -100, "Boodschappen")])
        d["transactions"] = []
        self.assertIsNone(self.run_js([{"data": d, "expr": SERIES}])[0])

    def test_maand_zonder_uitgaven_telt_als_nul(self):
        ks, d = dataset(13, exp=lambda i: 0 if i == 5 else 1200)
        r = self.run_js([{"data": d, "expr": SERIES}])[0]
        self.assertAlmostEqual(r["rollExp"][11], 1200 * 11 / 12)
        self.assertAlmostEqual(r["rollExp"][12], 1200 * 11 / 12)

    def test_onvolledige_maand_telt_niet_mee(self):
        # gegevens tot 17 december: december is onvolledig en valt weg
        ks, txs = series(13)
        txs.append(tx("2026-12-05", -99900, "Boodschappen"))
        r = self.run_js([{"data": data(txs, end="2026-12-17"), "expr": SERIES}])[0]
        self.assertEqual(r["months"][-1], "2026-11")

    def test_uitgesloten_tellen_niet_mee(self):
        ks, txs = series(12)
        txs.append(tx("2026-06-02", -500000, "Boodschappen", excluded=True))
        r = self.run_js([{"data": data(txs, end="2026-11-30"), "expr": SERIES}])[0]
        self.assertAlmostEqual(r["rollExp"][11], sum(1000 * (i + 1) for i in range(12)) / 12)


class Spaarpercentage(JSTestCase):
    def rate(self, inc, n=14):
        ks, d = dataset(n, inc=inc, exp=lambda i: 100000)
        return self.run_js([{"data": d, "expr": SERIES}])[0]["rate"]

    def test_wisselende_inkomsten_en_maand_zonder_inkomen(self):
        inc = lambda i: 0 if i == 3 else (500000 if i % 2 else 200000)  # noqa: E731
        r = self.rate(inc)
        for i in range(11, 14):
            si = sum(inc(j) for j in range(i - 11, i + 1))
            self.assertAlmostEqual(r[i], 100 * (si - 12 * 100000) / si)
        self.assertEqual(r[:11], [None] * 11)

    def test_geen_inkomsten_geeft_geen_percentage(self):
        r = self.rate(lambda i: 0)
        self.assertEqual(r, [None] * 14)
        ks, d = dataset(14, inc=lambda i: 0, exp=lambda i: 100000)
        h = self.run_js([{"data": d, "expr": "renderTrends(); __el('#tab-trends')"}])[0]
        self.assertIn("niet te berekenen: de inkomsten in deze maanden zijn netto € 0 of minder", h)

    def test_losse_maand_als_stip(self):
        # inkomen in maand 12 en een even grote terugboeking in maand 13: alleen
        # maand 12 heeft een percentage, de lijn is daar een losse stip
        ks, d = dataset(14, inc=lambda i: {11: 300000, 12: -300000}.get(i, 0), exp=lambda i: 10000)
        r, h = self.run_js([{"data": d, "expr": "const t = trendSeries(); renderTrends(); [t.rate, __el('#tab-trends')]"}])[0]
        self.assertEqual([i for i, v in enumerate(r) if v is not None], [11])
        rate_svg = h.split('aria-label="Spaarpercentage')[1].split("</svg>")[0]
        self.assertIn('r="3" fill="var(--accent)"', rate_svg)
        self.assertNotIn("rateline", rate_svg)

    def test_negatief_percentage(self):
        r = self.rate(lambda i: 50000)
        self.assertAlmostEqual(r[-1], -100.0)


KPIS = "trendKpis(trendSeries())"
CARDS = ("groupCards(trendSeries()).map((c) => ({ name: c.name, cur: c.cur, prev: c.prev, perMonth: c.perMonth,"
         " change: c.change, share: c.share }))")


class Kerncijfers(JSTestCase):
    def test_laatste_12_en_ervoor(self):
        ks, d = dataset(25)
        k = self.run_js([{"data": d, "expr": KPIS}])[0]
        exp = [1000 * (i + 1) for i in range(25)]
        self.assertEqual(k["exp"], sum(exp[13:]))
        self.assertEqual(k["prevExp"], sum(exp[1:13]))
        self.assertEqual((k["from"], k["to"], k["prevFrom"], k["prevTo"]), (ks[13], ks[24], ks[1], ks[12]))

    def test_onder_24_maanden_geen_vergelijking(self):
        ks, d = dataset(23)
        k = self.run_js([{"data": d, "expr": KPIS}])[0]
        self.assertIsNone(k["prevExp"])
        self.assertIsNone(k["prevFrom"])

    def test_onder_12_maanden_geen_kerncijfers(self):
        ks, d = dataset(11)
        self.assertIsNone(self.run_js([{"data": d, "expr": KPIS}])[0])


class Kaartjes(JSTestCase):
    def cards(self, extra, n=24):
        ks, txs = series(n, exp=lambda i: 0)
        txs += extra(ks)
        return self.run_js([{"data": data(txs, end=month_end(ks[-1])), "expr": CARDS}])[0]

    def test_volgorde_aandeel_en_verandering(self):
        def extra(ks):
            out = []
            for i, k in enumerate(ks):
                out.append(tx(k + "-03", -60000 if i >= 12 else -50000, "Huur & hypotheek"))   # Wonen +20%
                out.append(tx(k + "-04", -20000, "Boodschappen"))                              # Huishouden gelijk
                if i >= 12:
                    out.append(tx(k + "-05", -10000, "Uit eten & drinken"))                    # Vrije tijd nieuw
                else:
                    out.append(tx(k + "-06", -5000, "Laden & tanken"))                              # Vervoer −100%
            return out
        c = {x["name"]: x for x in self.cards(extra)}
        names = [x["name"] for x in self.cards(extra)]
        self.assertEqual(names, ["Wonen", "Huishouden", "Vrije tijd", "Vervoer"])
        self.assertAlmostEqual(c["Wonen"]["change"], 20.0)
        self.assertAlmostEqual(c["Huishouden"]["change"], 0.0)
        self.assertEqual(c["Vrije tijd"]["change"], "nieuw")
        self.assertAlmostEqual(c["Vervoer"]["change"], -100.0)
        self.assertEqual(c["Wonen"]["perMonth"], 60000)
        total = 12 * (60000 + 20000 + 10000)
        self.assertAlmostEqual(c["Wonen"]["share"], 100 * 12 * 60000 / total)
        self.assertAlmostEqual(c["Vervoer"]["share"], 0.0)

    def test_netto_negatieve_groep(self):
        # Overige uitgaven: eerder € 100 per maand, nu één terugbetaling van
        # € 1.500: de groep blijft staan, achteraan, met aandeel 0 en een
        # verandering onder −100%
        def extra(ks):
            out = [tx(k + "-04", -20000, "Boodschappen") for k in ks]
            out += [tx(ks[i] + "-05", -10000, "Winkelen") for i in range(12)]
            out += [tx(ks[20] + "-05", 150000, "Winkelen")]
            return out
        cards = self.cards(extra)
        c = {x["name"]: x for x in cards}
        self.assertEqual([x["name"] for x in cards], ["Huishouden", "Overige uitgaven"])
        self.assertEqual(c["Overige uitgaven"]["cur"], -150000)
        self.assertAlmostEqual(c["Overige uitgaven"]["change"], -225.0)
        self.assertAlmostEqual(c["Overige uitgaven"]["share"], 0.0)
        self.assertAlmostEqual(c["Huishouden"]["share"], 100.0)

    def test_alleen_terugbetaald_zonder_uitgaven_ervoor(self):
        def extra(ks):
            return [tx(k + "-04", -20000, "Boodschappen") for k in ks] + [tx(ks[20] + "-05", 15000, "Winkelen")]
        c = {x["name"]: x for x in self.cards(extra)}
        self.assertEqual((c["Overige uitgaven"]["prev"], c["Overige uitgaven"]["change"]), (0, "nvt"))
        ks, txs = series(24, exp=lambda i: 0)
        h = self.run_js([{"data": data(txs + extra(ks), end=month_end(ks[-1])), "expr": "renderTrends(); __el('#tab-trends')"}])[0]
        self.assertIn("geen uitgaven een jaar eerder", h)

    def test_netto_terug_in_beide_perioden(self):
        # een jaar eerder € 500 uitgegeven en € 600 terug, nu alleen € 200 terug:
        # wel uitgaven een jaar eerder, dus niet "geen uitgaven"
        def extra(ks):
            return ([tx(k + "-04", -20000, "Boodschappen") for k in ks]
                    + [tx(ks[3] + "-05", -50000, "Winkelen"), tx(ks[4] + "-05", 60000, "Winkelen"), tx(ks[18] + "-05", 20000, "Winkelen")])
        c = {x["name"]: x for x in self.cards(extra)}
        self.assertEqual((c["Overige uitgaven"]["prev"], c["Overige uitgaven"]["cur"], c["Overige uitgaven"]["change"]), (-10000, -20000, "nvt"))
        ks, txs = series(24, exp=lambda i: 0)
        h = self.run_js([{"data": data(txs + extra(ks), end=month_end(ks[-1])), "expr": "renderTrends(); __el('#tab-trends')"}])[0]
        self.assertIn("niet in % te vergelijken met een jaar eerder", h)
        self.assertNotIn("geen uitgaven een jaar eerder", h)

    def test_onder_24_maanden_geen_verandering(self):
        c = self.cards(lambda ks: [tx(k + "-04", -20000, "Boodschappen") for k in ks], n=18)
        self.assertEqual([(x["name"], x["prev"], x["change"]) for x in c], [("Huishouden", None, None)])

    def test_onder_12_maanden_geen_kaartjes(self):
        self.assertEqual(self.cards(lambda ks: [tx(k + "-04", -20000, "Boodschappen") for k in ks], n=11), [])


class Grafiek(JSTestCase):
    def test_as_bij_vooral_terugbetalingen(self):
        # € 1 uitgave en € 1.500 terug, geen inkomsten: de as telt een paar
        # stappen, niet duizenden
        ks, txs = series(24, exp=lambda i: 100 if i == 0 else 0, inc=lambda i: 0)
        txs.append(tx(ks[5] + "-10", 150000, "Winkelen"))
        h = self.run_js([{"data": data(txs, end=month_end(ks[-1])), "expr": "renderTrends(); __el('#tab-trends')"}])[0]
        main = h.split('aria-label="Spaarpercentage')[0]
        self.assertLessEqual(main.count('class="gridline"'), 8)
        self.assertGreaterEqual(main.count('class="gridline"'), 2)

    def test_eerste_gemiddelde_als_stip(self):
        # precies 12 maanden: één gemiddelde per lijn, getekend als stip
        ks, d = dataset(12)
        h = self.run_js([{"data": d, "expr": "renderTrends(); __el('#tab-trends')"}])[0]
        main = h.split('aria-label="Spaarpercentage')[0]
        self.assertNotIn("polyline", main)
        self.assertIn('style="fill:var(--ink)"/>', main)
        self.assertIn('style="fill:var(--exp)"/>', main)

    def test_verandering_als_tekst(self):
        out = self.run_js([{"data": data([tx("2026-01-10", -100, "Boodschappen")]), "expr":
                            "[null, 'nieuw', 'nvt', 0, 0.01, -0.4, 0.4, 12.6, -100].map((c) => chgText(c).txt + '|' + chgText(c).cls)"}])[0]
        self.assertEqual(out, ["–|", "nieuw|up", "niet in % te vergelijken|", "gelijk|", "+<0,1%|up",
                               "−0,4%|down", "+0,4%|up", "+13%|up", "−100%|down"])


class Horizon(JSTestCase):
    def html(self, d, horizon):
        return self.run_js([{"data": d, "expr": "S.trendHorizon = %r; renderTrends(); __el('#tab-trends')" % horizon}])[0]

    def test_horizon_en_minder_gegevens(self):
        ks, d = dataset(36)
        h2, h5, alle = self.html(d, "2"), self.html(d, "5"), self.html(d, "all")
        self.assertIn("dec &#39;24 t/m nov &#39;26", h2)
        self.assertIn("dec &#39;23 t/m nov &#39;26", h5)
        self.assertIn("er zijn 36 maanden gegevens, minder dan 5 jaar", h5)
        self.assertIn("dec &#39;23 t/m nov &#39;26", alle)
        self.assertNotIn("minder dan", alle)
        # bij 2 jaar loopt het gemiddelde vanaf de eerste getoonde maand (de
        # oudere gegevens tellen mee): geen grijs vlak
        self.assertNotIn("startband", h2.split("Spaarpercentage")[0])
        self.assertIn("startband", alle.split("Spaarpercentage")[0])

    def test_meldingen_onder_12_en_24(self):
        out = {}
        for n in (11, 23):
            ks, d = dataset(n)
            out[n] = self.html(d, "all")
        self.assertIn("Nog geen 12 volledige maanden (11 maanden)", out[11])
        self.assertIn("Komt er na 12 volledige maanden", out[11])
        self.assertNotIn("Laatste 12 maanden", out[11])
        self.assertIn("nog geen 12 maanden ervoor om mee te vergelijken", out[23])
        self.assertIn("nog geen jaar eerder om mee te vergelijken", out[23])
        self.assertNotIn("NaN", out[11] + out[23])
        self.assertNotIn("undefined", out[11] + out[23])

    def test_bronmelding(self):
        # 36 maanden (dec '23 t/m nov '26), horizon 2 jaar: getoond vanaf
        # dec '24; het eerste gemiddelde gebruikt jan '24 t/m dec '24
        def warns(amex, closed=False):
            ks, d = dataset(36, amex=amex)
            if closed:
                for a in d["accounts"]:
                    if a["source"] == "amex":
                        a["closed"] = True
            h = self.run_js([{"data": d, "expr": "S.trendHorizon = '2'; renderTrends(); __el('#tab-trends')"}])[0]
            return [x.split("</div>")[0] for x in h.split('<div class="notice">')[1:]]
        self.assertEqual(warns(("2024-02-03", "2026-11-28")),
                         ["Amex-gegevens beginnen pas op 3 feb 2024; de gemiddelden van daarvoor missen die posten."])
        self.assertEqual(warns(("2024-01-02", "2026-11-28")), [])
        self.assertEqual(warns(("2023-12-02", "2026-06-20")),
                         ["Amex-gegevens lopen tot 20 jun 2026; de maanden daarna missen die posten."])
        self.assertEqual(warns(("2023-12-02", "2026-06-20"), closed=True), [])

    def test_vijf_jaar_bij_72_maanden(self):
        ks, d = dataset(72)
        out = self.run_js([{"data": d, "expr":
                            "S.trendHorizon = '5'; renderTrends(); const t = trendSeries();"
                            "[t.months.length, __el('#tab-trends'), t.rollExp[12]]"}])[0]
        self.assertEqual(out[0], 72)
        self.assertIn("%s t/m nov &#39;26" % ks[12].replace("2021-12", "dec &#39;21"), out[1])
        self.assertNotIn("minder dan", out[1])
        # het eerste getoonde gemiddelde rekent met de 11 maanden ervoor
        self.assertAlmostEqual(out[2], sum(1000 * (i + 1) for i in range(1, 13)) / 12)
        self.assertNotIn("startband", out[1].split("Spaarpercentage")[0])

    def test_horizon_in_de_kop(self):
        ks, d = dataset(24)
        expr = ("S.tab = %r; render(); [$('#period-box').hidden, $('#tabctl').hidden,"
                " __el('#tabctl').includes('data-horizon=\"all\" class=\"active\" aria-pressed=\"true\"')]")
        out = self.run_js([{"data": d, "expr": expr % "trends"}, {"data": d, "expr": expr % "overview"}])
        self.assertEqual(out, [[True, False, True], [False, True, False]])

    def test_kiezen(self):
        ks, d = dataset(24)
        out = self.run_js([{"data": d, "expr":
                            "S.tab = 'trends'; S.trendGroup = ''; render();"
                            "__fire('click', { dataset: { horizon: '2' } });"
                            "__fire('click', { dataset: { trendgroup: 'Huishouden' } });"
                            "const h = __el('#tab-trends');"
                            "const a = [S.trendHorizon, S.trendGroup, h.includes('Huishouden per categorie'),"
                            " h.includes('data-cat=\"g:Huishouden\" data-period=\"12\"'),"
                            " h.includes('data-trendgroup=\"Huishouden\" aria-pressed=\"true\"'),"
                            " __el('#tabctl').includes('data-horizon=\"2\" class=\"active\" aria-pressed=\"true\"'),"
                            " h.includes('<button class=\"link\" data-cat=\"c:Boodschappen\" data-period=\"12\"')];"
                            "__fire('click', { dataset: { trendgroup: 'Huishouden' } });"
                            "a.concat([S.trendGroup, __el('#tab-trends').includes('per categorie')])"}])[0]
        self.assertEqual(out, ["2", "Huishouden", True, True, True, True, True, "", False])

    def test_escaping_en_geen_oude_blokken(self):
        ks, d = dataset(24)
        d["sections"] = [dict(s) for s in d["sections"]]
        for s in d["sections"]:
            if s["name"] == "Huishouden":
                s["name"] = "<b>Huis</b>"
        d["categories"] = [dict(c, section="<b>Huis</b>") if c.get("section") == "Huishouden" else c for c in d["categories"]]
        h = self.html(d, "all")
        self.assertIn("&lt;b&gt;Huis&lt;/b&gt;", h)
        self.assertNotIn("<b>Huis", h)
        for old in ("Categorie door de tijd", "trend-cat", "Vergeleken met een jaar eerder"):
            self.assertNotIn(old, h)


class ReloadVolgorde(JSTestCase):
    """#45: komt het antwoord van een oudere reload() pas na dat van een
    nieuwere binnen, dan toont applyData het niet meer. Staat hier omdat dit
    bestand al in de job JavaScript van controle.yml draait."""

    def test_oud_antwoord_overschrijft_niet(self):
        ks, d = dataset(12)
        out = self.run_js([{"data": d, "expr":
            "const nieuw = S.data, oud = { transactions: [] };"
            "const n = { render: 0, period: 0 }, r0 = render, p0 = buildPeriodSelect;"
            "render = () => { n.render++; r0(); }; buildPeriodSelect = () => { n.period++; p0(); };"
            "S.reloadSeq = 2; S.ruleTest = { oud: true }; const t0 = S.ruleTestSeq || 0;"
            "const r1 = applyData(1, oud);"
            "const a = [r1, S.data === nieuw, !!S.ruleTest, (S.ruleTestSeq || 0) === t0, n.render, n.period];"
            "S.data = null;"
            "const r2 = applyData(2, nieuw);"
            "a.concat([r2, S.data === nieuw, S.ruleTest, S.ruleTestSeq === t0 + 1, n.render, n.period])"}])[0]
        # het oude antwoord tekent niets; het nieuwe precies één keer
        self.assertEqual(out, [False, True, True, True, 0, 0, True, True, None, True, 1, 1])

    def test_ander_token_wist_bewerkingen(self):
        # #17: na een terugzetting wijzen open bewerkingen naar rijen van de vorige database
        ks, d = dataset(12)
        out = self.run_js([{"data": d, "expr":
            "render = () => {}; buildPeriodSelect = () => {};"
            "const set = () => { S.ruleForm = { id: 3 }; S.ruleFormShown = S.ruleForm; S.sel = new Set(['t1']);"
            " S.bulkLabel = 2; S.editAsset = 4; S.editPart = 5; S.partDetail = 6; S.mMatchDraft = 'HYPO'; };"
            "const kept = () => [S.ruleForm, S.ruleFormShown, S.sel.size, S.bulkLabel, S.editAsset, S.editPart, S.partDetail, S.mMatchDraft ?? null];"
            # een open project, anders wist applyData de selectie al (#174)
            "S.data.labels = [{ id: 2, name: 'Verbouwing' }];"
            "S.data.generation = 'oud'; set(); S.reloadSeq = 1;"
            "applyData(1, Object.assign({}, S.data)); const same = kept();"
            "applyData(1, Object.assign({}, S.data, { generation: 'nieuw' }));"
            "[same, kept()]"}])[0]
        self.assertEqual(out, [[{"id": 3}, {"id": 3}, 1, 2, 4, 5, 6, "HYPO"], [None, None, 0, None, None, None, None, None]])

    def test_volgnummer_voor_het_wachten(self):
        # fetch antwoordt in de driver nooit; het volgnummer staat er toch al
        out = self.run_js([{"data": {}, "expr":
            "const n = () => __fetches.filter((f) => f.path === '/api/data').length, n0 = n();"
            "S.reloadSeq = 5; reload(); reload();"
            "[S.reloadSeq, n() - n0]"}])[0]
        self.assertEqual(out, [7, 2])


MONTHS = ["jan", "feb", "mrt", "apr", "mei", "jun", "jul", "aug", "sep", "okt", "nov", "dec"]
MONTH_LABEL = re.compile(r"^[a-z]{3} '\d\d$")


class Vermogensgrafiek(JSTestCase):
    """#72: in "Netto vermogen per maand" (lineChart) viel het maandlabel
    onder het laatste punt over de rechterrand. Rechts is nu ruimte voor een
    gecentreerd label; welke maanden een label krijgen, blijft gelijk. Staat
    hier omdat dit bestand al in de job JavaScript van controle.yml draait."""

    LENGTHS = (2, 10, 13, 14, 19, 40, 83, 92)

    @staticmethod
    def make_series(n):
        """n verzonnen maanden vanaf januari 2019 met oplopende bedragen."""
        ks = ["%04d-%02d" % (2019 + i // 12, i % 12 + 1) for i in range(n)]
        return ks, [{"k": k, "net": 100000 + 5000 * i, "assetsSum": 150000 + 5000 * i, "debt": 50000}
                    for i, k in enumerate(ks)]

    def labels(self, svg):
        """De maandlabels op de horizontale as: (x, text-anchor, tekst). Alleen
        <text>-elementen met een maand als tekst, dus niet de bedragen op de
        verticale as en niet de <title>-elementen voor de tooltip."""
        out = []
        for attrs, txt in re.findall(r"<text([^>]*)>([^<]*)</text>", svg):
            if MONTH_LABEL.match(txt):
                a = dict(re.findall(r'([\w-]+)="([^"]*)"', attrs))
                out.append((float(a["x"]), a.get("text-anchor"), txt))
        return out

    def test_labels_binnen_de_rand(self):
        cases = [{"data": {}, "expr": "lineChart(__case.series)", "series": self.make_series(n)[1]} for n in self.LENGTHS]
        for n, svg in zip(self.LENGTHS, self.run_js(cases)):
            with self.subTest(n=n):
                W = float(re.search(r'viewBox="0 0 ([\d.]+) ', svg).group(1))
                ks = self.make_series(n)[0]
                every = -(-n // 10)
                # dezelfde selectie als voor #72: vanaf de eerste maand, elke 'every'
                want = ["%s '%s" % (MONTHS[int(k[5:]) - 1], k[2:4]) for i, k in enumerate(ks) if i % every == 0]
                got = self.labels(svg)
                self.assertEqual([t for _, _, t in got], want)
                for x, anchor, txt in got:
                    self.assertEqual(anchor, "middle", txt)
                    # een half label (ongeveer 20) plus marge tot beide randen
                    self.assertGreaterEqual(x, 24, txt)
                    self.assertLessEqual(x, W - 24, txt)


class BackupUITests(JSTestCase):
    """#17, deel 1: het paneel Back-up (backupPanelHtml), de bestandsnaam van
    de download (backupFileName), de fout van api() (apiError) en de zin in
    het paneel Opslag. Zuivere functies; het downloaden zelf (fetch) is met
    de hand in de browser gecontroleerd."""

    STORAGE = {"db_path": "/data/finapp.db", "code_hash": "a" * 64, "version": "1.2.0", "build": {},
               "network": {"lan": True, "login": True}}

    def js(self, *exprs):
        return self.run_js([{"data": self.STORAGE, "expr": e} for e in exprs])

    def test_paneel(self):
        html, busy, err = self.js("backupPanelHtml({})", "backupPanelHtml({ busy: true })",
                                  "backupPanelHtml({ error: 'Mislukt <script>x</script> & meer' })")
        self.assertIn("<h2>Back-up</h2>", html)
        self.assertIn("Het bestand bevat al je financiële gegevens", html)
        self.assertIn('data-backup="download">Back-up downloaden</button>', html)
        self.assertNotIn("disabled", html)
        self.assertNotIn('role="alert"', html)
        self.assertIn('data-backup="download" disabled>Back-up maken…</button>', busy)
        self.assertIn("Mislukt &lt;script&gt;x&lt;/script&gt; &amp; meer", err)
        self.assertNotIn("<script>", err)
        self.assertIn('role="alert"', err)

    def test_bestandsnaam(self):
        now = "new Date(2026, 11, 24, 9, 5)"
        got = self.js('backupFileName(\'attachment; filename="finapp-backup-2026-12-24-1405.db"\', %s)' % now,
                      "backupFileName(null, %s)" % now,
                      "backupFileName('attachment', %s)" % now,
                      'backupFileName(\'attachment; filename="../x.db"\', %s)' % now,
                      'backupFileName(\'attachment; filename="a\\\\b.db"\', %s)' % now)
        self.assertEqual(got, ["finapp-backup-2026-12-24-1405.db"] + ["finapp-backup-2026-12-24-0905.db"] * 4)

    def test_api_fout(self):
        got = self.js("(() => { const e = apiError(409, { error: 'Bezig', reason: 'restore_busy' });"
                      " return [e.message, e.status, e.data.reason]; })()",
                      "(() => { const e = apiError(500, null); return [e.message, e.status, e.data]; })()")
        self.assertEqual(got, [["Bezig", 409, "restore_busy"], ["Er ging iets mis", 500, {}]])

    def test_paneel_onder_opslag(self):
        html = self.js("settingsStorage()")[0]
        self.assertIn("Maak af en toe een back-up, hieronder.", html)
        self.assertNotIn("Maak hier af en toe een back-up van.", html)
        self.assertLess(html.index("<h2>Opslag</h2>"), html.index("<h2>Back-up</h2>"))


    # een antwoord van /api/restore/check; verzonnen gegevens
    SUMMARY = {"token": "t0", "filename": "finapp-<b>.db", "size": 9000000, "latest": 2,
               "file": {"transactions": 4812, "from": "2017-01-03", "to": "2026-11-28", "imports": 118,
                        "last_import": "2026-11-29T10:00:00", "own_rules": 12, "version": 1},
               "live": {"transactions": 5032, "from": "2017-01-03", "to": "2026-12-23", "imports": 121,
                        "last_import": "2026-12-23T08:00:00", "own_rules": 14, "version": 2}}

    def test_samenvatting(self):
        empty = dict(self.SUMMARY, file={"transactions": 0, "from": None, "to": None, "imports": 0,
                                         "last_import": None, "own_rules": 0, "version": 2})
        rare = dict(self.SUMMARY, file=dict(self.SUMMARY["file"], last_import="<img src=x onerror=alert(1)>"),
                    live=dict(self.SUMMARY["live"], last_import="2026-12-<b>"))
        html, leeg, verouderd, bezig, raar = self.js(
            "restoreSummaryHtml(Object.assign(%s, { until: new Date(2026, 11, 24, 14, 32, 59).getTime() }))"
            % json.dumps(self.SUMMARY), "restoreSummaryHtml(%s)" % json.dumps(empty),
            "restoreSummaryHtml(%s)" % json.dumps(dict(self.SUMMARY, changed=True)),
            "restoreSummaryHtml(%s, true)" % json.dumps(self.SUMMARY), "restoreSummaryHtml(%s)" % json.dumps(rare))
        for part in ("<h3>Dit bestand terugzetten?</h3>", "<td>finapp-&lt;b&gt;.db (9,0 MB)</td>",
                     "<td>4.812</td><td>5.032</td>", "<td>3 januari 2017 – 28 november 2026</td>",
                     "<td>118, laatste op 29 november 2026</td><td>121, laatste op 23 december 2026</td>",
                     "<td>12</td><td>14</td>", "<td>1, wordt bij terugzetten omgezet naar versie 2</td><td>2</td>",
                     "Alle gegevens die nu in FinApp staan, worden vervangen.", "Deze controle is geldig tot 14:32.",
                     'class="danger" data-backup="restore">Terugzetten</button>',
                     'data-backup="cancel">Annuleren</button>'):
            self.assertIn(part, html)
        self.assertNotIn("intussen veranderd", html)
        self.assertIn("<td>0</td><td>5.032</td>", leeg)
        self.assertIn("<td>–</td>", leeg)
        self.assertIn("<td>0</td><td>121, laatste", leeg)
        self.assertIn("<td>2</td><td>2</td>", leeg)
        self.assertIn("De gegevens in FinApp zijn intussen veranderd.", verouderd)
        self.assertIn('data-backup="restore" disabled>Terugzetten…</button>', bezig)
        self.assertIn('data-backup="cancel" disabled>Annuleren</button>', bezig)
        self.assertIn("<td>118, laatste op onbekend</td><td>121, laatste op onbekend</td>", raar)
        self.assertNotIn("<img", raar)
        self.assertNotIn("<b>", raar)

    def test_terugzetten_in_het_paneel(self):
        done = {"ok": True, "filename": "a<b>.db", "backup_path": "/data/<i>finapp.backup-v2-x-voor-terugzetten.db",
                "backup_size": 12300000, "migrated_from": None, "latest": 2}
        begin, bezig, fout, gelukt, omgezet, niet_ververst, vak = self.js(
            "backupPanelHtml({})", "backupPanelHtml({ restore: { busy: 'check' } })",
            "backupPanelHtml({ restore: { error: 'Kapot <i>bestand</i>' } })",
            "backupPanelHtml({ restore: { done: %s } })" % json.dumps(done),
            "backupPanelHtml({ restore: { done: %s } })" % json.dumps(dict(done, migrated_from=1)),
            "backupPanelHtml({ restore: { done: %s, reloadFailed: true } })" % json.dumps(done),
            "backupPanelHtml({ restore: { summary: %s } })" % json.dumps(self.SUMMARY))
        self.assertIn("<h3>Back-up terugzetten</h3>", begin)
        self.assertIn('<input type="file" id="restore-file" accept=".db,.sqlite,.sqlite3" hidden>', begin)
        self.assertIn('data-backup="choose">Bestand kiezen…</button>', begin)
        self.assertIn('data-backup="choose" disabled>Bestand controleren…</button>', bezig)
        self.assertIn('role="alert">Kapot &lt;i&gt;bestand&lt;/i&gt;</div>', fout)
        self.assertIn("<strong>Back-up teruggezet.</strong>", gelukt)
        self.assertIn("FinApp toont nu de gegevens uit a&lt;b&gt;.db.", gelukt)
        self.assertIn('<span class="mono">/data/&lt;i&gt;finapp.backup-v2-x-voor-terugzetten.db</span> (12,3 MB)', gelukt)
        self.assertNotIn("<i>", gelukt)
        self.assertIn("ververs dat dan", gelukt)
        self.assertNotIn("omgezet naar databaseversie", gelukt)
        self.assertIn("De back-up is omgezet naar databaseversie 2.", omgezet)
        self.assertIn("Ververs de pagina om de teruggezette gegevens te zien (a&lt;b&gt;.db).", niet_ververst)
        self.assertNotIn("FinApp toont nu", niet_ververst)
        self.assertIn("/data/&lt;i&gt;finapp.backup-v2-x-voor-terugzetten.db", niet_ververst)
        # kop en uitleg blijven boven het vak, zoals op het canvas
        self.assertLess(vak.index("<h3>Back-up terugzetten</h3>"), vak.index("Vervangt alle gegevens"))
        self.assertLess(vak.index("Vervangt alle gegevens"), vak.index("Dit bestand terugzetten?"))
        self.assertNotIn("Bestand kiezen", vak)

    def test_import_stopt_bij_een_ander_token(self):
        """#17: wisselt het token na het eerste bestand, of komt restored_meanwhile terug, dan stopt de import."""
        setup = ("__fetches.length = 0; for (const k in __replies) delete __replies[k];"
                 "reload = async () => true; S.data.generation = 'oud';"
                 "const files = ['een.xml', 'twee.xml', 'drie.xml'].map((n) => { const b = new Blob(['x']); b.name = n; return b; });"
                 "const done = { status: 200, body: { added: 1, duplicates: 0, source: 'bank', from: '2026-01-01', to: '2026-01-31' } };"
                 "const result = () => [__fetches.map((f) => [f.path, f.headers['X-FinApp-Generation']]),"
                 " (__el('#import-result').match(/niet ingelezen/g) || []).length];")
        wissel, geweigerd = self.js(
            "(async () => {" + setup + "__replies['/api/import'] = [Promise.resolve().then(() => {"
            " S.data.generation = 'nieuw'; return done; })];"
            "await importFiles(files); return result(); })()",
            "(async () => {" + setup + "__replies['/api/import'] = [done, { status: 409, body: { error: 'Ververs',"
            " reason: 'restored_meanwhile' } }];"
            "await importFiles(files); return result(); })()")
        self.assertEqual(wissel, [[["/api/import", "oud"]], 2])
        self.assertEqual(geweigerd, [[["/api/import", "oud"], ["/api/import", "oud"]], 1])

    def test_verloop(self):
        """Kiezen, controleren, bevestigen of annuleren, met fetch en reload() nagebootst."""
        setup = ("S.tab = 'settings'; S.settingsTab = 'storage'; S.restore = null; __fetches.length = 0;"
                 "for (const k in __replies) delete __replies[k];"
                 "let reloads = 0, reloadOk = true; reload = async () => { reloads++; return reloadOk; };"
                 "const toastText = () => document.querySelector('#toast').textContent;"
                 "const file = new Blob(['x']); file.name = 'mijn back-up.db';"
                 "const sum = %s; const ok = (body) => ({ status: 200, body });"
                 "const sent = () => __fetches.map((f) => [f.path, f.body, f.headers['X-Filename'] || null]);"
                 "const later = () => { let done; const p = new Promise((r) => { done = r; }); p.done = done; return p; };"
                 % json.dumps(self.SUMMARY))
        done = {"ok": True, "filename": "x.db", "backup_path": "/data/k.db", "backup_size": 1, "migrated_from": None}
        cases = {
            "gelukt": "__replies['/api/restore'] = [ok(%s)];"
                      "await __fire('click', { dataset: { backup: 'restore' } });"
                      "return [sent(), reloads, toastText(), S.restore.done.latest, !!S.restore.reloadFailed];"
                      % json.dumps(done),
            "niet ververst": "reloadOk = false; __replies['/api/restore'] = [ok(%s)];"
                             "await __fire('click', { dataset: { backup: 'restore' } });"
                             "return [reloads, S.restore.reloadFailed];" % json.dumps(done),
            "verouderd": "const timers = []; setTimeout = (fn, ms) => { timers.push([fn, ms]); return 0; };"
                         "__replies['/api/restore'] = [{ status: 409, body: Object.assign({}, sum, { token: 't1',"
                         " error: 'Veranderd', reason: 'restore_changed', live: Object.assign({}, sum.live,"
                         " { transactions: 5033 }) }) }];"
                         "await __fire('click', { dataset: { backup: 'restore' } });"
                         "const n = __fetches.length, held = __el('#tab-settings').includes('data-backup=\"restore\" disabled');"
                         "await __fire('click', { dataset: { backup: 'restore' } });"
                         "const second = __fetches.length - n;"
                         "const [fn, ms] = timers.find((t) => t[1] === 1000); fn();"
                         "return [S.restore.summary.changed, S.restore.summary.token, S.restore.summary.live.transactions,"
                         " reloads, __el('#tab-settings').includes('intussen veranderd'), held, second,"
                         " !!S.restore.hold, __el('#tab-settings').includes('data-backup=\"restore\">Terugzetten')];",
            "vervangen, controle mislukt": "__replies['/api/restore'] = [{ status: 500, body: { error: 'Teruggezet <b>maar</b>',"
                                           " reason: 'restore_replaced_check_failed' } }];"
                                           "await __fire('click', { dataset: { backup: 'restore' } });"
                                           "return [S.restore, reloads];",
            "onzeker, verversen mislukt": "reloadOk = false; __replies['/api/restore'] = [{ status: 500, body: {"
                                          " error: 'Mogelijk gelukt.', reason: 'restore_uncertain' } }];"
                                          "await __fire('click', { dataset: { backup: 'restore' } });"
                                          "return [S.restore, reloads];",
            "netwerkfout": "__replies['/api/restore'] = [Promise.reject(new TypeError('Failed to fetch'))];"
                           "await __fire('click', { dataset: { backup: 'restore' } });"
                           "return [S.restore, reloads];",
            "kapotte JSON": "__replies['/api/restore'] = [{ status: 200, get body() { throw new SyntaxError('x'); } }];"
                            "await __fire('click', { dataset: { backup: 'restore' } });"
                            "return [S.restore, reloads];",
            "onvolledig, verversen mislukt": "reloadOk = false; __replies['/api/restore'] = [ok({ ok: true, filename: 'x.db' })];"
                                             "await __fire('click', { dataset: { backup: 'restore' } });"
                                             "return [S.restore, reloads];",
            "tweede klik": "const p = later(); __replies['/api/restore'] = [p, ok(%s)];"
                           "const first = __fire('click', { dataset: { backup: 'restore' } });"
                           "await __fire('click', { dataset: { backup: 'restore' } });"
                           "const n = __fetches.length; p.done(ok(%s)); await first;"
                           "return [n, __fetches.length, !!S.restore.done];" % (json.dumps(done), json.dumps(done)),
            "ander tabblad": "const p = later(); __replies['/api/restore'] = [p];"
                             "const first = __fire('click', { dataset: { backup: 'restore' } });"
                             "const guard = { prevented: false, preventDefault() { this.prevented = true; } };"
                             "restoreUnloadGuard(guard);"
                             "await __fire('click', { dataset: { settab: 'accounts' } });"
                             "p.done({ status: 500, body: { error: 'Mogelijk gelukt.', reason: 'restore_uncertain' } });"
                             "await first;"
                             "await __fire('click', { dataset: { settab: 'storage' } });"
                             "const after = { prevented: false, preventDefault() { this.prevented = true; } };"
                             "restoreUnloadGuard(after);"
                             "return [guard.prevented, S.restore, __el('#tab-settings').includes('Mogelijk gelukt.'),"
                             " after.prevented];",
            # een ander tabblad terwijl de reload loopt (stap A, punt 6): de melding blijft
            "tabblad tijdens de reload": "let release; reload = () => { reloads++; return new Promise((r) => { release = r; }); };"
                                         "__replies['/api/restore'] = [ok(%s)];"
                                         "const first = __fire('click', { dataset: { backup: 'restore' } });"
                                         "for (let i = 0; i < 200 && !release; i++) await Promise.resolve();"
                                         "await __fire('click', { dataset: { settab: 'accounts' } });"
                                         "const during = !!(S.restore && S.restore.done);"
                                         "release(reloadOk); await first;"
                                         "await __fire('click', { dataset: { settab: 'storage' } });"
                                         "const html = __el('#tab-settings'), kept = [during, S.restore && S.restore.done.backup_path,"
                                         " !!(S.restore && S.restore.reloadFailed), html.includes('Ververs de pagina om de teruggezette'),"
                                         " html.includes('/data/k.db')];"
                                         "await __fire('click', { dataset: { settab: 'accounts' } });"
                                         "return kept.concat([S.restore === null]);" % json.dumps(done),
            "niets veranderd": "__replies['/api/restore'] = [{ status: 500, body: { error: 'Mislukt', code: 'ABC234' } }];"
                               "await __fire('click', { dataset: { backup: 'restore' } });"
                               "return [S.restore, reloads];",
            "annuleren": "await __fire('click', { dataset: { backup: 'cancel' } });"
                         "return [sent(), S.restore];",
        }
        exprs = ["(async () => {" + setup +
                 "__replies['/api/restore/check'] = [ok(sum)];"
                 "await __fire('change', { id: 'restore-file', files: [file] });"
                 "return [sent(), S.restore.summary.token, __el('#tab-settings').includes('Dit bestand terugzetten?')];})()"]
        # een leeg of ongeldig antwoord: de uitkomst is onbekend
        for name, extra in (("lege bestandsnaam", {"filename": ""}), ("leeg pad", {"backup_path": ""}),
                            ("grootte 0", {"backup_size": 0}), ("grootte negatief", {"backup_size": -1})):
            cases[name] = ("__replies['/api/restore'] = [ok(%s)];"
                           "await __fire('click', { dataset: { backup: 'restore' } });"
                           "return [S.restore, reloads];" % json.dumps(dict(done, **extra)))
        exprs += ["(async () => {" + setup + "S.restore = { summary: sum };" + c + "})()" for c in cases.values()]
        failed = ("(async () => {" + setup + "S.restore = { summary: sum }; reloadOk = false;"
                  + cases["tabblad tijdens de reload"] + "})()")
        out = dict(zip(["kiezen"] + list(cases) + ["tabblad, reload mislukt"], self.js(*(exprs + [failed]))))
        self.assertEqual(out["kiezen"], [[["/api/restore/check", "(bestand)", "mijn%20back-up.db"]], "t0", True])
        self.assertEqual(out["gelukt"], [[["/api/restore", {"action": "confirm", "token": "t0"}, None]], 1,
                                         "Back-up teruggezet", 2, False])
        self.assertEqual(out["niet ververst"], [1, True])
        self.assertEqual(out["verouderd"], [True, "t1", 5033, 0, True, True, 0, False, True])
        self.assertEqual(out["vervangen, controle mislukt"], [{"error": "Teruggezet <b>maar</b>"}, 1])
        self.assertEqual(out["onzeker, verversen mislukt"],
                         [{"error": "Mogelijk gelukt. Ververs de pagina om te zien welke gegevens er nu staan."}, 1])
        self.assertEqual(out["niets veranderd"], [{"error": "Mislukt"}, 0])
        unknown = self.js("RESTORE_UNKNOWN")[0]
        self.assertIn("Controleer wat er nu in FinApp staat voordat je opnieuw terugzet.", unknown)
        self.assertEqual(out["netwerkfout"], [{"error": unknown}, 1])
        self.assertEqual(out["kapotte JSON"], [{"error": unknown}, 1])
        self.assertEqual(out["onvolledig, verversen mislukt"],
                         [{"error": unknown + " Ververs de pagina om te zien welke gegevens er nu staan."}, 1])
        self.assertEqual(out["tweede klik"], [1, 1, True])
        # een onzekere uitkomst blijft staan, ook na een ander tabblad; tijdens het bevestigen waarschuwt sluiten
        self.assertEqual(out["ander tabblad"], [True, {"error": "Mogelijk gelukt."}, True, False])
        # tijdens de reload blijft de melding staan; is die gelukt, dan wist het volgende tabblad
        # (terug naar Opslag) haar; is die mislukt, dan blijven waarschuwing en pad staan
        self.assertEqual(out["tabblad tijdens de reload"], [True, None, False, False, False, True])
        self.assertEqual(out["tabblad, reload mislukt"], [True, "/data/k.db", True, True, True, False])
        for name in ("lege bestandsnaam", "leeg pad", "grootte 0", "grootte negatief"):
            self.assertEqual(out[name], [{"error": unknown}, 1], name)
        self.assertEqual(out["annuleren"], [[["/api/restore", {"action": "cancel", "token": "t0"}, None]], {}])

if __name__ == "__main__":
    unittest.main()
