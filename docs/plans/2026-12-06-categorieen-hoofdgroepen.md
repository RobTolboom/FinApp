# Vaste categorieën indelen in hoofdgroepen

Datum: 2026-12-06
Branch: `feat/categorieen-hoofdgroepen`
Status: voorstel, nog niet goedgekeurd
Issue: #95 (zie ook #41 en #50)
Ontwerp: voorstel *#95* op het ontwerpcanvas *FinApp – Schermen* (volgt)

## Doel

De 38 categorieën staan nu in één platte lijst. Na dit plan horen ze bij
12 hoofdgroepen, met 53 categorieën. Het overzicht, de grafieken en de
keuzelijsten tonen standaard de hoofdgroepen; daaronder kun je uitklappen.

Besloten met de eigenaar op 2026-12-06:

- **Twee niveaus.** Een transactie hoort altijd bij een categorie; de
  hoofdgroep is een optelling.
- **Eén soort per hoofdgroep**: uitgaven, inkomsten of overboekingen.
- **Categorieën liggen vast in de code.** Ze zijn niet bewerkbaar in de
  app. Wat niet past, wordt *Overig*. Een ontbrekende categorie vraag je aan
  met een issue. De knop "Categorie toevoegen" verdwijnt.
- **Zelf toegevoegde categorieën blijven werken** en komen in de hoofdgroep
  die bij hun soort past.
- **Eenmalig opnieuw beginnen** met de lijst met categorieën, via een
  omzetting in `MIGRATIONS`, niet via `RENAMES`. Handmatige keuzes en
  tegenpartij-regels worden daarbij omgezet, niet weggegooid.
- **Rente & dividend** komt erbij, zonder herkenningsregel.
- **Eén categorie voor creditcards**: de ongespecificeerde uitgaven van
  ICS en Amex komen samen in *Creditcard (ongespecificeerd)*.

## Indeling

→ hernoemd, ✂ nieuw door een bestaande regel te splitsen.

| Hoofdgroep | Soort | Categorieën |
|---|---|---|
| Wonen | uitgave | Huur & hypotheek (→ *Wonen*) · VvE & servicekosten ✂ · Energie (→ *Energie & water*) · Water ✂ · Telecom & internet · Gemeentelijke belastingen ✂ · Huis & tuin |
| Vervoer | uitgave | Laden & tanken ✂ · Parkeren ✂ · Auto & onderhoud (→ *Auto, laden & parkeren*) · Openbaar vervoer & taxi (→ *Openbaar vervoer*) |
| Huishouden | uitgave | Boodschappen · Persoonlijke verzorging · Huisdieren |
| Zorg | uitgave | Zorgverzekering ✂ · Zorgkosten (→ *Zorg & apotheek*) · Tandarts ✂ · Brillen & lenzen ✂ |
| Media & software | uitgave | Software & apps (→ *Software & abonnementen*) · Streaming (→ *Streaming & media*) · Kranten & tijdschriften ✂ · Boeken & luisterboeken ✂ |
| Vrije tijd | uitgave | Uit eten & drinken (→ *Horeca & uit eten*) · Bezorging & afhaal ✂ · Cultuur & uitjes · Sport & wellness · Hobby & spellen |
| Vakantie | uitgave | Reizen ✂ · Overnachtingen ✂ · Uitgaven op vakantie (→ *Reizen & vakantie*) |
| Financieel | uitgave | Verzekeringen · Leningen & studieschuld · Belastingen & overheid · Bank- & kaartkosten |
| Overige uitgaven | uitgave | Winkelen · Cadeaus & attenties · Goede doelen (→ *Loterijen & goede doelen*) · Loterijen ✂ · Beroep & lidmaatschappen |
| Niet ingedeeld | uitgave | Overig · Betalingen aan personen · Contant geld · Creditcard (ongespecificeerd) (→ *Creditcard ICS* en *Creditcard Amex (ongespecificeerd)*) |
| Inkomsten | inkomsten | Salaris · Belastingdienst & toeslagen ✂ · Rente & dividend · Terugbetalingen (Tikkie e.d.) · Schenkingen & giften · Overige inkomsten |
| Overboekingen | overboeking | Interne overboeking · Creditcard aflossing · Sparen & beleggen (→ *Vermogen & beleggen*) · Aflossing hypotheek |

