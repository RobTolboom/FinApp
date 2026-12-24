# Plan: back-up downloaden en terugzetten (#17)

Datum: 2026-12-24. Concept, bijgewerkt na de review door Codex (zie
*Review*). Codex en de orchestrator zijn het eens met deze versie; de
eigenaar keurt plan en canvas goed voordat er gebouwd wordt.

## Doel

Alle transacties, correcties, regels en instellingen staan in één
databasebestand op de eigen computer of NAS. Wie dat bestand kwijtraakt,
raakt al dat werk kwijt. Voortaan:

1. download je met één knop onder *Instellingen › Opslag* een consistente
   kopie van de database, `finapp-backup-JJJJ-MM-DD-UUMM.db`;
2. zet je zo'n bestand op dezelfde plek terug, met een controle van het
   bestand, een samenvatting vóór het overschrijven en een automatische
   kopie van de huidige gegevens vlak daarvoor.

## Besluiten van de eigenaar

Op 2026-12-24:

- Downloaden **en** terugzetten in deze ronde.
- Veiligheden bij terugzetten:
  1. **Eerst een automatische kopie.** Vlak voor het overschrijven maakt de
     app zelf een kopie van de huidige database, zoals `Store._backup` nu
     vóór een omzetting doet.
  2. **Controle van het bestand.** Geen geldige FinApp-database of een
     mislukte integriteitscontrole: weigeren. Een nieuwere databaseversie
     (`PRAGMA user_version` hoger dan de app kent): weigeren. Een oudere:
     omzetten met de bestaande `MIGRATIONS`.
  3. **Bevestigen met een samenvatting.** Vóór het overschrijven toont de
     app wat er in het bestand zit en vraagt om bevestiging.
- Niet gekozen: bij het terugzetten opnieuw om het wachtwoord vragen.
- Eerst dit plan en een voorstel op het canvas, dan bouwen.

Na de review, door de orchestrator en Codex overgenomen uit de open keuzes
(de eigenaar kan ze nog omdraaien):

