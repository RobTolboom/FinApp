# Eigen herkenningsregels, met regels-editor

Datum: 2026-12-24, herzien na twee onafhankelijke reviews op dezelfde dag
Branch: `feat/eigen-regels`
Status: goedgekeurd op 2026-12-24; de schemawijziging (tabel `own_rules`) wordt apart goedgekeurd
Issue: #50 (vervolg: #103, een eigen regel maken vanuit een transactie)
Vervangt: `docs/plans/2026-11-14-regels-in-database.md` (branch
`feat/regels-in-database`, niet gemerged) en verwerkt de review daarvan in
#50. Sinds dat plan zijn #60/#61 (schemaversie en `MIGRATIONS`) en #95
(vaste categorieën in hoofdgroepen) gemerged; daardoor is een groot deel
ervan achterhaald.
Ontwerp: nog te maken, als voorstel *#50* op het ontwerpcanvas
*FinApp – Schermen* (zie `docs/ui/ontwerpcanvas.md`).

## Doel

Herkenning is nu op twee manieren aan te passen: per transactie
(`tx_overrides`) of per exacte tegenpartij (`merchant_rules`). Wat
ontbreekt, is een regel op tekst: "alles met *X* in de tegenpartij of de
omschrijving is *categorie Y*". Die kan nu alleen in `app/rules.py`, en
daar horen alleen algemene regels; persoonlijke patronen zijn op
2026-11-12 bewust verwijderd. Op de NAS is `app/` bovendien niet
schrijfbaar.

Na dit plan kun je in de app **eigen regels** maken, testen, ordenen en
verwijderen. Ze staan in de eigen database, gaan voor de standaardregels
en zijn zichtbaar in een editor. De bestaande tegenpartij-regels worden in
diezelfde editor zichtbaar en te verwijderen.

## Uitgangspunten

- **De standaardregels blijven code in `app/rules.py`.** Het oude plan
  wilde ze naar JSON en de database verplaatsen, om persoonlijke patronen
  uit de code te houden en aanpassen op de NAS mogelijk te maken. Eigen
  regels in de database lossen beide op. Code houden betekent: geen
  synchronisatie tussen bestand en database (het grootste risico uit het
  oude plan), en `tests/test_categories.py` blijft de regels exact
  bewaken. De categorieën staan sinds #95 al vast in de code.
- **Alleen letterlijk zoeken, geen reguliere expressies.** Een regex kan
  bij opslaan snel zijn en na een latere import of een andere volgorde
  toch vastlopen. Omdat elke `GET /api/data` alle regels draait en de
  regex-engine daarbij de hele Python-interpreter bezet houdt, blokkeert
  dan de hele server, ook de editor waarmee je de regel zou verwijderen.
  Een controle bij opslaan vangt dat niet af. Letterlijk zoeken heeft dat
  risico niet en dekt het meeste gebruik. Regex kan later, met uitvoering
  in een begrensd proces, als daar echt vraag naar is. De tabel houdt
  daarvoor een kolom `mode`.
- **De categorie blijft een afgeleide.** Bij elke `GET /api/data` wordt
  alles opnieuw gecategoriseerd, zoals nu. Een regelwijziging werkt dus
  meteen door in alle transacties, ook in oudere, en verwijderen zet alles
  terug. Tijdelijk bewaren voor snelheid hoort bij #45, niet hier.
- **Een vakantie gaat voor een eigen regel** (besloten op 2026-12-24, na
  het eerste canvasvoorstel). Een eigen regel is algemeen: hij zegt wat
  voor uitgave het is. Een vakantie zegt dat je weg was en is daarmee
  specifieker. Handmatig en een tegenpartij-regel gaan wel voor een
  vakantie: die kies je bij een transactie zelf, en bij een
  tegenpartij-regel vervalt de keuze voor die ene transactie, zodat hij
  anders meteen zou terugspringen. De Amex-correctie raakt een eigen regel
  niet (zie *Redenen*).

## Omvang

### Volgorde van toetsen