Zelf toegevoegde categorieën: een uitgave komt in *Overige uitgaven*,
inkomsten in *Inkomsten*, een overboeking in *Overboekingen*.

## Omvang

### Categorieën in de code (`app/rules.py`)

- Nieuw: `GROUPS`, de hoofdgroepen in volgorde, met soort en basiskleur.
- `CATEGORIES` wordt `(naam, hoofdgroep, kleur)`; de soort volgt uit de
  hoofdgroep. De kleur van een categorie is een tint van de kleur van haar
  hoofdgroep. De definitieve kleuren worden op het canvas gekozen.
- `RENAMES` en `EXCLUDE_FROM_AVERAGES` blijven zoals ze zijn.

### Kleur, soort en volgorde uit de code

Nu zet de app bij de start ontbrekende standaardcategorieën in de tabel
`categories`, met kleur, soort en volgorde. Daarna leest hij ze uit de
database, dus een wijziging in de code komt bij bestaande installaties
nooit aan. Dat wordt:

- standaardcategorieën komen bij het laden altijd uit de code;
- de tabel `categories` bevat alleen nog zelf toegevoegde categorieën;
- `GET /api/data` levert per categorie ook `group`, en apart `groups`
  (naam, soort, kleur, volgorde).

Daarvoor is geen nieuwe kolom nodig.

### Omzetting 2 in `MIGRATIONS` (`app/app.py`)

Eén keer, met de automatische back-up vooraf:

1. In `tx_overrides` en `merchant_rules` de dertien oude namen omzetten
   naar hun nieuwe naam (de tabel hieronder).
2. Uit `categories` alle 38 oude standaardcategorieën verwijderen, en ook
   rijen met de naam van een nieuwe standaardcategorie (die komt voortaan
   uit de code). Wat overblijft zijn de zelf toegevoegde categorieën.

De lijsten staan bevroren in de omzetting zelf. Ze verwijzen niet naar
`rules.py`, want die verandert later en de omzetting mag nooit meer
veranderen.

| Oud | Nieuw |
|---|---|
| Wonen | Huur & hypotheek |
| Energie & water | Energie |
| Auto, laden & parkeren | Auto & onderhoud |
| Openbaar vervoer | Openbaar vervoer & taxi |
| Zorg & apotheek | Zorgkosten |
| Software & abonnementen | Software & apps |
| Streaming & media | Streaming |
| Horeca & uit eten | Uit eten & drinken |
| Reizen & vakantie | Uitgaven op vakantie |
| Loterijen & goede doelen | Goede doelen |
| Vermogen & beleggen | Sparen & beleggen |
| Creditcard ICS (ongespecificeerd) | Creditcard (ongespecificeerd) |
| Creditcard Amex (ongespecificeerd) | Creditcard (ongespecificeerd) |

Voor een nieuwe database verandert er niets: die krijgt meteen de laatste
versie en de standaardcategorieën uit de code.

### Herkenningsregels splitsen (`app/rules.py`)

Alleen patronen die er al staan, worden verdeeld; er komen geen nieuwe
patronen bij. Waar de volgorde ertoe doet, komt de nauwere regel eerst.