- Het foutenlog (#65) komt na terugzetten uit de back-up, net als alle
  andere gegevens.
- De automatische kopieën worden niet automatisch verwijderd; de app toont
  na terugzetten pad en grootte, de README legt uit hoe je ze opruimt.

## Wat er nu is

- `Store._backup(c, version)` (`app/app.py`) maakt vóór een omzetting met
  `Connection.backup()` een kopie naast de database
  (`finapp.backup-v<n>-<JJJJMMDD-uummss>.db`), doet een
  `PRAGMA integrity_check` op de kopie, geeft haar dezelfde rechten als de
  database en ruimt een halve kopie op.
- `Store._migrate()` leest `PRAGMA user_version`, weigert een nieuwere
  versie, maakt bij een oudere eerst een back-up, past `SCHEMA` toe en
  draait daarna elke omzetting in `MIGRATIONS` in een eigen transactie.
  Nu zijn er twee (`_migrate_1`, `_migrate_2`); de app kent versie 2.
- Alle wijzigingen lopen via `POST /api/...` onder `Store.lock`. `do_POST`
  controleert host, inlog (`_guard`) en de kop `X-FinApp: 1`, en maakt na
  elk `POST` dat door die controles komt het bewaarde antwoord van
  `/api/data` ongeldig (`DataCache.invalidate()`), vóórdat het antwoord
  teruggaat.
- Een `POST` leest de hele inhoud in het geheugen (`rfile.read`), tot
  50 MB; `/api/rules` controleert `Content-Length` streng.
- `GET`-routes kennen alleen `_guard`, geen `X-FinApp`. `_guard` vraagt
  het wachtwoord alleen als het is ingesteld (`FINAPP_PASSWORD`); zonder
  wachtwoord is de app alleen op deze computer bereikbaar, of op het
  thuisnetwerk met `FINAPP_NO_PASSWORD=1`.
- De app zet zelf geen WAL-modus aan, maar een database kan in WAL-modus
  staan (bijvoorbeeld na bewerken met een ander programma); `DataCache`
  houdt daar al rekening mee.
- In Docker is het bestandssysteem alleen-lezen (`read_only: true`), op
  `/data` (de map van de database) en een `tmpfs` op `/tmp` na. `/tmp` staat
  dus in het geheugen van de NAS.
- **Het wachtwoord staat niet in de database.** `FINAPP_PASSWORD`,
  `FINAPP_USER`, de thuisnetwerkmodus en de toegestane hosts komen uit
  omgevingsvariabelen. Wel in de database (tabel `settings`): eigen
  rekeningen (`own_ibans`), eigen namen (`own_names`), afgesloten
  rekeningen, de hypotheeksplitsing en het zoekwoord, het woongebied,
  `never_learn` en `renamed_categories`.
- *Instellingen › Opslag* toont het pad van de database, "Maak hier af en
  toe een back-up van.", hoe de app bereikbaar is, en versie en codehash.
- README, *Bijwerken en back-ups*: terugzetten kan alleen met de hand, met
  FinApp gestopt.

### Uitgeprobeerd

Met de Python 3.9 van macOS (SQLite 3.54), in een wegwerpmap:

- Een bestand in WAL-modus dat met `Connection.backup()` in een live
  database zonder WAL wordt gekopieerd, zet die live database ook in
  WAL-modus. Een live database in WAL-modus met een andere paginagrootte
  weigert zo'n kopie ("attempt to write a readonly database"). Een verse
  database met `journal_mode=DELETE` en de paginagrootte van de live
  database heeft beide problemen niet; de live database houdt haar eigen
  modus.
- Openen met `file:…?mode=ro&immutable=1` maakt geen `-wal` of `-shm`
  aan, ook niet bij een bestand met WAL in de kop; `PRAGMA trusted_schema=OFF`
  werkt (leest daarna 0); een authorizer die `SQLITE_ATTACH` weigert,
  geeft "not authorized"; `user_version` kan negatief zijn (−3 gelezen).
- `backup()` in stappen (`pages=100`) met een `progress`-callback die een
  uitzondering geeft: de kopie stopt en de doeldatabase is ongewijzigd
  (één transactie). De callback wordt ook aangeroepen terwijl het doel
  bezet is (status `SQLITE_BUSY`), dus een deadline werkt ook als een
  andere verbinding een slot vasthoudt; zonder deadline wacht `backup()`
  oneindig. Een lezer met een open leestransactie op het doel houdt de
  kopie ook tegen.

## Ontwerp

### 1. Gedeelde bouwstenen

- **Tijdelijke bestanden** staan in de map van de database (niet in
  `/tmp`, dat in Docker in het geheugen staat) en heten
  `<naam>.tmp-<doel>-<willekeurig>`, bijvoorbeeld
  `finapp.tmp-upload-k3j9x2`, met `doel` een van `upload`, `work`, `new`,
  `download`, `backup`. Aangemaakt met `tempfile.mkstemp` (rechten 0600);
  de descriptor wordt direct gesloten (`os.close`), daarna opent alleen
  `sqlite3` het bestand. Opruimen verwijdert steeds ook `-wal`, `-shm` en
  `-journal` ernaast.
- **`copy_db(src, dst, deadline)`**: kopiëren met `Connection.backup()`
  in stappen van 256 pagina's, tussen een bron- en een doelverbinding die
  alleen hiervoor worden geopend en in een `finally` worden gesloten. Beide
  met een korte busy-timeout (200 ms); de `progress`-callback geeft een
  `TimeoutError` zodra `time.monotonic()` de deadline passeert
  (`COPY_DEADLINE` = 120 s, in de tests korter). Een afgebroken kopie laat
  het doel zoals het was. Gebruikt voor de download, de werkkopie, de
  automatische kopie en de vervanging. `_backup` bij het starten blijft
  zoals het is: dan draait er nog niets anders.
- **De klok** (`time.monotonic` en `datetime.now`) is in de `Store` te
  vervangen, voor de tests van verlopen en deadlines.
- **Beveiligingskoppen**: één helper voor `Cache-Control: no-store`,
  `X-Content-Type-Options` en de CSP, gebruikt door `_send()` en door het
  versturen van een bestand.
- **Samenvatting**: één functie `summary(c)` die een verbinding meekrijgt
  en zelf geen slot neemt. Gebruikt voor de verse database en, onder
  `Store.lock`, voor de live database.
- **Schijfruimte**: `shutil.disk_usage()` op de map van de database, met
  een marge van 10% plus 50 MiB (zie §4 en §5).

### 2. Downloaden: `GET /api/backup`

- Achter `_guard` en precies één kop `X-FinApp: 1`
  (`headers.get_all("X-FinApp") == ["1"]`), ook al is het een `GET`. Zo kan
  een andere website geen download laten starten: een eigen kop kan alleen
  een script van FinApp zelf meesturen. De knop haalt het bestand met
  `fetch()` op en biedt het aan via een `blob:`-adres. Geen `POST`, omdat
  elk `POST` het bewaarde antwoord van `/api/data` ongeldig maakt; een test
  borgt dat de download dat niet doet.
- Werkwijze:
  1. Een tijdelijk bestand `finapp.tmp-download-…`.
  2. Onder `Store.lock`: `copy_db` van de live database daarheen. Zo valt
     een download nooit midden in een terugzetting. Het slot geldt alleen
     voor het kopiëren, niet voor het versturen.
  3. In de kopie `PRAGMA journal_mode=DELETE` (één losstaand bestand, ook
     als de live database in WAL-modus staat) en `PRAGMA integrity_check`.
     Verder verandert er niets: de download is een exacte kopie.
  4. Versturen in blokken van 1 MiB (`shutil.copyfileobj`), met
     `Content-Type: application/octet-stream`,
     `Content-Disposition: attachment; filename="finapp-backup-2026-12-24-1405.db"`
     (datum en tijd van de server, zie keuze 2), `Content-Length` en de
     beveiligingskoppen.
  5. Het tijdelijke bestand weg in een `finally`, ook als de browser de
     verbinding verbreekt.
- Fout bij het maken (schijf vol, geen rechten, kopie beschadigd, slot niet
  op tijd vrij): `500` met een melding en geen tijdelijk bestand achter.

### 3. Terugzetten, stap 1: `POST /api/restore/check`

De inhoud is het bestand zelf (zoals bij `/api/import`), de naam in
`X-Filename`. `do_POST` behandelt dit pad **vóór** de algemene lezer van de
inhoud.

**Ontvangen.**

1. Precies één `Content-Length`, alleen ASCII-cijfers, hooguit 9, en
   hooguit `RESTORE_MAX_BYTES` (200 MiB). Ontbreekt hij, staat hij er
   dubbel, is hij ongeldig (ook negatief), of staat er een
   `Transfer-Encoding`: weigeren zonder de inhoud te lezen en de verbinding
   sluiten (`close_connection`), zodat ongelezen inhoud niet als volgend
   verzoek wordt gelezen. Te groot: `413` met de melding over 200 MiB. Leeg:
   `400`.
2. `restore_lock` **zonder wachten** nemen, vóór er iets gelezen wordt.
   Lukt dat niet: `409` ("Er wordt al een back-up gecontroleerd of
   teruggezet …") en de verbinding sluiten.
3. Ruimtecontrole vooraf: vrij moet zijn de upload, twee werkbestanden van
   die grootte (werkkopie en verse database), en later de automatische kopie
   en het journaal bij de vervanging (elk zo groot als de live database),
   plus de marge. Anders weigeren (`400`) met de melding over
   schijfruimte, en de verbinding sluiten.
4. Lezen in blokken van 1 MiB naar `finapp.tmp-upload-…`, met een
   time-out per blok op de socket (30 s) en een totale deadline (10
   minuten). Komen er minder bytes dan aangekondigd of verloopt een
   time-out: bestand weg, `400`, verbinding sluiten. Daarna wordt het
   bestand gesloten en niet meer geschreven.

**Controleren** (stoppen bij de eerste weigering; elk tijdelijk bestand gaat
dan direct weg):

5. De eerste 16 bytes zijn `SQLite format 3\0`.
6. Openen met `file:<pad>?mode=ro&immutable=1` (URI met
   `pathlib.Path.as_uri()`), direct `PRAGMA trusted_schema=OFF` (en
   controleren dat het 0 leest) en een authorizer die onder meer
   `SQLITE_ATTACH`, `SQLITE_DETACH` en schrijfacties weigert.
7. `sqlite_master`: alleen `table` en `index`; geen `trigger`, `view` of
   virtuele tabel (`sql` begint, zonder hoofdletterverschil en witruimte
   vooraan, met `CREATE VIRTUAL`). Dan `PRAGMA integrity_check` = `ok`.
   Dan `PRAGMA user_version`: niet negatief en niet hoger dan
   `len(MIGRATIONS)`.
8. De verplichte tabellen voor die versie (`REQUIRED_TABLES`, per
   historische versie vastgelegd):
   - versie 0: `transactions`. De rest maakt `SCHEMA` aan; zo werkt een
     heel oude database met alleen transacties;
   - versie 1 en 2: de 17 tabellen die `SCHEMA` sinds de eerste versie
     heeft (`transactions`, `imports`, `tx_overrides`, `merchant_rules`,
     `recurring_overrides`, `categories`, `settings`, `tx_flags`,
     `vacations`, `balances`, `assets`, `valuations`, `labels`,
     `tx_labels`, `mortgage_parts`, `mortgage_rates`,
     `mortgage_corrections`). Een database van versie 1 of 2 is altijd
     door een FinApp gemaakt die bij elke start `SCHEMA` toepast.
     `own_rules` is later zonder nieuwe versie bijgekomen en dus niet
     verplicht.
   Een nieuwe omzetting voegt hier een regel toe; dat staat als opmerking
   bij `MIGRATIONS`.
   Alle SQL in deze stappen is vast; namen van tabellen en kolommen komen
   alleen uit de eigen `SCHEMA` of uit deze lijst, nooit uit het bestand.

**Omzetten op een werkkopie.**

9. `copy_db` van de upload naar `finapp.tmp-work-…`. Daarop een eigen
   schrijfverbinding, opnieuw met `trusted_schema=OFF` en de authorizer
   (nu zonder het verbod op schrijven), `SCHEMA` en de omzettingen vanaf
   de versie van het bestand. Daarvoor wordt `Store._migrate()`
   opgesplitst in `apply_migrations(c, version)` (SCHEMA en de
   omzettingen, zonder back-up) en `_migrate()` dat zoals nu eerst de
   versie controleert en de back-up maakt; geen gedragsverandering bij het
   starten. Mislukt het omzetten: weigeren, live database ongemoeid.

**Een verse database opbouwen.**

10. `finapp.tmp-new-…`: `PRAGMA page_size` gelijk aan die van de live
    database, `journal_mode=DELETE`, de eigen `SCHEMA`, `user_version` =
    `len(MIGRATIONS)`.
11. Per tabel uit de eigen `SCHEMA` (de namen gelezen uit `sqlite_master`
    van de verse database, dus vertrouwd): de kolommen die zowel in de
    verse als in de werkkopie staan, met
    `SELECT "<kol>", … FROM "<tabel>"` op de werkkopie en `executemany` in
    blokken van 1000 rijen in de verse database. Geen `ATTACH`. Kolommen
    die alleen in de werkkopie staan en tabellen die de eigen `SCHEMA` niet
    kent, vallen weg; dat mag, want een nieuwere versie wordt al
    geweigerd. Het foutenlog uit #65 staat in `SCHEMA` en gaat dus vanzelf
    mee zodra #65 gemerged is.
12. **Instellingen**: elke waarde in `settings` is geldige JSON, en bekende
    sleutels hebben het juiste type: `own_ibans`, `own_names`,
    `home_places`, `never_learn` een lijst van tekst;
    `closed_accounts` en `renamed_categories` een lijst van paren tekst;
    `mortgage_split` en `home_learn` waar/onwaar; `mortgage_match` tekst.
    Onbekende sleutels met geldige JSON blijven staan. Anders weigeren.
13. **Leesproef**: `PRAGMA integrity_check` op de verse database, en
    `Store(<vers>).data()`: precies wat de app straks met die gegevens
    doet. Een fout (bijvoorbeeld een bedrag dat geen getal is) betekent
    weigeren.
14. De werkkopie en de upload weg; alleen de verse database blijft staan.

**Samenvatting en token.**

15. `summary()` van de verse database, met de versie van het
    oorspronkelijke bestand, en onder `Store.lock` `summary()` van de live
    database ("Nu in FinApp"). Een token (`secrets.token_urlsafe(16)`),
    15 minuten geldig. Er staat hooguit één terugzetting klaar; een nieuwe
    controle vervangt de vorige en verwijdert háár verse database.
16. `restore_lock` los.

Antwoord (voorbeeld, verzonnen waarden):

```json
{"token": "…", "expires_in": 900,
 "file": {"name": "finapp-backup-2026-11-30-2114.db", "size": 9437184,
          "version": 2, "migrates_to": null,
          "transactions": 4812, "date_from": "2017-01-03", "date_to": "2026-11-28",
          "imports": 118, "last_import": "2026-11-29T20:02:11", "own_rules": 12},
 "current": {"version": 2, "transactions": 5032, "date_from": "2017-01-03",
             "date_to": "2026-12-23", "imports": 121, "last_import": "2026-12-23T19:40:00",
             "own_rules": 14}}
```

### 4. Terugzetten, stap 2: `POST /api/restore`

JSON `{"action": "confirm", "token": …}` of `{"action": "cancel", "token": …}`,
met een eigen lage grens (`RESTORE_JSON_MAX` = 4 KiB, `Content-Length`
streng zoals bij `/api/rules`). Ook hier `restore_lock` zonder wachten, anders
`409`.

- `cancel`: alleen als het token het klaarstaande token is, gaat de verse
  database weg. Een onbekend token verwijdert nooit het bestand van een
  andere controle.
- `confirm`:
  1. Token onbekend of verlopen: `400`.
  2. Onder `Store.lock`: `summary()` van de live database opnieuw. Wijkt
     die af van wat getoond werd: weigeren (`409`) met de nieuwe
     samenvatting; het scherm toont die en vraagt opnieuw om bevestiging
     (de verse database en het token blijven, met een nieuwe kolom "Nu in
     FinApp"). Niet `DataCache._gen` gebruiken: die gaat bij elk `POST`
     omhoog, ook als er niets veranderd is.
  3. Ruimtecontrole opnieuw: de automatische kopie (grootte van de live
     database), het journaal bij de vervanging (idem) en de verse database,
     plus de marge. Past dat niet: weigeren, niets veranderd.
  4. De vlag `Store.restoring` (een `threading.Event`) aan; zie §6.
  5. **Automatische kopie**: `copy_db` van de live database naar
     `finapp.tmp-backup-…` (0600), `integrity_check`, verbinding sluiten,
     rechten gelijk aan die van de database, en pas dan hernoemen
     (`os.replace`) naar
     `finapp.backup-v2-20261224-140512-voor-terugzetten.db`. Mislukt iets:
     niets teruggezet.
  6. **Vervangen**: `copy_db` van de verse database naar de live database.
     Dat is de laatste handeling op de database en één transactie: lukt
     het niet, dan blijft de live database zoals hij was. Geen bestanden
     verwisselen: de live database houdt haar naam, eigenaar, rechten en
     ACL's (op een Synology belangrijk) en haar journaalmodus; `-wal` en
     `-shm` beheert SQLite zelf.
  7. **Nacontrole** op een nieuwe verbinding: `PRAGMA quick_check` en
     `user_version` = `len(MIGRATIONS)`.
  8. Vlag uit (in een `finally`), verse database weg, token vervalt, een
     regel in de uitvoer (`docker compose logs`): "Back-up teruggezet uit
     finapp-backup-2026-11-30-2114.db; kopie van daarvoor: … (12,3 MB)".
     Zonder inhoud van gegevens.
- **Drie uitkomsten**, elk met een eigen melding:
  - *mislukt vóór de vervanging* (stap 1 tot en met 6): gegevens
    ongewijzigd;
  - *teruggezet*: `{"ok": true, "backup_path": "…", "backup_size": …,
    "migrated_from": 1 of null}`;
  - *vervangen, maar de nacontrole mislukte* (stap 7): de gegevens zijn
    vervangen, met het pad en de grootte van de automatische kopie. Die
    kopie is zelf een geldige back-up en kan via hetzelfde scherm worden
    teruggezet.
- `do_POST` maakt daarna zoals altijd het bewaarde antwoord van
  `/api/data` ongeldig. Een berekening die tijdens het terugzetten liep,
  wordt door de bestaande generatiecontrole niet bewaard.

### 5. Gelijktijdigheid, ruimte, opruimen en crashes

**Sloten.** `restore_lock` beschermt het klaarstaande token en zorgt dat er
één controle of terugzetting tegelijk loopt; het wordt altijd zonder wachten
genomen (anders `409`). De controle houdt `Store.lock` niet vast, behalve
kort voor `summary()` van de live database. Volgorde altijd eerst
`restore_lock`, dan `Store.lock`; geen methode met `Store.lock` neemt
`restore_lock`. Timers en annuleren werken alleen op hun eigen token.

**Schijfruimte.** Conservatief geschat met `shutil.disk_usage()`, vóór het
lezen van de upload en opnieuw vóór de bevestiging (zie §3 en §4). Liever een
keer te vaak weigeren dan zonder veiligheidskopie terugzetten.

**Tijdelijke bestanden van SQLite zelf.** SQLite zet tijdelijke bestanden
(statement-journalen, sorteerbestanden, een `VACUUM`) in de systeemmap, in
Docker dus in de `tmpfs` op `/tmp`. Dit ontwerp gebruikt geen `VACUUM`,
`backup()` maakt geen tijdelijke bestanden, het journaal van de live
database staat naast de database, en het overnemen van rijen is een gewone
`INSERT` zonder sorteren. Wat er overblijft, is klein en begrensd door de
upload (hooguit 200 MiB). Tijdens het bouwen wordt dat gemeten: een
terugzetting van 40 jaar demogegevens met `SQLITE_TMPDIR` naar een eigen,
lege map. Blijkt het toch veel, dan krijgen de verbindingen van het
terugzetten `PRAGMA temp_store=MEMORY` of gaat het tijdelijke werk naar de
datamap; dat meld ik dan.

**Opruimen.** Een tijdelijk bestand gaat weg bij een weigering, bij
annuleren, na het terugzetten, bij een nieuwe controle, na verlopen (een
`threading.Timer` als daemon, die alleen zijn eigen token opruimt, plus een
controle bij elk verzoek aan `/api/restore*`) en bij het starten. Bij het
starten ruimt `main()` (niet `Store.__init__`, dat ook voor de leesproef
wordt gebruikt) in de map van de database `<naam>.tmp-*` op dat ouder is
dan een uur; een tweede ronde draait een uur en vijf minuten na de start
voor wat toen nog te jong was. Bestanden van een lopende controle slaat het
opruimen over. Alleen dit patroon, met de naam van de database als begin.

**Een crash:**

- *vóór de vervanging*: de live database is ongewijzigd; tijdelijke
  bestanden (ook een halve automatische kopie, die nog `tmp-backup` heet)
  ruimt de volgende start op;
- *tijdens de vervanging*: er staat een journaal naast de live database;
  SQLite draait de onvoltooide transactie bij het volgende openen vanzelf
  terug, dus de live database is weer zoals voor het terugzetten. De
  automatische kopie staat er al onder haar definitieve naam;
- *na de commit*: de live database bevat de teruggezette gegevens, die al
  vooraf gecontroleerd zijn; de automatische kopie staat er. Alleen de
  melding en de regel in de uitvoer ontbreken, en de nacontrole is niet
  gedaan; de tijdelijke bestanden ruimt de volgende start op.

### 6. Koppelvlak met het foutenlog (#65)

Het foutenlog neemt geen `Store.lock`. Daarom:

- `Store.restoring` is een `threading.Event`. Zolang hij staat (van vlak
  vóór de automatische kopie tot na de vervanging), schrijft het foutenlog
  alleen naar stderr, niet naar de database.
- Een schrijfactie van het foutenlog die al liep toen de vlag aanging,
  houdt hoogstens even een slot vast; `copy_db` wacht daar begrensd op.
  Het foutenlog schrijft met een korte busy-timeout en valt bij een fout
  terug op alleen stderr.
- Wat het foutenlog tijdens het terugzetten naar stderr schreef, staat
  daarna niet in de tabel: het log is dat van de back-up (besluit hierboven).
- Een test met gelijktijdige schrijfacties van het foutenlog komt in de
  PR die als tweede gemerged wordt (#17 of #65), omdat pas dan beide
  bestaan.

### 7. Wat wel en niet terugkomt

- **Alles in de database** komt uit de back-up: transacties, imports,
  categorieën, handmatige keuzes, tegenpartij-regels, eigen regels, labels,
  vakanties, vermogen, hypotheek, het foutenlog (#65) en de instellingen
  in de app (eigen rekeningen en namen, afgesloten rekeningen,
  hypotheeksplitsing, woongebied). Wat je na de back-up hebt ingevoerd,
  staat daarna alleen nog in de automatische kopie.
- **Niet:** het wachtwoord, de gebruikersnaam, de thuisnetwerkmodus en de
  toegestane hosts. Die staan in omgevingsvariabelen; terugzetten verandert
  dus niets aan wie erbij kan. Dit staat ook in het scherm.
- Zet je een back-up van versie 1 terug, dan maakt `_migrate_2` zoals bij
  het starten zo nodig `renamed_categories` aan; *Instellingen ›
  Categorieën* toont dat al.

### 8. Frontend

In `app/static/app.js`, binnen `settingsStorage()` en de bestaande
klik-handler; geen nieuwe bestanden.

- **Downloaden**: `fetch("/api/backup", {headers: {"X-FinApp": "1"}})`;
  eerst `response.ok` controleren (anders de melding uit de JSON), dan
  `blob()`, de bestandsnaam uit `Content-Disposition` (anders
  `finapp-backup-<nu>.db`), `URL.createObjectURL`, een tijdelijke
  `<a download>` aanklikken, toast "Download gestart", en het adres pas na
  een minuut vrijgeven (`setTimeout` met `revokeObjectURL`), zodat de
  browser het bestand kan wegschrijven. Werkt dit onder de huidige CSP niet
  in een van de browsers, dan stop ik en meld ik dat (geen CSP-wijziging
  op eigen houtje).
- **Terugzetten**: een verborgen
  `<input type="file" accept=".db,.sqlite,.sqlite3">`, het bestand via
  `api("/api/restore/check", file, {"X-Filename": encodeURIComponent(name)})`
  (zoals bij importeren), daarna de samenvatting (zie *Scherm*). Bij
  bevestigen `api("/api/restore", …)`, daarna `await reload()`. Mislukt
  die reload, dan een aparte melding: teruggezet, maar het verversen is
  mislukt. Het verversen geldt alleen voor deze pagina; een ander open
  venster of apparaat toont de nieuwe gegevens pas na verversen, en dat
  staat in de melding.
- Alle tekst van de server en alle bestandsnamen en paden gaan door
  `esc()` voordat ze in HTML komen.
- Eén actie tegelijk in de pagina: de knoppen zijn uitgeschakeld zolang
  een verzoek loopt (zoals `S.ruleBusy`); de server weigert een tweede met
  `409`.
- Nieuwe stijl: `button.danger` (rode rand en tekst) voor *Terugzetten*.
  Waarschuwingen en fouten met de bestaande `.notice`, de melding na
  succes met `.notice.info`.

### 9. README

*Bijwerken en back-ups* bijwerken:

- nieuw: downloaden en terugzetten onder *Instellingen › Opslag*: wat er in
  het bestand zit, dat het al je gegevens bevat, wat wel en niet terugkomt
  (wachtwoord niet), en de automatische kopie
  `finapp.backup-v<n>-<datum>-<tijd>-voor-terugzetten.db`;
- opruimen: de app gooit geen kopieën weg (ook niet die van vóór
  terugzetten); hoe je ze zelf weggooit als alles goed werkt (in de map van
  de database, op de NAS in `data/`);
- met de hand terugzetten, voor een bestand groter dan 200 MiB of als de
  app niet start: FinApp stoppen, `finapp.db` hernoemen, de back-up de naam
  `finapp.db` geven, starten. De bestaande alinea over stoppen vóór
  bewerken met een ander programma blijft;
- *Terug naar een vorige versie* (Docker) blijft: oudere code start niet
  met een omgezette database, dus daar is het met de hand terugzetten nog
  nodig.

## Omvang

Eén pull request op `feat/backup-downloaden`, aangemaakt vanuit #17, met
`Closes #17`.

Wel:

- `GET /api/backup`, `POST /api/restore/check`, `POST /api/restore`;
- controle, omzetten op een werkkopie, verse database, automatische kopie,
  vervangen, nacontrole, opruimen;
- het paneel *Back-up* onder *Instellingen › Opslag*, `button.danger`;
- de vlag `Store.restoring` als koppelvlak met #65;
- README; tests.

Niet:

- automatische of geplande back-ups, of back-ups naar een andere plek;
- een lijst van de automatische kopieën in de app om daaruit terug te
  zetten;
- de automatische kopieën opruimen;
- versleutelen van de download;
- een deel van de gegevens terugzetten of samenvoegen;
- wijzigingen aan `SCHEMA`, `MIGRATIONS`, de CSP of de workflows.

## Takenlijst

1. Dit plan; Codex beoordeelt het; de orchestrator en Codex zijn het eens;
   de eigenaar keurt plan en canvas goed.
2. `app/app.py`: `apply_migrations(c, version)` uit `_migrate()` halen,
   zonder gedragsverandering (`tests/test_migrations.py` blijft groen);
   `REQUIRED_TABLES` per versie met een opmerking bij `MIGRATIONS`.
3. Bouwstenen: tijdelijke bestanden, `copy_db` met deadline, klok,
   beveiligingskoppen, `summary(c)`, ruimtecontrole.
4. Download: `GET /api/backup` met `X-FinApp`, versturen in blokken,
   opruimen.
5. Terugzetten: controle, werkkopie, verse database, leesproef, token met
   verloop; bevestigen met nieuwe samenvatting, ruimte, vlag, automatische
   kopie, vervangen, nacontrole; annuleren; opruimen bij het starten en een
   tweede ronde; in `do_POST` `/api/restore/check` vóór de algemene lezer,
   met strenge `Content-Length`, `Transfer-Encoding`, 200 MiB, `409` en
   time-outs.
6. Frontend: paneel *Back-up*, downloaden, kiezen, samenvatting,
   bevestigen, annuleren, meldingen; `button.danger` in `style.css`.
7. README bijwerken.
8. Tests (zie hieronder).
9. Controle met de hand: de app met een wegwerpdatabase
   (`python3 app/app.py --db /tmp/finapp-test.db --port 8766 --no-browser`),
   gevuld met `tools/demo_data.py`; downloaden, een ander bestand
   terugzetten, de foutgevallen; in Chrome, Safari en Firefox, met en
   zonder `FINAPP_PASSWORD`; meting van tijdelijke bestanden van SQLite
   (§5).
10. Canvas: het voorstel gelijk houden aan de code (door de orchestrator);
    na de merge *Ontwikkelversie (main)* bijwerken.

## Testen

Nieuw: `tests/test_backup.py` (Python; `unittest discover` neemt het mee),
met een server op een vrije poort zoals in `tests/test_laadtijd.py` en
alleen verzonnen gegevens (zoals `NL00DEMO0000000001`). De test schrijft de
SQLite-versie (`sqlite3.sqlite_version`) in zijn uitvoer.

Aanpak (overgenomen uit de review):

| Wat | Hoe |
|---|---|
| Ongeldige of dubbele `Content-Length`, `Transfer-Encoding`, te weinig bytes, time-out | ruwe sockets, omdat `http.client` zulke verzoeken niet maakt |
| Een kopie die faalt of te lang wacht | een eigen helper rond `copy_db` en een korte deadline; een andere verbinding die een slot vasthoudt (`BEGIN IMMEDIATE`, en een open leestransactie) |
| Schijf vol, geen rechten | een gerichte `OSError` (bijvoorbeeld `ENOSPC`) uit één vervangen functie, en een vervangen `shutil.disk_usage` |
| Een beschadigd bestand | deterministisch: vaste bytes op een vaste plek in een tabelpagina overschrijven, en een afgekapt bestand |
| Verlopen | een ingespoten klok, geen wachttijden |
| Gelijktijdigheid | `threading.Event` en `Barrier`, elke `wait()` en `join()` met een bovengrens |

Testbestanden voor versie 0 en 1 worden in de test opgebouwd zoals in
`tests/test_migrations.py`: versie 0 met alleen `transactions` (en een
variant met alle 17 tabellen), versie 1 met de 17 tabellen, oude
categorienamen in `tx_overrides` en `merchant_rules`, een eigen categorie
met een botsende naam, instellingen en een paar transacties.

Downloaden:

- een geldige SQLite-database met dezelfde rijen en `user_version` als de
  live database, `integrity_check` ok, `journal_mode` delete; naam
  `finapp-backup-JJJJ-MM-DD-UUMM.db` in `Content-Disposition`;
- ook vanuit een live database in WAL-modus;
- de download maakt het bewaarde antwoord van `/api/data` niet ongeldig
  (`DataCache.computed` blijft gelijk);
- een andere verbinding houdt een slot vast: na de deadline een melding,
  geen tijdelijk bestand achter;
- geen `finapp.tmp-*` achter, ook niet als het kopiëren faalt of de
  verbinding halverwege wegvalt;
- zonder `X-FinApp` of met twee `X-FinApp`-koppen: `403`.

Terugzetten, controle:

- een geldige back-up van dezelfde versie: samenvatting met de juiste
  aantallen, periode en versie; de live database is ongewijzigd;
- een kapot bestand en een afgekapt bestand: geweigerd als beschadigd;
- een tekstbestand en een SQLite-database zonder FinApp-tabellen:
  geweigerd als "geen back-up van FinApp";
- een database met een trigger, een view en een virtuele tabel: geweigerd,
  en de trigger is niet uitgevoerd;
- `user_version` hoger dan de app en negatief: geweigerd;
- versie 0 met alleen `transactions`, en versie 1: samenvatting met
  "wordt omgezet naar versie 2";
- een omzetting die faalt (vervangen `MIGRATIONS`-functie): geweigerd,
  live database ongewijzigd;
- een onbekende tabel en een onbekende kolom vallen weg; bekende tabellen
  en kolommen komen volledig over;
- een instelling met het verkeerde type (`own_ibans` als tekst) en
  ongeldige JSON: geweigerd; een onbekende sleutel blijft staan;
- een database die de leesproef niet doorstaat (een bedrag als tekst die
  `Store.data()` laat falen): geweigerd;
- de upload wordt alleen gelezen (`immutable`): er verschijnt geen `-wal`
  of `-shm` naast de upload, ook niet bij WAL in de kop;
- te groot (`RESTORE_MAX_BYTES` in de test verlaagd): `413`, inhoud niet
  gelezen, verbinding dicht; ontbrekende, dubbele, negatieve of ongeldige
  `Content-Length`, of `Transfer-Encoding`: geweigerd, verbinding dicht;
  minder bytes dan aangekondigd en een time-out: `400`;
- een tweede upload terwijl de eerste loopt: `409`, en de eerste gaat
  gewoon door;
- te weinig schijfruimte: geweigerd vóór het lezen;
- zonder `X-FinApp`: `403`.

Terugzetten, bevestigen:

- de live database bevat precies de gegevens van de verse database (ook
  `own_ibans` en de andere instellingen), `user_version` is die van de app,
  `integrity_check` ok;
- een oudere back-up is na het terugzetten omgezet;
- de automatische kopie `finapp.backup-v2-…-voor-terugzetten.db` bestaat,
  bevat de gegevens van vóór het terugzetten, heeft de rechten van de
  database en staat er alleen als ze gecontroleerd is (een mislukte kopie
  laat alleen een `tmp-backup` achter, dat wordt opgeruimd);
- mislukt de automatische kopie of is er te weinig ruimte: niets
  teruggezet;
- een andere verbinding houdt een slot vast tijdens het vervangen: na de
  deadline "mislukt vóór de vervanging", gegevens ongewijzigd;
- een mislukte nacontrole (vervangen functie): de melding met het pad van
  de automatische kopie;
- de live gegevens veranderen tussen controle en bevestigen (een
  transactie erbij): `409` met de nieuwe samenvatting; daarna lukt
  bevestigen;
- het bewaarde antwoord van `/api/data` is ongeldig: een `GET` na het
  antwoord toont de gegevens van de back-up;
- WAL: een upload met WAL in de kop in een live database zonder WAL, en een
  upload met een andere paginagrootte in een live database in WAL-modus;
  de live database houdt haar modus;
- een verlopen en een onbekend token: `400`; een onbekend token verwijdert
  niets; annuleren verwijdert alleen het eigen bestand; een tweede
  controle vervangt de eerste en verwijdert haar bestand; een timer van
  een oud token raakt een nieuwe controle niet;
- opruimen bij het starten: oude `finapp.tmp-*` weg, jonge en andere
  bestanden blijven; de tweede ronde ruimt de jonge later op;
- de vlag `Store.restoring` staat precies tijdens automatische kopie en
  vervangen, ook na een fout weer uit.

Toegang, voor alle drie de routes:

- met wachtwoord ingesteld: zonder of met een verkeerd wachtwoord `401`,
  met het goede wachtwoord werkt het;
- zonder wachtwoord op deze computer (`127.0.0.1`): werkt;
- thuisnetwerkmodus met `FINAPP_NO_PASSWORD=1`: werkt vanaf een privé-IP,
  en de bestaande weigering van een ongeldige host blijft;
- het wachtwoord van de server is na terugzetten ongewijzigd.

Frontend: een paar tests in `tests/test_trends.py` (dat bestand draait al
in de job JavaScript van `.github/workflows/controle.yml`, net als de test
voor #72), met `jsdriver.py`: het paneel met waarschuwing en knoppen; de
samenvatting met verzonnen waarden en "wordt omgezet"; `esc()` op een
bestandsnaam met `<`; *Terugzetten* stuurt `confirm` met het token,
*Annuleren* `cancel`; een `409` met een nieuwe samenvatting toont die; de
bestandsnaam uit `Content-Disposition`. Een eigen testbestand zou een
wijziging van de workflow vragen; daarom niet.

Daarnaast `python3 -m py_compile app/*.py`, alle tests, en de controle met
de hand (taak 9).

## Risico's

- **Gegevens kwijt door terugzetten.** Afgevangen met de automatische kopie
  vooraf (zonder gecontroleerde kopie geen terugzetting), de
  ruimtecontrole, de samenvatting met "Nu in FinApp" die bij bevestigen
  opnieuw wordt nagegaan, en een vervanging in één transactie als laatste
  stap.
- **Een kwaadaardig of vreemd bestand.** Het bestand komt nooit zelf in de
  live database: de app bouwt een verse database uit de eigen `SCHEMA` en
  neemt alleen bekende tabellen en kolommen over, met vaste SQL. Daarvoor:
  alleen lezen (`immutable`), `trusted_schema=OFF`, een authorizer zonder
  `ATTACH`, geen triggers, views of virtuele tabellen, integriteit, versie,
  typen van instellingen en een leesproef. Alleen na inloggen (als dat is
  ingesteld) en met `X-FinApp`.
- **De download bevat alle persoonlijke gegevens.** Waarschuwing in het
  scherm en in de README; alleen te starten door de app zelf; de tijdelijke
  kopie staat 0600 in de map van de database en gaat direct weg.
- **Schijfruimte.** Terugzetten vraagt tijdelijk ongeveer vier keer de
  grootte van de database (upload en werkkopie tijdens de controle; verse
  database, automatische kopie en journaal bij bevestigen). Vooraf
  gecontroleerd, twee keer.
- **Vastlopen.** Elke kopie heeft een deadline en elke verbinding een
  korte busy-timeout; een upload heeft time-outs; er loopt één terugzetting
  tegelijk en een tweede krijgt direct `409`.
- **Het foutenlog (#65) schrijft tijdens het vervangen.** De vlag
  `Store.restoring` en de begrensde kopie; het koppelvlak staat in §6 en
  wordt in #65 overgenomen.
- **Overblijfsels.** Tijdelijke bestanden gaan op elke route weg, en
  anders bij verlopen, de volgende start of de tweede opruimronde; getest.
- **Een tweede FinApp op dezelfde map.** Wordt niet ondersteund; het
  opruimen raakt alleen het eigen patroon en alleen bestanden ouder dan een
  uur.

## Scherm

*Instellingen › Opslag*. Het bestaande paneel *Opslag* blijft zoals het is,
behalve dat de zin "Maak hier af en toe een back-up van." wordt: "Maak af
en toe een back-up, hieronder." Daaronder komt een nieuw paneel
**Back-up**. Alle voorbeeldwaarden hieronder zijn verzonnen.

### Paneel Back-up, begintoestand

Kop (h2): **Back-up**

Tekst (muted): "Een back-up is een kopie van al je gegevens in FinApp:
transacties, categorieën en regels, labels, vakanties, vermogen, hypotheek
en instellingen. Bewaar hem op een veilige plek."

Waarschuwing (`.notice`): "Het bestand bevat al je financiële gegevens,
met rekeningnummers en namen van tegenpartijen. Deel het niet en bewaar het
niet onversleuteld in de cloud."

Knop (primair): **Back-up downloaden**
- Tijdens het maken: uitgeschakeld, tekst "Back-up maken…".
- Daarna slaat de browser `finapp-backup-2026-12-24-1405.db` op; toast
  "Download gestart".

Tussenkop (h3): **Back-up terugzetten**

Tekst (muted): "Vervangt alle gegevens in FinApp door die uit een eerder
gedownloade back-up. Vlak daarvoor bewaart de app zelf een kopie van de
huidige gegevens naast de database. Je wachtwoord en de manier waarop de
app bereikbaar is, veranderen niet."

Knop (gewoon): **Bestand kiezen…** (opent de bestandskiezer, `.db`)
- Tijdens uploaden en controleren: uitgeschakeld, tekst "Bestand
  controleren…".

### Samenvatting vóór bevestigen

Op de plek van de knop *Bestand kiezen…*, in een omlijnd vak:

Kop (h3): **Dit bestand terugzetten?**

Tabel met drie kolommen:

| | In het bestand | Nu in FinApp |
|---|---|---|
| Bestandsnaam | finapp-backup-2026-11-30-2114.db (9,0 MB) | |
| Transacties | 4.812 | 5.032 |
| Periode | 3 januari 2017 – 28 november 2026 | 3 januari 2017 – 23 december 2026 |
| Imports | 118, laatste op 29 november 2026 | 121, laatste op 23 december 2026 |
| Eigen regels | 12 | 14 |
| Databaseversie | 2 | 2 |

Varianten:
- Een oudere back-up: *Databaseversie* "1, wordt bij terugzetten omgezet
  naar versie 2".
- Een lege database: *Transacties* "0", *Periode* "–", *Imports* "0".

Waarschuwing (`.notice`) onder de tabel: "Alle gegevens die nu in FinApp
staan, worden vervangen. Wat je na het maken van deze back-up hebt
ingevoerd of geïmporteerd, staat daarna alleen nog in de kopie die de app
vlak voor het terugzetten maakt."

Kleine tekst (muted): "Eigen rekeningen, het woongebied en de andere
instellingen in de app komen uit de back-up. Deze controle blijft 15
minuten geldig."

Knoppen: **Terugzetten** (`button.danger`) en **Annuleren** (gewoon).
- Tijdens terugzetten: beide uitgeschakeld, tekst "Terugzetten…".
- *Annuleren*: terug naar de begintoestand, geen melding.

**Samenvatting verouderd.** Zijn de gegevens in FinApp tussen controle en
bevestigen veranderd, dan blijft het vak staan met de nieuwe kolom "Nu in
FinApp" en daarboven (`.notice`): "De gegevens in FinApp zijn intussen
veranderd. Kijk de samenvatting opnieuw na en bevestig nog een keer."

### Na succes

Het vak wordt een melding (`.notice.info`), die blijft staan tot je een
ander tabblad kiest:

"**Back-up teruggezet.** FinApp toont nu de gegevens uit
finapp-backup-2026-11-30-2114.db. De gegevens van daarvoor staan in
/data/finapp.backup-v2-20261224-140512-voor-terugzetten.db (12,3 MB); de
app gooit die kopie niet weg. Heb je FinApp nog in een ander venster of op
een ander apparaat open, ververs dat dan."

Bij een oudere back-up komt erbij: "De back-up is omgezet naar
databaseversie 2."

Daarnaast een toast: "Back-up teruggezet".

Mislukt daarna het ophalen van de gegevens: "**Back-up teruggezet**, maar
het verversen van deze pagina is mislukt. Ververs de pagina." (met de rest
van de melding hierboven).

### Foutmeldingen

Onder de knop in het paneel (`.notice`); daarna weer de begintoestand,
zodat je een ander bestand kunt kiezen. Op de plek van "(…)" staat de
technische oorzaak, zoals bij de bestaande meldingen over de database;
`/data` is de map van de database.

| Geval | Melding |
|---|---|
| Geen SQLite-bestand | "Dit is geen back-up van FinApp: het bestand is geen database. Er is niets veranderd." |
| Integriteitscontrole faalt | "Dit bestand is beschadigd: de controle van de database is mislukt. Er is niets veranderd." |
| Tabellen ontbreken | "Dit is geen back-up van FinApp: de tabel transactions ontbreekt. Er is niets veranderd." (met de eerste ontbrekende tabel) |
| Triggers, views of virtuele tabellen | "Dit bestand bevat onderdelen die FinApp zelf nooit maakt en wordt daarom niet teruggezet. Er is niets veranderd." |
| Instellingen of gegevens ongeldig (typen, leesproef) | "De gegevens in dit bestand kan FinApp niet lezen (…). Er is niets veranderd." |
| Nieuwere versie | "Deze back-up heeft databaseversie 3; deze FinApp kent versie 2. Werk FinApp eerst bij en zet de back-up daarna terug. Er is niets veranderd." |
| Omzetten mislukt | "De back-up kon niet worden omgezet naar databaseversie 2 (…). Er is niets veranderd." |
| Te groot | "Het bestand is groter dan 200 MiB; zo'n groot bestand kan FinApp niet terugzetten. In de README staat hoe het met de hand kan." |
| Upload afgebroken of te traag | "Het bestand is niet helemaal aangekomen. Probeer het opnieuw." |
| Er loopt al een controle of terugzetting (409) | "Er wordt al een back-up gecontroleerd of teruggezet, misschien in een ander venster. Wacht tot dat klaar is en probeer het opnieuw." |
| Te weinig schijfruimte | "Er is te weinig vrije ruimte op de schijf van de database om veilig terug te zetten: nodig is ongeveer 48 MB, vrij is 31 MB. Er is niets veranderd." |
| Controle verlopen of onbekend | "De controle van het bestand is verlopen. Kies het bestand opnieuw." |
| Automatische kopie mislukt | "Er kon geen kopie van de huidige gegevens worden gemaakt (…), dus er is niets teruggezet. Controleer de schijfruimte en de schrijfrechten op /data." |
| Mislukt vóór de vervanging (ook een slot dat niet vrijkomt) | "Het terugzetten is mislukt (…). Je gegevens zijn niet veranderd." |
| Vervangen, nacontrole mislukt | "De back-up is teruggezet, maar de controle daarna is mislukt (…). De gegevens van vóór het terugzetten staan in /data/finapp.backup-v2-20261224-140512-voor-terugzetten.db (12,3 MB); die kopie kun je hier op dezelfde manier terugzetten." |
| Download mislukt | "De back-up kon niet worden gemaakt (…). Controleer de schijfruimte en de schrijfrechten op /data." |

## Open keuzes voor de eigenaar

1. **Tijdstip van de back-up (was keuze 2).** Aanbevolen door de
   orchestrator en Codex: geen markering in de database (de download is dan
   een exacte kopie), wel datum en tijd in de naam,
   `finapp-backup-JJJJ-MM-DD-UUMM.db`. De samenvatting toont dan
   bestandsnaam, periode, laatste import en aantallen, zonder rij "Gemaakt
   op". Alternatief (het eerste concept): de app zet in de download een
   instelling `backup_made_at`, zodat de samenvatting "Gemaakt op" toont,
   ook als het bestand een andere naam heeft gekregen; de download is dan op
   die ene rij na gelijk aan de database. Dit plan en de sectie *Scherm*
   gaan uit van de aanbeveling.

## Review

Codex beoordeelde het eerste concept (commit 5f467f2) op 2026-12-24:
akkoord na verwerking van de punten hieronder. De orchestrator woog de
bevindingen; alles is overgenomen.

| Bevinding van Codex | Wat ermee gedaan is |
|---|---|
| 1, 2, 8, 11: het geüploade bestand werd na controle zelf in de live database gekopieerd; een vreemd bestand kan zo meer meebrengen dan de controle ziet | Andere kern: alleen-lezen openen met `immutable`, `trusted_schema=OFF`, authorizer zonder `ATTACH`; omzetten op een werkkopie; een verse database uit de eigen `SCHEMA` met alleen bekende tabellen en kolommen, vaste SQL, typecontrole van instellingen en een leesproef (§3). Verplichte tabellen per historische versie, zodat versie 0 met alleen `transactions` werkt. Geen `VACUUM` meer nodig. |
| 3: wat als het na `backup()` misgaat | Drie uitkomsten met eigen meldingen; alle inhoudelijke stappen vooraf; de vervanging is de laatste handeling (§4). |
| 4: `backup()` kan oneindig wachten | `copy_db` met eigen, gesloten verbindingen, busy-timeout en een deadline in de `progress`-callback, voor download, werkkopie, automatische kopie en vervanging; uitgeprobeerd (zie *Uitgeprobeerd*) en getest met een slot van een andere verbinding (§1). |
| 5: het foutenlog uit #65 neemt geen `Store.lock` | Vlag `Store.restoring` als koppelvlak (§6). |
| 6: uploads | Strenge `Content-Length` (één, ASCII, hooguit 9 cijfers, hooguit 200 MiB), `Transfer-Encoding` geweigerd, verbinding sluiten, `409` bij een tweede, time-outs, eigen grens voor het JSON-verzoek, nieuwe melding over 200 MiB en de README (§3, §4, §9). |
| 7, 18: schijfruimte en tijdelijke bestanden van SQLite | Ruimtecontrole twee keer; onderbouwing en meting voor de tijdelijke bestanden van SQLite; pad en grootte van de automatische kopie na succes; opruimen in de README (§5, §9). |
| 9: de samenvatting kan verouderd zijn | "Nu in FinApp" bij bevestigen opnieuw; bij verschil `409` met een nieuwe samenvatting; één `summary(c)` zonder slot; timers en annuleren alleen op het eigen token (§4, §5). |
| 10: crash en opruimen | Automatische kopie eerst onder een tijdelijke naam, pas na controle hernoemd; tweede opruimronde; descriptors en verbindingen expliciet dicht; crash vóór, tijdens en na de commit beschreven (§5). |
| 12: download | `GET` blijft, met precies één `X-FinApp: 1` en een gedeelde helper voor de beveiligingskoppen; test dat de download het bewaarde antwoord niet ongeldig maakt (§2). |
| 13: volgorde in `do_POST` | `/api/restore/check` vóór de algemene lezer (§3). |
| 14: acceptatiecriterium over het wachtwoord | Herschreven: `_guard` vraagt het alleen als het is ingesteld; tests ook zonder wachtwoord (*Testen*, *Acceptatiecriteria*). |
| 15: frontend | `response.ok` vóór `blob()`, object-URL later vrijgeven, toast "Download gestart", `esc()` en `encodeURIComponent()`, `await reload()` met een aparte melding als dat mislukt, verversen alleen voor deze pagina (§8). |
| Testaanpak | Tabel in *Testen* overgenomen: ruwe sockets, eigen helper voor de kopie, gerichte `OSError`, deterministisch beschadigen, ingespoten klok, `Event` en time-outs; de SQLite-versie in de testuitvoer. |
| Open keuzes | 1 (foutenlog uit de back-up) en 3 (kopieën bewaren, grootte tonen) overgenomen; 2 als aanbeveling voor de eigenaar (zie *Open keuzes*). |

## Acceptatiecriteria

- *Instellingen › Opslag* heeft een paneel *Back-up* zoals onder *Scherm*
  en op het canvas.
- *Back-up downloaden* levert `finapp-backup-JJJJ-MM-DD-UUMM.db`: een
  geldige, exacte en consistente kopie (test), zonder dat het bewaarde
  antwoord van `/api/data` vervalt (test). Zonder `X-FinApp` geweigerd
  (test).
- Terugzetten toont eerst de samenvatting en verandert niets tot je
  bevestigt; zijn de gegevens intussen veranderd, dan eerst een nieuwe
  samenvatting (test).
- Een kapot bestand, een niet-FinApp-bestand, een bestand met triggers,
  views of virtuele tabellen, ongeldige instellingen en een te nieuwe of
  negatieve versie worden geweigerd met de meldingen uit *Scherm*, zonder
  iets te veranderen (test).
- Een oudere back-up (versie 0, ook met alleen `transactions`, en versie 1)
  wordt teruggezet en omgezet (test).
- In de live database komen alleen tabellen en kolommen uit de eigen
  `SCHEMA` (test).
- Vóór elke terugzetting staat er een gecontroleerde automatische kopie
  naast de database; zonder die kopie of zonder genoeg ruimte geen
  terugzetting (test). Na succes toont de app pad en grootte.
- Geen enkele kopie wacht langer dan de deadline op een slot (test).
- Na terugzetten toont deze pagina direct de teruggezette gegevens (test op
  het bewaarde antwoord, en met de hand).
- Geen tijdelijke bestanden achter na succes, fout, annuleren of verlopen;
  overblijfsels van een crash verdwijnen bij de volgende start of de tweede
  opruimronde (test).
- De routes staan achter dezelfde `_guard` als de rest: met een ingesteld
  wachtwoord alleen na inloggen, zonder wachtwoord zoals de rest van de
  app (op deze computer, of op het thuisnetwerk met
  `FINAPP_NO_PASSWORD=1`); getest in alle drie de modi. Terugzetten
  verandert het wachtwoord en de toegang niet.
- README beschrijft downloaden, terugzetten, opruimen van de kopieën en
  terugzetten met de hand; alle bestaande tests groen,
  `tests/test_backup.py` erbij.
