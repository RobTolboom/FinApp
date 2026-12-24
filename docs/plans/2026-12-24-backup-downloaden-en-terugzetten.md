# Plan: back-up downloaden en terugzetten (#17)

Datum: 2026-12-24. Concept, nog niet goedgekeurd. Codex beoordeelt het plan,
de eigenaar keurt het plan en het ontwerp op het canvas goed voordat er
gebouwd wordt.

## Doel

Alle transacties, correcties, regels en instellingen staan in één
databasebestand op de eigen computer of NAS. Wie dat bestand kwijtraakt,
raakt al dat werk kwijt. Voortaan:

1. download je met één knop onder *Instellingen › Opslag* een consistente
   kopie van de database, `finapp-backup-JJJJ-MM-DD.db`;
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

## Wat er nu is

- `Store._backup(c, version)` (`app/app.py`) maakt vóór een omzetting met
  `Connection.backup()` een kopie naast de database
  (`finapp.backup-v<n>-<JJJJMMDD-uummss>.db`), doet een
  `PRAGMA integrity_check` op de kopie, geeft haar dezelfde rechten als de
  database en ruimt een halve kopie op. Bij een fout: `DatabaseFout` met de
  tekst "dus er is niets omgezet".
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
- `GET`-routes kennen alleen `_guard`, geen `X-FinApp`.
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

## Ontwerp

### 1. Downloaden: `GET /api/backup`

- Achter `_guard` (host en wachtwoord) **en** de kop `X-FinApp: 1`, ook al
  is het een `GET`. Zo kan een andere website geen download laten starten:
  een eigen kop kan alleen een script van FinApp zelf meesturen. De knop
  haalt het bestand daarom met `fetch()` op en biedt het aan via een
  `blob:`-adres (zie *Scherm*). Geen `POST`, omdat elk `POST` het bewaarde
  antwoord van `/api/data` ongeldig maakt.
- Werkwijze:
  1. Een tijdelijk bestand in de map van de database met
     `tempfile.mkstemp(dir=..., prefix="finapp.download-", suffix=".tmp")`
     (rechten 0600). Niet in `/tmp`: in Docker staat dat in het geheugen.
  2. Onder `Store.lock`: `Connection.backup()` van de live database naar
     dat bestand. Een `backup()` met alle pagina's in één stap is al een
     consistente momentopname; het slot zorgt er daarnaast voor dat een
     download nooit midden in een terugzetting valt. Het slot is alleen
     nodig voor het kopiëren (milliseconden tot hooguit enkele seconden),
     niet voor het versturen.
  3. In de kopie: `PRAGMA journal_mode=DELETE` (één losstaand bestand,
     ook als de live database in WAL-modus staat), de instelling
     `backup_made_at` met het tijdstip (lokale tijd, `JJJJ-MM-DDTuu:mm:ss`)
     en `PRAGMA integrity_check`. Het tijdstip is voor de samenvatting bij
     terugzetten; de download is daardoor op die ene rij na gelijk aan de
     database (keuze 2).
  4. Versturen in blokken van 1 MB (`shutil.copyfileobj`), met
     `Content-Type: application/octet-stream`,
     `Content-Disposition: attachment; filename="finapp-backup-2026-12-24.db"`,
     `Content-Length` en dezelfde kopregels als `_send()` (`no-store`,
     `nosniff`, CSP).
  5. Het tijdelijke bestand altijd weg in een `finally`, ook als de browser
     de verbinding verbreekt.
- Fout bij het maken (schijf vol, geen rechten, kopie beschadigd): `500`
  met een melding voor de gebruiker en geen tijdelijk bestand achter.

### 2. Terugzetten in twee stappen

**Stap 1, `POST /api/restore/check`.** De inhoud is het bestand zelf
(zoals bij `/api/import`), de naam in `X-Filename`.

1. `Content-Length` precies één keer, alleen cijfers (zoals bij
   `/api/rules`); groter dan `RESTORE_MAX_BYTES` (200 MB): `413` zonder de
   inhoud te lezen, en de verbinding sluiten (`close_connection`), zodat de
   ongelezen inhoud niet als volgend verzoek wordt gelezen. Een lege inhoud:
   `400`.