In `Categorizer._categorize` (`app/engine.py`); de eerste die past, wint:

1. handmatig per transactie (`tx_overrides`), reden `handmatig`
2. tegenpartij-regel (`merchant_rules`), reden `tegenpartij-regel`
3. eigen rekening of eigen naam (alleen banktransacties van het soort
   overboeking, iDEAL of leeg, zoals nu), reden `eigen rekening` of
   `eigen naam`
4. **eigen regels**, in de volgorde van de lijst, reden `eigen regel`
5. standaardregels uit `rules.py`, reden `standaardregel`
6. terugval (`terugbetaling`, `geen regel`), zoals nu

Daarna de vakantiecontrole in `Categorizer.categorize`: die overschrijft
naast een standaardregel en de terugval nu ook een eigen regel, maar niet
handmatig of een tegenpartij-regel. De volgorde voor de gebruiker is dus:
handmatig > tegenpartij-regel > vakantie > eigen regel > standaardregel.
Zoals nu blijft een vakantie beperkt tot betalingen ter plaatse buiten het
woongebied, in de categorieën van `VACATION_CATS`. Daarna, zoals nu: de
opvang van een onbekende categorie, de Amex-correctie, de
hypotheeksplitsing en de terugkerende lasten in `Store.data`.

### Hoe een eigen regel past

- **Zoektekst**: dezelfde als bij de standaardregels: tegenpartij, één
  spatie, omschrijving. Die opbouw komt in één hulpfunctie die beide
  gebruiken, net als de bepaling van de richting (bedrag boven nul is
  `in`, anders `out`).
- **Vergelijking**: de tekst van de regel komt letterlijk voor in de
  zoektekst. Voor eigen regels worden beide kanten genormaliseerd met
  `" ".join(tekst.casefold().split())`, zodat hoofdletters en een dubbele
  spatie in een bankomschrijving niet uitmaken. De tekst van een regel
  wordt één keer genormaliseerd bij het laden, de zoektekst hooguit één
  keer per transactie per doorloop. Een match over de grens van
  tegenpartij en omschrijving is mogelijk, net als bij de standaardregels.
- **Alleen voor eigen regels.** De hulpfunctie levert de oorspronkelijke
  zoektekst; de standaardregels en de terugval (`geen regel`) blijven
  daarop werken met `re.I`, precies zoals nu. In de database staat de
  tekst zoals de gebruiker hem invoerde, zonder witruimte aan de randen.
- **Voorwaarden**: `source` (`bank`, `amex` of beide) en `sign` (`in`,
  `out` of beide), net als bij de standaardregels.

### Redenen

De reden is ook een stuursignaal. Gecontroleerd in de code:

- `engine.py`, `Categorizer.categorize`: een vakantie overschrijft
  `standaardregel`, `geen regel` en `terugbetaling`, en nu ook `eigen
  regel` (constante `VACATION_REASONS`). Wint de vakantie, dan besliste de
  regel niet: hij telt niet als treffer maar, in de testactie, als
  geblokkeerd.
- `app.py`, `Store.data`: de Amex-correctie slaat nu `handmatig` en
  `eigen regel` (de huidige tekst voor een tegenpartij-regel) over. Dat
  wordt een constante `USER_REASONS = ("handmatig", "tegenpartij-regel",
  "eigen regel")` in `engine.py`; daarmee vallen eigen regels er ook
  onder.
- Andere plekken lezen de reden alleen: `app.py` (aantal transacties per
  vakantie), en `app.js` (het label bij een vakantie, de hovertekst bij de
  categorie, en het selecteren van de transacties van een vakantie). Die
  kijken alleen naar `vakantie: …` en raken niet aan `eigen regel`.

De tegenpartij-regel krijgt de reden `tegenpartij-regel`. Voor de
gebruiker verandert alleen de hovertekst bij de categorie; de reden wordt
niet opgeslagen, dus er is geen omzetting nodig.

### Database

