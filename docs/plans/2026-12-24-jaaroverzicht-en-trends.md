# Plan: Jaaroverzicht als eigen tabblad (#100) en Trends over langere tijd (#99)

Datum: 2026-12-24. Ontwerp besloten op 6 en 7 december 2026 op het canvas
*FinApp – Schermen* (*#100 Jaaroverzicht – voorstel*, *#99 Trends –
voorstel A (gekozen)*); de issues zijn met die besluiten bijgewerkt en
gelden als bron. Doel: release 1.3.0. Eerst #100, dan #99, elk een eigen
branch en pull request.

## Doel

- **#100:** een tabblad *Jaaroverzicht* direct na Trends: een terugblik per
  kalenderjaar met een eigen jaarkeuze en tien blokken (zie het issue).
- **#99:** Trends gaat over verloop over langere tijd, met een eigen
  horizon (2 jaar, 5 jaar, alles) en drie blokken: uitgaven en inkomsten,
  spaarpercentage, hoofdgroepen door de tijd.

## Wat er nu gebeurt

- `renderTrends()` (`app/static/app.js`) volgt de periodekeuze bovenin
  (`periodRange()`) en toont vier blokken: *Inkomsten en uitgaven*
  (`barChart`, `monthSums`), *Categorie door de tijd* (`S.trendCat`),
  *Vergeleken met een jaar eerder* (per categorie) en `yearReview()`. Bij
  nul volledige maanden stopt het met een melding, vóór `yearReview()`.
- `yearReview()` kijkt naar een heel kalenderjaar (`S.reviewYear`, standaard
  het nieuwste jaar met transacties), telt ook de lopende, onvolledige maand
  mee en vergelijkt per categorie, zonder te letten op gelijke dekking.
  Projecten kiest het op begin- of einddatum in het jaar (`labelStats()`).
- Sinds #108 bepaalt `periodRange()` met `coverageEnd()` en
  `lastFullMonth()` welke maanden volledig zijn: een maand telt als de
  vroegste bron hooguit twee dagen voor het einde stopt; een afgesloten
  bron of een die meer dan 45 dagen achterloopt, telt niet mee. Er kunnen
  meerdere onvolledige maanden zijn. `yearTable()` gebruikt dezelfde grens.
- Transacties: de lijst volgt `periodRange()` (`from` t/m `txTo`, dus met
  de onvolledige maanden); een labelfilter negeert de periode.
- Vermogen: `renderNetworth()` rekent per maand de bezittingen en schulden
  uit `networth.accounts[].monthly` (alleen rekeningen met een bekend
  eindsaldo, vanaf de eerste transactie), `networth.assets[].valuations`
  (bezit en schuld) en `mortgage.monthly_balance`; een ontbrekende
  rekeningstand telt als 0.
- Hypotheek: `Store._mortgage()` (`app/app.py`) rekent per maand rente
  (`interest_by_month`) en reguliere aflossing (`repay_by_month`, gebruikt
  door de splitsing) uit, maar stuurt alleen `parts` (met `interest_year`
  en `repayment_year` van het lopende jaar) en `monthly_balance` naar de
  frontend.
- Vaste lasten: `engine.find_recurring()` herkent vaste lasten over alle
  transacties, met de laatste boekdatum per bron en rekening, afgesloten
  rekeningen en handmatige keuzes (`recurring_overrides`). Per vaste last
  onder meer `amount` (mediaan van de laatste drie), `monthly`,
  `period_days`, `first`, `last`, `active`. Een transactie van een
  herkende vaste last krijgt `group`, anders `null`. Uitgesloten posten
  tellen daar gewoon mee, zoals op het tabblad Vaste lasten.

## Rekenregels

Eén definitie voor beide tabbladen; bedragen in centen, nooit
`Math.abs()` per transactie.

| Grootheid | Berekening |
|---|---|
| Uitgaven | `−Σ amount` voor `kind === "expense"` (terugboekingen verlagen) |
| Inkomsten | `Σ amount` voor `kind === "income"` |
| Overschot | inkomsten − uitgaven |
| Gewone cijfers | alleen `!excluded`; overboekingen tellen nooit mee |
| Ontvangen schenkingen | `Σ amount > 0` in *Schenkingen & giften* (altijd uitgesloten) |
| Uitgesloten uitgaven | `excluded && kind === "expense"` |
| Percentage | `null` als de basis 0 of negatief is; weergave "–" of "nieuw" |

## Keuzes in dit plan