2. De inhoud in blokken van 1 MB naar een tijdelijk bestand in de map van
   de database (`finapp.upload-XXXX.tmp`, 0600). Nooit helemaal in het
   geheugen. Breekt de verbinding af of komen er minder bytes dan
   aangekondigd: bestand weg, `400`.
3. De controle (§3). Bij elke weigering gaat het tijdelijke bestand direct
   weg.
4. Is het bestand ouder dan de app: de omzettingen draaien **op het
   tijdelijke bestand** (zelfde code als bij het starten, §4). Mislukt
   dat, dan is er niets veranderd en krijgt de gebruiker dat te horen
   vóór de bevestiging.
5. Het tijdelijke bestand klaarmaken voor het terugzetten:
   `PRAGMA journal_mode=DELETE`, `PRAGMA page_size` gelijk aan die van de
   live database, `VACUUM`, en daarna opnieuw `PRAGMA integrity_check`.
   Uitgeprobeerd met Python 3.9 / SQLite 3.54: zonder deze stap zet een
   bestand in WAL-modus de live database ook in WAL-modus, en mislukt het
   terugzetten in een live database in WAL-modus met een andere
   paginagrootte ("attempt to write a readonly database"). Met deze stap
   lukken beide en houdt de live database haar eigen modus.
6. Een samenvatting (§5) en een **token** (`secrets.token_urlsafe(16)`),
   15 minuten geldig. Er staat hooguit één terugzetting klaar: een nieuwe
   controle vervangt de vorige en verwijdert haar bestand.

Antwoord (voorbeeld, verzonnen waarden):

```json
{"token": "…", "expires_in": 900,
 "file": {"name": "finapp-backup-2026-11-30.db", "size": 9437184,
          "made_at": "2026-11-30T21:14:05", "version": 2, "migrates_to": null,
          "transactions": 4812, "date_from": "2017-01-03", "date_to": "2026-11-28",
          "imports": 118, "last_import": "2026-11-29T20:02:11", "own_rules": 12},
 "current": {"version": 2, "transactions": 5032, "date_from": "2017-01-03",
             "date_to": "2026-12-23", "imports": 121, "last_import": "2026-12-23T19:40:00",
             "own_rules": 14}}
```

**Stap 2, `POST /api/restore`** met JSON `{"action": "confirm", "token": …}`
of `{"action": "cancel", "token": …}`.

- `cancel`: het tijdelijke bestand weg, `{"ok": true}`.
- `confirm`, onder `Store.lock`:
  1. Token onbekend of verlopen: `400`, "De controle is verlopen …".
  2. **Automatische kopie** van de huidige database met `_backup`, met een
     eigen naam: `finapp.backup-v2-20261224-140512-voor-terugzetten.db`
     (zelfde begin als de kopieën vóór een omzetting, zodat ze bij elkaar
     staan). Mislukt die, dan wordt er niets teruggezet.
  3. `Connection.backup()` van het tijdelijke bestand naar de live
     database, met alle pagina's in één stap. Dat is één transactie op de
     live database: lukt het niet, dan blijft die zoals hij was. Geen
     bestanden verwisselen: de live database houdt zo haar naam, eigenaar,
     rechten en ACL's (op een Synology belangrijk), en verbindingen van
     andere verzoeken blijven geldig. De `-wal` en `-shm` van de live
     database beheert SQLite zelf.
  4. Op de live database: `PRAGMA integrity_check`, `user_version` moet de
     versie van de app zijn, en de instelling `backup_made_at` gaat weg
     (anders zou een latere handmatige kopie een oude datum tonen).
  5. Het tijdelijke bestand weg, het token vervalt.
  6. Een regel in de uitvoer (`docker compose logs`): "Back-up teruggezet
     uit finapp-backup-2026-11-30.db; kopie van daarvoor: …". Zonder
     inhoud van gegevens.
  7. Antwoord: `{"ok": true, "backup_path": "…", "migrated_from": 1 of null}`.
