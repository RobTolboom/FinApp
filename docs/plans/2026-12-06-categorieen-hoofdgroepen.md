# Vaste categorieën indelen in hoofdgroepen

Datum: 2026-12-06, herzien na de review op dezelfde dag
Branches: `feat/categorieen-indeling` (pull request 1),
`feat/categorieen-hoofdgroepen` (pull request 2)
Status: voorstel, nog niet goedgekeurd
Issue: #95 (zie ook #41, #50 en #96)
Ontwerp: voorstel *#95* op het ontwerpcanvas *FinApp – Schermen*, pagina
Voorstellen (B2 met palet Diep fjord)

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
  omzetting in `MIGRATIONS`. Handmatige keuzes en tegenpartij-regels worden
  daarbij omgezet, niet weggegooid.
- **Hernoemen gaat voortaan altijd via `MIGRATIONS`**; `RENAMES` verdwijnt.
- **Rente & dividend** komt erbij, zonder herkenningsregel.
- **Eén categorie voor creditcards**: de ongespecificeerde uitgaven van
  ICS en Amex komen samen in *Creditcard (ongespecificeerd)*.
- **Twee pull requests**: eerst de indeling en de regels (gedrag te
  controleren met de telling), daarna de weergave.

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
| Niet ingedeeld | uitgave | Overig · Betalingen aan personen · Contant geld · Creditcard (ongespecificeerd) (→ *Creditcard ICS (ongespecificeerd)* en *Creditcard Amex (ongespecificeerd)*) |
| Inkomsten | inkomsten | Salaris · Belastingdienst & toeslagen ✂ · Rente & dividend · Terugbetalingen (Tikkie e.d.) · Schenkingen & giften · Overige inkomsten |
| Overboekingen | overboeking | Interne overboeking · Creditcard aflossing · Sparen & beleggen (→ *Vermogen & beleggen*) · Aflossing hypotheek |

Zelf toegevoegde categorieën: een uitgave komt in *Overige uitgaven*,
inkomsten in *Inkomsten*, een overboeking in *Overboekingen*.

Geen hoofdgroep heeft dezelfde naam als een standaardcategorie (test).

## Pull request 1: indeling, omzetting en regels

Branch `feat/categorieen-indeling`, gemaakt vanaf
`feat/categorieen-hoofdgroepen` (dus met dit plan erin), met "Zie #95" in
de beschrijving, zodat de merge het issue niet sluit. Na de merge haalt
`feat/categorieen-hoofdgroepen` `main` binnen met een gewone merge; dat
vraagt geen force-push.

Wat de gebruiker merkt: de nieuwe namen in de bestaande schermen en in de
keuzelijsten (gegroepeerd met `optgroup`), en "Categorie toevoegen" is weg.
De grafieken en de lijst op het Overzicht blijven zoals ze zijn tot pull
request 2.

### Categorieën in de code (`app/rules.py`)

- Nieuw: `GROUPS`, de hoofdgroepen in volgorde, met soort (`expense`,
  `income`, `transfer`) en basiskleur.
- `CATEGORIES` wordt `(naam, hoofdgroep)`; de soort volgt uit de
  hoofdgroep en de kleur wordt in de code berekend als tint van de
  groepskleur (zie "Kleuren").
- `RENAMES` verdwijnt; zijn ene regel (*Kinderen & school* →
  *Cadeaus & attenties*) gaat mee in omzetting 2.
- `EXCLUDE_FROM_AVERAGES` blijft.
- De docstring ("Pas deze lijst gerust aan … verschijnen vanzelf") wordt
  herschreven: categorieën liggen vast, wijzigen gaat via een issue en een
  omzetting.

### De catalogus: standaard uit de code, eigen uit de tabel

- Standaardcategorieën komen bij het laden altijd uit de code: naam,
  hoofdgroep, soort, kleur en volgorde.
- De tabel `categories` bevat alleen nog zelf toegevoegde categorieën.
  Rijen met een naam die ook in de code staat, en rijen met een ongeldige
  soort, slaat de lader over: de code wint.
- Een eigen categorie krijgt de hoofdgroep van haar soort en een tint van
  die groepskleur (niet meer `EXTRA_COLORS`).
- Het aanvullen van standaardcategorieën bij de start
  (`app/app.py:238-241`) en de `RENAMES`-lus (`:233-237`) verdwijnen.