Het issue laat deze punten open. Codex heeft ze beoordeeld (zie *Review*);
De eigenaar beslist.

1. **Meetellende maanden.** Alle blokken van het Jaaroverzicht gebruiken
   dezelfde grens als *Per kalenderjaar*: van januari (of de eerste maand met
   gegevens) tot en met `lastFullMonth(coverageEnd().through)`, los van
   `S.period`. De maanden daarna in dat jaar zijn onvolledig (een
   verzameling, vaak één maand, soms twee). Uitzonderingen: de
   hypotheekrente over het hele kalenderjaar (keuze 3), de vaste lasten op
   de peildatum van keuze 8 en de vakantiekosten volgens keuze 4.
2. **Vergelijken met het vorige jaar** gebeurt alleen over maanden die in
   beide jaren volledig zijn. Begint je gegevens in juli 2025, dan vergelijkt
   2026 juli t/m november met 2025 juli t/m november, en dat staat erbij.
   Zonder gemeenschappelijke maand valt het verschil weg.
3. **Aflossing en rente.** Afgelost = `Σ (repayment + extra)` uit het schema
   van januari t/m de eindmaand van keuze 1; rente = `Σ interest` over het
   hele kalenderjaar, met "berekend over het hele jaar". Dat aflossing en
   het verschil in restschuld gelijk zijn, is geen eis: een nieuw
   leningdeel of een correctie maakt ze verschillend.
4. **Kosten vooraf bij een vakantie:** uitgaven in *Reizen* en
   *Overnachtingen* strikt vóór de startdatum tellen bij de eerstvolgende
   vakantie (vakanties oplopend op start), als die binnen 365 dagen begint.
   Elke transactie telt bij hoogstens één vakantie. *Ter plaatse* is de
   categorie *Uitgaven op vakantie* binnen de periode van de vakantie, ook
   handmatig ingedeelde posten. Een vakantie hoort bij het jaar waarin ze
   begint; vooruitbetalingen uit het vorige jaar tellen dus mee, en een
   vakantie over de jaargrens telt ook de uitgaven ter plaatse in al
   volledige maanden van het volgende jaar. Overlappen vakanties, dan telt
   een transactie bij de eerste passende vakantie (op startdatum, dan id).
   De toewijzing gebeurt over alle transacties, vóór de keuze van het jaar.
   Uitleg onder de tabel.
5. **Zorgkosten** in *Voor de aangifte*: de drie categorienamen in de uitleg
   zijn elk een link naar hun transacties. Zorg als groep bevat ook de
   premie.
6. **Links naar Transacties** lopen via één hulpfunctie `showTx({cat,
   flow, period})`. Die wist alle andere filters (zoeken, bron, richting,
   vaste lasten, label), zet de periode en de zichtbare periodekeuze: vanuit
   het Jaaroverzicht *Jaar JJJJ*, vanuit Trends *Laatste 12 maanden*. Net als
   bij de links in het Overzicht toont de lijst dan ook een onvolledige
   maand aan het eind en de uitgesloten posten (gemarkeerd); een eigen,
   tijdelijke maandgrens voor Transacties komt er niet. Omvat een bedrag
   minder maanden dan het hele jaar (een vergelijking over `common`), dan
   staat bij de link welke maanden het bedrag omvat en dat de lijst het hele
   jaar toont. Links vanuit het Overzicht en de tussenversie van Trends
   houden de periode die er al staat.
7. **Duurder geworden:** het bedrag per keer (`amount`) van een vaste last
   aan het eind van het gekozen jaar tegenover het eind van het vorige jaar
   (beide uit de engine, keuze 8). Alleen vaste lasten die op beide
   peildata actief zijn, met dezelfde sleutel en dezelfde frequentie; elke
   stijging telt, zonder drempel. Getoond: oud bedrag, nieuw bedrag en het
   verschil per jaar (`(nieuw − oud) × per_year`, afgerond op hele centen).