- `do_POST` maakt daarna zoals altijd het bewaarde antwoord van
  `/api/data` ongeldig, vóór het antwoord teruggaat. Een berekening die
  tijdens het terugzetten liep, wordt door de bestaande controle op de
  generatie niet bewaard.

**Gelijktijdigheid.** Een eigen slot `Store.restore_lock` beschermt het
klaarstaande token en zorgt dat er één controle of terugzetting tegelijk
loopt. De controle (stap 1, met integriteitscontrole, omzetten en
`VACUUM`) houdt `Store.lock` **niet** vast, zodat de app intussen gewoon
werkt. De bevestiging neemt eerst `restore_lock` en dan `Store.lock`; die
volgorde is overal gelijk en geen methode met `Store.lock` neemt
`restore_lock`.

**Opruimen.** Het tijdelijke bestand gaat weg bij een weigering, bij
annuleren, na het terugzetten, bij een nieuwe controle, na verlopen (een
`threading.Timer` als daemon, plus een controle bij elk verzoek aan
`/api/restore*`), en bij het starten: `Store` verwijdert dan in de map van
de database `finapp.upload-*.tmp` en `finapp.download-*.tmp` die ouder zijn
dan een uur (overblijfsels van een afgebroken proces). Alleen deze twee
patronen, met de naam van de database als begin, nooit iets anders. Steeds
met de `-wal`, `-shm` en `-journal` die SQLite naast een tijdelijk bestand
kan maken (een upload in WAL-modus maakt die bij het openen aan).

### 3. Wat een geldige FinApp-database is

Op volgorde, en stoppen bij de eerste weigering:

1. De eerste 16 bytes zijn `SQLite format 3\0`.
2. Openen met `PRAGMA trusted_schema=OFF`; `PRAGMA integrity_check` geeft
   `ok`.