| Oude regel | Wordt |
|---|---|
| Wonen | *Huur & hypotheek* (HYPOTHE, HUUR, WONINGCORPORATIE); *VvE & servicekosten* (VVE, VERENIGING VAN EIGENAARS, SERVICEKOSTEN); verhuizen naar *Huis & tuin* |
| Energie & water | *Energie* (energieleveranciers); *Water* (drinkwaterbedrijven) |
| Belastingen & overheid | *Gemeentelijke belastingen* (gemeente, waterschap, belastingsamenwerkingen) vóór de algemene regel, die *Belastingen & overheid* blijft |
| Verzekeringen | *Zorgverzekering* (zorgverzekeraars, ook de vroege regel voor ONVZ); de rest blijft *Verzekeringen* |
| Zorg & apotheek | *Tandarts*; *Brillen & lenzen* (opticiens, lenzenwinkels); de rest *Zorgkosten* |
| Auto, laden & parkeren | *Laden & tanken*; *Parkeren*; dealers, lease en motorrijtuigenbelasting *Auto & onderhoud* |
| Streaming & media | *Kranten & tijdschriften*; *Boeken & luisterboeken*; de rest *Streaming* |
| Horeca & uit eten | *Bezorging & afhaal* (bezorgdiensten) vóór *Uit eten & drinken* |
| Reizen & vakantie | *Reizen* (vervoer, reisorganisaties); *Overnachtingen* (hotels, verhuurplatforms) |
| Loterijen & goede doelen | *Loterijen*; de rest en het vangnet voor stichtingen *Goede doelen* |
| Creditcard ICS (ongespecificeerd) | *Creditcard (ongespecificeerd)* |
| Belastingdienst, bijgeschreven | *Belastingdienst & toeslagen* in plaats van *Overige inkomsten* |
| overige | alleen de nieuwe naam |

De indeling per patroon staat in de beschrijving van de pull request.
Twijfelgevallen (bijvoorbeeld een merk dat zowel laadpalen als auto's
verkoopt) gaan naar de bredere categorie en worden daar genoemd.

### Namen die vast in de code staan

- `app/app.py`: de hypotheeksplitsing zoekt op *Wonen* → *Huur & hypotheek*,
  ook in de docstring. Amex-aflossingen zonder Amex-gegevens gaan naar
  *Creditcard (ongespecificeerd)* in plaats van *Creditcard Amex
  (ongespecificeerd)*; de reden "geen Amex-gegevens voor deze periode"
  blijft, zodat je nog ziet om welke kaart het gaat.
- `app/engine.py`: `travel_cat` wordt *Uitgaven op vakantie*.
  `VACATION_CATS` krijgt de nieuwe namen met dezelfde betekenis: Overig,
  Uit eten & drinken, Boodschappen, Cultuur & uitjes, Openbaar vervoer &
  taxi, Laden & tanken, Parkeren, Auto & onderhoud, Persoonlijke
  verzorging, Contant geld, Sport & wellness.
- `app/static/app.js`: de trendgrafiek slaat standaard *Huur & hypotheek*
  over in plaats van *Wonen*; de uitleg bij de hypotheeksplitsing noemt
  *Huur & hypotheek*.
- `tools/telling.py`: de vakantietelling gebruikt de nieuwe naam. Bij
  `--vergelijk` met een telling van vóór de indeling worden de nieuwe
  categorieën teruggeteld naar hun oude categorie, zodat je op je eigen
  database kunt zien dat er alleen verdeeld is en niets verschoven.

### Weergave (`app/static/app.js`, `style.css`)

Eerst als voorstel op het canvas, daarna bouwen. Uitgangspunten:

- **Overzicht, lijst per hoofdgroep**: per hoofdgroep één regel met het
  totaal, standaard ingeklapt. De balk van een hoofdgroep loopt tot de
  grootste groep en is verdeeld in de tinten van haar categorieën.
  Uitklappen toont de categorieën met geld erin, elk met een dun balkje en
  een percentage voor het aandeel binnen de groep (onder 1%: "<1%").
  Daaronder een apart blok Inkomsten met een eigen balkschaal, dat niet bij
  de uitgaven optelt.
- **Uitgaven en inkomsten per maand** (voorstel B2, gekozen op
  2026-12-06): de staaf per maand wordt gestapeld per hoofdgroep in plaats
  van vast/variabel; de vaste lasten staan al in de KPI's erboven. 1 px
  witte naad tussen de segmenten. De inkomsten lopen als lijn van 2 px met een
  stip per maand over de staven. Lijn, stip en de kleur van Inkomsten in
  de lijst gebruiken de tekstkleur van het thema (`--ink`), de rand van de
  stip de kleur van het paneel (`--panel`); zo blijven ze zichtbaar in het
  lichte en het donkere thema. De staafkleuren zijn in beide thema's gelijk. Ligt de lijn
  boven de staaf, dan was er geld over. De tooltip blijft in deze pull request een
  SVG-`title` (per maand de bedragen per hoofdgroep, de inkomsten en het
  overschot); een eigen tooltip voor de hele app volgt in #96.