8. **Vaste lasten aan het eind van een jaar.** Voor elk jaar vóór dat van de
   nieuwste gegevens rekent de server `engine.find_recurring()` op de al
   gecategoriseerde en (bij de hypotheeksplitsing) al gesplitste
   transacties tot en met 31 december, met 31 december als `end_date` en
   alle rekeningen als `closed`: zo is 31 december voor elke rekening de
   referentiedatum; of een last actief is, bepaalt de bestaande termijn van
   de engine. Dit is een vaste historische peildatum. Latere gegevens
   garanderen geen volledige import per rekening: bij een stilgevallen
   import kan een last ten onrechte als gestopt gelden zodra die termijn
   (`period_days × 1,5 + 10`) is verstreken. De huidige handmatige keuzes gelden
   ook voor eerdere jaren: het is een herberekening met de instellingen van
   nu. De `group` van de transacties verandert niet.
   Voor het jaar van de nieuwste gegevens geldt de huidige stand
   (`S.data.recurring`), met de datum van de gegevens zichtbaar als
   peildatum; het totaal (som van `monthly` van de actieve lasten) is gelijk
   aan het tabblad Vaste lasten.
   Vergelijken gaat op sleutel. *Nieuw* = eind Y actief en eind Y−1 niet
   bekend; *opnieuw actief* = eind Y−1 inactief en eind Y actief; beide
   alleen met een betaling in Y. *Gestopt* = eind Y−1 actief en eind Y
   inactief, met de maand van de laatste betaling. Ontbreekt een sleutel op
   een van beide peildata terwijl dezelfde tegenpartij (`merchant_key`) er
   onder een andere sleutel staat (andere indeling in bedragclusters), dan
   is de overeenkomst onzeker en telt hij niet als nieuw, gestopt of
   duurder.
   *Uitwerking tijdens de bouw:* vergeleken wordt pas als de gegevens in
   Y−1 uiterlijk in september beginnen (minstens vier maanden, genoeg om
   maandelijkse lasten te herkennen); met minder staat er een melding. Begint
   de reeks in de loop van Y−1, dan telt *nieuw* alleen met een eerste
   betaling in Y, omdat een jaarlijkse last in dat korte stuk nog niet
   herkend kon worden.
9. **Tussenstand.** De PR voor #100 haalt `yearReview()` en *Vergeleken met
   een jaar eerder* uit Trends, zodat het Jaaroverzicht meteen de enige
   jaar-op-jaarvergelijking is. De periodekeuze blijft op Trends zichtbaar
   en werkzaam tot de horizon in #99 komt; Trends houdt tot dan *Inkomsten
   en uitgaven* en *Categorie door de tijd*.
10. **Voortschrijdend gemiddelde (Trends)** rekent over alle gegevens, ook
    vóór de gekozen horizon; de horizon bepaalt alleen wat je ziet. Het
    grijze vlak staat alleen bij de eerste elf maanden van alle gegevens.
11. **Standaardjaar** is het nieuwste jaar met gegevens (zoals het issue
    zegt). Heeft dat jaar nog geen volledige maand, dan meldt het tabblad
    "Nog geen volledige maand in JJJJ" en kun je het vorige jaar kiezen.

## Ontwerp #100 Jaaroverzicht

