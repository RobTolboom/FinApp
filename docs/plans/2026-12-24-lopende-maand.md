# Plan: lopende maand als onvolledig tonen in het Overzicht (#105)

Datum: 2026-12-24. Ontwerp goedgekeurd op 24 december 2026 op het canvas
*FinApp – Schermen* (*#105 Overzicht – voorstel*, licht en donker).

## Doel

De maandgrafiek in het Overzicht laat nu de lopende maand weg. Daardoor
loopt het overzicht een halve tot een hele maand achter. Voortaan staat de
lopende maand er wel in, herkenbaar als onvolledig. Ze telt niet mee in de
gemiddelden en KPI's.

## Wat er nu gebeurt

- `periodRange()` (`app/static/app.js`) bepaalt de maanden van de periode.
  Een maand telt als compleet als `end_date`, de nieuwste transactie van alle
  bronnen samen (`app.py`, `Store.data`), hooguit twee dagen voor het
  einde van de maand valt. Anders stopt de periode bij de vorige maand. Op
  die berekening draaien de maandgrafiek, de KPI's en *Per hoofdgroep* in
  het Overzicht, en Trends.
- `yearTable()` (*Per kalenderjaar*) heeft een eigen kopie van die
  berekening.
- Transacties toont de lopende maand wel (`txTo`).
- Loopt Amex achter op de bank, dan ziet de app dat niet: `end_date` is de
  nieuwste datum van beide. Alleen de waarschuwing boven het Overzicht
  noemt het.

## Ontwerp (zoals besloten)

- **Compleet tot en met:** een nieuwe functie `coverageEnd()` geeft de
  vroegste laatste datum van de bronnen die je nog gebruikt (bank, Amex),
  en die datum per bron.
  - Een bron telt niet mee als al haar rekeningen zijn afgesloten, of als ze
    meer dan `STALE_DAYS` (45) dagen achterloopt; dan staat er al een
    melding.
  - De berekening gaat per bron en niet per rekening: een spaarrekening met
    één overboeking per maand zou anders elke maand onvolledig maken.
- **`periodRange()`:** gebruikt `coverageEnd()` en geeft ook `partial`
  terug: de maanden na de laatste volledige maand tot het einde van de
  gegevens, of tot het einde van het gekozen jaar. Meestal is dat één maand.
  Loopt een bron een maand achter, dan zijn het er twee.
- **`yearTable()`:** gebruikt dezelfde grens; de eigen kopie van de
  berekening verdwijnt. Wat er in de tabel staat, verandert niet: de
  lopende maand telt niet mee.
- **De grafiek** (`sectionChart`):
  - de onvolledige maanden komen achteraan, als lichtere staaf: 42% in het
    lichte thema, 55% in het donkere, via `--part-opacity`;
  - er komt een gestippelde omtrek om de staaf. Een datum erboven komt er
    niet: tot wanneer de imports lopen, staat al in de kop, en de vorm laat
    zien dat de maand onvolledig is (besloten bij de bouw);
  - de inkomstenlijn loopt gestippeld naar die maand, met een open stip;
  - de legenda krijgt "Onvolledige maand";
  - de tooltip zegt dat de maand onvolledig is en niet meetelt.

  Omtrek en stippellijn leunen niet op kleur.
- **De zin onder de grafiek:** noemt de onvolledige maand, de datum en, bij
  twee bronnen, de datum per bron.
- **Niet meegeteld:** de KPI's, *Per hoofdgroep* en *Per kalenderjaar*
  rekenen zoals nu, zonder de onvolledige maanden.
- **Inkomsten:** zijn er in de lopende maand nog geen inkomsten (het
  salaris komt vaak pas aan het eind), dan duikt de gestippelde lijn naar
  nul. Dat is eerlijk en herkenbaar als onvolledig (besloten).
- **Nog geen volledige maand** in de periode (de eerste weken na de eerste
  import, of een jaar dat net begonnen is): de KPI's en *Per hoofdgroep*
  tonen geen gemiddelden ("–", "Nog geen volledige maand"), de grafiek toont
  de onvolledige maanden licht, en Trends meldt dat het alleen volledige
  maanden toont (besloten na de review).
- **Transacties** volgt de grafiek: de lijst loopt van de eerste maand van
  de periode tot en met de onvolledige maanden. Loopt Amex achter, dan
  begint de lijst dus een maand eerder, net als de grafiek.
- **Ongemoeid:** Trends (wordt in #99 vernieuwd; `partial` laat het
  ongebruikt) en Vaste lasten (geen maandgrafiek).

## Omvang

- `app/static/app.js`: `coverageEnd()`, `periodRange()`, `yearTable()`,
  `renderOverview()` en `sectionChart()`.
- `app/static/style.css`: de stijl voor de onvolledige maand, en
  `--part-opacity` in het donkere thema.
- `tests/test_lopende_maand.py` (nieuw): draait de rekenfuncties uit
  `app.js` met `node`, in een afgeschermde `vm`-context met lege stubs
  voor `document` en `fetch`. Zonder `node` slaat de test zichzelf over.
  De Python-containers in de controle op GitHub hebben geen Node; daarom
  draait de job JavaScript (Ubuntu, met Node en Python) dit testbestand
  apart, met één extra stap in `.github/workflows/controle.yml` (akkoord
  van de eigenaar na de review). Er komt geen dependency bij.
- Geen wijziging aan de database, de API of `app.py`.

## Taken

1. [ ] `coverageEnd()` en de nieuwe `periodRange()`; `yearTable()` op
   dezelfde grens.
2. [ ] Overzicht en grafiek: onvolledige maanden, omtrek, datum,
   gestippelde lijn, open stip, legenda, tooltip en de zin onder de
   grafiek.
3. [ ] Stijl, ook voor het donkere thema.
4. [ ] Tests (`tests/test_lopende_maand.py`):
   - een volledige maand;
   - de lopende maand;
   - bank en Amex tot verschillende datums, ook een hele maand verschil;
   - een afgesloten bron, en een bron die meer dan 45 dagen achterloopt;
   - een spaarrekening met maar één datum per maand;
   - Jaar 2026 tegenover Jaar 2025, en de periode Alles;
   - de KPI-maanden zonder `partial`.
5. [ ] Controle in de browser met demogegevens (tot 17 december en tot
   30 november): licht en donker, 390 px breed, de tooltip, en geen fouten
   in de console.
6. [ ] Canvas: het voorstel gelijk houden aan de code.
7. [ ] PR, review, merge. Daarna Ontwikkelversie (main) bijwerken
   (Overzicht) en het voorstel naar Archief.

## Risico's

- **Een bron met weinig transacties** (een creditcard die je zelden
  gebruikt) heeft een laatste datum die vroeger ligt dan het afschrift.
  Dan staat een maand ten onrechte licht. Beperkt: de tooltip en de zin
  onder de grafiek noemen de datum per bron, en na 45 dagen telt de bron
  niet meer mee.
- **Het Overzicht toont één maand eerder als laatste volledige maand** dan
  nu, als Amex achterloopt. Dat is bedoeld: die maand mist uitgaven.
- **Trends** gebruikt ook `periodRange()`. Het krijgt de nieuwe grens: een
  maand waar Amex nog ontbreekt, telt daar ook niet meer mee. De vorm van
  Trends verandert niet.

## Review

Codex beoordeelde de branch op 24 december 2026 (commit e526f9e). Opgelost:
geen volledige maand in de periode (de onvolledige maand telde dan toch als
volledig, en bij Jaar 2026 begin februari viel januari weg); de grafiek
verdween als alleen de onvolledige maand uitgaven had; de grens per bron
gaat nu uit van de open rekeningen; de zin onder de grafiek zegt alleen
"de lopende maand" als dat klopt; onvolledige maanden in de aria-label; de
legenda volgt `--part-opacity`; de nieuwe tests draaien ook op GitHub; meer
tests, ook voor het Overzicht zelf. Vervallen: de overlap van datumlabels
(het label is weg).

Een tweede review (9f74978 en 9e96225) vond geen blokkerende punten.
Opgelost: een gekozen jaar begint bij je eerste gegevens als die later in
dat jaar liggen, net als Laatste 12 maanden en Alles; eerder telden de lege
maanden daarvoor mee in de gemiddelden (dat deed main ook al). Verder
vullen de testgegevens nu echt een staaf, en de KPI-bedragen worden in het
juiste vak gecontroleerd.

## Acceptatiecriteria

- In het Overzicht staat de lopende maand als laatste staaf, licht, met een
  gestippelde omtrek en een gestippelde inkomstenlijn met een open stip,
  in het lichte en het donkere thema.
- De KPI's, *Per hoofdgroep* en *Per kalenderjaar* zijn gelijk aan nu als
  bank en Amex tot dezelfde datum lopen.
- Loopt een bron achter, dan bepaalt de vroegste datum welke maanden licht
  staan; een afgesloten bron, of een die meer dan 45 dagen achterloopt,
  telt niet mee.
- Alle tests slagen, ook de nieuwe; `node --check` slaagt; geen fouten in
  de console.