Additieve schemawijziging. Die vraagt aparte goedkeuring volgens
`CLAUDE.md`. Een nieuwe tabel in `SCHEMA`, zonder omzetting in
`MIGRATIONS` en zonder ophoging van `user_version`:

```sql
CREATE TABLE IF NOT EXISTS own_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mode TEXT NOT NULL DEFAULT 'contains',  -- nu alleen 'contains'
    pattern TEXT NOT NULL,
    category TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT '',        -- '', 'bank' of 'amex'
    sign TEXT NOT NULL DEFAULT '',          -- '', 'in' of 'out'
    sort INTEGER NOT NULL
);
```

- `SCHEMA` draait bij elke start, ook bij een database met de actuele
  versie. Een bestaande database krijgt de tabel er dus bij, zonder
  back-up of versieophoging. Een oudere versie van de app negeert hem.
- **Volgorde**: altijd lezen met `ORDER BY sort, id`. Een nieuwe regel komt
  onderaan. Verplaatsen gebeurt onder `self.lock` in één transactie en
  nummert daarna de hele lijst opnieuw (0, 1, 2, …). Bewerken houdt `id`
  en plek. Geen UNIQUE op `sort`.
- Een latere hernoeming van een categorie (een omzetting in `MIGRATIONS`)
  moet ook `own_rules.category` bijwerken. Dat komt in `CONTRIBUTING.md`
  bij de uitleg over omzettingen.

### Validatie

Eén functie, `validate_own_rule(rule, catalog)`, gebruikt bij toevoegen,
bewerken, testen én laden. Ze controleert:

- de JSON-typen: tekst voor `pattern`, `category`, `source`, `sign`,
  `mode`;
- `mode` is `contains`; `source` is `''`, `bank` of `amex`; `sign` is
  `''`, `in` of `out`;
- `pattern` heeft na normaliseren minstens 2 en hooguit 100 tekens
  (en de ingevoerde tekst hooguit 400);
- `category` staat in de catalogus van `Store.catalog(c)` (standaard plus
  eigen) en is geen categorie uit `TX_ONLY`: *Declaraties werkgever* geldt
  alleen per transactie, net als bij tegenpartij-regels.

Een fout geeft een `ValueError` met een Nederlandse melding. Er wordt dan
niets opgeslagen.

Bij laden wordt een rij die niet door de validatie komt (bijvoorbeeld een
categorie die er niet meer is), overgeslagen bij het categoriseren, maar
niet gewijzigd of verwijderd. De editor toont hem met `valid: false` en de
melding, zodat je hem kunt aanpassen of verwijderen.

De categorieën die een eigen regel mag kiezen, geeft de server mee
(`rule_categories`), zodat `app.js` `TX_ONLY` niet dupliceert.

### Eén gedeelde categorisering

De stappen van categoriseren tot en met de Amex-correctie komen uit
`Store.data` in één functie, bijvoorbeeld
`Store._categorize_all(txs, cats, st, tx_ov, m_rules, own_rules,
vacations)`. Elke aanroep maakt een eigen `Categorizer` en roept daarop
`prepare()` aan. Ze geeft terug: per `uid` de categorie, de reden en, als
een eigen of tegenpartij-regel won, welke (`rule_id` of `merchant_key`),
plus de woongebiedinformatie die `Store.data` nu uit de `Categorizer`
haalt (`home`).

- `Store.data` gebruikt haar, zodat er voor de normale weergave niets
  verandert. `Store.data` blijft zelf verantwoordelijk voor wat daarna
  komt: soort, `excluded_by_category`, `excluded`, labels,
  `has_merchant_rule`, de hypotheeksplitsing en de vaste lasten.
- De testactie gebruikt haar twee keer, op kopieën van de transacties,
  vóór de hypotheeksplitsing. `prepare()` hangt niet af van regels, dus
  beide doorlopen leren dezelfde thuisplaatsen; twee keer voorbereiden
  houdt het eenvoudig en kost naar verwachting weinig (niet gemeten).

### Treffers en testen

Begrippen, overal hetzelfde:

- **Treffer**: de regel wint voor een transactie. Per transactie wint
  hooguit één regel; bij twee eigen regels met dezelfde tekst krijgt
  alleen de bovenste de treffers.
- **Geblokkeerd**: de regel past (tekst, bron en richting), maar iets
  eerder in de volgorde wint: handmatig, een tegenpartij-regel, eigen
  rekening of eigen naam, of een eigen regel hoger in de lijst.
- **Gewijzigd** (alleen bij testen): de uiteindelijke categorie verschilt
  tussen de huidige regels en de voorgestelde.

Geteld wordt op geïmporteerde transacties, vóór de hypotheeksplitsing; de
aflossingsregels die de splitsing toevoegt, tellen niet mee.

`GET /api/data` levert per eigen regel en per tegenpartij-regel het aantal
treffers. Dat komt uit de categorisering zelf; bij `GET /api/data` worden
geen regels extra getoetst.

Voor *geblokkeerd* toetst de testactie de voorgestelde regel daarnaast
zelfstandig (tekst, bron en richting) op alle geïmporteerde transacties.
Een transactie die past, maar waarvoor de regel in het nieuwe scenario
niet wint, is geblokkeerd. Zo geldt: passend = treffers + geblokkeerd. Het
aantal gewijzigde transacties staat daar los van en kan bij bewerken groter
zijn dan het aantal treffers.

De testactie vergelijkt twee lijsten van eigen regels:

- **toevoegen**: de opgeslagen regels, tegenover dezelfde regels met de
  nieuwe onderaan;
- **bewerken**: de opgeslagen regels, tegenover dezelfde lijst met de
  bewerkte regel op dezelfde plek. Transacties die de oude versie wel en
  de nieuwe niet meer pakt, tellen ook mee als ze van categorie veranderen.

Ze geeft terug:

- het aantal gewijzigde transacties en de eerste 10 daarvan, gesorteerd
  op `date DESC, uid`: datum, tegenpartij, het oorspronkelijke bedrag,
  oude categorie en reden, nieuwe categorie en reden;
- het aantal treffers en het aantal geblokkeerde transacties voor de
  voorgestelde regel. Een treffer met dezelfde categorie als voorheen telt
  dus wel als treffer, niet als gewijzigd.

De testactie schrijft niets in de database, ook niet tijdelijk.

De editor zegt erbij dat een andere categorie ook doorwerkt in de vaste
lasten, de gemiddelden en de hypotheeksplitsing; die worden niet
apart gesimuleerd.

### API

- `GET /api/data` levert:
  - `own_rules`: per regel `id`, `mode`, `pattern`, `category`, `source`,
    `sign`, `sort`, `hits`, `valid` en bij ongeldig `error`;
  - `merchant_rules`: per regel `key`, `category`, `hits` en een
    leesbare tegenpartij uit de nieuwste transactie met die sleutel, of
    een neutrale tekst als die er niet is. Ook regels zonder transacties
    staan erin. De sleutel zelf wordt niet getoond;
  - `rule_categories`: de namen die een eigen regel mag kiezen.
- `POST /api/rules` met `action`:
  - `add` en `update` (met `id`): valideren, dan opslaan;
  - `delete` (met `id`);
  - `move` (met `id` en `to`: `up`, `down`, `first` of `last`); voorbij
    de rand doet niets;
  - `test` (met de regel en optioneel `id` bij bewerken);
  - `delete_merchant` (met `key`): een rechtstreekse `DELETE` op die
    sleutel in `merchant_rules`. Handmatige keuzes (`tx_overrides`)
    blijven staan; dat is bewust anders dan `Store.categorize`, dat bij
    een tegenpartij-keuze ook de keuze op die ene transactie wist.
- Een onbekende `action`, een onbekende `id` of een verkeerd type geeft
  400 met een Nederlandse melding. Alleen geparametriseerde SQL.
