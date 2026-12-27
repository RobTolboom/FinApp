# Plan: een label afronden in plaats van verwijderen

Datum: 2026-12-27. Hoort bij #174.

## Doel

Een label (project of reis) kunnen **afronden** en **weer openen**. Een
afgerond label houdt zijn transacties en zijn totaal, telt mee in het
Jaaroverzicht van de jaren waarin er uitgaven op vielen, en blijft te kiezen
als filter in Transacties. Het staat alleen niet meer in de lijsten waarmee
je labels toekent. Zo hoef je een afgerond project niet te verwijderen, wat
nu de koppeling met de transacties en dus het totaal wist.

## Besluiten van de eigenaar

- Opslaan in een kolom van de tabel `labels`, met een omzetting naar
  schemaversie 4 (niet in een instelling).
- Geen voorstel op het ontwerpcanvas; dit plan beschrijft de schermen. Na de
  merge worden Projecten en Transacties op *Ontwikkelversie (main)*
  bijgewerkt.
- Een afgerond label kan niet worden toegekend of afgehaald; daarvoor eerst
  *Weer openen*.
- In de gebruikersteksten heet een label voortaan **project**, overal in de
  app (zie *Woordkeuze*). In code, API en database blijft het `label`.
- De tests van de overgang van versie 3 naar 4 blijven: ze testen de omzetting
  die elke bestaande database krijgt, en het terugzetten van de back-up die
  de app vóór het omzetten maakt (die is van versie 3).

## Omvang

In de omvang:

- Kolom `archived_at` (datum `JJJJ-MM-DD` of `NULL`) in `labels`, in `SCHEMA`
  en via `_migrate_4`.
- `/api/labels` met de acties `archive` en `reopen`; `/api/data` levert de
  kolom mee (gebeurt vanzelf met `SELECT *`).
- `/api/tx_labels` weigert toekennen en afhalen bij een afgerond label.
- Projecten, Transacties (menu "+ label", bulkactie, labelfilter) en het blok
  *Projecten* in het Jaaroverzicht.
- Terugzetten van een back-up: versie 4 herkennen.
- Woordkeuze: "label" wordt "project" in alle gebruikersteksten.

Niet in de omvang:

- Een begroting, handmatige posten of labelregels (besproken, niet gekozen).
- Een afgerond label automatisch afronden of openen op basis van datums.
- Andere schermen dan hierboven.

## Gegevens en omzetting

- `SCHEMA`: `CREATE TABLE IF NOT EXISTS labels (id INTEGER PRIMARY KEY
  AUTOINCREMENT, name TEXT UNIQUE, color TEXT, archived_at TEXT);`
- `_migrate_4(c)`: voegt `archived_at TEXT` toe als de kolom nog ontbreekt
  (`PRAGMA table_info`), net als `_migrate_3`. Bestaande labels blijven open
  (`NULL`). Achteraan in `MIGRATIONS`; de app maakt vóór het omzetten zelf een
  back-up en zet `PRAGMA user_version` op 4.
- Terugzetten: `REQUIRED_TABLES` is geïndexeerd op `user_version` en heeft
  nu vier elementen (versie 0 tot en met 3); versie 4 krijgt een vijfde
  (`_FIRST_TABLES`). Een test bewaakt `len(REQUIRED_TABLES) ==
  len(MIGRATIONS) + 1`. `archived_at` komt bij `DATE_COLUMNS["labels"]`,
  zodat een ongeldige datum in een back-up wordt geweigerd (`NULL` mag).
  `HISTORICAL_COLUMN_EXCEPTIONS` en `NOT_NULL_COLUMNS` blijven zoals ze zijn:
  het terugzetten zet de kopie eerst om en vergelijkt dan met de huidige
  `SCHEMA`. Een back-up van versie 3 wordt omgezet zoals elke oudere versie.
- `_migrate_4` laat een bestaande waarde in `archived_at` staan als de kolom
  er al is (geen `UPDATE`).