**Tabblad en kop.** `index.html` krijgt `<button data-tab="year">` en
`<section id="tab-year">` na Trends, en in de kop naast `.period` een vak
`#tabctl` voor de keuze van het tabblad. `render()` verbergt `.period` op
Jaaroverzicht (in #99 ook op Trends), vult `#tabctl` met "Jaar" + select
`#year-pick` en maakt het elders leeg. CSS: `.period[hidden],
#tabctl[hidden] { display: none }`; `.tabs` scrolt horizontaal met
niet-afbrekende namen, de kop slaat op smalle schermen om, brede tabellen
scrollen binnen hun blok. De rest van de mobiele weergave blijft #23.

**Rekenfuncties** (los van de HTML, zodat ze te testen zijn; per render
één keer over de transacties):

- `yearMonths(Y)`: `months` (meetellend), `partial` (onvolledig),
  `common` (volledig in Y en Y−1) en de dekking per bron.
- `yearSums(Y)`: per categorie, hoofdgroep en maand de uitgaven en
  inkomsten voor `months` en voor `common` in beide jaren.
- `networthAt(k)`: per rekening en post de stand aan het eind van maand k
  (`null` als onbekend; een bekende 0 is 0), de hypotheek, bezittingen,
  schulden (ook handmatige) en netto. **Uit `renderNetworth()` gehaald** en
  daar gebruikt; Vermogen toont daarna precies hetzelfde. Begin = december
  Y−1, eind = de laatste maand van `months`. Een onderdeel dat aan het begin
  nog niet bestond (nieuwe post, nieuw leningdeel) telt als 0; een rekening
  zonder bekende stand aan het begin geeft "–" en geen verschil, en dan
  ook geen netto verschil.
- `mortgageYear(Y, endMonth)`: keuze 3.
- `fixedYear(Y)`: keuzes 7 en 8.
- `vacationsYear(Y)`: keuze 4, plus het totaal *Declaraties werkgever*
  (aantal betalingen en bedrag).
- `notCounted(Y)`: uitgesloten uitgaven (aantal, categorieën, totaal) en
  ontvangen schenkingen.
- `taxTotals(Y)`: rente; *Goede doelen*; *Zorgkosten* + *Tandarts* +
  *Brillen & lenzen*; de **ontvangsten** in *Belastingdienst & toeslagen*
  (`amount > 0`, zoals het issue: "wat je ontving").

**Weergave** (`renderYear()`), in de volgorde van het issue, met kleuren
uit het palet van de hoofdgroepen en eigen SVG:

1. Kerncijfers: uitgaven, inkomsten, overschot of tekort met het
   percentage van de inkomsten, duurste en zuinigste maand; bij een
   onvolledig jaar over welke maanden het gaat.
2. Maandritme: staven Y naast Y−1 per maand; een maand zonder gegevens is
   leeg ("nog geen"), een onvolledige maand ook ("onvolledig"); tooltip
   met beide bedragen.
3. Per hoofdgroep: beide jaren over `common`, het verschil in oranje (meer)
   of blauw (minder), open te klappen per groep (`S.openYearGroups`, eigen
   `data-yeargroup`-handler met focusherstel) naar de categorieën, met
   "Transacties bekijken" per groep. Waarschuwing als een bron later begint
   of eerder eindigt dan de gebruikte vergelijkingsperiode, ook als ze pas in
   het gekozen jaar begint; op basis van de volledige `S.data.sources` en
   `S.data.accounts` (bewust afgesloten rekeningen tellen niet).
4. Inkomsten per bron: per inkomstencategorie (zonder schenkingen) beide
   jaren over `common` en het verschil, in neutrale kleur.
5. Vermogen en hypotheek: rekeningen, overige bezittingen, handmatige
   schulden, restschuld, netto, begin en eind; daaronder afgelost en rente.
   Is de netto aflossing negatief (een correctie verhoogde de restschuld),
   dan staat er een min en een korte uitleg. Link naar Vermogen.
6. Vaste lasten: totaal per maand eind Y tegenover eind Y−1, nieuw, opnieuw
   actief en gestopt (met maand), link naar Vaste lasten; daarnaast *Duurder
   geworden*.
7. Vakanties (vooraf, ter plaatse, totaal) en *Declaraties werkgever* met
   link naar de transacties.
8. Niet meegeteld: uitgesloten uitgaven en ontvangen schenkingen, met link
   naar de uitgesloten posten (`showTx({flow: "excl"})`).
9. Voor de aangifte: vier totalen, elk met een link (rente: naar Vermogen,
   want de rente is berekend en niet geboekt), en de zin dat alleen de
   regels van de Belastingdienst bepalen wat aftrekbaar is.
10. Terugblik: meeste uitgegeven bij, grootste eenmalige uitgaven (zoals
    nu, over `months`), en projecten met hun netto bedrag **binnen** die
    maanden (dezelfde rekenregel als `labelStats()`, dus uitgesloten
    projectuitgaven tellen mee; een project dat het hele jaar doorloopt,
    staat er ook). `labelStats()` zelf blijft ongewijzigd.

Een blok zonder gegevens toont één regel of valt weg; nooit een lege tabel.

**Server (alleen erbij, geen schemawijziging):**

- `mortgage.interest_by_month` en `mortgage.repaid_by_month` (aflossing plus
  `extra`, over de hele looptijd) in `GET /api/data`; zonder leningdelen
  lege objecten. `repay_by_month` en `terms_by_month` en de splitsing
  blijven ongewijzigd.
- `per_year` (keer per jaar, uit `PERIODS`) bij elke vaste last.
- `recurring_year_end`: `{JJJJ: [{key, merchant_key, name, category,
  period, amount, monthly, per_year, active, first, last}]}` voor elk jaar
  vóór dat van de nieuwste gegevens (keuze 8). Alleen de velden die het
  Jaaroverzicht gebruikt.

**Weg uit Trends:** `yearReview()`, *Vergeleken met een jaar eerder*,
`S.reviewYear` en de handler voor `#review-year`. CSS van `table.cmp`,
`.dtrack` en `.dbar` blijft: het Jaaroverzicht gebruikt die.

## Ontwerp #99 Trends

**Horizon** in `#tabctl`: "Trends over: 2 jaar · 5 jaar · Alles"
(knoppen met `aria-pressed`, `S.trendHorizon`, standaard Alles). De
periodekeuze is vanaf nu op Trends verborgen. Het venster loopt tot en met
de laatste volledige maand; minder gegevens dan gekozen → alles wat er is.

**Rekenfuncties:**

- `trendSeries()`: per maand van alle gegevens (t/m de laatste volledige)
  uitgaven, inkomsten en uitgaven per hoofdgroep; een maand binnen de
  gegevens zonder uitgaven telt als 0. Voortschrijdend gemiddelde op maand
  k = som van k−11 t/m k gedeeld door 12; het eerste op de twaalfde maand.
  Eén schuivend venster, niet per maand opnieuw optellen.
- `trendKpis()`: uitgaven, inkomsten en overschot over de laatste 12
  maanden, en de verandering tegenover de 12 aansluitende maanden daarvoor
  (alleen bij minstens 24 maanden).
- `savingsRate()`: `100 × (Σ12 inkomsten − Σ12 uitgaven) / Σ12 inkomsten`,
  `null` bij inkomsten ≤ 0 (de lijn wordt daar onderbroken). Verschil in
  procentpunten met twaalf maanden eerder, berekend vóór het afronden.
- `groupCards()`: per uitgavengroep het bedrag per maand (laatste 12
  maanden / 12), de verandering in procenten ("nieuw" bij een vorige
  periode ≤ 0; "–" onder 24 maanden), het verloop (eigen schaal), het
  aandeel `max(0, groep) / som van de positieve groepen` ("–" bij een
  noemer van 0); gesorteerd op grootte. Een groep die nu 0 of minder is maar
  in de vorige periode uitgaven had, blijft staan, met de gewone procentuele
  verandering (ook onder −100% bij netto terugbetalingen). Per groep de
  categorieën met beide bedragen en het verschil.

**Weergave** (`renderTrends()` opnieuw):

1. *Uitgaven en inkomsten*: drie kerncijfers met verandering, een
   lijngrafiek (inkomsten `--ink`, uitgaven `--exp`), de losse maanden als
   lichte punten, het grijze vlak bij de eerste elf maanden.
2. *Spaarpercentage*: lijn, huidig percentage en verschil met een jaar
   eerder; een nullijn als het percentage negatief wordt.
3. *Hoofdgroepen door de tijd*: kaartjes zoals voorstel A; een gekozen
   kaartje (`S.trendGroup`) toont de categorieën en een link naar de
   transacties (keuze 6).

Tooltips blijven SVG-`<title>` met `.hover` (zoals nu, tot #96). Meer in
oranje, minder in blauw, groepskleuren uit `GROUPS`, `aria-label` op elke
grafiek.

**Weinig gegevens:** onder 12 volledige maanden alleen de losse punten en
een melding; onder 24 geen verandering tegenover een jaar eerder ("–" met
uitleg). Een waarschuwing als een bron binnen de gebruikte maanden later
begint of eerder stopt dan de rest, ook in de maanden vóór de horizon die
het eerste gemiddelde bepalen; een bewust afgesloten bron telt niet.

**Weg:** `barChart()`, `monthSums()`, `S.trendCat`, de handler voor
`#trend-cat` en de oude vergelijkingslogica; ongebruikte CSS (`.bar-inc`,
`.bar-cat`, `.avgline`, …) na controle op gedeelde selectors.

## Omvang

| | #100 | #99 |
|---|---|---|
| `app/static/app.js` | `renderYear()` en rekenfuncties, `networthAt()`, `showTx()`, `render()`, kop, events; `yearReview()` en de vergelijking weg uit Trends | `renderTrends()` opnieuw, rekenfuncties, horizon; oude grafiekfuncties weg |
| `app/static/index.html` | tabblad, sectie, `#tabctl` | — |
| `app/static/style.css` | jaaroverzicht, kop en tabbalk smal, `[hidden]`, donker thema | kaartjes, lijnen, horizon, donker thema |
| `app/app.py` | `interest_by_month`, `repaid_by_month`, `recurring_year_end` | — |
| `app/engine.py` | `per_year` | — |
| tests | `tests/test_jaaroverzicht.py` (nieuw, `jsdriver`), `test_mortgage.py`, `test_recurring.py`, een test voor `recurring_year_end` | `tests/test_trends.py` (nieuw, `jsdriver`) |
| `.github/workflows/controle.yml` | nieuwe testmodule in de job JavaScript (**apart akkoord**) | idem |
| `docs/ui/ontwerpcanvas.md` | — | commit 80560d4 cherry-picken |

Geen schemawijziging, geen omzetting, geen nieuwe dependency; de eigenaar hoeft op
:dev niets te verwachten aan de database. De API krijgt alleen velden
erbij. `README.md` alleen bijwerken als de beschrijving van Trends daar niet
meer klopt.

## Taken

**#100 Jaaroverzicht** (branch `feat/jaaroverzicht`, aangemaakt met
`gh issue develop 100 --base main --name feat/jaaroverzicht --checkout`;
issue toewijzen aan `@me`; dit plan is de eerste commit)

1. [ ] Server: `interest_by_month`, `repaid_by_month`, `per_year`,
   `recurring_year_end`. Tests: sommen gelijk aan `interest_year` en
   `repayment_year`; `per_year` per frequentie; splitsing aan en uit geeft
   dezelfde uitgaven als nu; een extra aflossing en een verhogende
   correctie; een vaste last die in een jaar stopt, een die erbij komt, een
   die opnieuw actief wordt, een rekening die stil ligt (maandelijkse en
   jaarlijkse last), een handmatige keuze, de hypotheeksplitsing aan;
   de tijd van `Store.data()` met 36 en 72 maanden demogegevens vóór en na
   (meten, niet raden).
2. [ ] `networthAt()` uit `renderNetworth()` halen; test dat Vermogen
   dezelfde uitkomst geeft.
3. [ ] `showTx()` en de links in het Overzicht en Trends daarop.
4. [ ] Rekenfuncties van het Jaaroverzicht.
5. [ ] Tabblad, kop met jaarkeuze, `renderYear()` met de tien blokken,
   meldingen, links, eigen handlers; `#tabctl` leeg buiten het tabblad.
6. [ ] Trends: `yearReview()` en *Vergeleken met een jaar eerder* weg; de
   periodekeuze blijft er werken.
7. [ ] Stijl: licht en donker, 390 px zonder horizontaal scrollen van de
   pagina, focusranden.
8. [ ] `tests/test_jaaroverzicht.py` (state per geval opnieuw zetten):
   maanden (lopend jaar, twee onvolledige maanden door een achterlopende
   bron, eerste jaar met gegevens halverwege, jaar zonder volledige maand,
   standaardjaar); vergelijking alleen over `common`; hoofdgroepen en
   inkomsten per bron; tekens (terugboeking, negatieve inkomsten,
   synthetische aflossing telt niet); vermogen begin en eind (rekening,
   bezit, handmatige schuld, nieuw leningdeel, ontbrekend begin);
   rente en aflossing; vaste lasten en duurder geworden uit
   `recurring_year_end`; vakanties (twee opeenvolgend, reis over de
   jaargrens, handmatig ingedeelde post, vooruitbetaling in december);
   declaraties; niet meegeteld; aangifte (Belastingdienst alleen
   ontvangsten); projecten (meerjarig, uitgesloten uitgave, terugbetaling);
   vaste lasten met een andere clusterindeling, een andere frequentie, een
   stilgevallen rekening zonder nieuwe betaling; een bron die pas in het
   gekozen jaar begint; overlappende vakanties en een vakantie over de
   jaargrens; een negatieve netto aflossing;
   `showTx()` zet periode en wist het label; de render met alle tien
   blokken in volgorde, lege blokken zonder tabel; periodekeuze verborgen op
   Jaaroverzicht en zichtbaar op Overzicht en Trends; een lege dataset
   (`.period` en `#tabctl` goed gezet vóór de vroege terugkeer in
   `render()`). De driver deelt één context: elk geval zet `S` en de
   nep-DOM opnieuw.
9. [ ] `controle.yml`: `tests.test_jaaroverzicht` in de job JavaScript
   (apart vragen); controleren dat de module daar echt draait, zonder skips.
10. [ ] Controle: `py_compile`, alle tests, `node --check`; in de browser
    met `tools/demo_data.py --seed 42 --maanden 36 --eind 2026-11-30` plus
    vakantie en hypotheek, en een stand tot halverwege december; de route
    Overzicht → Jaaroverzicht → Trends → Transacties → Overzicht; licht en
    donker, 390 px, geen fouten in de console. Handmatig gecontroleerde
    cijfers van één jaar in de PR-beschrijving.
11. [ ] Canvas: voorstel #100 gelijk houden aan de code.
12. [ ] PR (`Closes #100`), review door Codex volgens de review-werkwijze,
    merge door de eigenaar.

**#99 Trends** (branch `feat/trends-verloop` vanuit issue 99, op `main` na
de merge van #100)

13. [ ] Commit 80560d4 cherry-picken (gesigneerd opnieuw vastleggen).
14. [ ] Horizon in de kop; periodekeuze op Trends verborgen.
15. [ ] Rekenfuncties en `renderTrends()` met de drie blokken.
16. [ ] Oude grafiekfuncties en CSS weg.
17. [ ] `tests/test_trends.py`: gemiddelde tegen een handberekening bij 0,
    1, 11, 12, 13, 23, 24 en 25 maanden; horizon 2/5/alles, minder gegevens
    dan gekozen, oudere gegevens vóór de horizon; spaarpercentage met sterk
    wisselende inkomsten, een maand zonder inkomen, inkomsten ≤ 0 over 12
    maanden; kaartjes (volgorde, aandeel, verandering, "nieuw", −100%);
    meldingen onder 12 en 24 maanden; de onvolledige maand telt niet mee;
    bronwaarschuwing; een negatieve netto-uitgavengroep; periodekeuze
    verborgen op Trends.
18. [ ] `controle.yml`: `tests.test_trends` erbij (apart vragen);
    controleren dat de module daar echt draait, zonder skips.
19. [ ] Controle zoals bij taak 10, ook met `--maanden 72` en met 11 en 23
    maanden; handmatig gecontroleerde cijfers in de PR-beschrijving.
20. [ ] Canvas: voorstel #99 A gelijk houden aan de code.
21. [ ] PR (`Closes #99`), review door Codex, merge door de eigenaar.

Committen en pushen op de topic-branch mag zonder apart akkoord (Robs
doorlopende afspraak); een PR openen, mergen, force-push en verwijderen
vraag ik telkens apart.

## Canvas en nazorg (los van de acceptatie)

- Na de merge van #100: op Ontwikkelversie (main) het Jaaroverzicht nieuw,
  Trends bijgewerkt, de tabbalk in alle schermen.
- Na de merge van #99: Trends, en ook *Instellingen – Categorieën* na #102
  (Robs wens: samen met #99 en #100); titels `– na 1.2.0`. Voorstellen #99
  (A en B) en #100 met artboards naar Archief.
- De branch `docs/canvas-archief-artboards` lokaal en op GitHub verwijderen:
  apart akkoord.

## Risico's

- **Herkenning per jaarultimo kost tijd** bij elke `GET /api/data`: één
  extra run van `find_recurring()` per voorbij jaar (bij zes jaar ruwweg
  3,5 keer zoveel werk als nu voor de vaste lasten). Taak 1 meet het; is het te
  traag, dan alleen de jaren die het Jaaroverzicht nodig heeft (eind Y−1
  en eind Y voor het gekozen jaar) via een aparte route. Dat zou een
  afwijking van het plan zijn; dan vraag ik eerst.
- **Vakanties vooraf** hangt af van een heuristiek: een vlucht voor een
  werkreis of voor een vakantie zonder ingevoerde periode telt bij de
  eerstvolgende vakantie. De uitleg onder de tabel zegt hoe het werkt.
- **Hypotheekrente is berekend,** niet betaald: correcties en afwijkende
  bankberekeningen geven verschillen met het jaaroverzicht van de bank.
- **Vermogen aan het begin van het eerste jaar** is vaak onbekend
  (rekeningsaldo's beginnen bij de eerste transactie); dan "–".
- **Transacties na een link** tonen het hele gekozen jaar, ook een
  onvolledige maand en de uitgesloten posten (keuze 6); bij een vergelijking
  over minder maanden kan dat veel meer zijn dan het bedrag in het blok. De
  tekst bij de link zegt het; de som onderaan kan dus afwijken.
- **Vaste lasten van eerdere jaren** zijn een herberekening met de
  handmatige keuzes van nu, en bedragclusters kunnen tussen jaren anders
  uitvallen; onzekere overeenkomsten blijven daarom buiten nieuw, gestopt en
  duurder.
- **Grootte van `app.js`.** Er komt veel bij; de rekenfuncties staan apart
  en Trends ruimt eigen code op.
- **De JS-tests** draaien in een nep-DOM; zichtbaarheid, focus en
  toetsenbord controleer ik in de browser.

## Review

Codex beoordeelde de eerste versie van dit plan op 24 december 2026 (30
punten, oordeel "herwerken vóór goedkeuring"). Verwerkt: standaardjaar
volgens het issue; de periodekeuze op Trends blijft tot #99; één
hulpfunctie voor links naar Transacties die ook het label wist; vaste
lasten per jaarultimo uit de engine in plaats van een eigen benadering;
meerdere onvolledige maanden en vergelijken over gemeenschappelijke
maanden; bronwaarschuwingen voor begin en einde; aflossing zonder
gegarandeerde gelijkheid met de restschuld; nieuwe hypotheekvelden naast de
bestaande; ontbrekende waarden bij vermogen; geen drempel bij *Duurder
geworden*; vakanties chronologisch en met handmatige posten; één tabel met
rekenregels; Belastingdienst alleen ontvangsten; alle UI-eisen uit het
issue in de weergave; projecten binnen het jaar; randgevallen van
gemiddelden en percentages; eigen handlers; `[hidden]` en smalle kop;
langere demogegevens; canvas en nazorg apart. Niet overgenomen: een
tijdelijke maandgrens voor Transacties (de links gedragen zich als die in
het Overzicht), en de peildatum van de vaste lasten in het jaar van de
nieuwste gegevens (huidige stand, gelijk aan het tabblad Vaste lasten).

Een tweede ronde (25 van 30 punten verwerkt, 5 deels; oordeel "bijna")
accepteerde die twee keuzes, mits de tekst bij de link de maanden noemt en
de peildatum zichtbaar is. Verwerkt: de uitzonderingen in keuze 1;
vakanties over de jaargrens en bij overlap; de uitleg bij links; *Duurder
geworden* alleen bij dezelfde sleutel en frequentie; vaste lasten met
nieuw, opnieuw actief en gestopt, en onzekere overeenkomsten bij een
andere clusterindeling buiten beschouwing; bronwaarschuwing ook bij een
bron die pas in het gekozen jaar begint; aandeel en verandering bij
negatieve groepen; extra tests en meting met 72 maanden. Anders opgelost
dan voorgesteld: in plaats van een regel "45 dagen stil = afgesloten" geldt
bij een voorbij jaareinde 31 december voor alle rekeningen als
referentiedatum (ongeacht de laatste import per rekening); in plaats van een apart
veld voor correcties toont het Jaaroverzicht alleen een negatieve netto
aflossing apart (Codex noemde dat als alternatief).

Een korte derde ronde ging met beide oplossingen akkoord; de nuance over
een stilgevallen import staat nu in keuze 8. Codex staat achter dit plan.

## Acceptatiecriteria

**#100** (uit het issue, aangevuld)
- Het tabblad Jaaroverzicht staat direct na Trends met een eigen
  jaarkeuze (standaard het nieuwste jaar met gegevens); de periodekeuze is
  daar verborgen en werkt elders als voorheen, ook op Trends.
- Alle tien blokken staan er in volgorde, met de onderdelen uit het issue;
  een blok zonder gegevens toont een korte melding of valt weg, zonder lege
  tabellen.
- De vergelijking per hoofdgroep klapt open naar de categorieën en verwijst
  door naar de transacties van dat jaar; vergeleken wordt over dezelfde
  volledige maanden, en die staan erbij.
- Rente en aflossing kloppen met `app/mortgage.py`; het vermogen klopt met
  het tabblad Vermogen; in het lopende jaar is het totaal aan vaste lasten
  gelijk aan het tabblad Vaste lasten.
- *Duurder geworden* toont alleen vaste lasten die in beide jaren voorkomen
  en waarvan het gebruikelijke bedrag is gestegen, met oud en nieuw bedrag.
- Trends bevat geen jaaroverzicht en geen jaar-op-jaarvergelijking meer.
- Bij een onvolledig jaar of een onvolledige bron toont het tabblad een
  melding.
- De tabbladen passen op 390 px zonder dat de pagina horizontaal scrolt;
  licht en donker thema zijn leesbaar.
- Tests voor de nieuwe berekeningen slagen, ook op GitHub en zonder skips.

**#99** (uit het issue, aangevuld)
- Trends toont de drie blokken en niets uit het Overzicht dubbel.
- De horizon werkt; de periodekeuze is op Trends verborgen.
- Gemiddelden en spaarpercentage kloppen met een handberekening; tests
  slagen, ook op GitHub en zonder skips.
- Onder 12 of 24 maanden een begrijpelijke melding in plaats van een lege
  of misleidende grafiek; een ongeldig percentage onderbreekt de lijn.
- Een kaartje toont bedrag per maand, verandering, verloop en aandeel;
  kiezen toont de categorieën en een link naar de transacties.
- Licht en donker thema leesbaar; geen fouten in de console.