- **Palet "Diep fjord"** (gekozen op 2026-12-06 uit zeven opties op het
  canvas; voorgesteld door Codex, nagerekend): koele petrol-, blauw- en
  iristinten met zacht goud voor Vakantie, passend bij het accent van de
  app. Van onder naar boven in de staaf: Wonen `#007798`, Zorg `#78B2EA`,
  Financieel `#656970` (grijs), Media & software `#A291DA`, Huishouden
  `#00889E`, Vervoer `#B792D5`, Vrije tijd `#5968AC`, Vakantie `#C6AD5C`,
  Overige uitgaven `#7665A7`, Niet ingedeeld `#9FA4AB` (grijs). Inkomsten
  in de tekstkleur van het thema (zie hierboven) en Overboekingen
  `#2F6F5E` (alleen in lijsten).
  Gecontroleerd op kleurenblindheid tussen buren in de staaf: slechtste
  paar ΔE 10,2 bij protanopie (norm ≥ 8), bij normaal zicht ≥ 18. Vier
  kleuren halen geen 3:1 tegen wit; de bedragen staan daarom altijd ook als
  tekst in de lijst ernaast. Categorieën krijgen tinten van hun groepskleur
  (tot 55% gemengd met wit).
- **Kleur van overschot en vaste lasten** (gekozen op 2026-12-06): de KPI
  *Vaste lasten per maand* verliest het accentgroen (`kpi accent`); dat
  hoorde bij de groene staafdelen voor vaste lasten, die in B2 verdwijnen.
  In de KPI's staat een overschot als bedrag in `--pos`, zonder teken. Bij
  een tekort wordt het label *Gem. tekort per maand* (Overzicht) of
  *Tekort* (Trends) en staat het bedrag zonder minteken in `--neg`; zo
  hangt de betekenis niet alleen aan de kleur. In de jaartabel op het
  Overzicht, waar de kolomkop vast is, staat een tekort als "−bedrag" in
  `--neg`. Dit gaat met een eigen klasse (niet `.neg`, want die geldt ook
  voor gewone afschrijvingen bij Transacties), op `app.js:250`, `:307` en
  `:461`. Beide kleuren hebben al een variant in
  het donkere thema. Het accentgroen bij Vermogen en Vaste lasten blijft.
- **Trends**: in de keuzelijst de hoofdgroepen als `optgroup`, en een
  hoofdgroep zelf ook te kiezen.
- **Transacties**: de keuzelijst per transactie en het filter gegroepeerd
  met `optgroup`; het filter kan ook op een hele hoofdgroep.
- **Instellingen › Categorieën**: de indeling alleen-lezen, met kleur en
  soort, en de zin dat je een ontbrekende categorie via een issue aanvraagt.
  Het formulier "Categorie toevoegen" verdwijnt, en daarmee de route
  `POST /api/categories` en `Store.add_category`.

## Takenlijst

- [ ] `app/rules.py`: `GROUPS`, `CATEGORIES` met hoofdgroep, regels
      gesplitst en hernoemd.
- [ ] `app/app.py`: omzetting 2, standaardcategorieën uit de code laden,
      `group` en `groups` in `GET /api/data`, de toevoeging aan
      `categories` bij de start weg, `add_category` en de route weg,
      hypotheeksplitsing.
- [ ] `app/engine.py`: `travel_cat` en `VACATION_CATS`.
- [ ] Voorstel op het canvas: Overzicht, Trends, Transacties en
      Instellingen › Categorieën.
- [ ] `app/static/app.js` en `style.css` volgens het voorstel.
- [ ] `tools/telling.py`: nieuwe naam en terugtellen bij vergelijken.
- [ ] Tests (zie hieronder).
- [ ] `README.md` en `CONTRIBUTING.md` nalopen waar ze categorieën of
      "Categorie toevoegen" noemen.