- De datum van afronden is de datum van de server op het moment van de
  actie (`date.today()`), dezelfde bron als de andere datums die de server
  zet.

## API

`POST /api/labels`:

- `{"action": "archive", "id": n}`: zet `archived_at` op vandaag als het
  label nog open is; is het al afgerond, dan blijft de oorspronkelijke
  datum staan.
- `{"action": "reopen", "id": n}`: zet `archived_at` op `NULL`; nogmaals
  openen verandert niets.
- Bij beide een onbekend id (bijvoorbeeld net verwijderd in een ander
  tabblad): 400, "Dit label bestaat niet meer". `rename` en `delete` houden
  hun huidige gedrag bij een onbekend id.
- `rename` en `delete` blijven werken, ook voor een afgerond label.

`POST /api/tx_labels`: bij een afgerond label een `InvoerFout` ("Dit project
is afgerond. Open het eerst weer op Projecten."), zowel voor `add` als voor
`remove`, binnen de lock en vóórdat er iets verandert, ook bij meer dan 500
uids. Afhalen van een verwijderd label blijft zoals nu.

## Schermen

**Projecten**

- Bovenaan de open labels, zoals nu (gesorteerd op de laatste transactie).
  Op elke kaart naast *Transacties bekijken*, *Hernoemen* en *Verwijderen*
  een knop *Afronden*.
- Daaronder, alleen als er afgeronde labels zijn, een ingeklapt blok
  *Afgeronde projecten (n)* (een knop met `aria-expanded`, zoals de
  hoofdgroepen in het Jaaroverzicht). Uitgeklapt: dezelfde kaarten, iets
  rustiger (gedempte titel), met onder de periode "afgerond op 3 mei 2027" en
  de knoppen *Transacties bekijken*, *Weer openen*, *Hernoemen* en
  *Verwijderen*. Gesorteerd op datum van afronden, nieuwste eerst.
- Of het blok open staat, blijft bewaard zolang de pagina open is
  (`S.openArchivedLabels`), niet in de database.
- Na *Afronden* een melding: "Project X afgerond. Je vindt het onder
  Afgeronde projecten." Na *Weer openen*: "Project X staat weer bij de
  open projecten."
- De uitleg *Zo werkt het* krijgt één zin over afronden.
- Zijn alle labels afgerond, dan zegt de pagina "Geen open projecten" (niet
  "Nog geen labels") en blijft het blok *Afgeronde projecten* zichtbaar.
- De bevestiging bij *Verwijderen* zegt dat ook het totaal en de koppeling
  met de transacties verdwijnen, en wijst op *Afronden*.

**Transacties**

- `renderTx` gebruikt nu één lijst `labels` voor alles. Die wordt twee
  lijsten: **alle labels** voor het filter, de melding en de labelchips, en
  **open labels** voor alles waarmee je toekent: de vinkjes per regel en
  *alles selecteren*, `S.sel`, `S.bulkLabel`, de bulkbalk en de knop en het
  menu "+ label".
- Menu "+ label" (#168) en de keuzelijst van de bulkactie tonen alleen open
  labels. Zijn er geen open labels, dan geen vinkjes, geen knop "+ label" en
  geen bulkbalk, en worden `S.sel`, `S.bulkLabel` en `S.labelMenu` gewist
  (zodat een oude selectie niet terugkomt als een project weer opengaat).
- Het labelfilter toont de open labels en daaronder, in een `<optgroup
  label="Afgerond">`, de afgeronde. De melding "Transacties met label X, over
  alle periodes" zegt bij een afgerond label "(afgerond)".
- Labelchips op een transactie blijven staan, ook van een afgeronde; ze
  blijven klikbaar als filter. Een afgerond label krijgt in de chip geen
  andere kleur (de chip blijft herkenbaar).
- `S.bulkLabel` dat naar een afgerond label wijst, valt terug op het eerste
  open label. Het menu "+ label" wordt bij elke weergave opgebouwd uit de
  open labels, dus een afgerond label verdwijnt eruit na het herladen.
- **Twee tabbladen:** rondt het ene tabblad een project af, dan weet het
  andere dat pas na herladen. Weigert de server toekennen of afhalen omdat
  het label afgerond is, dan toont de app de melding én herlaadt ze de
  gegevens, zodat het afgeronde label meteen uit de menu's verdwijnt en je
  niet opnieuw dezelfde keuze krijgt.

**Jaaroverzicht**

- Het blok *Projecten* blijft tellen zoals nu: elk label met een gelabelde
  transactie in het jaar, dus ook een jaar met alleen een terugbetaling.
  Afgeronde projecten tellen gewoon mee. Achter de naam van een afgerond
  project staat "afgerond". De bedragen veranderen niet.

## Woordkeuze

Het tabblad heet *Projecten* en afronden spreekt over "project afgerond".
Daarom zegt de app in alle gebruikersteksten "project" in plaats van
"label". Een label voor een reis heet dan ook "project"; vakanties zijn een
apart onderdeel. Alleen tekst; identifiers, CSS-klassen, `data-`attributen,
API-velden en de database blijven `label`.

- Transacties: "+ project" (en `aria-label` "Project kiezen voor …"),
  "Alle projecten", "Project toekennen", "Project weghalen", "Vink
  transacties aan om een project toe te kennen", "Transacties van project X,
  over alle periodes", "Een projectfilter geldt voor alle periodes", de
  meldingen ("Project X toegekend", "Project X van deze transactie
  gehaald", "Niets gewijzigd: …"), en de tip onderaan.
- Projecten: "Nieuw project", "Nog geen projecten", de uitleg *Zo werkt het*
  en de meldingen bij aanmaken en verwijderen.
- Server: de foutmeldingen in `Store.label` en `Store.tx_labels` ("Geef het
  project een naam", "Er bestaat al een project met deze naam", …).
- `README.md` regel 23: "projecten toekennen". De regel over de back-up
  (regel 84, de inhoud van de database) mag "labels" houden.
- Bestaande tests die op deze teksten controleren, worden bijgewerkt.

## Takenlijst

1. Omzetting: `SCHEMA`, `_migrate_4`, `MIGRATIONS`, `REQUIRED_TABLES` (vijfde
   element), `DATE_COLUMNS`. Tests:
   - de oude schema's in `tests/test_migrations.py` en `tests/test_backup.py`
     worden nu uit de huidige `app.SCHEMA` afgeleid; met de nieuwe kolom
     zouden ook "versie 3"-databases die kolom al hebben. Daarom een
     `SCHEMA_V3` zonder `archived_at`, `SCHEMA_V2` daarvan afgeleid, en een
     controle dat de testdatabase de kolom vóór het omzetten mist;
   - de vastgezette versies (`(3, 2)`, `3`) in de migratietests worden
     `len(app.MIGRATIONS)`;
   - de testdatabase met een ongeldig id in `tests/test_backup.py` krijgt de
     kolom erbij;
   - nieuw: versie 3 naar 4 met back-up (ids, koppelingen en totalen gelijk),
     tweede start doet niets, kolom al aanwezig met een datum blijft staan,
     terugzetten van een back-up van versie 3 en van versie 4 (`NULL` en een
     datum komen terug; een ongeldige datum wordt geweigerd).
2. Server: acties `archive` en `reopen` in `Store.label`; weigering in
   `Store.tx_labels`; tests voor twee keer afronden (datum blijft), twee keer
   openen, onbekend id, verwijderen tussen twee acties, hernoemen van een
   afgerond label (datum en koppelingen blijven), en weigeren van toekennen
   en afhalen (ook bij meer dan 500 uids).
3. Projecten: kaarten, blok *Afgeronde projecten*, knoppen en meldingen;
   tests in het bestaande testbestand voor projecten
   (`tests/test_jaaroverzicht.py`, klasse `Projecttotalen`, of het bestand
   dat al in de JavaScript-job draait).
4. Transacties: twee lijsten in `renderTx`, menu, bulkactie, filter met
   optgroup, melding, herladen na een geweigerde actie; tests in
   `tests/test_transacties_selectie.py`, ook voor: het actieve filter of de
   bulkkeuze wordt afgerond, alle labels afgerond, een verwijderd label dat
   het actieve filter was.
5. Jaaroverzicht: "afgerond" achter de naam; test.
5a. Woordkeuze: alle gebruikersteksten volgens *Woordkeuze*; tests die op
   tekst controleren bijwerken.
6. Controle in de browser met demogegevens en verzonnen labels: afronden,
   weer openen, filteren, Jaaroverzicht; licht en donker thema; 390 px.
7. Release-tekst (later, bij de release): **Let op** over de omzetting naar
   schemaversie 4.

## Risico's

- **Omzetting op een database met echte gegevens** (de eigenaar gebruikt
  `:dev` dagelijks). Klein risico: alleen een kolom erbij, met een back-up
  vooraf; vooraf melden voordat het op `main` komt. De back-up is een
  momentopname: wie later teruggaat naar die back-up, verliest wat er
  sindsdien is veranderd. Dat komt in de releasetekst onder **Let op**.
- **Terugzetten:** een back-up van een nieuwere versie (5 of hoger) blijft
  geweigerd; een back-up van versie 4 op een oudere app ook. Bij een
  downgrade van de app (bijvoorbeeld terug naar 1.3.0) weigert de app een
  database van versie 4; dat is bestaand gedrag.
- **Verborgen labels in de bulkactie:** een selectie met een afgerond label
  kan niet meer bulk worden afgehaald. Bedoeld: eerst weer openen.
- **Twee tabbladen open:** het ene rondt af terwijl het andere nog een
  label wil toekennen; de server weigert dan met een duidelijke melding.

## Acceptatiecriteria

- Een database van versie 3 wordt bij het starten versie 4, met een back-up,
  en alle labels zijn open.
- Afronden en weer openen werken op Projecten; een afgerond project staat in
  het blok *Afgeronde projecten* met de datum van afronden en zijn totaal.
- Een afgerond label staat niet in "+ label" en niet in de bulkactie, wel in
  het filter onder *Afgerond*; de server weigert toekennen en afhalen.
- Het Jaaroverzicht toont een afgerond project in de jaren met uitgaven,
  met "afgerond" erachter.
- Een back-up van versie 3 en van versie 4 kan worden teruggezet.
- Afronden van het actieve filter laat het filter staan; afronden van de
  bulkkeuze kiest het eerste open label; zijn alle labels afgerond, dan zijn
  er geen vinkjes, geen "+ label" en geen bulkbalk, en blijven de afgeronde
  projecten en het filter bereikbaar.
- Een geweigerde actie vanuit een tweede tabblad geeft een duidelijke
  melding en het afgeronde label staat daarna niet meer in de menu's.
- Bestaande totalen in Projecten en het Jaaroverzicht veranderen niet.
- Alle tests groen op Python 3.9 en 3.12; geen nieuwe afhankelijkheden.

## Na de review van het plan door Codex

Verwerkt: `REQUIRED_TABLES` krijgt een vijfde element (het plan zei eerst
vierde); oude schema's in de tests worden niet meer uit de huidige `SCHEMA`
afgeleid; twee lijsten labels in `renderTx`; gedrag bij twee tabbladen;
onbekend id bij afronden en openen; lege toestand op Projecten; de
bevestiging bij verwijderen; het Jaaroverzicht houdt zijn huidige regel
(ook een jaar met alleen een terugbetaling); extra acceptatiecriteria.

## Na het overleg met de eigenaar

- "+ label" wordt "+ project", en dan consequent: alle gebruikersteksten
  zeggen "project" (*Woordkeuze*).
- De tests van de overgang van versie 3 naar 4 blijven, na uitleg; de
  eigenaar ging akkoord.
