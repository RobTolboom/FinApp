"""Tests voor het tabblad Jaaroverzicht (#100): welke maanden meetellen
(yearMonths), de bedragen (yearSums), de grafiek Maandritme met tot vier
jaren (yearBars, #164), vermogen en hypotheek (networthAt met valueOn,
geleidelijk tussen waarderingen, #171; networthYear, mortgageYear), vaste
lasten per jaarultimo (fixedYear), vakanties (vacationsYear), meldingen
(yearWarnings), doorklikken naar Transacties (showTx) en de render met de jaarkeuze in de kop. Ook de
projecttotalen (labelAmount, labelStats, renderProjects; #81), omdat het
Jaaroverzicht projecten op dezelfde manier telt als het tabblad Projecten,
en het afronden en weer openen van een project (#174).
En op het tabblad Vermogen: de melding bij het hypotheekpatroon (#104), de
uitleg en namen bij de posten (#137), bevestigen en melden bij verwijderen
(#138; ook voor een vakantie onder Instellingen) en het vinkje Maandtermijn
splitsen (#139).

De rekenregels staan in docs/plans/2026-12-24-jaaroverzicht-en-trends.md.
De functies staan in app/static/app.js; de test draait ze met node via de
gedeelde opzet in jsdriver.py. Alle gegevens zijn verzonnen.

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import json
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "app"))

import rules  # noqa: E402
from jsdriver import JSTestCase  # noqa: E402

KIND = {c["name"]: c["kind"] for c in rules.catalog()}


def tx(date, amount, category, merchant="Winkel", **kw):
    t = {"uid": "bank:%s:%s:%d" % (date, category, amount), "date": date, "amount": amount,
         "kind": KIND[category], "category": category, "counterparty": merchant,
         "merchant_key": merchant.upper(), "description": "", "source": "bank", "account": "",
         "labels": [], "synthetic": False, "excluded": False, "reason": "regel", "group": None}
    t.update(kw)
    return t


def months(first, last):
    y, m = int(first[:4]), int(first[5:7])
    out = []
    while "%04d-%02d" % (y, m) <= last:
        out.append("%04d-%02d" % (y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def base(first="2024-01", last="2026-11", groceries=-10000, salary=300000):
    """Elke maand boodschappen en salaris, zodat elke maand gegevens heeft."""
    out = []
    for k in months(first, last):
        out.append(tx(k + "-10", groceries, "Boodschappen", "Supermarkt"))
        out.append(tx(k + "-25", salary, "Salaris", "Werkgever"))
    return out


def data(txs, end=None, bank_to=None, amex=None, **extra):
    txs = sorted(txs, key=lambda t: t["date"], reverse=True)
    end = end or txs[0]["date"]
    first = txs[-1]["date"]
    sources = {"bank": {"count": len(txs), "from": first, "to": bank_to or end}}
    accounts = [{"source": "bank", "account": "", "from": first, "to": bank_to or end, "closed": False}]
    if amex:
        sources["amex"] = {"count": 1, "from": amex[0], "to": amex[1]}
        accounts.append({"source": "amex", "account": "", "from": amex[0], "to": amex[1], "closed": False})
    d = {"end_date": end, "transactions": txs, "sources": sources, "accounts": accounts,
         "categories": rules.catalog(), "sections": rules.sections(), "labels": [],
         "settings": {"own_ibans": []}, "networth": {"accounts": [], "assets": []},
         "mortgage": {"parts": [], "monthly_balance": {}, "interest_by_month": {}, "repaid_by_month": {}},
         "recurring": [], "recurring_year_end": {}, "vacations": []}
    d.update(extra)
    return d


def rec(key, amount, period="Maandelijks", per_year=12, active=True, first="2024-01-05", last="2026-11-05",
        merchant=None, name=None):
    return {"key": key, "merchant_key": merchant or key.split("|")[0], "name": name or key.title(),
            "category": "Energie", "period": period, "amount": amount, "monthly": round(amount * per_year / 12),
            "per_year": per_year, "active": active, "first": first, "last": last}


class Maanden(JSTestCase):
    EXPR = "(() => { const r = yearMonths(%r); return [r.months, r.prevMonths, r.common, r.partial]; })()"

    def ym(self, d, Y):
        return self.run_js([{"data": d, "expr": self.EXPR % Y}])[0]

    def test_lopend_jaar(self):
        d = data(base(last="2026-12"), end="2026-12-17")
        cur, prev, common, partial = self.ym(d, "2026")
        self.assertEqual(cur, months("2026-01", "2026-11"))
        self.assertEqual(prev, months("2025-01", "2025-12"))
        self.assertEqual(common, ["%02d" % m for m in range(1, 12)])
        self.assertEqual(partial, ["2026-12"])

    def test_achterlopende_bron(self):
        # Amex loopt tot 20 november: november en december zijn onvolledig
        d = data(base(last="2026-12") + [tx("2026-12-02", -500, "Boodschappen")], end="2026-12-02",
                 amex=("2024-01-03", "2026-11-20"))
        cur, _, common, partial = self.ym(d, "2026")
        self.assertEqual(cur[-1], "2026-10")
        self.assertEqual(partial, ["2026-11", "2026-12"])
        self.assertEqual(common[-1], "10")

    def test_eerste_jaar_halverwege(self):
        d = data(base(first="2024-05"), end="2026-11-30")
        cur, prev, common, _ = self.ym(d, "2024")
        self.assertEqual(cur, months("2024-05", "2024-12"))
        self.assertEqual((prev, common), ([], []))
        # het jaar daarna vergelijkt alleen mei t/m december
        self.assertEqual(self.ym(d, "2025")[2], ["%02d" % m for m in range(5, 13)])

    def test_jaar_zonder_volledige_maand(self):
        d = data(base(last="2027-01"), end="2027-01-20")
        self.assertEqual(self.ym(d, "2027")[0], [])
        out = self.run_js([{"data": d, "expr": "S.year = '2027'; renderYear(); __el('#tab-year')"}])[0]
        self.assertIn("Nog geen volledige maand in 2027", out)
        self.assertNotIn("<table", out)

    def test_standaardjaar(self):
        d = data(base(), end="2026-11-30")
        out = self.run_js([{"data": d, "expr": "S.year = undefined; renderYear(); [yearChoices(), S.year]"},
                           {"data": d, "expr": "S.year = '1999'; renderYear(); S.year"}])
        self.assertEqual(out[0], [["2026", "2025", "2024"], "2026"])
        self.assertEqual(out[1], "2026")


SUMS = ("(() => { const ym = yearMonths(%r), r = yearSums(ym); return { exp: r.exp, inc: r.inc,"
        " cat: r.cat, incCat: r.incCat, excl: [r.excl.n, r.excl.total, [...r.excl.cats]], gifts: r.gifts,"
        " decl: r.decl, charity: r.charity, care: r.care, taxIn: r.taxIn, labels: r.labels,"
        " oneoff: r.oneoff.map((t) => t.amount), byMonth: r.expByMonth }; })()")


class Bedragen(JSTestCase):
    def sums(self, d, Y="2026", **kw):
        d.update(kw)
        return self.run_js([{"data": d, "expr": SUMS % Y}])[0]

    def test_vergelijking_alleen_over_dezelfde_maanden(self):
        # 2025 begint pas in juli; 2026 heeft januari t/m november. De
        # vergelijking gaat over juli t/m november, het totaal over heel 2026.
        d = data(base(first="2025-07"), end="2026-11-30")
        r = self.sums(d)
        self.assertEqual(r["exp"], 11 * 10000)
        self.assertEqual(r["cat"]["Boodschappen"], {"cur": 5 * 10000, "prev": 5 * 10000})
        self.assertEqual(r["incCat"]["Salaris"], {"cur": 5 * 300000, "prev": 5 * 300000})

    def test_tekens_en_wat_niet_meetelt(self):
        extra = [
            tx("2026-03-04", 2500, "Boodschappen"),                # terugboeking: minder uitgaven
            tx("2026-03-05", -4000, "Salaris"),                    # teruggeboekt salaris: minder inkomsten
            tx("2026-03-06", -150000, "Aflossing hypotheek", synthetic=True),   # overboeking
            tx("2026-04-01", -90000, "Boodschappen", excluded=True),
            tx("2026-04-02", 50000, "Schenkingen & giften", excluded=True),
            tx("2026-05-01", -12000, "Declaraties werkgever"),
            tx("2026-05-02", -2500, "Goede doelen"),
            tx("2026-05-03", -7000, "Zorgkosten"), tx("2026-05-04", -3000, "Tandarts"),
            tx("2026-05-05", -1000, "Brillen & lenzen"),
            tx("2026-06-01", 40000, "Belastingdienst & toeslagen"),
            tx("2026-06-02", -5000, "Belastingdienst & toeslagen"),   # terugbetaling telt niet als ontvangst
        ]
        r = self.sums(data(base() + extra, end="2026-11-30"))
        self.assertEqual(r["exp"], 11 * 10000 - 2500 + 12000 + 2500 + 7000 + 3000 + 1000)
        self.assertEqual(r["inc"], 11 * 300000 - 4000 + 40000 - 5000)
        self.assertEqual(r["excl"], [1, 90000, ["Boodschappen"]])
        self.assertEqual(r["gifts"], 50000)
        self.assertEqual(r["decl"], {"n": 1, "total": 12000})
        self.assertEqual((r["charity"], r["care"], r["taxIn"]), (2500, 11000, 40000))
        self.assertEqual(r["byMonth"]["2026-03"], 10000 - 2500)
        self.assertNotIn("Aflossing hypotheek", r["cat"])

    def test_eenmalig_zonder_groep(self):
        extra = [tx("2026-02-01", -80000, "Energie", group="ENERGIE|800.00"), tx("2026-02-02", -60000, "Energie")]
        r = self.sums(data(base() + extra, end="2026-11-30"))
        self.assertEqual(r["oneoff"][0], -60000)
        self.assertNotIn(-80000, r["oneoff"])

    def test_terugboeking_niet_in_ranglijsten(self):
        extra = [tx("2026-02-01", 20000, "Energie", "Retour"), tx("2026-02-02", -60000, "Energie", "Duur")]
        d = data(base() + extra, end="2026-11-30")
        html = self.run_js([{"data": d, "expr": "S.year = '2026'; renderYear(); __el('#tab-year')"}])[0]
        r = self.sums(d)
        self.assertTrue(all(a < 0 for a in r["oneoff"]))
        self.assertNotIn("Retour", html)
        self.assertIn("Duur", html)

    def test_maand_met_meer_terug_dan_uitgegeven(self):
        # maart 2026: € 100 boodschappen en € 250 terug, netto −€ 150: de
        # maand krijgt een staaf (onder de nullijn) en de as loopt onder nul
        d = data(base() + [tx("2026-03-20", 25000, "Boodschappen")], end="2026-11-30")
        out = self.run_js([{"data": d, "expr": "(() => { const ym = yearMonths('2026'), r = yearSums(ym);"
                            " return [r.expByMonth['2026-03'], yearBars(ym, r)]; })()"}])[0]
        self.assertEqual(out[0], -15000)
        self.assertEqual(out[1].count('class="bar-exp"'), 11)
        self.assertIn("€\u00a0-150</text>", out[1])   # onderste aslabel

    def test_projecten(self):
        # meerjarig project: alleen 2026 telt; een uitgesloten uitgave telt
        # wel mee, een terugbetaling gaat eraf
        extra = [tx("2025-06-01", -30000, "Boodschappen", labels=[7]),
                 tx("2026-02-01", -20000, "Boodschappen", labels=[7]),
                 tx("2026-02-03", -50000, "Boodschappen", labels=[7], excluded=True),
                 tx("2026-02-05", 5000, "Terugbetalingen (Tikkie e.d.)", labels=[7])]
        r = self.sums(data(base() + extra, end="2026-11-30"))
        self.assertEqual(r["labels"], {"7": {"cost": 70000, "refunds": 5000}})


class Maandritme(JSTestCase):
    """De grafiek Maandritme toont het gekozen jaar naast tot drie eerdere
    jaren met gegevens (#164); de tabellen blijven bij het vorige jaar."""
    BARS = ("(() => { const ym = yearMonths(%r), r = yearSums(ym);"
            " return [ym.barYears.map((b) => [b.y, b.months.length]), r.pastExpByMonth, r.cat, yearBars(ym, r)]; })()")

    def bars(self, d, Y):
        return self.run_js([{"data": d, "expr": self.BARS % Y}])[0]

    def counts(self, svg):
        return [svg.count('class="%s"' % c) for c in ("bar-prev3", "bar-prev2", "bar-prev", "bar-exp")]

    def test_aantal_jaren(self):
        d = data(base(first="2022-01"), end="2026-11-30")
        years, _, _, svg = self.bars(d, "2026")
        self.assertEqual(years, [["2023", 12], ["2024", 12], ["2025", 12]])
        self.assertEqual(self.counts(svg), [12, 12, 12, 11])
        self.assertIn('aria-label="Uitgaven per maand in 2026 naast 2023, 2024 en 2025"', svg)
        self.assertIn("<title>januari: 2023 € 100,00, 2024 € 100,00, 2025 € 100,00, 2026 € 100,00</title>",
                      svg.replace("\u00a0", " "))
        # nooit meer dan drie eerdere jaren, ook als er meer zijn
        self.assertEqual([y for y, _ in self.bars(d, "2025")[0]], ["2022", "2023", "2024"])
        self.assertEqual(self.bars(d, "2023")[0], [["2022", 12]])
        years, _, _, svg = self.bars(d, "2022")
        self.assertEqual(years, [])
        self.assertEqual(self.counts(svg), [0, 0, 0, 12])
        self.assertIn('aria-label="Uitgaven per maand in 2022"', svg)

    def test_onvolledig_eerste_jaar(self):
        d = data(base(first="2023-10"), end="2026-11-30")
        years, past, _, svg = self.bars(d, "2026")
        self.assertEqual(years, [["2023", 3], ["2024", 12], ["2025", 12]])
        self.assertEqual(self.counts(svg), [3, 12, 12, 11])
        self.assertNotIn("2023-09", past)
        self.assertIn("<title>januari: 2023 geen gegevens, 2024", svg)
        # december 2026 heeft nog geen gegevens: één melding, boven de staven van eerdere jaren
        self.assertEqual(svg.count('class="barnote">nog geen<'), 1)

    def test_bedragen_en_vergelijking(self):
        extra = [tx("2023-03-12", -5000, "Boodschappen"), tx("2024-05-12", -7000, "Boodschappen", excluded=True),
                 tx("2024-05-13", 80000, "Salaris")]
        d = data(base(first="2023-01") + extra, end="2026-11-30")
        _, past, cat, _ = self.bars(d, "2026")
        self.assertEqual(past["2023-03"], 15000)
        self.assertEqual(past["2024-05"], 10000)   # uitgesloten en inkomsten tellen niet
        self.assertEqual(past["2025-03"], 10000)
        # de vergelijking per categorie gaat alleen over 2025 en 2026
        self.assertEqual(cat["Boodschappen"], {"cur": 11 * 10000, "prev": 11 * 10000})

    def test_jaar_zonder_transacties_ertussen(self):
        # 2024 ontbreekt helemaal: het valt weg, ook al ligt het binnen de reeks
        d = data([t for t in base(first="2023-01") if not t["date"].startswith("2024")], end="2026-11-30")
        years, past, _, svg = self.bars(d, "2026")
        self.assertEqual([y for y, _ in years], ["2023", "2025"])
        self.assertNotIn("2024-01", past)
        self.assertEqual(self.counts(svg), [12, 0, 12, 11])
        self.assertNotIn("2024", svg)

    def test_alleen_terugbetalingen(self):
        # 2026 heeft geen uitgaven, 2025 alleen een netto terugbetaling: de as
        # krijgt een gewone stap en niet tienduizenden lijnen
        txs = [t for t in base(first="2025-01") if t["category"] == "Salaris"]
        txs.append(tx("2025-04-10", 100000, "Boodschappen"))
        _, past, _, svg = self.bars(data(txs, end="2026-11-30"), "2026")
        self.assertEqual(past["2025-04"], -100000)
        self.assertLess(svg.count('class="gridline"'), 12)
        self.assertNotIn("NaN", svg)
        self.assertNotIn("undefined", svg)

    def test_inkomsten_van_oudere_jaren_tellen_niet_mee(self):
        extra = [tx("2023-06-25", 999900, "Salaris"), tx("2024-06-25", 999900, "Salaris")]
        d = data(base(first="2023-01") + extra, end="2026-11-30")
        r = self.run_js([{"data": d, "expr": "yearSums(yearMonths('2026')).incCat"}])[0]
        self.assertEqual(r["Salaris"], {"cur": 11 * 300000, "prev": 11 * 300000})

    def test_render_legenda_en_tabellen(self):
        d = data(base(first="2022-01"), end="2026-11-30")
        html = self.run_js([{"data": d, "expr": "S.year = '2026'; renderYear(); __el('#tab-year')"}])[0]
        self.assertIn("uitgaven per maand, 2026 naast 2023, 2024 en 2025", html)
        legend = re.search(r'<div class="legend" style="margin-top:10px">(.*?)</div>', html).group(1)
        self.assertEqual(re.findall(r'<i class="(sw-[a-z0-9]+)"></i>(\d{4})', legend),
                         [("sw-prev3", "2023"), ("sw-prev2", "2024"), ("sw-prev", "2025"), ("sw-exp", "2026")])
        self.assertIn("Per hoofdgroep ten opzichte van 2025", html)
        cmp_table = re.search(r'<table class="cmp">(.*?)</table>', html, re.S).group(1)
        self.assertIn('<th class="num">2025</th>', cmp_table)
        self.assertNotIn("2024", cmp_table)

    def test_eerste_jaar_zonder_vorig_jaar(self):
        d = data(base(first="2026-01"), end="2026-11-30")
        html = self.run_js([{"data": d, "expr": "S.year = '2026'; renderYear(); __el('#tab-year')"}])[0]
        legend = re.search(r'<div class="legend" style="margin-top:10px">(.*?)</div>', html).group(1)
        self.assertEqual(legend, '<span><i class="sw-exp"></i>2026</span>')
        self.assertIn("uitgaven per maand, 2026</span>", html)


class VermogenEnHypotheek(JSTestCase):
    def nw(self):
        acct = {"account": "NL00DEMO0000000001", "monthly": {k: 100000 + i * 1000 for i, k in
                                                             enumerate(months("2024-01", "2026-11"))}}
        assets = [{"id": 1, "name": "Woning", "side": "bezit",
                   "valuations": [{"date": "2025-01-01", "value": 30000000}, {"date": "2026-06-01", "value": 32000000}]},
                  {"id": 2, "name": "Lening ouders", "side": "schuld",
                   "valuations": [{"date": "2026-03-01", "value": 1000000}]}]
        mort = {"parts": [{"name": "Deel 1"}], "monthly_balance": {"2025-12": 20000000, "2026-11": 19500000},
                "interest_by_month": {"2025-12": 70000, "2026-01": 60000, "2026-12": 55000},
                "repaid_by_month": {"2026-01": 40000, "2026-11": 40000, "2026-12": 40000}}
        return {"accounts": [acct], "assets": assets}, mort

    def test_begin_en_eind(self):
        nw, mort = self.nw()
        d = data(base(), end="2026-11-30", networth=nw, mortgage=mort)
        r = self.run_js([{"data": d, "expr": "networthYear(yearMonths('2026'))"}])[0]
        rows = {x["name"]: [x["begin"], x["end"]] for x in r["rows"]}
        self.assertEqual(rows["Rekeningen"], [100000 + 23000, 100000 + 34000])
        # 31 december 2025 ligt 364 van de 516 dagen tussen de twee waarderingen (#171)
        self.assertEqual(rows["Woning"], [31410853, 32000000])
        self.assertEqual(rows["Lening ouders"], [0, 1000000])     # er nog niet: begint op 0
        self.assertEqual(rows["Hypotheek (restschuld)"], [20000000, 19500000])
        self.assertEqual(r["begin"], 123000 + 31410853 - 20000000)
        self.assertEqual(r["end"], 134000 + 32000000 - 1000000 - 19500000)

    def test_gelijk_aan_vermogen(self):
        # het kerncijfer Netto vermogen op het tabblad Vermogen is gelijk aan
        # networthAt en aan het eind van het Jaaroverzicht, met hypotheek
        nw, mort = self.nw()
        mort["parts"] = [{"id": 1, "name": "Deel 1", "principal": 25000000, "rate": 3.5, "rate_now": 3.5,
                          "rates": [], "corrections": [], "kind": "annuitair", "start": "2023-06-01",
                          "term_months": 360, "end_month": "2053-05", "balance_now": 19500000}]
        d = data(base(), end="2026-11-30", networth=nw, mortgage=mort)
        expected = 134000 + 32000000 - 1000000 - 19500000
        out = self.run_js([{"data": d, "expr":
                            "localToday = () => '2026-11-20'; renderNetworth();"
                            "const m = __el('#tab-networth').match(/Netto vermogen<\\/div><div class=\"v\">([^<]*)</);"
                            "[networthAt('2026-11').net, networthYear(yearMonths('2026')).end, m && m[1], eur(%d, 1)]" % expected}])[0]
        self.assertEqual(out[:2], [expected, expected])
        self.assertEqual(out[2], out[3])

    def gradual(self):
        """#171: een dalende schuld met drie waarderingen (de laatste van
        vandaag), een bezit met een waardering in de toekomst en een post met
        alleen een toekomstige waardering."""
        assets = [{"id": 1, "name": "Studieschuld", "side": "schuld", "valuations": [
                      {"date": "2024-01-31", "value": 2000000}, {"date": "2024-03-31", "value": 1940010},
                      {"date": "2026-11-20", "value": 1000000}]},
                  {"id": 2, "name": "Beleggingen", "side": "bezit", "valuations": [
                      {"date": "2026-06-30", "value": 500000}, {"date": "2027-06-30", "value": 900000}]},
                  {"id": 3, "name": "Auto", "side": "bezit", "valuations": [{"date": "2027-01-01", "value": 100}]}]
        return data(base(), end="2026-11-30", networth={"accounts": [], "assets": assets})

    def test_geleidelijk_tussen_waarderingen(self):
        pv = lambda k: "networthAt('%s', '2026-11-20').posts.map((p) => p.value)" % k
        out = self.run_js([{"data": self.gradual(), "expr": "[%s]" % ", ".join(pv(k) for k in (
            "2023-12", "2024-01", "2024-02", "2024-12", "2025-11", "2026-06", "2026-11"))},
            {"data": self.gradual(), "expr": "const r = networthAt('2026-11', '2026-11-20'); [r.assetsSum, r.debt, r.net]"}])
        self.assertEqual(out[0], [
            [None, None, None],            # vóór de eerste waardering: nog geen waarde
            [2000000, None, None],         # precies op een waardering
            [1971005, None, None],         # 29 van de 60 dagen (schrikkeljaar), afgerond
            [1671854, None, None],         # 275 van de 964 dagen
            [1346166, None, None],
            [1139441, 500000, None],       # een toekomstige waardering telt nog niet mee
            [1000000, 500000, None]])      # waardering van vandaag; daarna blijft die gelden
        self.assertEqual(out[1], [500000, 1000000, -500000])

    def test_geleidelijk_op_het_scherm(self):
        # Vermogen: de lijst toont de laatst ingevoerde waarde (geen
        # toekomstige), het kerncijfer is gelijk aan die lijst en het verschil
        # met een jaar geleden volgt de grafiek. Een post met alleen een
        # waardering later deze maand geeft nog geen meetpunt. Daarbij
        # de nieuwe uitleg en geen banknaam, ook niet op Importeren; het
        # Jaaroverzicht zegt dat de waarde tussen twee waarderingen geschat is.
        d = self.gradual()
        d["imports"] = []
        later = data(base(), end="2026-11-30", networth={"accounts": [], "assets": [
            {"id": 1, "name": "Auto", "side": "bezit", "valuations": [{"date": "2026-11-25", "value": 100}]}]})
        stub = "for (const s of ['#drop', '#file']) document.querySelector(s).addEventListener = () => {};"
        out = self.run_js([
            {"data": d, "expr": "localToday = () => '2026-11-20'; S.editAsset = null; S.partDetail = null;"
                                " renderNetworth(); const h = __el('#tab-networth');"
                                " [h, eur(-500000, 1), eur(1000000, 1), eur(1346166 - 500000, 1), eur(900000, 1)]"},
            {"data": later, "expr": "localToday = () => '2026-11-20'; renderNetworth(); __el('#tab-networth')"},
            {"data": d, "expr": stub + " renderImport(); __el('#tab-import')"},
            {"data": d, "expr": "localToday = () => '2026-11-20'; S.year = '2025'; renderYear(); __el('#tab-year')"}])
        h, net, debt, diff, future = out[0]
        self.assertIn('<div class="v">%s</div>' % net, h)
        self.assertIn("−%s" % debt, h)                                  # Studieschuld in de lijst
        self.assertIn("+%s t.o.v. een jaar geleden" % diff, h)
        self.assertNotIn(future, h)
        self.assertIn('<div class="v">–</div>', out[1])
        self.assertNotIn("<svg", out[1])
        self.assertIn("Tussen twee waarderingen van een post loopt de waarde geleidelijk (naar rato van de dagen)"
                      " van de ene naar de andere; na de laatste waardering geldt die waarde.", h)
        self.assertIn("CAMT.053-bestand van je bank nog een keer", h)
        self.assertIn("<strong>Je bank:</strong> transacties downloaden", out[2])
        self.assertIn("Tussen twee waarderingen is de waarde van een post geschat.", out[3])
        for html in (h, out[2], out[3]):
            self.assertNotIn("Lanschot", html)
            self.assertNotIn("laatst ingevoerde waarde", html)

    def test_ontbrekend_begin(self):
        nw, _ = self.nw()
        del nw["accounts"][0]["monthly"]["2025-12"]
        d = data(base(), end="2026-11-30", networth=nw)
        r = self.run_js([{"data": d, "expr": "networthYear(yearMonths('2026'))"}])[0]
        self.assertIsNone(r["begin"])
        self.assertIsNotNone(r["end"])

    def test_geen_bekende_waarde(self):
        # alleen een woningwaardering uit 2026: 2025 heeft geen vermogen, geen € 0
        nw = {"accounts": [], "assets": [{"id": 1, "name": "Woning", "side": "bezit",
                                          "valuations": [{"date": "2026-06-01", "value": 32000000}]}]}
        d = data(base(), end="2026-11-30", networth=nw)
        out = self.run_js([{"data": d, "expr": "networthYear(yearMonths('2025'))"},
                           {"data": d, "expr": "networthYear(yearMonths('2026')).rows.length"}])
        self.assertEqual(out, [None, 1])

    def test_rekening_zonder_bekend_saldo(self):
        # het eerste saldo is van juni 2026: in 2025 geen rij Rekeningen
        acct = {"account": "NL00DEMO0000000001", "monthly": {k: 50000 for k in months("2026-06", "2026-11")}}
        d = data(base(), end="2026-11-30", networth={"accounts": [acct], "assets": []})
        self.assertIsNone(self.run_js([{"data": d, "expr": "networthYear(yearMonths('2025'))"}])[0])
        # een bekend saldo van € 0 blijft staan
        acct["monthly"] = {"2025-12": 0, "2026-11": 0}
        r = self.run_js([{"data": d, "expr": "networthYear(yearMonths('2026'))"}])[0]
        self.assertEqual([(x["name"], x["begin"], x["end"]) for x in r["rows"]], [("Rekeningen", 0, 0)])

    def test_geen_vermogen(self):
        r = self.run_js([{"data": data(base(), end="2026-11-30"), "expr": "networthYear(yearMonths('2026'))"}])[0]
        self.assertIsNone(r)

    def test_rente_heel_jaar_aflossing_tot_eindmaand(self):
        _, mort = self.nw()
        d = data(base(), end="2026-11-30", mortgage=mort)
        out = self.run_js([{"data": d, "expr": "mortgageYear(yearMonths('2026'))"},
                           {"data": data(base(), end="2026-11-30"), "expr": "mortgageYear(yearMonths('2026'))"}])
        self.assertEqual(out[0], {"interest": 60000 + 55000, "repaid": 80000, "partial": True})
        self.assertIsNone(out[1])

    def test_negatieve_aflossing(self):
        _, mort = self.nw()
        mort["repaid_by_month"] = {"2026-02": -100000, "2026-03": 30000}
        d = data(base(), end="2026-11-30", mortgage=mort)
        self.assertEqual(self.run_js([{"data": d, "expr": "mortgageYear(yearMonths('2026')).repaid"}])[0], -70000)
        html = self.run_js([{"data": d, "expr": "S.year = '2026'; renderYear(); __el('#tab-year')"}])[0]
        self.assertIn("verhoogde de restschuld", html)


FIXED = ("(() => { const f = fixedYear(yearMonths(%r)); return { total: f.total, before: f.before, peil: f.peil,"
         " added: f.added.map((x) => x.key), back: f.back.map((x) => x.key), stopped: f.stopped.map((x) => x.key),"
         " dearer: f.dearer.map((r) => [r.x.key, r.old, r.perYear]),"
         " cheaper: f.cheaper.map((r) => [r.x.key, r.old, r.perYear]) }; })()")


class VasteLasten(JSTestCase):
    def fixed(self, Y, end_list, prev_list, newest=False, first="2024-01"):
        key = "recurring" if newest else "recurring_year_end"
        cur = end_list if newest else None
        # zonder gegevens over het vorige jaar levert de server dat jaar niet
        ye = {} if prev_list is None else {str(int(Y) - 1): prev_list}
        if not newest:
            ye[Y] = end_list
        extra = {"recurring_year_end": ye}
        if cur is not None:
            extra[key] = cur
        d = data(base(first=first), end="2026-11-30", **extra)
        return self.run_js([{"data": d, "expr": FIXED % Y}])[0]

    def test_nieuw_gestopt_weer_actief_duurder(self):
        prev = [rec("ENERGIE", 10000), rec("STREAM", 1299), rec("KRANT", 2500),
                rec("SPORT", 3000, active=False, last="2024-03-05"),
                rec("VERZEKERING", 60000, "Jaarlijks", 1)]
        now = [rec("ENERGIE", 11000), rec("STREAM", 1299), rec("KRANT", 2500, active=False, last="2025-04-05"),
               rec("SPORT", 3000, last="2025-11-05"), rec("VERZEKERING", 66000, "Jaarlijks", 1),
               rec("WATER", 2000, first="2025-02-05", last="2025-11-05")]
        r = self.fixed("2025", now, prev)
        self.assertEqual(r["added"], ["WATER"])
        self.assertEqual(r["back"], ["SPORT"])
        self.assertEqual(r["stopped"], ["KRANT"])
        self.assertEqual(r["dearer"], [["ENERGIE", 10000, 12000], ["VERZEKERING", 60000, 6000]])
        self.assertEqual(r["cheaper"], [])
        self.assertEqual(r["peil"], "2025-12-31")
        self.assertEqual(r["total"], sum(x["monthly"] for x in now if x["active"]))

    def test_nieuwste_jaar_gebruikt_huidige_stand(self):
        r = self.fixed("2026", [rec("ENERGIE", 11000)], [rec("ENERGIE", 10000)], newest=True)
        self.assertEqual((r["peil"], r["total"]), ("2026-11-30", 11000))
        self.assertEqual(r["dearer"], [["ENERGIE", 10000, 12000]])

    def test_sortering_bij_nieuw_weer_actief_en_gestopt(self):
        # het hoogste maandbedrag bovenaan, bij gelijke bedragen op naam (niet
        # op sleutel); gestopt en weer actief met een lager bedrag zijn niet
        # 'goedkoper geworden'
        prev = [rec("KRANT", 3000), rec("AAA", 2500, name="Zwembad"), rec("VERZEKERING", 60000, "Jaarlijks", 1),
                rec("CLUB", 6000, "Per kwartaal", 4, active=False, last="2024-03-05"),
                rec("BBB", 3000, active=False, last="2024-03-05", name="Zeilclub"),
                rec("SPORT", 3500, active=False, last="2024-03-05")]
        stop = dict(active=False, last="2025-04-05")
        now = [rec("KRANT", 2500, name="Krant", **stop), rec("AAA", 2500, name="Zwembad", **stop),
               rec("VERZEKERING", 60000, "Jaarlijks", 1, **stop),
               rec("CLUB", 6000, "Per kwartaal", 4, last="2025-11-05"),
               rec("BBB", 3000, last="2025-11-05", name="Zeilclub"), rec("SPORT", 3000, last="2025-11-05"),
               rec("CCC", 2000, first="2025-02-05", name="Water"), rec("DDD", 2000, first="2025-02-05", name="Tuin"),
               rec("EEE", 4000, first="2025-02-05")]
        r = self.fixed("2025", now, prev)
        self.assertEqual(r["stopped"], ["VERZEKERING", "KRANT", "AAA"])
        self.assertEqual(r["back"], ["SPORT", "BBB", "CLUB"])
        self.assertEqual(r["added"], ["EEE", "DDD", "CCC"])
        self.assertEqual(r["cheaper"], [])

    def test_goedkoper_geworden(self):
        # besparing per jaar positief, de grootste bovenaan, bij gelijke
        # besparing op naam en daarna op sleutel; duurder en gelijk blijven erbuiten
        week = 365.25 / 7
        prev = [rec("BOX", 2500, "Wekelijks", week), rec("ZZZ", 1500, name="Zuivel"), rec("AAA", 1500, name="Zuivel"),
                rec("VERZEKERING", 66000, "Jaarlijks", 1), rec("ENERGIE", 11000), rec("STREAM", 1299),
                rec("BBB", 1000, name="Zorg"), rec("WATER", 2000)]
        now = [rec("BOX", 2400, "Wekelijks", week), rec("ZZZ", 1000, name="Zuivel"), rec("AAA", 1000, name="Zuivel"),
               rec("VERZEKERING", 60000, "Jaarlijks", 1), rec("ENERGIE", 10000), rec("STREAM", 1299),
               rec("BBB", 1100, name="Zorg"), rec("WATER", 2100)]
        r = self.fixed("2025", now, prev)
        # wekelijks: 100 cent × 365,25 / 7 = 5217,86, afgerond 5218
        self.assertEqual(r["cheaper"], [["ENERGIE", 11000, 12000], ["VERZEKERING", 66000, 6000],
                                        ["AAA", 1500, 6000], ["ZZZ", 1500, 6000], ["BOX", 2500, 5218]])
        self.assertEqual(r["dearer"], [["WATER", 2000, 1200], ["BBB", 1000, 1200]])

    def test_andere_frequentie_is_niet_duurder_of_goedkoper(self):
        r = self.fixed("2025", [rec("CLUB", 9000, "Per kwartaal", 4), rec("KRANT", 2000, "Per kwartaal", 4)],
                       [rec("CLUB", 3000), rec("KRANT", 3000)])
        self.assertEqual((r["dearer"], r["cheaper"]), ([], []))

    def test_andere_clusterindeling_is_onzeker(self):
        # dezelfde winkel, ander bedragcluster: niet nieuw en niet gestopt
        prev = [rec("APPLE|2.99", 299, merchant="APPLE"), rec("FILM|17.99", 1799, merchant="FILM")]
        now = [rec("APPLE|9.99", 999, merchant="APPLE", first="2025-03-05", last="2025-11-05"),
               rec("FILM|13.99", 1399, merchant="FILM", first="2025-03-05", last="2025-11-05")]
        r = self.fixed("2025", now, prev)
        self.assertEqual((r["added"], r["stopped"], r["dearer"], r["cheaper"]), ([], [], [], []))

    def test_nieuw_vraagt_betaling_in_het_jaar(self):
        # 'actief' aan het eind van het jaar maar laatste betaling ervoor
        r = self.fixed("2025", [rec("LOTERIJ", 1500, first="2024-12-05", last="2024-12-20")], [])
        self.assertEqual(r["added"], [])

    def test_vorig_jaar_deels_gedekt(self):
        # de gegevens beginnen in juli 2025: wel vergelijken (duurder, gestopt),
        # maar 'nieuw' alleen met een eerste betaling in 2026
        prev = [rec("ENERGIE", 10000, first="2025-07-05", last="2025-12-05"),
                rec("INTERNET", 5000, first="2025-07-05", last="2025-12-05")]
        now = [rec("ENERGIE", 11000, first="2025-07-05"), rec("INTERNET", 4500, first="2025-07-05"),
               rec("VERZEKERING", 30000, "Jaarlijks", 1, first="2025-09-01", last="2026-09-01"),
               rec("WATER", 2000, first="2026-02-05")]
        r = self.fixed("2026", now, prev, newest=True, first="2025-07")
        self.assertEqual(r["before"], 15000)
        self.assertEqual(r["dearer"], [["ENERGIE", 10000, 12000]])
        self.assertEqual(r["cheaper"], [["INTERNET", 5000, 6000]])
        self.assertEqual(r["added"], ["WATER"])

    def test_te_weinig_maanden_in_vorig_jaar(self):
        # alleen oktober t/m december 2025: niet vergelijken
        r = self.fixed("2026", [rec("ENERGIE", 11000), rec("INTERNET", 4500)],
                       [rec("ENERGIE", 10000), rec("INTERNET", 5000)], newest=True, first="2025-10")
        self.assertIsNone(r["before"])
        self.assertEqual((r["added"], r["dearer"], r["cheaper"]), ([], [], []))

    def test_geen_vorig_jaar(self):
        r = self.fixed("2024", [rec("ENERGIE", 10000)], None, first="2024-02")
        self.assertIsNone(r["before"])
        self.assertEqual(r["added"], [])


class VasteLastenWeergave(JSTestCase):
    """De kolom Duurder en Goedkoper geworden in het Jaaroverzicht (#166)."""

    def column(self, *cases):
        # per geval (eind 2025, eind 2024 of None): de HTML van de rechterkolom
        expr = ("S.year = '2025'; renderYear(); (() => { const h = __el('#tab-year');"
                " return h.slice(h.indexOf('<h2>Duurder geworden</h2>'), h.indexOf('<h2>Vakanties</h2>')); })()")
        runs = []
        for now, prev in cases:
            ye = {"2025": now} if prev is None else {"2024": prev, "2025": now}
            runs.append({"data": data(base(), end="2026-11-30", recurring_year_end=ye), "expr": expr})
        # eur() zet een harde spatie tussen € en het bedrag
        return [h.replace("\xa0", " ") for h in self.run_js(runs)]

    def test_goedkoper_onder_duurder(self):
        both, only_cheaper, empty, none = self.column(
            ([rec("WATER", 2100), rec("INTERNET", 4500), rec("ENERGIE", 10000)],
             [rec("WATER", 2000), rec("INTERNET", 5000), rec("ENERGIE", 11000)]),
            ([rec("ENERGIE", 10000)], [rec("ENERGIE", 11000)]),
            ([rec("ENERGIE", 10000)], []),
            ([rec("ENERGIE", 10000)], None))
        uitleg = "Het gebruikelijke bedrag per keer eind 2025 tegenover eind 2024."

        dearer, cheaper = both.split("Goedkoper geworden</h2>")
        self.assertIn('<td class="num up-txt">+€ 12,00</td>', dearer)
        self.assertEqual((dearer.count(uitleg), cheaper.count(uitleg)), (1, 0))
        # de grootste besparing bovenaan, met min en de kleur voor minder uitgeven
        self.assertLess(cheaper.index("Energie"), cheaper.index("Internet"))
        cells = re.findall(r'<td class="num down-txt">([^<]*)</td>', cheaper)
        self.assertEqual(cells, ["−€ 120,00", "−€ 60,00", "−€ 180,00"])
        self.assertIn("<td>Samen</td>", cheaper)
        self.assertNotIn("up-txt", cheaper)

        # alleen goedkoper: de uitleg staat bij de tabel Goedkoper geworden
        dearer, cheaper = only_cheaper.split("Goedkoper geworden</h2>")
        self.assertIn("Geen vaste lasten duurder geworden.", dearer)
        self.assertEqual((dearer.count(uitleg), cheaper.count(uitleg)), (0, 1))

        # een lege stand eind vorig jaar vergelijkt wel: twee lege meldingen
        self.assertIn("Geen vaste lasten duurder geworden.", empty)
        self.assertIn("Geen vaste lasten goedkoper geworden.", empty)
        self.assertNotIn(uitleg, empty)

        # zonder vorig jaar één melding en geen blok Goedkoper geworden
        self.assertEqual(none.count("Nog geen vorig jaar om mee te vergelijken."), 1)
        self.assertNotIn("Goedkoper geworden", none)


VAC = "vacationsYear(yearMonths(%r)).map((x) => [x.v.name, x.before, x.there])"


class Vakanties(JSTestCase):
    def vac(self, Y, extra, vacs, end="2026-11-30"):
        d = data(base(last=end[:7]) + extra, end=end, vacations=vacs)
        return self.run_js([{"data": d, "expr": VAC % Y}])[0]

    VACS = [{"id": 1, "name": "Voorjaar", "start": "2026-04-10", "end": "2026-04-17"},
            {"id": 2, "name": "Zomer", "start": "2026-07-04", "end": "2026-07-18"}]

    def test_twee_opeenvolgende(self):
        extra = [tx("2026-01-15", -30000, "Reizen"),            # bij Voorjaar
                 tx("2026-04-12", -5000, "Uitgaven op vakantie"),
                 tx("2026-05-01", -40000, "Overnachtingen"),    # na Voorjaar: bij Zomer
                 tx("2026-07-04", -20000, "Reizen"),            # op de startdag: niet vooraf
                 tx("2026-07-10", -8000, "Uitgaven op vakantie", reason="handmatig"),
                 tx("2026-08-01", -9000, "Uitgaven op vakantie")]   # na de vakantie: niet ter plaatse
        self.assertEqual(self.vac("2026", extra, self.VACS),
                         [["Voorjaar", 30000, 5000], ["Zomer", 40000, 8000]])

    def test_vooruitbetaling_in_december(self):
        vacs = [{"id": 3, "name": "Ski", "start": "2026-02-07", "end": "2026-02-14"}]
        extra = [tx("2025-12-05", -60000, "Overnachtingen"), tx("2024-12-01", -10000, "Reizen")]  # >365 dagen
        self.assertEqual(self.vac("2026", extra, vacs), [["Ski", 60000, 0]])
        self.assertEqual(self.vac("2025", extra, vacs), [])

    def test_over_de_jaargrens(self):
        # telt bij het startjaar; januari telt mee zodra die maand volledig is
        vacs = [{"id": 4, "name": "Oud en nieuw", "start": "2025-12-28", "end": "2026-01-04"}]
        extra = [tx("2025-12-29", -3000, "Uitgaven op vakantie"), tx("2026-01-02", -4000, "Uitgaven op vakantie")]
        self.assertEqual(self.vac("2025", extra, vacs), [["Oud en nieuw", 0, 7000]])
        self.assertEqual(self.vac("2025", extra, vacs, end="2026-01-20"), [["Oud en nieuw", 0, 3000]])
        self.assertEqual(self.vac("2026", extra, vacs), [])

    def test_overlappend_telt_een_keer(self):
        vacs = [{"id": 5, "name": "A", "start": "2026-07-01", "end": "2026-07-20"},
                {"id": 6, "name": "B", "start": "2026-07-10", "end": "2026-07-15"}]
        extra = [tx("2026-07-12", -1000, "Uitgaven op vakantie")]
        self.assertEqual(self.vac("2026", extra, vacs), [["A", 0, 1000]])


class Meldingen(JSTestCase):
    def test_bron_begint_in_het_jaar(self):
        d = data(base(), end="2026-11-30", amex=("2026-03-02", "2026-11-28"))
        w = self.run_js([{"data": d, "expr": "yearWarnings(yearMonths('2026'))"}])[0]
        self.assertEqual(len(w), 1)
        self.assertIn("Amex-gegevens beginnen pas op", w[0])

    def test_bron_begint_in_vergelijkingsjaar(self):
        d = data(base(), end="2026-11-30", amex=("2025-05-02", "2026-11-28"))
        w = self.run_js([{"data": d, "expr": "yearWarnings(yearMonths('2026'))"}])[0]
        self.assertIn("vergelijking met 2025 is daardoor vertekend", w[0])

    def test_stilgevallen_bron(self):
        # Amex staat sinds augustus stil (meer dan 45 dagen): november telt
        # wel, maar mist de Amex-posten
        d = data(base(), end="2026-11-30", amex=("2024-01-02", "2026-08-14"))
        w = self.run_js([{"data": d, "expr": "yearWarnings(yearMonths('2026'))"}])[0]
        self.assertEqual(w, ["Amex-gegevens lopen tot 14 aug 2026; latere maanden missen die posten."])

    def test_afgesloten_kaart_verbergt_open_kaart_niet(self):
        d = data(base(), end="2026-11-30", amex=("2024-01-02", "2026-11-29"))
        d["accounts"] = [a for a in d["accounts"] if a["source"] != "amex"] + [
            {"source": "amex", "account": "kaart 1", "from": "2024-01-02", "to": "2026-05-15", "closed": False},
            {"source": "amex", "account": "kaart 2", "from": "2024-01-02", "to": "2026-11-29", "closed": True}]
        w = self.run_js([{"data": d, "expr": "yearWarnings(yearMonths('2026'))"}])[0]
        self.assertEqual(w, ["Amex-gegevens lopen tot 15 mei 2026; latere maanden missen die posten."])

    def test_geen_melding_bij_volledige_bronnen(self):
        d = data(base(), end="2026-11-30", amex=("2024-01-02", "2026-11-28"))
        self.assertEqual(self.run_js([{"data": d, "expr": "yearWarnings(yearMonths('2026'))"}])[0], [])


BLOCKS = ["Jaaroverzicht 2026", "Maandritme", "Per hoofdgroep", "Inkomsten per bron", "Vermogen en hypotheek",
          "Vaste lasten", "Duurder geworden", "Vakanties", "Declaraties werkgever", "Niet meegeteld",
          "Voor de aangifte", "Meeste uitgegeven bij", "Grootste eenmalige uitgaven", "Projecten"]


class Render(JSTestCase):
    def test_blokken_in_volgorde_en_lege_blokken(self):
        html = self.run_js([{"data": data(base(), end="2026-11-30"),
                             "expr": "S.year = '2026'; renderYear(); __el('#tab-year')"}])[0]
        pos = [html.find(b) for b in BLOCKS]
        self.assertNotIn(-1, pos, [b for b, p in zip(BLOCKS, pos) if p < 0])
        self.assertEqual(pos, sorted(pos))
        for msg in ("Geen vakanties met uitgaven in 2026", "Geen declaraties in deze maanden",
                    "Niets buiten de cijfers gehouden", "Nog geen rekeningsaldo", "Geen projecten in deze maanden"):
            self.assertIn(msg, html)
        self.assertNotIn("NaN", html)
        self.assertNotIn("undefined", html)

    def test_geen_uitgaven_geen_tabel(self):
        txs = [t for t in base() if t["category"] == "Salaris"]
        html = self.run_js([{"data": data(txs, end="2026-11-30"),
                             "expr": "S.year = '2026'; renderYear(); __el('#tab-year')"}])[0]
        self.assertIn("Geen uitgaven in januari t/m november van beide jaren", html)
        self.assertNotIn('table class="cmp"', html)

    def test_escaping(self):
        vacs = [{"id": 1, "name": "<b>Zon</b>", "start": "2026-07-01", "end": "2026-07-10"}]
        extra = [tx("2026-07-02", -1000, "Uitgaven op vakantie", "<i>Strand</i>", group=None)]
        html = self.run_js([{"data": data(base() + extra, end="2026-11-30", vacations=vacs),
                             "expr": "S.year = '2026'; renderYear(); __el('#tab-year')"}])[0]
        self.assertIn("&lt;b&gt;Zon&lt;/b&gt;", html)
        self.assertIn("&lt;i&gt;Strand&lt;/i&gt;", html)
        self.assertNotIn("<b>Zon", html)

    def test_jaarkeuze_in_de_kop(self):
        d = data(base(), end="2026-11-30")
        expr = ("S.tab = %r; render(); [$('#period-box').hidden, $('#tabctl').hidden, __el('#tabctl').includes('year-pick')]")
        out = self.run_js([{"data": d, "expr": expr % "year"}, {"data": d, "expr": expr % "overview"},
                           {"data": d, "expr": expr % "trends"}])
        # Trends heeft sinds #99 een eigen horizon in de kop (tests/test_trends.py)
        self.assertEqual(out, [[True, False, True], [False, True, False], [True, False, False]])

    def test_lege_dataset(self):
        d = data([tx("2026-01-01", -1, "Boodschappen")])
        d["transactions"] = []
        out = self.run_js([{"data": d, "expr": "S.tab = 'year'; render(); [$('#period-box').hidden, $('#tabctl').hidden]"}])[0]
        self.assertEqual(out, [False, True])

    def test_jaar_kiezen_en_groep_openklappen(self):
        d = data(base(), end="2026-11-30")
        out = self.run_js([{"data": d, "expr":
                            "S.tab = 'year'; S.openYearGroups = new Set(); render();"
                            "__fire('change', { id: 'year-pick', value: '2025' });"
                            "__fire('click', { dataset: { yeargroup: 'Huishouden' } });"
                            "const h = __el('#tab-year');"
                            "[S.year, [...S.openYearGroups], h.includes('Jaaroverzicht 2025'),"
                            " h.includes('data-cat=\"g:Huishouden\" data-period=\"y2025\"')]"}])[0]
        self.assertEqual(out, ["2025", ["Huishouden"], True, True])

    def test_show_tx_zet_periode_en_wist_label(self):
        d = data(base(), end="2026-11-30")
        out = self.run_js([{"data": d, "expr":
                            "Object.assign(S.txFilter, { label: '3', q: 'x', source: 'amex', fixedOnly: true });"
                            "showTx({ cat: 'c:Zorgkosten', period: 'y2025' });"
                            "[S.tab, S.period, S.txFilter.cat, S.txFilter.label, S.txFilter.q, S.txFilter.source, S.txFilter.fixedOnly]"}])[0]
        self.assertEqual(out, ["tx", "y2025", "c:Zorgkosten", "", "", "", False])

    def test_trends_zonder_jaarvergelijking(self):
        html = self.run_js([{"data": data(base(), end="2026-11-30"), "expr": "renderTrends(); __el('#tab-trends')"}])[0]
        self.assertIn("Hoofdgroepen door de tijd", html)
        self.assertNotIn("Vergeleken met een jaar eerder", html)
        self.assertNotIn("review-year", html)


LABELS = [{"id": 7, "name": "Verbouwing", "color": "#3366aa"}, {"id": 8, "name": "Zolder", "color": "#aa6633"}]


def mortgage_term(uid, date, interest, repayment, labels=(), **kw):
    """Een gesplitste hypotheektermijn zoals _split_mortgage (app.py) hem
    levert: het origineel met het rentedeel als bedrag en de berekende
    aflossingsregel ernaast (een kopie, dus ook met orig_amount)."""
    orig = tx(date, -interest, "Huur & hypotheek", "Hypotheekbank", uid=uid, labels=list(labels),
              orig_amount=-(interest + repayment), split_repayment=repayment, **kw)
    rep = dict(orig, uid=uid + "#aflossing", amount=-repayment, category="Aflossing hypotheek",
               kind="transfer", synthetic=True, labels=[], excluded=False, split_repayment=None)
    return [orig, rep]


STATS = ("(() => { const s = labelStats(%d); return { cost: s.cost, refunds: s.refunds, net: s.net,"
         " byCat: s.byCat, sum: Object.values(s.byCat).reduce((a, v) => a + v, 0), uids: s.txs.map((t) => t.uid) }; })()")


class Projecttotalen(JSTestCase):
    """#81: een project telt een gesplitste hypotheektermijn met de hele
    termijn, op Projecten en in het Jaaroverzicht; de gewone cijfers tellen
    alleen het rentedeel."""

    def stats(self, txs, label=7):
        return self.run_js([{"data": data(txs, labels=LABELS), "expr": STATS % label}])[0]

    def test_label_amount(self):
        orig, rep = mortgage_term("h1", "2026-02-01", 50000, 100000, labels=[7])
        plain = tx("2026-02-02", -2000, "Boodschappen")
        missing = dict(orig, uid="h2")
        del missing["orig_amount"]
        out = self.run_js([{"data": data([orig, rep, plain, missing]),
                            "expr": "S.data.transactions.map((t) => [t.uid, labelAmount(t)])"}])[0]
        self.assertEqual(dict(out), {"h1": -150000, "h1#aflossing": -100000, plain["uid"]: -2000, "h2": -50000})

    def test_labelstats_gesplitst(self):
        txs = mortgage_term("h1", "2026-02-01", 50000, 100000, labels=[7]) + [
            tx("2026-03-01", -150000, "Huur & hypotheek", "Hypotheekbank", uid="h2", labels=[7]),   # niet gesplitst
            tx("2026-03-05", -2000, "Boodschappen", labels=[7]),
            tx("2026-03-06", 500, "Terugbetalingen (Tikkie e.d.)", labels=[7])]
        r = self.stats(txs)
        self.assertEqual(r["cost"], 150000 + 150000 + 2000)
        self.assertEqual(r["refunds"], 500)
        self.assertEqual(r["net"], 302000 - 500)
        self.assertEqual(r["byCat"], {"Huur & hypotheek": 300000, "Boodschappen": 2000})
        self.assertEqual(r["sum"], r["cost"])
        self.assertNotIn("h1#aflossing", r["uids"])
        self.assertEqual(len(r["uids"]), 4)

    def test_twee_labels(self):
        txs = mortgage_term("h1", "2026-02-01", 50000, 100000, labels=[7, 8])
        self.assertEqual(self.stats(txs, 7)["cost"], 150000)
        self.assertEqual(self.stats(txs, 8)["cost"], 150000)

    def test_twee_afschrijvingen_in_een_maand(self):
        txs = mortgage_term("h1", "2026-02-01", 30000, 60000, labels=[7]) + mortgage_term("h2", "2026-02-01", 20000, 40000)
        r = self.stats(txs)
        self.assertEqual(r["cost"], 90000)
        self.assertEqual(r["uids"], ["h1"])

    def test_termijn_zonder_rentedeel(self):
        r = self.stats(mortgage_term("h1", "2026-02-01", 0, 120000, labels=[7]))
        self.assertEqual(r["cost"], 120000)
        self.assertEqual(r["byCat"], {"Huur & hypotheek": 120000})

    def test_jaaroverzicht(self):
        # maart: gewone termijn; april: uitgesloten termijn. Het project telt
        # beide helemaal, de gewone jaarcijfers alleen de rente van maart.
        extra = (mortgage_term("h1", "2026-03-01", 50000, 100000, labels=[7])
                 + mortgage_term("h2", "2026-04-01", 50000, 100000, labels=[7], excluded=True))
        r = self.run_js([{"data": data(base() + extra, end="2026-11-30", labels=LABELS), "expr": SUMS % "2026"}])[0]
        self.assertEqual(r["labels"], {"7": {"cost": 300000, "refunds": 0}})
        self.assertEqual(r["exp"], 11 * 10000 + 50000)
        self.assertEqual(r["byMonth"]["2026-03"], 10000 + 50000)
        self.assertEqual(r["byMonth"]["2026-04"], 10000)
        self.assertEqual(r["cat"]["Huur & hypotheek"]["cur"], 50000)
        self.assertEqual(r["excl"], [1, 50000, ["Huur & hypotheek"]])
        self.assertNotIn("Aflossing hypotheek", r["cat"])

    def test_render_projecten(self):
        # met de splitsing uit levert de server de termijn ongesplitst aan
        split = mortgage_term("h1", "2026-02-01", 50000, 100000, labels=[7])
        whole = [tx("2026-02-01", -150000, "Huur & hypotheek", "Hypotheekbank", uid="h1", labels=[7])]
        expr = ("(() => { renderProjects(); const h = __el('#tab-projects');"
                " return [h.includes(eur(150000, 1)), h.includes(eur(50000, 1)), h.includes('alleen het rentedeel')]; })()")
        # de zin over de splitsing staat er alleen met splitsing aan én een
        # leningdeel (#118); welke transacties er zijn, doet er niet toe
        on, off = {"own_ibans": [], "mortgage_split": True}, {"own_ibans": [], "mortgage_split": False}
        mort = {"parts": [{"name": "Deel 1"}], "monthly_balance": {}, "interest_by_month": {}, "repaid_by_month": {}}
        cases = [data(split, labels=LABELS, settings=on, mortgage=mort),    # leningdeel, splitsing aan
                 data(whole, labels=LABELS, settings=off, mortgage=mort),   # leningdeel, splitsing uit
                 data(whole, labels=LABELS, settings=on),                   # geen leningdelen, splitsing aan
                 data(whole, labels=LABELS, settings=on, mortgage=mort)]    # leningdeel, alleen ongesplitste termijn
        out = self.run_js([{"data": d, "expr": expr} for d in cases])
        self.assertEqual(out, [[True, False, True], [True, False, False], [True, False, False], [True, False, True]])


class ProjectAfronden(JSTestCase):
    """#174: open projecten bovenaan, afgeronde in een ingeklapt blok; afronden,
    weer openen en verwijderen sturen het juiste verzoek en melden het."""

    RESET = ("__fetches.length = 0; for (const k in __replies) delete __replies[k];"
             "document.querySelector('#toast').textContent = ''; S.tab = 'projects';"
             "const asked = []; const answer = (a) => { confirm = (m) => { asked.push(m); return a; }; };"
             "const toastText = () => document.querySelector('#toast').textContent;"
             "const sent = () => __fetches.map((f) => [f.path, f.body]);")

    def labels(self, *archived):
        return [dict(LABELS[0], archived_at=archived[0] if archived else None),
                dict(LABELS[1], archived_at=archived[1] if len(archived) > 1 else None),
                {"id": 9, "name": "Fietsreis", "color": "#33aa66", "archived_at": archived[2] if len(archived) > 2 else None}]

    def txs(self):
        return base() + [tx("2026-03-02", -2000, "Boodschappen", labels=[7]),
                         tx("2025-06-01", -30000, "Boodschappen", labels=[8]),
                         tx("2026-05-01", -4500, "Boodschappen", labels=[9])]

    def render(self, labels, steps="", open_=False):
        d = data(self.txs(), end="2026-11-30", labels=labels)
        expr = ("(() => {" + self.RESET + "S.openArchivedLabels = %s; renderProjects();" % json.dumps(open_)
                + steps + " return __el('#tab-projects'); })()")
        return self.run_js([{"data": d, "expr": expr}])[0]

    def test_ingeklapt_blok(self):
        html = self.render(self.labels(None, "2027-05-03", "2027-06-10"))
        self.assertIn('data-archivedlabels="1" aria-expanded="false"><span', html)
        self.assertNotIn("aria-controls", html)
        self.assertIn("Afgeronde projecten (2)", html)
        self.assertIn("Verbouwing", html)
        self.assertNotIn("Zolder", html)
        self.assertNotIn("Fietsreis", html)
        self.assertIn('data-archivelabel="7">Afronden</button>', html)
        self.assertNotIn("data-reopenlabel", html)

    def test_uitgeklapt_blok(self):
        html = self.render(self.labels(None, "2027-05-03", "2027-06-10"), steps=
                           "__fire('click', { dataset: { archivedlabels: '1' } });")
        self.assertIn('aria-expanded="true" aria-controls="archived-projects"', html)
        block = html[html.index('id="archived-projects"'):]
        # de laatst afgeronde eerst, met de datum, het totaal en Weer openen
        self.assertLess(block.index("Fietsreis"), block.index("Zolder"))
        self.assertIn("afgerond op 3 mei 2027", block)
        self.assertIn("afgerond op 10 jun 2027", block)
        self.assertIn('data-reopenlabel="8">Weer openen</button>', block)
        self.assertIn('data-labelfilter="8">Transacties bekijken</button>', block)
        self.assertIn('data-renamelabel="8"', block)
        self.assertIn('data-dellabel="8"', block)
        self.assertNotIn("data-archivelabel", block)
        self.assertIn('<h2 style="margin:0" class="muted">', block)
        self.assertIn(self.run_js([{"data": data(base()), "expr": "eur(30000, 1)"}])[0], block)

    def test_lege_toestanden(self):
        none = self.render([])
        self.assertIn("Nog geen projecten", none)
        self.assertNotIn("Afgeronde projecten", none)
        all_done = self.render(self.labels("2027-01-01", "2027-01-02", "2027-01-03"))
        self.assertIn("Geen open projecten", all_done)
        self.assertNotIn("Nog geen projecten", all_done)
        self.assertIn("Afgeronde projecten (3)", all_done)

    def handle(self, labels, dataset, answer=True):
        d = data(self.txs(), end="2026-11-30", labels=labels)
        expr = ("(async () => {" + self.RESET + "answer(%s);"
                "__replies['/api/labels'] = [{ status: 200, body: { ok: true } }];"
                "__replies['/api/data'] = [{ status: 200, body: __case.data }];"
                "await __fire('click', { dataset: %s });"
                "return [asked, sent(), toastText()]; })()" % (json.dumps(answer), json.dumps(dataset)))
        return self.run_js([{"data": d, "expr": expr}])[0]

    def test_afronden_en_weer_openen(self):
        asked, sent, msg = self.handle(self.labels(), {"archivelabel": "7"})
        self.assertEqual(asked, [])
        self.assertEqual(sent, [["/api/labels", {"action": "archive", "id": 7}], ["/api/data", None]])
        self.assertEqual(msg, "Project Verbouwing afgerond. Je vindt het onder Afgeronde projecten.")
        asked, sent, msg = self.handle(self.labels(None, "2027-05-03"), {"reopenlabel": "8"})
        self.assertEqual(sent, [["/api/labels", {"action": "reopen", "id": 8}], ["/api/data", None]])
        self.assertEqual(msg, "Project Zolder staat weer bij de open projecten.")

    def test_verwijderen_vraagt_en_wijst_op_afronden(self):
        asked, sent, msg = self.handle(self.labels(), {"dellabel": "7"}, answer=False)
        self.assertEqual(len(asked), 1)
        self.assertIn("Project Verbouwing verwijderen?", asked[0])
        self.assertIn("Het totaal en de koppeling met de transacties verdwijnen", asked[0])
        self.assertIn("Afronden", asked[0])
        self.assertEqual([sent, msg], [[], ""])
        asked, sent, msg = self.handle(self.labels(), {"dellabel": "7"})
        self.assertEqual(sent, [["/api/labels", {"action": "delete", "id": 7}], ["/api/data", None]])
        self.assertEqual(msg, "Project Verbouwing verwijderd")
        # een afgerond project: geen advies om af te ronden
        asked, sent, msg = self.handle(self.labels(None, "2027-05-03"), {"dellabel": "8"}, answer=False)
        self.assertIn("Project Zolder verwijderen?", asked[0])
        self.assertNotIn("Afronden", asked[0])

    def test_jaaroverzicht_toont_afgerond(self):
        # een afgerond project telt mee in de jaren met uitgaven, met "afgerond" erachter
        d = data(self.txs(), end="2026-11-30", labels=self.labels(None, "2027-05-03", "2026-12-01"))
        out = self.run_js([{"data": d, "expr": "S.year = %r; renderYear(); __el('#tab-year')" % y} for y in ("2026", "2025")])
        y2026 = out[0][out[0].index("<h3 style=\"margin-top:0\">Projecten</h3>"):]
        y2026 = y2026[:y2026.index("</table>")]
        self.assertIn("Verbouwing</td>", y2026)
        self.assertIn('Fietsreis <span class="muted" style="font-size:12px">afgerond</span></td>', y2026)
        self.assertNotIn("Zolder", y2026)
        self.assertIn('Zolder <span class="muted" style="font-size:12px">afgerond</span></td>', out[1])
        # de bedragen veranderen niet door afronden, ook niet in een jaar met
        # alleen een terugbetaling
        txs = self.txs() + [tx("2024-04-01", 1500, "Terugbetalingen (Tikkie e.d.)", labels=[9])]
        sums = [self.run_js([{"data": data(txs, end="2026-11-30", labels=ls), "expr": SUMS % y} for y in ("2024", "2025", "2026")])
                for ls in (self.labels(), self.labels("2027-01-01", "2027-01-02", "2027-01-03"))]
        self.assertEqual([r["labels"] for r in sums[0]], [r["labels"] for r in sums[1]])
        self.assertEqual(sums[0][0]["labels"], {"9": {"cost": 0, "refunds": 1500}})


class Ontsnappen(JSTestCase):
    """#17: de kleur van een label en de soort van een post komen uit de
    database, ook uit een teruggezette back-up, en gaan dus door esc()."""

    def test_labelkleur_en_soort(self):
        bad = '#000" onclick="x'
        labels = [dict(LABELS[0], color=bad)]
        d = data(base() + [tx("2026-03-02", -2000, "Boodschappen", labels=[7])], end="2026-11-30", labels=labels)
        nw = nw_data(networth={"accounts": [], "assets": [dict(ASSET, side="<b>bezit</b>")]})
        out = self.run_js([
            {"data": d, "expr": "labelChips(S.data.transactions.find((t) => t.labels.length))"},
            {"data": d, "expr": "renderProjects(); __el('#tab-projects')"},
            {"data": d, "expr": "S.year = '2026'; renderYear(); __el('#tab-year')"},
            {"data": nw, "expr": "localToday = () => '2026-11-20'; S.editAsset = null; S.partDetail = null;"
                                 " renderNetworth(); __el('#tab-networth')"}])
        for html in out[:3]:
            self.assertIn("#000&quot; onclick=&quot;x", html)
            self.assertNotIn('onclick="x', html)
        self.assertIn("&lt;b&gt;bezit&lt;/b&gt;", out[3])
        self.assertNotIn("<b>bezit", out[3])


class Schermfout(JSTestCase):
    """#17: een teruggezette back-up kan NULL bevatten waar de app dat zelf
    nooit opslaat. Mislukt het tekenen van een scherm toch, dan vervangt een
    melding de inhoud en blijven er geen oude knoppen met oude id's staan."""

    IMP = {"id": 12, "filename": "demo.xml", "source": "bank", "imported_at": "2026-11-29T10:00:00", "added": 3,
           "duplicates": 0, "date_from": "2026-11-01", "date_to": "2026-11-28"}

    # het nep-element van de driver kent geen addEventListener
    STUB = "for (const s of ['#drop', '#file']) document.querySelector(s).addEventListener = () => {};"

    def test_import_zonder_tijdstip(self):
        d = data(base(), end="2026-11-30", imports=[dict(self.IMP, imported_at=None)])
        html = self.run_js([{"data": d, "expr": self.STUB + " renderImport(); __el('#tab-import')"}])[0]
        self.assertIn("<td>onbekend</td>", html)
        self.assertIn('data-delimport="12"', html)

    def test_scherm_dat_gooit(self):
        expr = ("(() => { " + self.STUB + " const errors = []; console.error = (e) => errors.push(String(e));"
                " S.tab = 'import'; render(); const before = __el('#tab-import');"
                " S.data.imports = [Object.assign({}, S.data.imports[0], { imported_at: 5 })];"
                " render(); const after = __el('#tab-import');"
                " return [before.includes('data-delimport=\"12\"'), after.includes('data-delimport'),"
                " after.includes('Dit scherm kon niet'), errors.length]; })()")
        out = self.run_js([{"data": data(base(), end="2026-11-30", imports=[dict(self.IMP)]), "expr": expr}])[0]
        self.assertEqual(out, [True, False, True, 1])


class Hypotheekpatroon(JSTestCase):
    """#104: het hypotheekpatroon zoekt letterlijk. Bevat het opgeslagen
    patroon tekens die in een regex iets betekenden, dan staat er onder het
    veld een melding (mortgageMatchNote); alleen | en gewone tekens niet."""

    PART = {"id": 1, "name": "Deel 1", "principal": 25000000, "rate": 3.5, "rate_now": 3.5, "rates": [],
            "corrections": [], "kind": "annuitair", "start": "2023-06-01", "term_months": 360,
            "end_month": "2053-05", "balance_now": 19500000}
    NOTE = "Het hypotheekpatroon zoekt nu letterlijk"

    def test_tekens(self):
        special = list(".*+?^${}()[]\\")
        plain = ["", "HYPOTHE", "HYPOTHE|LENING", "A-B", "-", "|", "a b", "é", "B V"]
        out = self.run_js([{"data": data(base()), "expr":
                            "[%s, %s, mortgageMatchNote(undefined), mortgageMatchNote(null)]"
                            % (json.dumps(["x" + c + "y" for c in special]) + ".map(mortgageMatchNote)",
                               json.dumps(plain) + ".map(mortgageMatchNote)")}])[0]
        self.assertEqual(dict(zip(special, out[0])), {c: True for c in special})
        self.assertEqual(dict(zip(plain, out[1])), {p: False for p in plain})
        self.assertEqual(out[2:], [False, False])

    def render(self, settings):
        mort = {"parts": [dict(self.PART)], "monthly_balance": {}, "interest_by_month": {}, "repaid_by_month": {}}
        d = data(base(), end="2026-11-30", mortgage=mort, settings=dict({"own_ibans": []}, **settings))
        return self.run_js([{"data": d, "expr": "localToday = () => '2026-11-20'; renderNetworth(); __el('#tab-networth')"}])[0]

    def test_melding_bij_oud_regexpatroon(self):
        html = self.render({"mortgage_split": True, "mortgage_match": "HYPOTHE.*BANK"})
        self.assertIn(self.NOTE, html)
        self.assertIn('value="HYPOTHE.*BANK"', html)
        self.assertIn("width:24ch;max-width:100%", html)
        self.assertIn("meerdere zoekteksten scheid je met |, bijvoorbeeld HYPOTHE|LENING.", html)
        self.assertIn("Tekens als . * ( ) [ ] en \\ zijn gewone tekens", html)
        self.assertIn("pas het patroon zo nodig aan", html)

    def test_geen_melding(self):
        for st in ({"mortgage_split": True, "mortgage_match": "HYPOTHE|LENING"},
                   {"mortgage_split": True, "mortgage_match": "HYPOTHE"}, {}):
            html = self.render(st)
            self.assertIn('id="m-match"', html)
            self.assertNotIn(self.NOTE, html, st)


# Begintoestand voor de klikken op Vermogen (#138, #139): geen verzoeken of
# antwoorden van eerdere gevallen, een vaste datum, en hulpjes om confirm te
# beantwoorden en lopende beloften af te handelen. reload() wacht op
# /api/data; zonder antwoord daarop blijft hij wachten, dus flush() wacht
# alleen tot de stappen ervóór klaar zijn.
NW_RESET = ("__fetches.length = 0; for (const k in __replies) delete __replies[k];"
            "document.querySelector('#toast').textContent = '';"
            "localToday = () => '2026-11-20'; S.tab = 'networth'; S.mMatchDraft = undefined;"
            "const asked = []; const answer = (a) => { confirm = (m) => { asked.push(m); return a; }; };"
            "const ok = (body) => ({ status: 200, body });"
            "const flush = async () => { for (let i = 0; i < 50; i++) await Promise.resolve(); };"
            "const toastText = () => document.querySelector('#toast').textContent;"
            "const sent = () => __fetches.map((f) => [f.path, f.body]);"
            "const later = () => { let done; const p = new Promise((r) => { done = r; }); p.done = done; return p; };"
            "const mort = () => __fetches.filter((f) => f.path === '/api/mortgage').map((f) => f.body);"
            "S.mSettings = undefined; S.mPending = 0; S.mQueue = undefined;")

PART = {"id": 1, "name": "Deel 1", "principal": 25000000, "rate": 3.5, "rate_now": 4.1,
        "rates": [{"date": "2027-06-01", "rate": 4.1}], "corrections": [{"date": "2025-01-01", "balance": 20000000}],
        "kind": "annuitair", "start": "2023-06-01", "term_months": 360, "end_month": "2053-05", "balance_now": 19500000}
ASSET = {"id": 7, "name": "Beleggingsrekening", "side": "bezit",
         "valuations": [{"date": "2026-01-01", "value": 1250000}, {"date": "2026-06-30", "value": 1300000}]}
ACCOUNT = {"account": "NL00DEMO0000000001", "anchor_date": "2026-11-15", "anchor": 150000,
           "monthly": {"2026-10": 140000, "2026-11": 150000}}


def nw_data(settings=None, **extra):
    mort = {"parts": [dict(PART)], "monthly_balance": {"2026-11": 19500000}, "interest_by_month": {},
            "repaid_by_month": {}}
    st = dict({"own_ibans": [], "mortgage_split": True, "mortgage_match": "HYPOTHE"}, **(settings or {}))
    d = data(base(), end="2026-11-30", mortgage=mort, settings=st,
             networth={"accounts": [dict(ACCOUNT)], "assets": [dict(ASSET)]},
             vacations=[{"id": 3, "name": "Zonvakantie", "start": "2026-07-01", "end": "2026-07-14", "count": 5}])
    d.update(extra)
    return d


class VermogenPosten(JSTestCase):
    """#137: de uitleg bij Post toevoegen leidt niet tot dubbel tellen, en
    een ingelezen rekening heet zoals bij Instellingen (accountLabel)."""

    def render(self):
        return self.run_js([{"data": nw_data(), "expr": "localToday = () => '2026-11-20'; S.editAsset = null;"
                             " S.partDetail = null; renderNetworth(); __el('#tab-networth')"}])[0]

    def test_naam_van_ingelezen_rekening(self):
        html = self.render()
        self.assertIn("Bankrekening eindigend op 0001", html)
        self.assertNotIn("Betaalrekening", html)

    def test_voorbeeld_zonder_dubbel_tellen(self):
        html = self.render()
        start = html.index("<h2>Post toevoegen</h2>")
        panel = html[start:html.index("</div>\n      </div>", start)]
        self.assertNotIn("spaarrekening", panel.lower())
        self.assertIn("beleggingsrekening", panel)
        self.assertIn("de woning tegen de WOZ- of taxatiewaarde", panel)
        self.assertIn("Ingelezen bankrekeningen staan er al vanzelf bij; voeg ze niet nog eens toe.", panel)
        self.assertIn('placeholder="Bijv. Beleggingsrekening"', panel)


class VermogenGeneratie(JSTestCase):
    """#17: een verzoek in de wachtrij van saveMortgageSettings gaat met het
    token van het moment van klikken, ook als het token intussen wisselt;
    het antwoord verandert S.data.settings dan niet, en de wachtrij is leeg."""

    def test_wachtrij_houdt_het_oude_token(self):
        expr = ("(async () => {" + NW_RESET +
                "render = () => {}; buildPeriodSelect = () => {};"
                "S.data.generation = 'oud'; const first = later();"
                "__replies['/api/mortgage'] = [first, ok({ ok: true })];"
                "const a = saveMortgageSettings({ split: false }), b = saveMortgageSettings({ match: 'LENING' });"
                "await flush();"
                "S.reloadSeq = 1; applyData(1, Object.assign({}, S.data, { generation: 'nieuw',"
                " settings: Object.assign({}, S.data.settings) }));"
                "const queue = [S.mSettings ?? null, S.mPending, S.mQueue ?? null];"
                "first.done(ok({ ok: true })); await a; await b; await flush();"
                "return [__fetches.filter((f) => f.path === '/api/mortgage').map((f) => f.headers['X-FinApp-Generation']),"
                " S.data.settings.mortgage_split, S.data.settings.mortgage_match, queue, S.mPending]; })()")
        out = self.run_js([{"data": nw_data(), "expr": expr}])[0]
        self.assertEqual(out, [["oud", "oud"], True, "HYPOTHE", [None, 0, None], 0])


class VermogenVerwijderen(JSTestCase):
    """#138: een waarde, renteherziening, correctie of vakantie verwijder je
    pas na een vraag die noemt wat er weggaat; daarna volgt een melding."""

    # knop, pad, verzoek, wat er in de vraag moet staan, de melding
    CASES = [
        ({"delvalue": "7", "date": "2026-01-01"}, "/api/assets", {"action": "delvalue", "id": 7, "date": "2026-01-01"},
         ["Beleggingsrekening", "1 jan 2026", "eur(1250000, 1)"], "Waarde van Beleggingsrekening op 1 jan 2026 verwijderd"),
        ({"delrate": "1", "date": "2027-06-01"}, "/api/mortgage", {"action": "del_rate", "id": 1, "date": "2027-06-01"},
         ["Deel 1", "1 jun 2027", "4,1%"], "Renteherziening van Deel 1 per 1 jun 2027 verwijderd"),
        ({"delcorr": "1", "date": "2025-01-01"}, "/api/mortgage", {"action": "del_corr", "id": 1, "date": "2025-01-01"},
         ["Deel 1", "1 jan 2025", "eur(20000000, 1)"], "Correctie van Deel 1 op 1 jan 2025 verwijderd"),
        ({"delvacation": "3"}, "/api/vacations", {"action": "delete", "id": 3},
         ["Zonvakantie", "1 jul 2026", "14 jul 2026"], "Vakantieperiode Zonvakantie verwijderd"),
    ]

    def run_case(self, dataset, path, answer):
        expr = ("(async () => {" + NW_RESET + "answer(%s);"
                "__replies[%s] = [ok({ ok: true })];"
                "__fire('click', { dataset: %s }); await flush();"
                "return [asked, sent(), toastText(), eur(1250000, 1), eur(20000000, 1)]; })()"
                % (json.dumps(answer), json.dumps(path), json.dumps(dataset)))
        return self.run_js([{"data": nw_data(), "expr": expr}])[0]

    def test_nee_verwijdert_niets(self):
        for dataset, path, _body, words, _done in self.CASES:
            asked, sent, toast_text, e1, e2 = self.run_case(dataset, path, False)
            self.assertEqual(len(asked), 1, dataset)
            for w in words:
                self.assertIn({"eur(1250000, 1)": e1, "eur(20000000, 1)": e2}.get(w, w), asked[0], dataset)
            self.assertTrue(asked[0].endswith("verwijderen?"), asked[0])
            self.assertEqual(sent, [], dataset)
            self.assertEqual(toast_text, "", dataset)

    def test_ja_verwijdert_en_meldt(self):
        for dataset, path, body, _words, done in self.CASES:
            asked, sent, toast_text, _e1, _e2 = self.run_case(dataset, path, True)
            self.assertEqual(len(asked), 1, dataset)
            self.assertEqual(sent, [[path, body], ["/api/data", None]], dataset)
            self.assertEqual(toast_text, done, dataset)

    def test_naam_voor_schermlezers(self):
        expr = ("localToday = () => '2026-11-20'; S.editAsset = 7; S.partDetail = 1; renderNetworth();"
                " __el('#tab-networth')")
        html = self.run_js([{"data": nw_data(), "expr": expr}])[0]
        buttons = re.findall(r"<button[^>]*data-del(?:value|rate|corr)=[^>]*>", html)
        self.assertEqual(len(buttons), 4, buttons)          # twee waarden, een renteherziening, een correctie
        for b in buttons:
            self.assertIn("aria-label=", b)
        self.assertIn('aria-label="Waarde van 1 jan 2026 verwijderen"', html)
        self.assertIn('aria-label="Renteherziening van 1 jun 2027 verwijderen"', html)
        self.assertIn('aria-label="Correctie van 1 jan 2025 verwijderen"', html)

    def test_datum_wordt_ontsnapt(self):
        # een datum uit de database (bijvoorbeeld uit een teruggezette
        # back-up) komt nooit rauw in de HTML: fmtDate geeft onverwachte
        # invoer letterlijk terug, dus ook die uitvoer gaat door esc()
        bad = '"><img src=x onerror=alert(1)>'
        # ook de ingangsdatum en de eindmaand van een leningdeel, in de tabel
        # en in het formulier om het leningdeel te wijzigen
        part = dict(PART, rates=[{"date": bad, "rate": 4.1}], corrections=[{"date": bad, "balance": 100}],
                    start=bad, end_month=bad)
        asset = dict(ASSET, valuations=[{"date": bad, "value": 1250000}])
        d = nw_data(networth={"accounts": [], "assets": [asset]},
                    vacations=[{"id": 3, "name": "Zonvakantie", "start": bad, "end": bad, "count": 1}])
        d["mortgage"]["parts"] = [part]
        out = self.run_js([{"data": d, "expr": "localToday = () => '2026-11-20'; S.editAsset = 7; S.partDetail = 1;"
                            " S.editPart = 1; renderNetworth(); S.settingsTab = 'vacations'; renderSettings();"
                            " [__el('#tab-networth'), __el('#tab-settings')]"}])[0]
        for html in out:
            self.assertNotIn("<img", html)
        self.assertEqual(out[0].count('data-date="&quot;&gt;&lt;img src=x onerror=alert(1)&gt;"'), 3)
        self.assertIn('id="m-start" value="&quot;&gt;&lt;img src=x onerror=alert(1)&gt;"', out[0])
        self.assertIn("&lt;img", out[1])

    def test_vakantiedatum_in_labelmenu_wordt_ontsnapt(self):
        # dezelfde fout in het labelmenu bij Projecten (Codex-review)
        bad = '"><img src=x onerror=alert(1)>'
        d = nw_data(vacations=[{"id": 3, "name": "Zonvakantie", "start": bad, "end": bad, "count": 1}])
        html = self.run_js([{"data": d, "expr": "renderProjects(); __el('#tab-projects')"}])[0]
        self.assertIn('id="l-vac"', html)
        self.assertNotIn("<img", html)
        self.assertIn("&lt;img", html)


class MaandtermijnSplitsen(JSTestCase):
    """#139: het vinkje slaat meteen op, met de opgeslagen zoektekst; een half
    getypte zoektekst gaat niet mee en blijft na het opnieuw tekenen staan. De
    knop opslaan bewaart de zoektekst en laat het vinkje zoals het is."""

    def test_vinkje_slaat_meteen_op(self):
        saved = nw_data({"mortgage_split": False})
        expr = ("(async () => {" + NW_RESET + "renderNetworth();"
                "__fire('input', { id: 'm-match', value: 'HYPO|HALF' });"
                "__replies['/api/mortgage'] = [ok({ ok: true })]; __replies['/api/data'] = [ok(__case.saved)];"
                "await __fire('change', { id: 'm-split', checked: false });"
                "const html = __el('#tab-networth');"
                "return [sent(), toastText(), html.includes('value=\"HYPO|HALF\"'),"
                " /id=\"m-split\" checked/.test(html), S.data.settings.mortgage_split]; })()")
        out = self.run_js([{"data": nw_data(), "saved": saved, "expr": expr}])[0]
        self.assertEqual(out[0], [["/api/mortgage", {"action": "settings", "split": False, "match": "HYPOTHE"}],
                                  ["/api/data", None]])
        self.assertEqual(out[1], "Maandtermijn splitsen staat uit")
        self.assertTrue(out[2], "de half getypte zoektekst is weg na het opnieuw tekenen")
        self.assertFalse(out[3])
        self.assertFalse(out[4])

    def test_vinkje_aan(self):
        expr = ("(async () => {" + NW_RESET + "renderNetworth();"
                "__replies['/api/mortgage'] = [ok({ ok: true })];"
                "__fire('change', { id: 'm-split', checked: true }); await flush();"
                "return [sent(), toastText()]; })()")
        out = self.run_js([{"data": nw_data({"mortgage_split": False}), "expr": expr}])[0]
        self.assertEqual(out[0], [["/api/mortgage", {"action": "settings", "split": True, "match": "HYPOTHE"}],
                                  ["/api/data", None]])
        self.assertEqual(out[1], "Maandtermijn splitsen staat aan")

    def test_vinkje_terug_bij_fout(self):
        # mislukt het opslaan, dan toont het vinkje weer de opgeslagen stand
        expr = ("(async () => {" + NW_RESET + "renderNetworth();"
                "__fire('input', { id: 'm-match', value: 'HALF' });"
                "__replies['/api/mortgage'] = [{ status: 400, body: { error: 'Ongeldige invoer' } }];"
                "await __fire('change', { id: 'm-split', checked: false }); const html = __el('#tab-networth');"
                "return [toastText(), /id=\"m-split\" checked/.test(html), html.includes('value=\"HALF\"')]; })()")
        self.assertEqual(self.run_js([{"data": nw_data(), "expr": expr}])[0], ["Ongeldige invoer", True, True])

    def test_knop_bewaart_alleen_de_zoektekst(self):
        expr = ("(async () => {" + NW_RESET + "renderNetworth();"
                "__fire('input', { id: 'm-match', value: 'HYPO|LENING' });"
                "document.querySelector('#m-match').value = 'HYPO|LENING';"
                "document.querySelector('#m-split').checked = false;"   # niet opgeslagen: telt niet
                "__replies['/api/mortgage'] = [ok({ ok: true })];"
                "__fire('click', { dataset: { savemsettings: '1' } }); await flush();"
                "return [sent(), toastText(), S.mMatchDraft === undefined]; })()")
        out = self.run_js([{"data": nw_data(), "expr": expr}])[0]
        self.assertEqual(out[0], [["/api/mortgage", {"action": "settings", "split": True, "match": "HYPO|LENING"}],
                                  ["/api/data", None]])
        self.assertEqual(out[1], "Zoektekst opgeslagen")
        self.assertTrue(out[2], "na het opslaan geldt weer de opgeslagen zoektekst")

    def test_overlappende_verzoeken_laatste_keuze_wint(self):
        # Codex-review: het vinkje uit, en terwijl dat verzoek nog loopt de
        # zoektekst opslaan. Het tweede verzoek wacht op het eerste en stuurt
        # beide laatste keuzes mee; het vinkje springt intussen niet terug.
        expr = ("(async () => {" + NW_RESET + "renderNetworth();"
                "const a = later(); __replies['/api/mortgage'] = [a, ok({ ok: true })];"
                "__fire('change', { id: 'm-split', checked: false }); await flush();"
                "document.querySelector('#m-match').value = 'HYPO|LENING';"
                "__fire('click', { dataset: { savemsettings: '1' } }); await flush();"
                "const during = mort().length; renderNetworth();"
                "const shown = /id=\"m-split\" checked/.test(__el('#tab-networth'));"
                "a.done(ok({ ok: true })); await flush();"
                "return [during, shown, mort(), S.mSettings === undefined]; })()")
        during, shown, bodies, cleared = self.run_js([{"data": nw_data(), "expr": expr}])[0]
        self.assertEqual(during, 1, "het tweede verzoek wacht niet op het eerste")
        self.assertFalse(shown, "het vinkje springt terug terwijl het verzoek loopt")
        self.assertEqual(bodies, [{"action": "settings", "split": False, "match": "HYPOTHE"},
                                  {"action": "settings", "split": False, "match": "HYPO|LENING"}])
        self.assertTrue(cleared, "na de laatste verzoeken gelden weer de opgeslagen instellingen")

    def test_wijziging_tijdens_reload(self):
        # Codex-review: het vinkje uit; de POST is klaar, maar de reload
        # (GET /api/data) nog niet. Wie dan de zoektekst opslaat, stuurt de
        # net opgeslagen stand mee (split uit), niet de oude uit S.data.
        expr = ("(async () => {" + NW_RESET + "renderNetworth();"
                "const get = later();"
                "__replies['/api/mortgage'] = [ok({ ok: true }), ok({ ok: true })];"
                "__replies['/api/data'] = [get, ok(__case.saved)];"
                "__fire('change', { id: 'm-split', checked: false }); await flush();"
                "const posted = mort().length, reloading = __fetches.filter((f) => f.path === '/api/data').length;"
                "document.querySelector('#m-match').value = 'HYPO|LENING';"
                "__fire('click', { dataset: { savemsettings: '1' } }); await flush();"
                "get.done(ok(__case.saved)); await flush();"
                "return [posted, reloading, mort()]; })()")
        saved = nw_data({"mortgage_split": False, "mortgage_match": "HYPO|LENING"})
        posted, reloading, bodies = self.run_js([{"data": nw_data(), "saved": saved, "expr": expr}])[0]
        self.assertEqual([posted, reloading], [1, 1], "de test hoort tussen POST en GET te zitten")
        self.assertEqual(bodies, [{"action": "settings", "split": False, "match": "HYPOTHE"},
                                  {"action": "settings", "split": False, "match": "HYPO|LENING"}])

    def test_snel_aan_en_uit(self):
        expr = ("(async () => {" + NW_RESET + "const a = later(), b = later();"
                "__replies['/api/mortgage'] = [a, b];"
                "__fire('change', { id: 'm-split', checked: false }); await flush();"
                "__fire('change', { id: 'm-split', checked: true }); await flush();"
                "const during = mort().length;"
                "a.done(ok({ ok: true })); await flush(); b.done(ok({ ok: true })); await flush();"
                "return [during, mort().map((x) => x.split)]; })()")
        # het tweede verzoek vertrekt pas als het eerste klaar is; de server
        # krijgt ze dus in deze volgorde en de laatste keuze (aan) wint
        self.assertEqual(self.run_js([{"data": nw_data(), "expr": expr}])[0], [1, [False, True]])

    def test_doortypen_tijdens_opslaan(self):
        # het concept vervalt alleen als het nog gelijk is aan wat er is verzonden
        expr = ("(async () => {" + NW_RESET + "renderNetworth();"
                "__fire('input', { id: 'm-match', value: 'HYPO|LEN' });"
                "document.querySelector('#m-match').value = 'HYPO|LEN';"
                "const a = later(); __replies['/api/mortgage'] = [a];"
                "__fire('click', { dataset: { savemsettings: '1' } }); await flush();"
                "__fire('input', { id: 'm-match', value: 'HYPO|LENING' });"
                "a.done(ok({ ok: true })); await flush(); renderNetworth();"
                "return [mort()[0].match, S.mMatchDraft, __el('#tab-networth').includes('value=\"HYPO|LENING\"')]; })()")
        self.assertEqual(self.run_js([{"data": nw_data(), "expr": expr}])[0], ["HYPO|LEN", "HYPO|LENING", True])

    def test_focus_na_fout(self):
        # na een fout terug op het vinkje, maar alleen als de focus daar nog
        # stond of op body; focus die de gebruiker ergens anders zette, blijft
        expr = ("(async () => {" + NW_RESET + "let n = 0; document.querySelector('#m-split').focus = () => n++;"
                "document.body = { id: 'body' }; const res = [];"
                "for (const where of ['body', 'elders']) {"
                "  n = 0; document.activeElement = where === 'body' ? document.body : { id: 'v-name' };"
                "  __replies['/api/mortgage'] = [{ status: 400, body: { error: 'Ongeldige invoer' } }];"
                "  await __fire('change', { id: 'm-split', checked: false }); res.push(n); }"
                "return res; })()")
        self.assertEqual(self.run_js([{"data": nw_data(), "expr": expr}])[0], [1, 0])

    def test_zoekveld_niet_in_het_label(self):
        html = self.run_js([{"data": nw_data(), "expr": "localToday = () => '2026-11-20'; renderNetworth();"
                             " __el('#tab-networth')"}])[0]
        label = re.search(r'<label[^>]*>\s*<input type="checkbox" id="m-split".*?</label>', html, re.S).group(0)
        self.assertNotIn('id="m-match"', label)
        self.assertNotIn("data-savemsettings", label)
        self.assertIn('id="m-match"', html)


if __name__ == "__main__":
    unittest.main()