3. `PRAGMA user_version` is niet hoger dan `len(MIGRATIONS)`.
4. In `sqlite_master` alleen tabellen en indexen: **geen triggers, views of
   virtuele tabellen**. Die maakt FinApp nooit, en een trigger zou na het
   terugzetten bij elke wijziging code in de database uitvoeren. Deze
   controle komt vóór elke schrijfactie op het bestand (omzetten,
   `VACUUM`). Onbekende gewone tabellen mogen: die doen niets, en een
   nieuwere FinApp kan een tabel toevoegen zonder het versienummer te
   verhogen (zoals het foutenlog uit #65).
5. De 17 tabellen die FinApp vanaf de eerste versie heeft, bestaan
   (`transactions`, `imports`, `tx_overrides`, `merchant_rules`,
   `recurring_overrides`, `categories`, `settings`, `tx_flags`, `vacations`,
   `balances`, `assets`, `valuations`, `labels`, `tx_labels`,
   `mortgage_parts`, `mortgage_rates`, `mortgage_corrections`).
6. Na het omzetten en `SCHEMA` (dat ontbrekende nieuwere tabellen zoals
   `own_rules` aanmaakt): elke tabel uit `SCHEMA` heeft minstens de
   kolommen uit `SCHEMA`. Vergeleken met een database in het geheugen
   waarop `SCHEMA` is toegepast, zodat er geen tweede lijst met kolommen
   in de code komt.
7. De instellingen in `settings` zijn geldige JSON (anders faalt
   `Store.settings()` straks bij elke aanvraag).

Een automatische kopie van de app zelf (`finapp.backup-v1-….db`) en een
database van de Mac voldoen hieraan en kunnen dus ook worden teruggezet.

### 4. Omzetten: één stuk code voor starten en terugzetten

`Store._migrate()` wordt opgesplitst: een functie die op een gegeven
verbinding `SCHEMA` toepast en de omzettingen vanaf een versie draait
(`apply_migrations(c, version)`), en `_migrate()` dat zoals nu eerst de
versie controleert en de back-up maakt. Bij het terugzetten draait
`apply_migrations` op het tijdelijke bestand, zonder extra back-up: het
origineel staat nog bij de gebruiker. `_backup` krijgt een achtervoegsel
voor de naam en een melding per doel ("dus er is niets omgezet" of "dus
er is niets teruggezet"). Geen wijziging van `SCHEMA` en geen nieuwe
omzetting.

Zet je een back-up van versie 1 terug, dan maakt `_migrate_2` zoals bij het
starten zo nodig `renamed_categories` aan; *Instellingen › Categorieën*
toont dat al.

### 5. Samenvatting

Voor het bestand en voor de huidige database, met dezelfde functie:

| Veld | Bron |
|---|---|
| Bestandsnaam en grootte | `X-Filename` en de ontvangen bytes (alleen het bestand) |
| Gemaakt op | instelling `backup_made_at`; ontbreekt die (een automatische kopie of een handmatige kopie), dan "onbekend" (alleen het bestand) |
| Databaseversie | `PRAGMA user_version`, en zo nodig "wordt omgezet naar versie 2" |
| Transacties | `COUNT(*)` |
| Periode | `MIN(date)`, `MAX(date)` van de transacties |
| Imports, laatste import | `COUNT(*)` en `MAX(imported_at)` van `imports` |
| Eigen regels | `COUNT(*)` van `own_rules` (0 als de tabel ontbrak) |

Gelezen vóór het omzetten, zodat de versie die van het bestand is. Geen
namen, bedragen of rekeningnummers in de samenvatting.

### 6. Wat wel en niet terugkomt

- **Alles in de database** komt uit de back-up: transacties, imports,
  categorieën, handmatige keuzes, tegenpartij-regels, eigen regels, labels,
  vakanties, vermogen, hypotheek en de instellingen in de app (eigen
  rekeningen en namen, afgesloten rekeningen, hypotheeksplitsing,
  woongebied). Wat je na de back-up hebt ingevoerd, staat daarna alleen nog
  in de automatische kopie.
- **Niet:** het wachtwoord, de gebruikersnaam, de thuisnetwerkmodus en de
  toegestane hosts. Die staan in omgevingsvariabelen, niet in de database;
  terugzetten verandert dus niets aan wie erbij kan. Dit staat ook in het
  scherm.
- **Foutenlog (#65).** Wordt gelijktijdig gepland als nieuwe tabel in
  `SCHEMA` (`CREATE TABLE IF NOT EXISTS`). Een back-up neemt hem mee. Zet
  je een back-up terug van vóór #65, dan maakt `SCHEMA` de tabel tijdens de
  controle aan, leeg. Na het terugzetten is het log dat van de back-up
  (keuze 1). Wordt #65 eerder gemerged, dan komt dit in de tests; anders
  komt het in de PR van #65.

### 7. Frontend

In `app/static/app.js`, binnen `settingsStorage()` en de bestaande
klik-handler; geen nieuwe bestanden.

- Downloaden: `fetch("/api/backup", {headers: {"X-FinApp": "1"}})`,
  bestandsnaam uit `Content-Disposition` (anders
  `finapp-backup-<vandaag>.db`), `URL.createObjectURL`, een tijdelijke
  `<a download>` aanklikken, het adres daarna vrijgeven. Fout: de melding
  van de server in het paneel. Werkt dit onder de huidige CSP niet in een
  van de browsers, dan stop ik en meld ik dat (geen CSP-wijziging op eigen
  houtje).
- Terugzetten: een verborgen `<input type="file" accept=".db,.sqlite,.sqlite3">`,
  het bestand via `api("/api/restore/check", file, {"X-Filename": …})`
  (zoals bij importeren), daarna de samenvatting in het paneel (zie
  *Scherm*) met de knoppen. Bij bevestigen `api("/api/restore", …)`,
  daarna `reload()` en de melding. Wie het tabblad verlaat of de pagina
  ververst, ziet de samenvatting niet meer; het token verloopt dan vanzelf.
- Eén actie tegelijk: de knoppen zijn uitgeschakeld zolang een verzoek
  loopt (zoals `S.ruleBusy`).
- Nieuwe stijl: `button.danger` (rode rand en tekst) voor *Terugzetten*.
  Waarschuwingen en fouten met de bestaande `.notice`, de melding na
  succes met `.notice.info`.

### 8. README

*Bijwerken en back-ups* bijwerken:

- nieuw: downloaden en terugzetten onder *Instellingen › Opslag*, met wat
  er in het bestand zit, dat het al je gegevens bevat, wat wel en niet
  terugkomt (wachtwoord niet), en de automatische kopie
  `finapp.backup-v<n>-<datum>-<tijd>-voor-terugzetten.db`;
- de alinea "Zet je zelf een back-up terug … stop FinApp dan eerst" blijft
  voor terugzetten met de hand en bewerken met een ander programma, met de
  verwijzing dat het via de app kan terwijl FinApp draait;
- "De app gooit deze kopieën niet weg" geldt ook voor de kopieën vóór
  terugzetten;
- *Terug naar een vorige versie* (Docker) blijft: een oudere code start
  niet met een omgezette database, dus daar is het met de hand terugzetten
  nog nodig.

## Omvang

Eén pull request op `feat/backup-downloaden`, aangemaakt vanuit #17, met
`Closes #17`.

Wel:

- `GET /api/backup`, `POST /api/restore/check`, `POST /api/restore`;
- controle, omzetten van het tijdelijke bestand, automatische kopie,
  terugzetten, opruimen;
- het paneel *Back-up* onder *Instellingen › Opslag*, `button.danger`;
- README; tests.

Niet:

- automatische of geplande back-ups, of back-ups naar een andere plek;
- een lijst van de automatische kopieën in de app om daaruit terug te
  zetten;
- de automatische kopieën opruimen (keuze 3);
- versleutelen van de download;
- een deel van de gegevens terugzetten of samenvoegen;
- wijzigingen aan `SCHEMA`, `MIGRATIONS`, de CSP of de workflows.

## Takenlijst

1. Dit plan; Codex beoordeelt het; de orchestrator en Codex zijn het eens;
   de eigenaar keurt plan en canvas goed.
2. `app/app.py`: `apply_migrations(c, version)` uit `_migrate()`
   halen, zonder gedragsverandering (bestaande tests in
   `tests/test_migrations.py` blijven groen).
3. `_backup` met achtervoegsel en melding per doel.
4. Download: `Store.backup_copy()` (tijdelijk bestand, kopie, markering,
   controle) en `GET /api/backup` met `X-FinApp`, versturen in blokken,
   opruimen.
5. Terugzetten: `Store.restore_check(path, name)`, `Store.restore_confirm(token)`,
   `Store.restore_cancel(token)`, `restore_lock`, token met verloop,
   opruimen bij het starten; in `do_POST` `/api/restore/check` vóór het
   gewone `rfile.read`, met streng `Content-Length`, 200 MB-grens en
   streamen naar het tijdelijke bestand.
6. Frontend: paneel *Back-up*, downloaden, kiezen, samenvatting,
   bevestigen, annuleren, meldingen; `button.danger` in `style.css`.
7. README bijwerken.
8. Tests (zie hieronder).
9. Controle met de hand: de app met een wegwerpdatabase
   (`python3 app/app.py --db /tmp/finapp-test.db --port 8766 --no-browser`),
   gevuld met `tools/demo_data.py`; downloaden, een ander bestand
   terugzetten, de foutgevallen; in Chrome, Safari en Firefox, ook met
   `FINAPP_PASSWORD` gezet.
10. Canvas: het voorstel gelijk houden aan de code (door de orchestrator);
    na de merge *Ontwikkelversie (main)* bijwerken.

## Testen

Nieuw: `tests/test_backup.py` (Python; `unittest discover` neemt het mee),
met een server op een vrije poort zoals in `tests/test_laadtijd.py` en
verzonnen gegevens (zoals `NL00DEMO0000000001`).

Downloaden:

- de download is een geldige SQLite-database met dezelfde rijen en
  `user_version` als de live database, `integrity_check` ok, met
  `backup_made_at`, `journal_mode` delete; naam
  `finapp-backup-JJJJ-MM-DD.db` in `Content-Disposition`;
- ook vanuit een live database in WAL-modus;
- geen `finapp.download-*.tmp` achter, ook niet als het kopiëren faalt
  (vervangen `Connection.backup` of een map zonder schrijfrechten) of de
  verbinding halverwege wegvalt;
- zonder `X-FinApp`: `403`; met wachtwoord ingesteld en zonder of met een
  verkeerd wachtwoord: `401`; in beide gevallen geen tijdelijk bestand.

Terugzetten, controle:

- een geldige back-up van dezelfde versie: samenvatting met de juiste
  aantallen, periode, versie en "gemaakt op"; de live database is nog
  ongewijzigd;
- een kapot bestand (bytes in het midden overschreven, en een afgekapt
  bestand): geweigerd met de melding over beschadiging;
- een tekstbestand en een SQLite-database zonder FinApp-tabellen:
  geweigerd als "geen back-up van FinApp";
- een database met een trigger, een view en een virtuele tabel: geweigerd,
  en de trigger is niet uitgevoerd;
- `user_version` hoger dan de app: geweigerd met de melding over bijwerken;
- een oudere database (versie 0 en 1, opgebouwd zoals in
  `tests/test_migrations.py`): samenvatting met "wordt omgezet naar
  versie 2";
- een omzetting die faalt (vervangen `MIGRATIONS`-functie): geweigerd vóór
  de bevestiging, live database ongewijzigd;
- te groot (`RESTORE_MAX_BYTES` in de test verlaagd): `413`, inhoud niet
  gelezen; ontbrekende, dubbele of ongeldige `Content-Length`: `400`;
  minder bytes dan aangekondigd: `400`;
- zonder `X-FinApp`: `403`; zonder wachtwoord: `401`.

Terugzetten, bevestigen:

- na bevestigen: de live database bevat precies de gegevens van de back-up
  (ook `own_ibans` en de andere instellingen), `user_version` is die van de
  app, `integrity_check` ok, `backup_made_at` weg;
- een oudere back-up is na het terugzetten omgezet;
- de automatische kopie `finapp.backup-v2-…-voor-terugzetten.db` bestaat,
  bevat de gegevens van vóór het terugzetten en heeft de rechten van de
  database;
- mislukt de automatische kopie (vervangen `_backup`), dan is er niets
  teruggezet;
- het bewaarde antwoord van `/api/data` is ongeldig: een `GET` na het
  antwoord toont de gegevens van de back-up (en `DataCache.computed` gaat
  omhoog);
- WAL: een upload in WAL-modus in een live database zonder WAL, en een
  upload met een andere paginagrootte in een live database in WAL-modus;
  de live database houdt haar modus;
- een verlopen token (tijd in de test vervangen) en een onbekend token:
  `400`, tijdelijk bestand weg; annuleren: tijdelijk bestand weg; een
  tweede controle vervangt de eerste en verwijdert haar bestand;
- na elke test: geen `finapp.upload-*.tmp` of `finapp.download-*.tmp` in de
  map; bij het starten worden oude overblijfsels opgeruimd en andere
  bestanden niet aangeraakt;
- het wachtwoord van de server is na het terugzetten ongewijzigd.

Frontend: een paar tests in `tests/test_trends.py` (dat bestand draait al
in de job JavaScript van `.github/workflows/controle.yml`, net als de test
voor #72), met `jsdriver.py`: het paneel toont waarschuwing en knoppen; de
samenvatting met verzonnen waarden en "wordt omgezet"; *Terugzetten*
stuurt `confirm` met het token; *Annuleren* stuurt `cancel`; de
bestandsnaam uit `Content-Disposition`. Een eigen testbestand zou een
wijziging van de workflow vragen; daarom niet.

Daarnaast `python3 -m py_compile app/*.py`, alle tests, en de controle met
de hand (taak 9).

## Risico's

- **Gegevens kwijt door terugzetten.** Afgevangen met de automatische kopie
  vooraf (zonder kopie geen terugzetting), de samenvatting met "nu in de
  app" ernaast, en een terugzetting in één transactie.
- **Een kwaadaardig of vreemd bestand.** Alleen na inloggen en met
  `X-FinApp`; header, integriteit, versie, geen triggers, views of virtuele
  tabellen, `trusted_schema=OFF`, de verplichte tabellen en kolommen, en
  geldige JSON in `settings`. Alle schrijfacties op het bestand pas na die
  controles en op een eigen tijdelijke kopie.
- **De download bevat alle persoonlijke gegevens.** Waarschuwing in het
  scherm en in de README; alleen te starten door de app zelf (`X-FinApp`);
  de tijdelijke kopie staat 0600 in de map van de database en gaat direct
  weg.
- **Schijfruimte.** Terugzetten vraagt tijdelijk ruim drie keer de grootte
  van de database (upload, automatische kopie, live). Een fout door een
  volle schijf geeft een melding en laat de live database ongemoeid.
- **WAL en paginagrootte.** Zie §2, stap 5; met tests voor beide gevallen.
- **Lang wachten.** De controle van een groot bestand duurt even, maar
  houdt `Store.lock` niet vast; alleen het kopiëren bij bevestigen houdt de
  app kort tegen.
- **Gelijktijdigheid.** Eén vaste volgorde van sloten (`restore_lock`, dan
  `Store.lock`); de bestaande generatiecontrole van `DataCache`.
- **Overblijfsels.** Tijdelijke bestanden gaan op elke route weg, en
  anders bij verlopen of de volgende start; getest.
- **Een tweede FinApp op dezelfde map.** Wordt niet ondersteund; het
  opruimen bij het starten raakt alleen eigen patronen ouder dan een uur.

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
- Daarna: de browser slaat `finapp-backup-2026-12-24.db` op; melding
  (toast): "Back-up gedownload: finapp-backup-2026-12-24.db".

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
| Bestand | finapp-backup-2026-11-30.db (9,0 MB) | |
| Gemaakt op | 30 november 2026, 21:14 | |
| Transacties | 4.812 | 5.032 |
| Periode | 3 januari 2017 – 28 november 2026 | 3 januari 2017 – 23 december 2026 |
| Imports | 118, laatste op 29 november 2026 | 121, laatste op 23 december 2026 |
| Eigen regels | 12 | 14 |
| Databaseversie | 2 | 2 |

Varianten:
- Zonder `backup_made_at` (automatische of handmatige kopie): *Gemaakt op*
  "onbekend".
- Een oudere back-up: *Databaseversie* "1, wordt bij terugzetten omgezet
  naar versie 2".
- Een lege database: *Transacties* "0", *Periode* "–", *Imports* "0".

Waarschuwing (`.notice`) onder de tabel: "Alle gegevens die nu in FinApp
staan, worden vervangen. Wat je na 30 november 2026 hebt ingevoerd of
geïmporteerd, staat daarna alleen nog in de kopie die de app vlak voor het
terugzetten maakt." Zonder *Gemaakt op* begint de tweede zin met "Wat je
na de back-up hebt ingevoerd …".

Kleine tekst (muted): "Eigen rekeningen, het woongebied en de andere
instellingen in de app komen uit de back-up. Deze controle blijft 15
minuten geldig."

Knoppen: **Terugzetten** (`button.danger`) en **Annuleren** (gewoon).
- Tijdens terugzetten: beide uitgeschakeld, tekst "Terugzetten…".
- *Annuleren*: terug naar de begintoestand, geen melding.

### Na succes

Het vak wordt een melding (`.notice.info`), die blijft staan tot je een
ander tabblad kiest:

"**Back-up teruggezet.** FinApp toont nu de gegevens uit
finapp-backup-2026-11-30.db. De gegevens van daarvoor staan in
/data/finapp.backup-v2-20261224-140512-voor-terugzetten.db."

Bij een oudere back-up komt erbij: "De back-up is omgezet naar
databaseversie 2."

Daarnaast een toast: "Back-up teruggezet". Alle tabbladen tonen direct de
teruggezette gegevens.

### Foutmeldingen

Onder de knop in het paneel (`.notice`); daarna weer de begintoestand,
zodat je een ander bestand kunt kiezen.

| Geval | Melding |
|---|---|
| Geen SQLite-bestand | "Dit is geen back-up van FinApp: het bestand is geen database. Er is niets veranderd." |
| Integriteitscontrole faalt | "Dit bestand is beschadigd: de controle van de database is mislukt. Er is niets veranderd." |
| Tabellen ontbreken of kolommen kloppen niet | "Dit is geen back-up van FinApp: de tabel transactions ontbreekt. Er is niets veranderd." (met de eerste ontbrekende tabel) |
| Triggers, views, virtuele tabellen of ongeldige instellingen | "Dit bestand bevat onderdelen die FinApp zelf nooit maakt en wordt daarom niet teruggezet. Er is niets veranderd." |
| Nieuwere versie | "Deze back-up heeft databaseversie 3; deze FinApp kent versie 2. Werk FinApp eerst bij en zet de back-up daarna terug. Er is niets veranderd." |
| Omzetten mislukt | "De back-up kon niet worden omgezet naar databaseversie 2 (…). Er is niets veranderd." |
| Te groot | "Het bestand is groter dan 200 MB; dat is geen back-up van FinApp. Er is niets veranderd." |
| Upload afgebroken | "Het bestand is niet helemaal aangekomen. Probeer het opnieuw." |
| Controle verlopen of onbekend | "De controle van het bestand is verlopen. Kies het bestand opnieuw." |
| Automatische kopie mislukt | "Er kon geen kopie van de huidige gegevens worden gemaakt (…), dus er is niets teruggezet. Controleer de schijfruimte en de schrijfrechten op /data." |
| Terugzetten mislukt | "Het terugzetten is mislukt (…). Je gegevens zijn niet veranderd; de kopie van daarvoor staat in …" |
| Download mislukt | "De back-up kon niet worden gemaakt (…). Controleer de schijfruimte en de schrijfrechten op /data." |

Op de plek van "(…)" staat de technische oorzaak, zoals bij de bestaande
meldingen over de database; `/data` is het pad van de map van de database.

## Open keuzes voor de eigenaar

1. **Foutenlog na terugzetten (#65).** Aanbevolen: het log is dat van de
   back-up, net als alle andere gegevens (eenvoudig, één regel: alles komt
   uit het bestand). Alternatief: het huidige log behouden; dat vraagt dat
   #17 het schema van #65 kent.
2. **Tijdstip in de download.** Aanbevolen: de app zet in de gedownloade
   kopie `backup_made_at`, zodat de samenvatting "Gemaakt op" kan tonen. De
   download is daardoor op die ene rij na gelijk aan de database.
   Alternatief: geen markering; dan alleen de bestandsnaam en de laatste
   import.
3. **Automatische kopieën.** Aanbevolen: de app gooit ze, zoals nu, niet
   weg; de README zegt dat. Alternatief: alleen de laatste paar bewaren
   (een nieuwe regel voor het verwijderen van bestanden).

## Review

Nog te doen: Codex beoordeelt dit plan; de uitkomst en wat ermee gedaan is,
komen hier.

## Acceptatiecriteria

- *Instellingen › Opslag* heeft een paneel *Back-up* zoals onder *Scherm*
  en op het canvas.
- *Back-up downloaden* levert `finapp-backup-JJJJ-MM-DD.db`: een geldige,
  consistente kopie (test), ook met wachtwoord en vanaf het thuisnetwerk.
  Zonder wachtwoord of zonder `X-FinApp` geweigerd (test).
- Terugzetten toont eerst de samenvatting en verandert niets tot je
  bevestigt (test).
- Een kapot bestand, een niet-FinApp-bestand, een bestand met triggers of
  views en een te nieuwe versie worden geweigerd met de meldingen uit
  *Scherm*, zonder iets te veranderen (test).
- Een oudere back-up wordt teruggezet en omgezet (test).
- Vóór elke terugzetting staat er een automatische kopie naast de database;
  zonder die kopie geen terugzetting (test).
- Na terugzetten toont de app direct de teruggezette gegevens (test op het
  bewaarde antwoord, en met de hand).
- Geen tijdelijke bestanden achter na succes, fout, annuleren of verlopen
  (test).
- Het wachtwoord en de toegang veranderen niet door terugzetten.
- README beschrijft downloaden en terugzetten; alle bestaande tests groen,
  `tests/test_backup.py` erbij.