- [ ] Na de merge: de geraakte schermen op *Ontwikkelversie (main)*
      bijwerken.

Alles in één pull request, in samenhangende commits. De branch hangt aan
#95, dus de merge sluit het issue.

## Tests

- `tests/test_migrations.py`: omzetting 2 op een database van versie 1 met
  verzonnen gegevens. Handmatige keuzes en tegenpartij-regels met een oude
  naam krijgen de nieuwe naam; keuzes met een naam die blijft, veranderen
  niet; een zelf toegevoegde categorie blijft staan; oude
  standaardcategorieën zijn weg; een back-up is gemaakt.
- Nieuw `tests/test_categories.py`:
  - elke categorie hoort bij een bestaande hoofdgroep, en elke naam komt
    één keer voor;
  - elke regel verwijst naar een bestaande categorie en compileert met
    `re.I`;
  - elke oude standaardnaam bestaat nog of staat in de omzetting;
  - per gesplitste regel een paar verzonnen omschrijvingen die in de
    juiste categorie landen, ook waar de volgorde ertoe doet;
  - een zelf toegevoegde categorie komt in de hoofdgroep van haar soort.
- `tests/test_home.py` en `tests/test_recurring.py`: de nieuwe namen.

## Acceptatiecriteria

- Met de demogegevens (`tools/demo_data.py`) komt elke transactie in een
  categorie die terugtelt naar dezelfde oude categorie als vóór de
  wijziging. Uitzonderingen zijn alleen bewuste correcties, en die staan in
  de pull request.
- Een bestaande database van versie 1 start zonder handwerk, met een
  back-up, en daarna:
  - staan handmatige keuzes en tegenpartij-regels op de nieuwe namen, en
    komt geen transactie op "onbekende categorie" terecht;
  - werken zelf toegevoegde categorieën nog en staan ze in de juiste
    hoofdgroep;
  - hebben de standaardcategorieën de nieuwe kleuren en volgorde.
- De hypotheeksplitsing en de vakantieherkenning werken zoals voorheen
  (bestaande tests groen).
- Je kunt geen categorie meer toevoegen in de app.
- Overzicht, Trends, Transacties en Instellingen › Categorieën zijn gelijk
  aan het voorstel op het canvas.
- `py_compile`, alle tests en `tools/privacy_check.py` slagen.

## Risico's

- **Een regel verdeelt verkeerd.** Een patroon dat in de verkeerde nieuwe
  categorie valt, valt in het overzicht van een hoofdgroep niet op.
  Opvangen met het terugtellen met de demogegevens, en de eigenaar draait
  `tools/telling.py` op zijn eigen database.
- **Bestaande fout in de volgorde.** De regel voor energie staat vóór die
  voor laden, dus een laadpas van een energieleverancier valt nu onder
  *Energie & water*. Bij het splitsen wordt de volgorde nagelopen; een
  correctie staat apart in de pull request.
- **Omzetting en #50.** Komt de tabel `rules` van #50 vóór deze omzetting
  op `main`, dan moet omzetting 2 ook die tabel bijwerken. Afgestemd in
  #50; dit plan gaat ervan uit dat #95 eerst komt.
- **Zelf toegevoegde categorie met een nieuwe standaardnaam.** Heet een
  eigen categorie toevallig *Water* of *Parkeren*, dan wordt het de
  standaardcategorie, met haar hoofdgroep en kleur. De transacties blijven
  waar ze zijn.
- **Omvang van de pull request.** Data, omzetting, regels en weergave
  samen is veel. De commits volgen de takenlijst, zodat de review per stap
  kan.

## Buiten de omvang

- Categorieën of hoofdgroepen bewerken in de app.
- Een herkenningsregel voor rente en dividend.
- Budgetten per categorie of hoofdgroep (#14).
- Een eigen tooltip in plaats van `title` (#96).
- De vaste banknamen in schermteksten uit #41.