- `GET /api/data` levert per categorie `name`, `kind`, `color`, `sort` en
  `section` (de naam van de hoofdgroep), en apart `sections` (naam, soort,
  kleur, volgorde). Het veld heet bewust niet `group`: `t.group` is al de
  sleutel van een vaste last (`app/app.py:465`, `app/static/app.js:218`).
- `POST /api/categorize` accepteert alleen namen uit de catalogus
  (standaard plus eigen); een lege naam blijft "wissen".
- `POST /api/categories`, `Store.add_category`, de `data-addcat`-handler en
  `EXTRA_COLORS` verdwijnen.

Geen nieuwe kolom, dus geen schemawijziging.

### Omzetting 2 in `MIGRATIONS` (`app/app.py`)

Eén keer, binnen een transactie, met de automatische back-up vooraf. De
lijsten staan bevroren in de omzetting zelf; ze verwijzen niet naar
`rules.py`, want die verandert later en de omzetting mag nooit meer
veranderen.

1. **Naamsbotsingen** met de 28 nieuwe standaardnamen. Heet een eigen
   categorie (een rij in `categories` die geen oude standaardnaam is) als
   een nieuwe standaardcategorie:
   - zelfde soort: de rij verdwijnt, de standaardcategorie neemt het over;
     verwijzingen blijven staan en totalen veranderen niet;
   - andere soort: de eigen categorie krijgt een vrije naam ("Water
     (eigen)", zo nodig "Water (eigen 2)"), houdt haar soort, en
     `tx_overrides` en `merchant_rules` verhuizen mee. Zonder deze stap zou
     de soort uit de code winnen en zouden dezelfde boekingen ineens anders
     meetellen.
2. **Hernoemen** in `tx_overrides` en `merchant_rules` volgens de tabel
   hieronder, inclusief de oude `RENAMES`-regel.
3. **Opruimen**: de 38 oude standaardcategorieën en *Kinderen & school*
   verdwijnen uit `categories`. Wat overblijft zijn de eigen categorieën.
4. De omzetting onthoudt welke eigen categorieën hernoemd zijn
   (instelling via `setdefault`); de app meldt dat één keer bij de start.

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
| Kinderen & school | Cadeaus & attenties |

Een nieuwe database krijgt meteen de laatste versie en slaat de omzetting
over. Een database van versie 0 krijgt omzetting 1 en 2 achter elkaar, met
één back-up.

Handmatige keuzes verliezen soms precisie: een zelf ingedeelde VvE-bijdrage
onder *Wonen* wordt *Huur & hypotheek*, een vlucht onder *Reizen &
vakantie* wordt *Uitgaven op vakantie*. Dat komt als **Let op** in de
releasetekst, net als dat teruggaan naar een oudere versie alleen kan met
de back-up.

### Herkenningsregels splitsen (`app/rules.py`)

Alleen patronen die er al staan, worden verdeeld; er komen geen nieuwe
patronen bij. De volgorde blijft gelijk: de delen van een oude regel staan
direct na elkaar, op de plek van de oude regel, met dezelfde `source` en
`sign`. Waar binnen een oude regel de volgorde ertoe doet, komt het nauwere
deel eerst.

| Oude regel | Wordt |
|---|---|
| Wonen (`:104`) | *Huur & hypotheek* (HYPOTHE, HUUR, WONINGCORPORATIE); *VvE & servicekosten* (VVE, VERENIGING VAN EIGENAARS, SERVICEKOSTEN); verhuizen naar *Huis & tuin* (bewuste correctie) |
| Energie & water (`:105`) | *Energie* (energieleveranciers); *Water* (drinkwaterbedrijven) |
| ONVZ en VVAA SCHADE (`:93`) | twee regels op dezelfde plek: ONVZ → *Zorgverzekering*, VVAA SCHADE → *Verzekeringen* |
| Verzekeringen (`:107`) | eerst *Zorgverzekering* (alleen zuivere zorgverzekeraars: ONVZ, Zilveren Kruis, Menzis, CZ, VGZ, DSW), daarna de rest als *Verzekeringen*, met VERZEKER (OHRA, FBTO, Univé, Interpolis en Achmea blijven *Verzekeringen*) |
| Zorg & apotheek (`:108`) | *Tandarts*; *Brillen & lenzen* (opticiens, lenzenwinkels); de rest *Zorgkosten* |
| Belastingdienst, bijgeschreven (`:112`) | BELASTINGDIENST → *Belastingdienst & toeslagen*; het losse TERUGGAAF blijft *Overige inkomsten* |
| Belastingen & overheid (`:113`) | *Gemeentelijke belastingen* (gemeente, waterschap, belastingsamenwerkingen) vóór de rest, die *Belastingen & overheid* blijft |
| Streaming & media | *Kranten & tijdschriften*; *Boeken & luisterboeken*; de rest *Streaming* (AMZN DIGITAL en APPLE.COM/BILL blijven *Streaming*) |
| Reizen & vakantie | *Reizen* (vervoer, reisorganisaties); *Overnachtingen* (hotels, verhuurplatforms) |
| Horeca & uit eten | *Bezorging & afhaal* (bezorgdiensten) vóór *Uit eten & drinken* |
| Auto, laden & parkeren (`:127`) | *Laden & tanken*; *Parkeren*; dealers, lease, TESLA, POLESTAR en motorrijtuigenbelasting *Auto & onderhoud* |
| Loterijen & goede doelen | *Loterijen*; de rest en het vangnet voor stichtingen *Goede doelen* |
| Creditcard ICS (ongespecificeerd) | *Creditcard (ongespecificeerd)* |
| overige | alleen de nieuwe naam |

Bestaande fout: VATTENFALL in de energieregel (`:105`) staat vóór VATTENFALL
INCHARGE in de laadregel (`:127`), dus een laadpas valt nu onder energie.
Dit plan verandert de volgorde niet; de correctie (INCHARGE vóór de
energieregel) is een aparte, bewuste wijziging in de pull request.

### Namen die vast in de code staan

- `app/app.py`: de hypotheeksplitsing zoekt op *Huur & hypotheek* in plaats
  van *Wonen*, ook in de docstring. Amex-aflossingen zonder Amex-gegevens
  gaan naar *Creditcard (ongespecificeerd)*; de reden "geen Amex-gegevens
  voor deze periode" blijft.
- `app/engine.py`: `travel_cat` wordt *Uitgaven op vakantie*.
  `VACATION_CATS` krijgt de nieuwe namen met dezelfde betekenis: Overig,
  Uit eten & drinken, **Bezorging & afhaal**, Boodschappen, Cultuur &
  uitjes, Openbaar vervoer & taxi, Laden & tanken, Parkeren, Auto &
  onderhoud, Persoonlijke verzorging, Contant geld, Sport & wellness.
- `app/static/app.js`: de standaardkeuze van de trendgrafiek slaat *Huur &
  hypotheek* over in plaats van *Wonen*; de uitleg bij de
  hypotheeksplitsing en de vakantieteksten (`:1144`, `:1177`) noemen de
  nieuwe namen.
- `tools/telling.py`: de docstring noemt de nieuwe naam (de vakantietelling
  zelf kijkt naar de reden). Bij `--vergelijk` met een telling van vóór de
  indeling worden oude en nieuwe categorieën opgeteld naar een
  gemeenschappelijke sleutel (bevroren tabel, zie Tests), zodat je op je
  eigen database ziet dat er alleen verdeeld is. De telling "voor" draait op
  de back-up of met de vorige versie van de code.

### Keuzelijsten (deel van pull request 1)

- Bij een transactie en in het filter bij Transacties de categorieën
  gegroepeerd met `optgroup` per hoofdgroep. Een hoofdgroep zelf is bij een
  transactie niet te kiezen.
- In het filter bij Transacties en de keuzelijst bij Trends kun je ook een
  hele hoofdgroep kiezen. Een groep heeft een eigen waarde (`g:Wonen`), zodat
  hij niet verward wordt met een eigen categorie die toevallig zo heet.
- Instellingen › Categorieën: de indeling alleen-lezen, met kleur en soort,
  eigen categorieën apart, en de zin dat je een ontbrekende categorie via
  een issue aanvraagt.

## Pull request 2: weergave

Op `feat/categorieen-hoofdgroepen` (gekoppeld aan #95; de merge sluit het
issue), volgens het voorstel B2 op het canvas.

### Overzicht

- **Lijst per hoofdgroep**: per hoofdgroep één regel, standaard ingeklapt,
  gesorteerd op bedrag. De balk loopt tot de grootste groep en is verdeeld
  in de tinten van haar categorieën. Een klik op de groep klapt uit of in
  (de stand staat in `S`, want elke render vervangt de HTML); een klik op
  een categorie gaat naar Transacties, zoals nu. Uitgeklapt: de
  categorieën met geld erin, elk met een dun balkje en een percentage voor
  het aandeel binnen de groep (onder 1%: "<1%"). Daaronder een apart blok
  Inkomsten met een eigen balkschaal, dat niet bij de uitgaven optelt.
- **Uitgaven en inkomsten per maand** (voorstel B2): de staaf per maand is
  gestapeld per hoofdgroep, in de vaste volgorde van onder naar boven:
  Wonen, Zorg, Financieel, Media & software, Huishouden, Vervoer, Vrije
  tijd, Vakantie, Overige uitgaven, Niet ingedeeld. 1 px naad tussen de
  segmenten (een opening, dus in de kleur van het paneel). De inkomsten
  lopen als lijn van 2 px met een stip per maand over de staven. Lijn, stip
  en de kleur van Inkomsten in de lijst gebruiken `--ink`, de rand van de
  stip `--panel`, zodat ze in beide thema's zichtbaar zijn. De y-as schaalt
  op het hoogste van uitgaven en inkomsten. De tooltip blijft een
  SVG-`title` met per maand de bedragen per hoofdgroep, de inkomsten en het
  overschot; een eigen tooltip volgt in #96.
- **Negatieve en lege waarden**: terugbetalingen kunnen een groep of
  categorie in een maand netto negatief maken. In de staaf en bij de
  percentages tellen alleen positieve delen; de lijst en de tooltip tonen
  het netto bedrag. Een maand zonder uitgaven toont een lege staaf.
- **Vaste lasten**: de verdeling vast/variabel verdwijnt uit de
  maandgrafiek en de lijst; de KPI *Vaste lasten per maand* blijft, zonder
  accentgroen (dat hoorde bij de groene staafdelen). Bij Trends blijven
  `--fixed` en `--var` in gebruik.
- **Overschot en tekort**: in de KPI's een overschot als bedrag in `--pos`,
  zonder teken. Bij een tekort wordt het label *Gem. tekort per maand*
  (Overzicht) of *Tekort* (Trends) en staat het bedrag zonder minteken in
  `--neg`. In de jaartabel, waar de kolomkop vast is, staat een tekort als
  "−bedrag" in `--neg`. Met een eigen klasse, niet `.neg` (die geldt ook
  voor gewone afschrijvingen). Plekken: `app.js:250`, `:307`, `:461`. Het
  accentgroen bij Vermogen en Vaste lasten blijft.

### Andere schermen met categorieën

| Scherm | Keuze |
|---|---|
| Trends, grafiek per categorie | ook een hoofdgroep te kiezen (zie Keuzelijsten) |
| Trends, "Vergeleken met een jaar eerder" (`:446-501`) | blijft per categorie |
| Projecten, stapelbalk en legenda (`:553`) | per hoofdgroep, want tinten van één groep zijn naast elkaar niet te onderscheiden; de legenda noemt de groepen |
| Jaaroverzicht (`:842`, `:853`) | blijft per categorie, met de kleur van de categorie |
| Vaste lasten, indeling en CSV (`:906-940`) | blijft per categorie; de CSV krijgt een kolom Hoofdgroep |

### Kleuren

- **Palet "Diep fjord"** (gekozen op 2026-12-06 uit zeven opties op het
  canvas; voorgesteld door Codex, nagerekend): Wonen `#007798`, Zorg
  `#78B2EA`, Financieel `#656970` (grijs), Media & software `#A291DA`,
  Huishouden `#00889E`, Vervoer `#B792D5`, Vrije tijd `#5968AC`, Vakantie
  `#C6AD5C`, Overige uitgaven `#7665A7`, Niet ingedeeld `#9FA4AB` (grijs).
  Inkomsten `--ink`. Overboekingen een neutraal blauwgrijs `#8B95A1`, niet
  het accentgroen. De staafkleuren zijn in beide thema's gelijk.
- Gecontroleerd op kleurenblindheid tussen buren in de staaf: slechtste
  paar ΔE 10,2 bij protanopie (norm ≥ 8), bij normaal zicht ≥ 18, op het
  lichte en het donkere paneel. Op wit halen vier kleuren geen 3:1, op het
  donkere paneel Financieel net niet (2,96:1); de bedragen staan daarom
  altijd ook als tekst in de lijst.
- Categorieën krijgen een tint van hun groepskleur, berekend in de code,
  tot hoogstens 40% gemengd met wit (lichter valt weg tegen de lege baan
  `--line`).

## Takenlijst

Pull request 1 (`feat/categorieen-indeling`):

- [ ] `app/rules.py`: `GROUPS`, `CATEGORIES`, regels gesplitst en
      hernoemd, docstring, `RENAMES` weg.
- [ ] `app/app.py`: omzetting 2, de lader, `section` en `sections` in
      `GET /api/data`, validatie in `/api/categorize`, aanvullen en
      `RENAMES`-lus weg, `add_category` en de route weg, vaste namen.
- [ ] `app/engine.py`: `travel_cat` en `VACATION_CATS`.
- [ ] `app/static/app.js`: keuzelijsten met `optgroup` en groepsfilter,
      Instellingen › Categorieën, vaste namen en teksten, `data-addcat` weg.
- [ ] `tools/telling.py`: docstring en optellen naar de gemeenschappelijke
      sleutel.
- [ ] Tests (zie hieronder).
- [ ] `CLAUDE.md` §5 en `CONTRIBUTING.md`: hernoemen via `MIGRATIONS`, niet
      meer `RENAMES` (akkoord van de eigenaar op 2026-12-06).
- [ ] `README.md` nalopen.
- [ ] Ontwikkelversie (main) op het canvas bijwerken na de merge
      (Instellingen › Categorieën en de keuzelijst bij Transacties).

Pull request 2 (`feat/categorieen-hoofdgroepen`, na de merge van 1 `main`
binnenhalen):

- [ ] `app/static/app.js` en `style.css`: Overzicht (lijst en grafiek),
      KPI's, Trends, Projecten, Vaste lasten (CSV), kleuren.
- [ ] Tests voor de rekenhulpen van de weergave (zie hieronder).
- [ ] Schermafbeeldingen in de README (`docs/img/overzicht.webp`,
      `vaste-lasten.webp`) vervangen.
- [ ] Ontwikkelversie (main) op het canvas bijwerken na de merge.

Na pull request 1 in #50 melden dat de standaardcategorieën vast in de
code staan (53 in plaats van de eerder genoemde 54) en dat een eventuele
tabel `rules` alleen naar namen uit de catalogus mag verwijzen.

## Tests

Pull request 1:

- `tests/test_migrations.py`:
  - `test_one_backup_for_several_migrations` verwacht nu vast versie 2
    (`:155`); dat wordt `len(app.MIGRATIONS) + 1`.
  - Omzetting 2 op een database van versie 1 met de 38 oude
    standaardrijen, *Kinderen & school*, eigen categorieën en verzonnen
    keuzes: oude namen in beide tabellen worden nieuw; namen die blijven,
    veranderen niet; eigen categorieën blijven; een eigen *Creditcard ICS*
    blijft ongemoeid; naamsbotsing met dezelfde soort (samenvoegen) en met
    een andere soort (hernoemd, verwijzingen mee, melding); een back-up.
  - Versie 0 naar 2 in één keer met één back-up; een lege database; een
    tweede start verandert niets meer.
  - Na de omzetting: `Store.data()` geeft één catalogus zonder dubbele
    namen en zonder "onbekende categorie".
- Nieuw `tests/test_categories.py`:
  - elke categorie hoort bij een bestaande hoofdgroep, elke naam komt één
    keer voor, en geen hoofdgroep heet als een categorie;
  - elke regel verwijst naar een bestaande categorie en compileert met
    `re.I`;
  - alle namen die vast in de code staan bestaan (Overig, Overige
    inkomsten, Betalingen aan personen, Interne overboeking, Creditcard
    aflossing, Aflossing hypotheek, Creditcard (ongespecificeerd), Huur &
    hypotheek, Uitgaven op vakantie, Salaris, Terugbetalingen (Tikkie e.d.),
    Schenkingen & giften) en alles in `VACATION_CATS` bestaat;
  - **structurele toets op het splitsen**: tegen een bevroren kopie van de
    oude `RULES` en een bevroren tabel nieuw → gemeenschappelijke sleutel
    is elk oud patroon op het hoogste niveau (`|`) precies verdeeld over
    aaneengesloten nieuwe regels met dezelfde `source` en `sign`, die
    terugtellen naar dezelfde oude categorie. Bewuste afwijkingen
    (verhuizen, TERUGGAAF, eventueel INCHARGE) staan expliciet in de test;
  - voorbeeldteksten waar de volgorde ertoe doet (zorgverzekeraar tegen
    VERZEKER, gemeente tegen Belastingdienst, bezorging tegen horeca, ONVZ
    tegen VVAA SCHADE, beide tekens bij de Belastingdienst);
  - de lader: eigen categorie met een standaardnaam wordt overgeslagen,
    ongeldige soort wordt overgeslagen, eigen categorie krijgt de
    hoofdgroep van haar soort;
  - `/api/categorize` weigert een onbekende naam en accepteert wissen.
- `Store.data()`-tests met verzonnen gegevens: een HYPOTHE-afschrijving met
  een leningdeel wordt gesplitst in *Huur & hypotheek* en *Aflossing
  hypotheek* (in centen); een Amex-aflossing zonder Amex-gegevens komt in
  *Creditcard (ongespecificeerd)* met de juiste reden, en met Amex-gegevens
  niet; een pinbetaling op vakantie en een bezorgbetaling op vakantie komen
  in *Uitgaven op vakantie*.
- Demogegevens per `uid` (vaste `--seed` en `--eind`): elke transactie
  telt terug naar dezelfde gemeenschappelijke sleutel als vóór de wijziging,
  behalve de bewuste afwijkingen.
- `tests/test_home.py` en `tests/test_recurring.py`: de nieuwe namen.

Pull request 2:

- De repository heeft geen tests voor `app.js` (de tests draaien alleen
  Python). De rekenhulpen van de weergave (aandeel binnen de groep met
  "<1%" en negatieve delen, stapelhoogtes met alleen positieve delen, y-as
  op het hoogste van uitgaven en inkomsten, label bij overschot en tekort)
  staan daarom in losse functies en worden in de browser gecontroleerd met
  de demogegevens en met een wegwerpdatabase met randgevallen: een maand
  met tekort, een lege maand, inkomsten boven uitgaven en een netto
  negatieve groep. Een testopzet voor JavaScript valt buiten dit plan.

## Acceptatiecriteria

Pull request 1:

- De demogegevens geven per `uid` dezelfde uitkomst, teruggeteld naar de
  gemeenschappelijke sleutel, op de bewuste afwijkingen na; de structurele
  toets op het splitsen slaagt.
- Een bestaande database van versie 0 of 1 start zonder handwerk, met één
  back-up, en daarna: handmatige keuzes en tegenpartij-regels staan op de
  nieuwe namen, geen transactie krijgt "onbekende categorie", eigen
  categorieën werken nog en staan in de juiste hoofdgroep, en een
  naamsbotsing met een andere soort verandert geen totalen.
- De hypotheeksplitsing, de Amex-aflossing zonder gegevens en de
  vakantieherkenning werken zoals voorheen (nieuwe tests groen).
- Je kunt geen categorie meer toevoegen, en de app accepteert geen
  onbekende categorienaam.
- De eigenaar draait `tools/telling.py --vergelijk` op zijn eigen database
  en ziet alleen verdelingen en de bewuste afwijkingen.

Pull request 2:

- Overzicht, Trends en Projecten zijn gelijk aan het voorstel B2 op het
  canvas, in het lichte en het donkere thema.
- Een maand met een tekort, een lege maand, inkomsten boven uitgaven en
  negatieve groepen geven geen kapotte grafiek.
- Uitklappen werkt met muis en toetsenbord (de groepsregel is een
  `button` met `aria-expanded`).

Beide: `py_compile`, alle tests en `tools/privacy_check.py` slagen.

## Risico's

- **Een regel verdeelt verkeerd.** Opgevangen door de structurele toets,
  de vergelijking per `uid` en de telling op de eigen database.
- **Naamsbotsing.** Opgevangen in omzetting 2; zie daar.
- **Omzetting en #50.** Komt de tabel `rules` van #50 vóór deze omzetting
  op `main`, dan moet omzetting 2 ook die tabel bijwerken. Dit plan gaat
  ervan uit dat #95 eerst komt.
- **Oude rijen van vóór git (vermoeden).** Standaardnamen uit een versie
  van vóór git die niet in de oude `RENAMES` stonden, blijven als eigen
  categorie staan en komen in *Overige uitgaven*. Onschadelijk.
- **Omvang.** Opgevangen door twee pull requests en commits die de
  takenlijst volgen.

## Goedkeuring

- Het plan, inclusief de omzetting van bestaande gegevens (omzetting 2):
  aparte goedkeuring volgens CLAUDE.md §1.
- De aanpassing van `CLAUDE.md` §5: akkoord op 2026-12-06.

## Buiten de omvang

- Categorieën of hoofdgroepen bewerken in de app.
- Een herkenningsregel voor rente en dividend.
- Budgetten per categorie of hoofdgroep (#14).
- Een eigen tooltip in plaats van `title` (#96).
- Aparte kleuren voor het donkere thema.
- De vaste banknamen in schermteksten uit #41.