- Alleen `/api/rules` krijgt een grens van 64 KiB, vóór het lezen van de
  body. Alle andere routes houden de huidige grens van 50 MiB; bulklabels
  sturen lange lijsten met `uid`'s mee. Voor `/api/rules` wordt eerst
  gecontroleerd dat `Content-Length` een geldig, niet-negatief getal is.

### Regels-editor

Een nieuwe subtab **Regels** in Instellingen, tussen Categorieën en
Opslag. Het precieze scherm komt eerst op het ontwerpcanvas; deze punten
liggen vast:

- **Eigen regels**: een lijst met volgnummer, tekst, categorie,
  voorwaarden (alleen bank of Amex, alleen af of bij), het aantal treffers
  en de knoppen omhoog, omlaag, eerste, laatste, bewerken en verwijderen.
  Geen slepen: knoppen werken ook met het toetsenbord en op een telefoon
  (#44, #23). Een ongeldige regel staat er gemarkeerd tussen, met de
  melding.
- **Regel toevoegen of bewerken**: het tekstveld ("tegenpartij of
  omschrijving bevat"), categorie, richting (af, bij of beide) en bron
  (bank, Amex of beide). Het formulier staat onder de lijst en is dicht
  tot je op **Regel toevoegen** of bij een regel op **bewerken** drukt; na
  opslaan of annuleren gaat het weer dicht (besloten op 2026-12-24). De
  knop **Testen** toont het resultaat van `test`. Opslaan kan ook zonder
  testen.
- **Tegenpartij-regels**: de bestaande `merchant_rules` met tegenpartij,
  categorie en aantal transacties, met de knop verwijderen. Omzetten naar
  een eigen regel komt er niet: bij incasso's bestaat de sleutel uit
  incassant en machtiging, waar geen tekst bij hoort.
- **Standaardregels**: een korte uitleg dat ze in `rules.py` staan en dat
  eigen regels voorgaan; geen lijst. De uitleg over herkenningsregels
  verhuist van Categorieën naar deze subtab.
- Alle tekst uit de database komt in het scherm via `esc()`. Geen inline
  event-handlers; de bestaande manier van event-delegatie in `app.js`.

### Buiten de omvang

- **Reguliere expressies** in eigen regels. Zie *Uitgangspunten*.
- **Standaardregels uitzetten.** Dat vraagt een vaste id per regel in
  `rules.py`. Met een eigen regel kun je wel specifieke gevallen van een
  standaardregel voorrang geven, omdat die voorgaat. Een standaardregel met
  alternatieven of woordgrenzen is met één letterlijke regel niet volledig
  te vervangen.
- **Een eigen regel maken vanuit een transactie**: #103.
- **Categorieën bewerken**: ligt sinds #95 vast in de code.
- **De standaardset opschonen**: al gedaan op 2026-11-12 en bij #95.
- **Snelheid** van `GET /api/data`: #45.
- **Het hypotheekpatroon** (Instellingen, Hypotheek) is een regex die de
  gebruiker zelf kiest en die bij elke `GET /api/data` draait. Dat heeft
  hetzelfde risico als hierboven en bestaat al. Het krijgt een eigen
  issue.

## Takenlijst

Eén branch en één pull request, in kleine commits. Het scherm volgt na
een canvasronde.

1. [x] Eerst de regressietest *gelijk gedrag* (zie *Testen*), geschreven
       en groen tegen de huidige code, vóór enige wijziging in `engine.py`
       of `app.py`.
2. [x] `app/engine.py`: hulpfunctie voor zoektekst en richting;
       normaliseren; eigen regels in `Categorizer`; per transactie de
       winnende regel bijhouden; `USER_REASONS`; reden
       `tegenpartij-regel`.
3. [x] `app/app.py`: tabel `own_rules` in `SCHEMA`; `validate_own_rule`;
       `_categorize_all` uit `Store.data`; Amex-correctie via
       `USER_REASONS`; `own_rules`, `merchant_rules` en `rule_categories`
       in de uitvoer; route `POST /api/rules` met de acties en de
       verzoekgrens.
4. [x] De overige tests (zie *Testen*).
5. [x] Voorstel *#50* op het ontwerpcanvas: de subtab Regels met de
       blokken hierboven, met verzonnen gegevens. Wachten op akkoord van
       de eigenaar.
6. [x] `app/static/app.js` en `style.css`: de subtab Regels volgens het
       goedgekeurde ontwerp.
7. [x] `CONTRIBUTING.md`: een hernoeming werkt ook `own_rules` bij;
       persoonlijke herkenning hoort in een eigen regel, niet in
       `rules.py`. `README.md` en `CLAUDE.md`: de zinnen die alleen
       tegenpartij-regels noemen als plek voor eigen herkenning.
8. [x] Het issue voor het hypotheekpatroon aanmaken (#104).
9. [x] Controles: `py_compile`, alle tests, de app met een wegwerpdatabase
       en de nepdata uit `tools/demo_data.py` in de browser.

## Testen

Automatisch, in `tests/test_own_rules.py`, met een vaste seed en
einddatum voor de nepdata en vergelijking per `uid`:

- **Gelijk gedrag** (de eerste taak): zonder eigen regels geeft de
  volledige `Store.data` per `uid` dezelfde categorie, soort,
  `excluded_by_category` en `excluded` als voor de wijziging, ook voor de
  categorie die automatisch buiten de gemiddelden valt
  (`EXCLUDE_FROM_AVERAGES`); alleen de reden van tegenpartij-regels
  verandert. Met nepdata die ook Unicode en dubbele witruimte in
  omschrijvingen bevat, zodat zichtbaar is dat de standaardregels niet op
  genormaliseerde tekst gaan werken.
- **Volgorde**: handmatig > tegenpartij-regel > eigen rekening en eigen
  naam > eigen regel > standaardregel; binnen de eigen regels wint de
  bovenste; twee regels met dezelfde tekst: alleen de bovenste krijgt
  treffers.
- **Passen**: hoofdletters en dubbele spaties maken niet uit; tekens als
  `.`, `+`, `(` en `\` zoeken letterlijk; een match over de grens van
  tegenpartij en omschrijving; `source` en `sign`; bedrag nul telt als
  `out`.
- **Vakantie en Amex**: een vakantie gaat voor een eigen regel naar een
  categorie uit `VACATION_CATS` (geen treffer, wel geblokkeerd), laat een
  eigen regel naar een andere categorie of buiten de vakantie staan, en
  wijkt voor handmatig en een tegenpartij-regel; een
  buiten de vakantie geleerde thuisplaats geeft in de testactie en in
  `Store.data` dezelfde uitkomst; een eigen regel naar *Creditcard
  aflossing* blijft staan voor, op en na de grensdatum van de
  Amex-correctie.
- **Hypotheek en vaste lasten**: een eigen regel die een betaling wel of
  niet *Huur & hypotheek* maakt, splitst wel of niet, zonder dubbele
  treffers en met het oorspronkelijke bedrag in de testactie; een eigen
  regel die een reeks een overboeking maakt, haalt hem uit de vaste
  lasten; verwijderen zet alles terug.
- **Validatie**: lege of te korte tekst, te lang, onbekende categorie, een
  `TX_ONLY`-categorie, ongeldige `mode`, `source` of `sign`, verkeerde
  JSON-typen, een onbekende `action` of `id`. Verzoekgrens op
  `/api/rules`: precies 65.536 bytes gaat door, 65.537 niet, een negatieve
  of ongeldige `Content-Length` geeft 400; een bulklabel-verzoek groter dan
  64 KiB werkt nog.
- **Ongeldige opgeslagen regel**: `Store.data` blijft werken, de regel
  wordt overgeslagen, gemeld en blijft te bewerken en te verwijderen.
- **Volgorde wijzigen**: `move` in alle richtingen en aan de randen,
  `delete`, `update` houdt de plek, opnieuw nummeren.
- **Testactie**: bij toevoegen en bij bewerken (ook een kleiner bereik);
  passend = treffers + geblokkeerd; na opslaan geeft `Store.data` per
  geïmporteerde `uid` de voorspelde categorie en reden;
  treffer zonder wijziging; geblokkeerd door eigen rekening of
  tegenpartij-regel; meer dan 10 wijzigingen geeft het juiste totaal en
  de eerste 10 op `date DESC, uid`; de database is na afloop ongewijzigd.
- **Tegenpartij-regels**: `delete_merchant` verwijdert alleen die
  sleutel; een handmatige keuze op een transactie van die tegenpartij
  blijft staan; een regel zonder transacties staat in de lijst met 0
  treffers.
- **Schema** (in `tests/test_migrations.py`): een database met de
  actuele versie zonder `own_rules` krijgt de tabel bij het openen,
  `user_version` blijft gelijk, er komt geen back-up, bestaande gegevens
  blijven, en eigen regels blijven bewaard na een tweede start.
- **Schermtekst**: een regel met `<`, `&`, aanhalingstekens en een
  backslash komt ongewijzigd terug uit de API (de weergave via `esc()`
  wordt met de hand gecontroleerd).

Met de hand, met een wegwerpdatabase: een nieuwe database; een database
van de huidige versie (start zonder handwerk); regel toevoegen, testen,
verplaatsen, bewerken en verwijderen; een tegenpartij-regel verwijderen;
een regel met HTML-tekens in het scherm; de subtab met alleen het
toetsenbord.

## Risico's

- **Schemawijziging.** Additief, alleen een nieuwe tabel. Vraagt aparte
  goedkeuring.
- **De categorisering uit `Store.data` halen.** Een fout daar verandert
  alle categorieën. Daarom eerst de test *gelijk gedrag* (per `uid`, over
  de volledige `Store.data`), dan pas de eigen regels.
- **Gewijzigde reden voor tegenpartij-regels.** Gezocht in `app/` en
  `tests/`: alleen de Amex-correctie gebruikt de tekst `eigen regel`.
- **Een eigen regel die te breed is**, verandert ongemerkt veel
  transacties. De minimale lengte, de testknop en het aantal treffers in
  de lijst maken dat zichtbaar; verwijderen zet alles terug.
- **Prestaties.** Letterlijk zoeken heeft geen risico op vastlopen. Het
  werk groeit met het aantal transacties maal het aantal regels; bij
  tientallen eigen regels en enkele duizenden transacties is de
  verwachting dat het weinig toevoegt aan wat de standaardregels nu al
  kosten. Dat is een inschatting, niet gemeten; verdere versnelling hoort
  bij #45. De testactie
  doet twee volledige doorlopen; dat is een expliciete knop, geen gewoon
  verzoek.

## Acceptatiecriteria

- Eigen regels kunnen worden toegevoegd, getest, bewerkt, verplaatst en
  verwijderd, en gaan voor de standaardregels.
- Een handmatige keuze, een tegenpartij-regel en eigen rekening of naam
  gaan voor een eigen regel; een vakantie gaat voor een eigen regel,
  zoals voor een standaardregel; de Amex-correctie laat een eigen regel
  staan.
- Testen toont hoeveel transacties van categorie veranderen, met de eerste
  10, plus het aantal treffers en geblokkeerde transacties, zonder iets
  op te slaan. Bij verder ongewijzigde gegevens komen de voorspelde
  categorie en reden per geïmporteerde `uid` overeen met `Store.data` na
  opslaan; de aflossingsregels van de hypotheeksplitsing tellen daarbij
  niet mee.
- Ongeldige invoer geeft een duidelijke Nederlandse melding en wordt niet
  opgeslagen; een ongeldige opgeslagen regel breekt de app niet.
- Tegenpartij-regels zijn zichtbaar en te verwijderen, zonder dat
  handmatige keuzes verdwijnen.
- Een bestaande database start zonder handwerk; zonder eigen regels
  verandert geen enkele categorie.
- Op de NAS (`app/` alleen-lezen) werkt de editor.
- `rules.py` krijgt geen nieuwe patronen; alle tests slagen.
