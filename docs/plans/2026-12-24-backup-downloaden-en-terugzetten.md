# Plan: back-up downloaden en terugzetten (#17)

Datum: 2026-12-24. Drie keer beoordeeld door Codex (zie *Review*) en bij de
eindcontrole goedgekeurd. Goedgekeurd door de eigenaar op 2026-12-24.

## Doel

Alle gegevens van FinApp staan in één databasebestand. Voortaan:

1. download je onder *Instellingen › Opslag* met één knop een consistente
   kopie, `finapp-backup-JJJJ-MM-DD-UUMM.db`;
2. zet je zo'n bestand op dezelfde plek terug: na een controle, met een
   samenvatting vóór het overschrijven en een automatische kopie van de
   huidige gegevens vlak daarvoor.

## Besluiten

Van de eigenaar (2026-12-24): downloaden én terugzetten; vóór terugzetten
een automatische kopie, een controle van het bestand (geen FinApp-database
of beschadigd: weigeren; nieuwere `user_version`: weigeren; oudere: omzetten
met `MIGRATIONS`) en bevestigen na een samenvatting. Niet opnieuw om het
wachtwoord vragen. Eerst plan en canvas.

Overgenomen door orchestrator en Codex (de eigenaar kan ze omdraaien): het
foutenlog (#65) komt na terugzetten uit de back-up; automatische kopieën
worden nooit automatisch verwijderd, de app toont pad en grootte.

Verdere besluiten van de eigenaar: zie *Open keuzes*.

## Twee pull requests

- **PR 1, downloaden**, op `feat/backup-downloaden-1` (met `git switch -c`
  vanaf `main`, omdat hij #17 maar gedeeltelijk oplost), met `Zie #17`.
  Inhoud: §1, §2, de knop en de waarschuwing, de README over downloaden, de
  tests van PR 1, en dit plan.
- **PR 2, terugzetten**, op `feat/backup-downloaden` (aangemaakt vanuit
  #17), met `Closes #17`. Pas na PR 2 van #65, zodat het terugzetten wordt
  getest met de echte tabel `error_log`, `Store.restoring` en
  `store.errors.wait_idle()`.
- Volgorde van mergen: #17 PR 1 en #65 PR 1 (onderling vrij), dan #65 PR 2,
  dan #17 PR 2. Een latere PR haalt `main` binnen met `git merge origin/main`.

## Wat er nu is

- `Store._backup(c, version)` maakt vóór een omzetting met
  `Connection.backup()` een kopie `finapp.backup-v<n>-<JJJJMMDD-uummss>.db`
  (met volgnummer als de naam bestaat), controleert haar en geeft haar de
  rechten van de database. `Store._migrate()` weigert een nieuwere versie,
  maakt bij een oudere eerst die back-up, past `SCHEMA` toe en draait de
  omzettingen (nu twee; de app kent versie 2).
- Wijzigingen lopen via `POST` onder `Store.lock`; `do_POST` controleert
  host, inlog (`_guard`, alleen als er een wachtwoord is ingesteld) en
  `X-FinApp: 1`, en maakt daarna het bewaarde antwoord van `/api/data`
  ongeldig. `GET` kent geen `X-FinApp`.
- Het wachtwoord, de gebruiker, de thuisnetwerkmodus en de toegestane hosts
  staan in omgevingsvariabelen, **niet** in de database. In `settings` staan
  wel eigen rekeningen en namen, afgesloten rekeningen, de
  hypotheeksplitsing, het woongebied, `never_learn` en
  `renamed_categories`.
- In Docker is alleen `/data` schrijfbaar; `/tmp` is een `tmpfs` (geheugen).

### Uitgeprobeerd

Python 3.9 van macOS, SQLite 3.54, wegwerpbestanden:

- `backup()` van een bestand in WAL-modus zet een live database zonder WAL
  ook in WAL-modus; in een live database in WAL-modus met een andere
  paginagrootte mislukt het. Een verse database met `journal_mode=DELETE` en
  de paginagrootte van de live database heeft geen van beide problemen.
- `file:…?mode=ro&immutable=1` maakt geen `-wal` of `-shm` aan;
  `trusted_schema=OFF` leest daarna 0; een authorizer weigert `ATTACH`;
  `user_version` kan negatief zijn.
- `backup()` in stappen met een `progress`-callback die een uitzondering
  geeft, breekt af en laat het doel ongewijzigd. De callback komt ook als het
  doel of de bron bezet is (`SQLITE_BUSY`); zonder deadline wacht `backup()`
  oneindig, ook op een open leestransactie.

## Ontwerp

### 1. Bouwstenen (PR 1)

- **Tijdelijke bestanden** in de map van de database (niet in `/tmp`):
  `<naam>.tmp-<doel>-<8 tekens van mkstemp>`, met `<naam>` de volledige
  naam van de database (`finapp.db.tmp-download-…`), zodat een andere
  database in dezelfde map (`finapp.sqlite`) er nooit onder valt; `doel` een
  van `download` (PR 1), `upload`, `work`, `new`, `backup` (PR 2); rechten
  0600, de descriptor van `mkstemp` direct gesloten (lukt dat niet, dan gaat
  het bestand meteen weg). Opruimen verwijdert elk bestand apart, neemt
  `-wal`, `-shm` en `-journal` mee en gooit nooit: een fout bij het opruimen
  komt op stderr en verdringt nooit de oorspronkelijke fout. Twee FinApps
  tegelijk op dezelfde database worden niet ondersteund; daartegen
  beschermen de namen niet.
- **Opruimen bij het starten**: `main()` verwijdert vóór het eerste verzoek
  alleen bestanden die precies passen op
  `^<naam>\.tmp-(download|upload|work|new|backup)-[a-z0-9_]{8}(-wal|-shm|-journal)?$`
  (PR 1 alleen `download`). Migratieback-ups en automatische kopieën worden
  nooit automatisch opgeruimd.
- **`copy_db(src, dst, deadline)`**: `backup()` in stappen van 256
  pagina's, met een eigen bron- en doelverbinding (busy-timeout 200 ms) die
  in `finally` sluiten. Beide bestanden moeten al bestaan: de bron gaat open
  met `mode=ro`, het doel met `mode=rw` (URI), zodat er nooit een lege
  database ontstaat als een bestand ontbreekt (anders zou een verdwenen
  database als lege back-up worden verstuurd). De `progress`-callback geeft een `TimeoutError` als
  de monotone klok de deadline (`COPY_DEADLINE`, 120 s) passeert, maar
  **alleen bij status `SQLITE_OK`, `SQLITE_BUSY` of `SQLITE_LOCKED`**: dan
  is er nog niets vastgelegd en draait `sqlite3_backup_finish` de kopie
  terug. Bij elke andere status gooit de callback nooit. De deadline wordt
  alleen tussen de stappen gecontroleerd: een SQLite-stap die al loopt (256
  pagina's, of het wachten van de busy-timeout) kan haar iets
  overschrijden.
- **Wat Python doorgeeft** (nagelezen in `Modules/_sqlite/connection.c`
  van 3.9.0, 3.10.0, 3.11.0 en 3.12.0, en uitgeprobeerd met 3.9.6): na elke
  `sqlite3_backup_step` roept Python de callback aan met `(status,
  remaining, pagecount)`, waarbij `status` de returnwaarde van die stap is,
  dus ook `SQLITE_DONE` (101) na de laatste stap en een foutcode als de stap
  mislukt. Gooit de callback, dan roept Python `sqlite3_backup_finish` aan
  en geeft de uitzondering door, ook na `SQLITE_DONE`: uitgeprobeerd, het
  doel is dan wél vervangen. Keert `backup()` zonder fout terug, dan was de
  laatste stap `SQLITE_DONE`. `remaining == 0` bewijst niets.
- **De uitkomst van `copy_db`**, uit wat de callback zag en hoe `backup()`
  eindigde: *gekopieerd* (`backup()` zonder fout, of `SQLITE_DONE` gezien);
  *niet gekopieerd* (onze eigen `TimeoutError` bij `OK`/`BUSY`/`LOCKED`,
  of een fout vóór de eerste stap); *onzeker* (al het andere, zoals een
  stap die een foutcode gaf: dan is niet vast te stellen of de commit
  gelukt is).
- **Klok** (`time.monotonic`, `datetime.now`) vervangbaar in de `Store`,
  voor tests.
- **Beveiligingskoppen**: één helper (`no-store`, `nosniff`, CSP) voor
  `_send()` en voor het versturen van een bestand.

### 2. Downloaden (PR 1)

`GET /api/backup`, achter `_guard` en precies één `X-FinApp: 1`. Zo kan een
andere website geen download starten. Geen `POST`, want dat maakt het
bewaarde antwoord van `/api/data` ongeldig.

1. De deadline vóór het slot bepalen, dan `Store.lock.acquire(timeout=
   resterende tijd)`; lukt dat niet, dan de melding "bezet" (zie *Scherm*)
   zonder tijdelijk bestand. Daarna, onder het slot, het tijdelijke bestand
   `finapp.db.tmp-download-…` en `copy_db` van de live database daarheen,
   met dezelfde deadline. Het slot alleen voor het kopiëren.
2. In de kopie `journal_mode=DELETE` en `integrity_check`. De download is
   een **logische** kopie: dezelfde tabellen, rijen en `user_version`, niet
   per se dezelfde bytes.
3. Versturen in blokken van 1 MiB met `Content-Disposition: attachment;
   filename="finapp-backup-2026-12-24-1405.db"` (tijd van de server),
   `Content-Length` en de beveiligingskoppen.
4. Het tijdelijke bestand weg in `finally`, ook als de browser afbreekt.

Fout (ruimte, rechten, beschadigd, slot niet op tijd vrij): `500` met een
melding, geen tijdelijk bestand achter.

### 3. Terugzetten, controle: `POST /api/restore/check` (PR 2)

**Ontvangen** (vóór de algemene lezer in `do_POST`). Voor beide
restore-routes: precies één `Content-Length`, alleen ASCII-cijfers, hooguit
9; een `Transfer-Encoding` of een ongeldige lengte: weigeren en de
verbinding sluiten. Voor de upload hooguit 200 MiB (`413`), voor het
JSON-verzoek van §4 hooguit 4 KiB. Daarna `restore_lock` **zonder wachten**
(anders `409`, `reason: restore_busy`), de ruimtecontrole (§5) en lezen naar
`finapp.db.tmp-upload-…` met `rfile.read1()` en vóór elke leesactie een
socket-time-out van min(30 s, resterende tijd van 10 minuten). Te weinig
bytes, stilvallen of te traag: bestand weg, `400`, verbinding dicht.

**Het bestand lezen** (stoppen bij de eerste weigering; tijdelijke bestanden
direct weg):

1. De kop is `SQLite format 3\0`.
2. Openen met `file:<pad>?mode=ro&immutable=1`, `trusted_schema=OFF` en
   nalezen dat het 0 is (anders weigeren: te oude SQLite), plus de
   authorizer van fase *lezen* (zie hieronder).
3. Objecten: **altijd** `sqlite_master` voor alle typen (`PRAGMA
   table_list` toont geen triggers), met alleen `table` en `index`; geen
   `trigger` of `view`, en geen tabel waarvan `sql` met `CREATE VIRTUAL`
   begint. Daarnaast, waar beschikbaar (SQLite 3.37+), `PRAGMA table_list`:
   alleen type `table`, geen `virtual` of `shadow`. Dan `integrity_check`,
   dan `user_version`: 0 tot en met `len(MIGRATIONS)`.
4. Verplichte tabellen per versie (`REQUIRED_TABLES`): versie 0
   `transactions`; versie 1 en 2 de 17 tabellen die `SCHEMA` sinds de eerste
   versie heeft. `own_rules` en later toegevoegde tabellen zijn niet
   verplicht. Een nieuwe omzetting voegt hier een regel toe (opmerking bij
   `MIGRATIONS`).

**Authorizer per fase:**

| Fase | Toegestaan | Geweigerd |
|---|---|---|
| lezen (upload) | `SELECT`, lezen, een vaste lijst `PRAGMA`'s (`table_list`, `table_info`, `index_list`, `integrity_check`, `user_version`, `trusted_schema`) en functies (`count`, `min`, `max`, `typeof`, `length`) | al het andere, ook `ATTACH`, `DETACH`, schrijven |
| werkkopie | daarbij wat `SCHEMA` en `MIGRATIONS` echt doen: `INSERT`, `UPDATE`, `DELETE`, `CREATE TABLE`/`INDEX`, `ALTER TABLE` (`ADD COLUMN` in `_migrate_1`), transacties, `PRAGMA table_info` en `user_version`, en de functies die daarbij nodig zijn (`like` uit `_migrate_1`, plus wat SQLite zelf voor `ALTER TABLE` aanroept), elk uitdrukkelijk in de lijst | `ATTACH`, `DETACH`, triggers, views, virtuele tabellen, andere `PRAGMA`'s en functies |
| verse database | geen authorizer op de eigen verse database; de leesverbinding op de werkkopie houdt die van *werkkopie* | |

De lijsten zijn vast in de code. Een test draait elke omzetting (vanaf
versie 0 en vanaf versie 1, op de testbestanden uit *Testen*) onder de echte
authorizer, zodat een handeling die ontbreekt meteen opvalt. Een nieuwe
omzetting die iets anders nodig heeft, breidt de lijst uit (opmerking bij
`MIGRATIONS`).

**Werkkopie.** `copy_db` van de upload naar `finapp.db.tmp-work-…`; een eigen
schrijfverbinding met `trusted_schema=OFF` en de authorizer; `SCHEMA` en de
omzettingen vanaf de versie van het bestand via `apply_migrations(c,
version)`, dat uit `_migrate()` wordt gehaald zonder gedragsverandering bij
het starten.

**Kolommen**, per tabel uit de eigen `SCHEMA`, met `PRAGMA table_info` van de
verse database als referentie: elke verwachte kolom staat in de werkkopie,
met een verenigbaar type (dezelfde affiniteit) en dezelfde primaire
sleutel. Extra kolommen mogen en vallen weg. Afwijkingen die historisch
voorkomen, staan uitdrukkelijk in `HISTORICAL_COLUMN_EXCEPTIONS`; die lijst
wordt bij het bouwen getoetst aan elke versie van `SCHEMA` in de
git-geschiedenis.

**Verse database** `finapp.db.tmp-new-…`: `page_size` van de live database,
`journal_mode=DELETE`, de eigen `SCHEMA`, `user_version` = nieuwste.

- Per tabel uit de eigen `SCHEMA`, behalve alle `sqlite_*`: de gedeelde
  kolommen met vaste SQL (namen uit de eigen `SCHEMA`, nooit uit het
  bestand), `executemany` in blokken van 1000, zonder `ATTACH`. Onbekende
  tabellen vallen weg; `error_log` staat in `SCHEMA` en komt mee.
- `sqlite_sequence`: per tabel met `AUTOINCREMENT` de teller op
  max(teller in de werkkopie, hoogste id).
- **Waarden**, op de verse database (dus na de typeconversie van SQLite):
  bedragen (`transactions.amount`, `balances.amount`, `valuations.value`,
  `mortgage_parts.principal`, `mortgage_corrections.balance`) en id's zijn
  `integer`; verplichte sleutels (zoals `transactions.uid`) niet `NULL`;
  datums in het formaat dat de app schrijft (`JJJJ-MM-DD`, per kolom
  vastgelegd) en binnen een redelijk bereik; tekstkolommen bevatten tekst
  (geen BLOB).
- **Instellingen**: elke waarde geldige JSON; bekende sleutels met het
  juiste type (`own_ibans`, `own_names`, `home_places`, `never_learn`: lijst
  van tekst; `closed_accounts`, `renamed_categories`: lijst van paren tekst;
  `mortgage_split`, `home_learn`: waar/onwaar; `mortgage_match`: tekst).
  Onbekende sleutels met geldige JSON blijven.
- **Leesproef**: `Store(<vers>)` (de versie is al de nieuwste, dus geen
  migratieback-up), `data()`, en het resultaat door dezelfde codeerfunctie
  als `DataCache` en daarnaast `json.dumps(..., allow_nan=False)` en
  UTF-8. Daarna de verwijzingen weg, zodat de verbindingen sluiten.
- Werkkopie en upload weg.

**Samenvatting en token.** Eén functie `summary(c)` (zonder slot):
transacties, periode, imports en laatste import, eigen regels, versie. Van
de verse database (met de versie van het oorspronkelijke bestand) en, onder
`Store.lock`, van de live database ("Nu in FinApp"), samen met een
momentopname van de revisie (§5). Een token (`secrets.token_urlsafe(16)`),
15 minuten; hooguit één klaarstaande terugzetting; een nieuwe controle
vervangt de vorige en verwijdert háár bestand. Timers en annuleren werken
alleen op hun eigen token.

### 4. Terugzetten, bevestigen: `POST /api/restore` (PR 2)

`{"action": "confirm" | "cancel", "token": …}`; `restore_lock` zonder wachten.
`cancel` verwijdert alleen de verse database van dat token. `confirm`:

1. Token onbekend of verlopen: `400`.
2. Onder `Store.lock`: is de revisie veranderd (§5), dan `409`,
   `reason: restore_changed`, met een nieuwe samenvatting en momentopname.
3. Ruimtecontrole (§5).
4. `store.restoring.set()`.
5. `store.errors.wait_idle(timeout=5)`: een lopende schrijfactie van het
   foutenlog is klaar, een nieuwe gaat alleen naar stderr. Lukt dat niet op
   tijd: mislukt vóór de vervanging.
6. **Automatische kopie**: `copy_db` naar `finapp.db.tmp-backup-…`,
   `integrity_check`, sluiten, rechten van de database. Dan publiceren onder
   `finapp.backup-v2-20261224-140512-voor-terugzetten.db`, met naam en
   volgnummer uit dezelfde helper als `_backup()`, en alleen op een manier
   waarbij overschrijven onmogelijk is:
   - `os.link(tmp, final)` en daarna `os.unlink(tmp)`; bestaat `final`
     (`FileExistsError`), dan het volgende volgnummer;
   - kan de map geen harde links (bijvoorbeeld `EPERM`, `ENOTSUP`): de naam
     reserveren met `os.open(final, O_CREAT|O_EXCL|O_WRONLY, 0o600)`
     (bestaat hij, dan het volgende volgnummer), de descriptor sluiten, en
     `os.replace(tmp, final)` over dat eigen, gereserveerde bestand;
   - lukt geen van beide: afbreken, "Je gegevens zijn niet veranderd".
   Nooit `os.rename` na een controle op bestaan.
7. **Vervangen**: `copy_db` van de verse database naar de live database, als
   laatste handeling op de database. Geen bestanden verwisselen: naam,
   eigenaar, rechten, ACL's en journaalmodus van de live database blijven.
8. **Nacontrole** op een nieuwe verbinding: `quick_check`, `user_version`.
   In WAL-modus daarna `PRAGMA wal_checkpoint(TRUNCATE)`, zodat de `-wal`
   niet zo groot blijft als de verse database; lukt dat niet (een lezer),
   dan is dat geen fout: SQLite doet het later bij een checkpoint.
9. `finally`: `store.restoring.clear()`; verse database weg; een regel in de
   uitvoer ("Back-up teruggezet uit …; kopie van daarvoor: … (12,3 MB)").

**Vier uitkomsten**, uit de uitkomst van `copy_db` (§1) in stap 7:

- *mislukt vóór de vervanging* (stap 1 tot en met 6, of 7 met *niet
  gekopieerd*): gegevens ongewijzigd;
- *teruggezet* (*gekopieerd* en de nacontrole goed): `{"ok": true,
  "backup_path", "backup_size", "migrated_from"}`;
- *vervangen, nacontrole mislukt* (*gekopieerd*, nacontrole fout, of een
  fout ná de kopie): `500`, `reason: restore_replaced_check_failed`, met
  `backup_path` en `backup_size`;
- *onzeker* (*onzeker*): `500`, `reason: restore_uncertain`, met
  `backup_path` en `backup_size`. De app zegt dan niet "ongewijzigd" en ook
  niet "teruggezet".

Daarna maakt `do_POST` zoals altijd het bewaarde antwoord van `/api/data`
ongeldig.

### 5. Revisie, ruimte en crashes (PR 2)

**Revisie.** `Store.revision` en `Store.writes_in_flight`, onder een klein
eigen slot. `do_POST` verhoogt voor elk `POST` behalve `/api/errors` en
`/api/restore*` eerst `writes_in_flight`, voert het uit, en verhoogt in
`finally` `revision` en verlaagt `writes_in_flight`. Een momentopname is
`(revision, writes_in_flight == 0)`, genomen onder `Store.lock`. Bevestigen
gaat alleen door als de momentopname schoon was, er nu niets loopt en de
revisie gelijk is; anders `restore_changed`. Zo telt ook een wijziging die
vlak voor de samenvatting begon. Geen bestandskenmerk (schrijfacties van het
foutenlog tellen daar mee) en geen `DataCache._gen`.

**Ruimte** (`shutil.disk_usage()`, een voorzorg, met een marge van 10% plus
50 MiB), per fase vanaf het meetmoment, met werkelijke groottes inclusief
`-wal`:

- vóór het lezen van de upload: upload + werkkopie + verse database (elk de
  aangekondigde lengte);
- vóór bevestigen (de verse database bestaat al en telt niet), met *live* de
  database met `-wal` en *vers* de verse database:
  - de automatische kopie: *live*;
  - de groei van het live bestand: max(0, *vers* − *live*);
  - het journaal van de vervanging: zonder WAL een rollbackjournaal, in
    WAL-modus de `-wal`; beide kunnen tot ongeveer *vers* groeien. Een
    `-wal` krimpt pas bij een checkpoint (stap 8 in §4);
  - plus de marge.

**Tijdelijke bestanden van SQLite zelf** komen in Docker in de `tmpfs`. Dit
ontwerp gebruikt geen `VACUUM` en geen sorteerwerk, `backup()` maakt geen
tijdelijke bestanden en het journaal staat naast de database. Bij het bouwen
gemeten met `SQLITE_TMPDIR` naar een lege map; valt het tegen, dan meld ik
dat.

**Een crash:**

- *vóór de vervanging*: live database ongewijzigd; tijdelijke bestanden
  (ook een halve `tmp-backup`) ruimt de volgende start op. Valt de crash
  precies tussen het reserveren van de naam en `os.replace` (alleen zonder
  harde links), dan blijft onder de definitieve naam een leeg bestand
  staan; de app ruimt het niet op, maar het is aan de grootte (0 bytes) te
  herkennen;
- *tijdens de vervanging*: zonder WAL draait SQLite bij het volgende openen
  het hete journaal terug; in WAL-modus telt een transactie zonder
  commitframe niet mee. In beide gevallen weer de oude gegevens; de
  automatische kopie staat er al;
- *na de commit*: de teruggezette (vooraf gecontroleerde) gegevens; zonder
  WAL in het bestand, in WAL-modus in `-wal` tot het volgende checkpoint.
  Alleen de melding en de nacontrole ontbreken.

Daarom horen `-wal`, `-shm` en `-journal` altijd bij de database (zie
README).

### 6. Koppelvlak met #65

Uit het plan van #65 (5ae57c0 op `feat/foutenlog`): **#65 maakt**
`Store.restoring` (`threading.Event`, standaard uit) en `store.errors`
(`ErrorLog`) met `wait_idle(timeout)`. Staat de vlag, dan schrijft `record`
alleen naar stderr en geven `list` en `clear` (`/api/errors`) `503` ("Er
wordt een back-up teruggezet; probeer het zo opnieuw"), na de controles van
host, inlog en `X-FinApp`. **#17 zet** de vlag (§4 stap 4), roept
`wait_idle` aan (stap 5; lukt dat niet: "mislukt, je gegevens zijn niet
veranderd", vlag weer uit) en haalt de vlag in `finally` weg. #17 gebruikt
`ErrorLog._db_lock` niet zelf. Wat het foutenlog tijdens het terugzetten
naar stderr schreef, staat daarna niet in de tabel.

### 7. Wat wel en niet terugkomt

Alles in de database komt uit de back-up: transacties, imports, categorieën,
keuzes, regels, labels, vakanties, vermogen, hypotheek, het foutenlog en de
instellingen in de app. Niet: wachtwoord, gebruiker, thuisnetwerkmodus en
toegestane hosts (omgevingsvariabelen). Een back-up van versie 1 krijgt
zoals bij het starten zo nodig `renamed_categories`.

### 8. Frontend

In `app/static/app.js` (`settingsStorage()` en de klik-handler) en
`button.danger` in `style.css`.

- **Fouten van `api()`**, achterwaarts verenigbaar: de `Error` houdt
  `message` zoals nu en krijgt `status` en `data` (de JSON). `code` is van
  #65 (de foutcode van een 500, pas vanaf #65 PR 2; in #65 PR 1 is er bij
  een 500 een algemene melding zonder code). Daarom gebruiken de redenen van
  #17 een eigen veld `reason` (`restore_busy`, `restore_changed`,
  `restore_replaced_check_failed`, `restore_uncertain`; de laatste twee met
  `backup_path` en `backup_size` in `data`). Code zonder `reason` valt terug op `message`, en
  bij een 500 zonder `code` op de algemene melding. De PR die als tweede
  merget, brengt dit samen met `toastError(err)` van #65.
- **Downloaden** (PR 1): `fetch("/api/backup", {headers: {"X-FinApp": "1"}})`;
  eerst `response.ok`, anders de melding uit de JSON; dan `blob()`, de naam
  uit `Content-Disposition`, een tijdelijke `<a download>`, toast "Download
  gestart", en `revokeObjectURL` na een minuut. Werkt dit onder de huidige
  CSP niet in een van de browsers, dan stop ik en meld ik het.
- **Terugzetten** (PR 2): verborgen `<input type="file"
  accept=".db,.sqlite,.sqlite3">`; `api("/api/restore/check", file,
  {"X-Filename": encodeURIComponent(name)})`; de samenvatting; bevestigen;
  daarna `await reload()`, met een aparte melding als dat mislukt. Het
  verversen geldt alleen voor deze pagina.
- Alle tekst van de server, bestandsnamen en paden door `esc()`. Knoppen
  uitgeschakeld zolang een verzoek loopt.
- De HTML en het lezen van `Content-Disposition` zijn losse, zuivere
  functies (`backupPanelHtml(state)`, `restoreSummaryHtml(summary)`,
  `backupFileName(header, now)`, `restoreErrorText(err)`), zodat ze zonder
  `fetch` te testen zijn.

### 9. README

PR 1: downloaden; het bestand bevat al je gegevens. PR 2: terugzetten, wat
wel en niet terugkomt, de automatische kopie
`finapp.backup-v<n>-<datum>-<tijd>-voor-terugzetten.db`, en dat de app geen
kopieën weggooit en hoe je ze zelf opruimt. Met de hand terugzetten (groter
dan 200 MiB, of als de app niet start): FinApp stoppen; `finapp.db` en een
eventuele `finapp.db-wal`, `-shm` en `-journal` samen opzij zetten; de
back-up de naam `finapp.db` geven; starten. *Terug naar een vorige versie*
(Docker) blijft.

## Omvang

Niet: geplande back-ups of back-ups naar een andere plek; een lijst van
kopieën in de app; kopieën automatisch opruimen; versleutelen; een deel
terugzetten of samenvoegen; wijzigingen aan `SCHEMA`, `MIGRATIONS`, de CSP of
de workflows.

## Taken

PR 1:
1. Dit plan; Codex en orchestrator eens; de eigenaar keurt plan en canvas
   goed.
2. Tijdelijke bestanden, opruimen bij het starten, `copy_db`, klok,
   beveiligingskoppen.
3. `GET /api/backup`; knop, waarschuwing, `api()`-fouten; README.
4. Tests; controle met de hand (wegwerpdatabase op poort 8766, Chrome,
   Safari en Firefox, met en zonder `FINAPP_PASSWORD`).

PR 2 (na #65 PR 2, met `git merge origin/main`):
1. `apply_migrations`, `REQUIRED_TABLES`, `HISTORICAL_COLUMN_EXCEPTIONS`.
2. Ontvangen, lezen, werkkopie, verse database, waarden, instellingen,
   leesproef, samenvatting, token, revisie.
3. Bevestigen met vlag, `wait_idle`, ruimte, kopie, vervangen, nacontrole,
   vier uitkomsten.
4. Frontend terugzetten; README.
5. Tests; meting van piekgeheugen en doorlooptijd van de leesproef met 40
   jaar demogegevens (`tools/demo_data.py`) en van tijdelijke bestanden van
   SQLite, in de PR-beschrijving; controle met de hand.
6. Canvas gelijk aan de code (orchestrator); na elke merge *Ontwikkelversie
   (main)* bijwerken.

## Testen

`tests/test_backup.py` (nieuw, Python), met een server op een vrije poort
zoals in `tests/test_laadtijd.py`, alleen verzonnen gegevens, en de
SQLite-versie in de uitvoer. Werkwijze: ruwe sockets voor afwijkende
verzoeken; een eigen helper rond `copy_db`; een gerichte `OSError`
(`ENOSPC`) uit één vervangen functie; deterministisch beschadigen (vaste
bytes op een vaste plek); een ingespoten klok; `Event`/`Barrier` en elke
`wait()` en `join()` met een bovengrens.

PR 1:
- download: dezelfde tabellen, rijen en `user_version` als de live database,
  `integrity_check` ok, `journal_mode` delete, naam
  `finapp-backup-JJJJ-MM-DD-UUMM.db`; ook vanuit WAL-modus;
- de download maakt het bewaarde antwoord van `/api/data` niet ongeldig;
- een geblokkeerde bron: een andere verbinding met `BEGIN EXCLUSIVE`. Zonder
  WAL houdt alleen een exclusief slot het lezen tegen; een open
  leestransactie of `BEGIN IMMEDIATE` (een gereserveerd slot) niet, en dat
  wordt apart getest: de kopie lukt dan gewoon. Na de deadline de melding
  "bezet", niets achter;
- `Store.lock` vastgehouden door een andere thread (met een `Event`): de
  download wacht hooguit tot de deadline, maakt geen tijdelijk bestand en
  meldt "bezet"; daarna lukt hij;
- een database die na de start is verdwenen: een nette fout, en er ontstaat
  geen nieuw bestand;
- `copy_db`: een geblokkeerd doel apart; een klok die precies bij de
  callback met `SQLITE_DONE` over de deadline gaat: de kopie slaagt en heet
  *gekopieerd*; een eigen `TimeoutError` bij `SQLITE_BUSY`: *niet
  gekopieerd*, doel ongewijzigd. *Onzeker* met een echte foutcode van een
  stap, niet gesimuleerd: een doel in WAL-modus met een andere
  paginagrootte, waarbij de eerste stap `SQLITE_READONLY` geeft. Dat zegt
  het meest, omdat het de echte weg door Python en SQLite test (de
  callback krijgt een status die geen `OK`, `BUSY`, `LOCKED` of `DONE`
  is). Dat dit geval in werkelijkheid niets vastlegt, maakt niet uit: zonder
  `SQLITE_DONE` is het niet vast te stellen, dus *onzeker*; ontbrekende
  bestanden geven *niet gekopieerd*;
- schijf vol (`ENOSPC`) en een afgebroken verbinding: niets achter;
- opruimen bij het starten: passende `tmp-download`-bestanden weg, een
  migratieback-up en bestanden met een net andere naam blijven, ook die van
  `finapp.sqlite` naast `finapp.db`; een fout bij het verwijderen van één
  bestand houdt de rest niet tegen;
- zonder of met twee `X-FinApp`: `403`; toegang in drie modi (wachtwoord
  ingesteld: `401` zonder of fout, goed werkt; zonder wachtwoord op
  `127.0.0.1`; thuisnetwerk met `FINAPP_NO_PASSWORD=1`).

PR 2, controle:
- geldig, zelfde versie: samenvatting klopt, live database ongewijzigd;
- **hersteltest**: een database van versie 0 en van versie 1 openen met
  `Store`, precies `store.backup_path` terugzetten; ook de automatische kopie
  van een terugzetting terugzetten;
- versie 0 met alleen `transactions`: werkt;
- alle omzettingen (vanaf versie 0 en vanaf 1) draaien onder de echte
  authorizer van fase *werkkopie*; een handeling buiten de lijst wordt
  geweigerd;
- geweigerd: geen database, beschadigd, afgekapt, geen FinApp-tabellen,
  trigger (niet uitgevoerd; ook gevonden waar `table_list` bestaat), view,
  virtuele tabel, een afwijkende
  tabeldefinitie, `user_version` te hoog en negatief, `trusted_schema` niet
  uit te zetten (vervangen), een omzetting die faalt;
- kolommen: een ontbrekende kolom, een afwijkend type en een andere
  primaire sleutel geweigerd; een extra kolom en een onbekende tabel vallen
  weg;
- waarden: een ontbrekend id, `NULL` in een verplicht veld, een bedrag als
  tekst, een datum buiten het formaat, een BLOB in een tekstkolom:
  geweigerd; een waarde die SQLite omzet (tekst `'1250'` naar integer):
  zoals verwacht;
- `sqlite_sequence`: teller blijft na het terugzetten minstens even hoog,
  ook voor een tabel die leeg is gemaakt;
- instellingen: verkeerd type en ongeldige JSON geweigerd; een onbekende,
  geneste JSON-instelling blijft;
- `Store(vers)` maakt geen migratieback-up;
- de upload blijft zonder `-wal`/`-shm`;
- ontvangen, voor beide routes: ontbrekende, dubbele, negatieve en
  ongeldige lengte en `Transfer-Encoding` geweigerd, verbinding dicht; te
  groot `413` zonder lezen; een langzame upload (over de totale deadline) en
  een die stilvalt: `400`; een tweede tijdens de eerste: `409
  restore_busy`; te weinig ruimte;
- ruimte: een back-up die flink groter is dan de live database (tien keer):
  de berekening telt de groei van het live bestand en het journaal of de
  `-wal` mee; met een vervangen `shutil.disk_usage` net te weinig: geweigerd
  vóór de automatische kopie.

PR 2, bevestigen:
- de live database bevat de gegevens van de verse database, versie de
  nieuwste, `integrity_check` ok; een oudere back-up is omgezet;
- automatische kopie: bestaat, oude gegevens, rechten van de database; met
  een vaste klok krijgt een tweede kopie een volgnummer en wordt niets
  overschreven; ook in de weg zonder harde links (`os.link` vervangen door
  een functie die `EPERM` geeft); kan geen van beide (ook de reservering
  faalt): "Je gegevens zijn niet veranderd"; mislukt de kopie (`ENOSPC`),
  dan niets teruggezet en alleen een `tmp-backup` dat wordt opgeruimd;
- `wait_idle` lukt niet op tijd: niets veranderd, vlag weer uit;
- gelijktijdig schrijven van het foutenlog tijdens het terugzetten: geen
  vastloper, de regel gaat naar stderr, `/api/errors` geeft 503;
- een geblokkeerd doel tijdens het vervangen: na de deadline "mislukt vóór
  de vervanging", ongewijzigd; de deadline precies bij `SQLITE_DONE`:
  teruggezet;
- apart: een mislukte nacontrole na *gekopieerd* geeft
  `restore_replaced_check_failed`, en *onzeker* uit `copy_db` geeft
  `restore_uncertain`, elk met pad en grootte van de kopie;
- WAL-modus: na het terugzetten is de `-wal` door het checkpoint klein; een
  lezer die dat tegenhoudt, maakt het terugzetten niet mislukt;
- verouderd: een categoriecorrectie en een gewijzigde instelling bij gelijke
  aantallen geven `restore_changed`; ook een wijziging die vóór de
  samenvatting begon en erna schreef; daarna lukt bevestigen;
- WAL: een upload met WAL in de kop in een live database zonder WAL, en een
  andere paginagrootte in een live database in WAL-modus; de live database
  houdt haar modus;
- tokens: verlopen en onbekend `400`, een onbekend token verwijdert niets,
  een timer of annuleren van een oud token raakt een nieuwe controle niet;
- na terugzetten toont `GET /api/data` de back-up; het wachtwoord is gelijk;
  nergens blijven `finapp.db.tmp-*` achter.

JavaScript: een eigen klasse `BackupUITests` in `tests/test_trends.py` (dat
bestand draait al in de job JavaScript; een nieuw bestand vraagt een
wijziging van de workflow). De zuivere functies uit §8: het paneel, de
samenvatting met "wordt omgezet", `esc()` op een naam met `<`, de
bestandsnaam uit `Content-Disposition`, en de foutteksten per `reason`, met
en zonder `code`. Asynchrone stromen (downloaden, bevestigen, `409` met een
nieuwe samenvatting) met de uitbreiding van `tests/jsdriver.py` uit #65 PR
2, die eerder wordt gemerged; in PR 1 alleen de zuivere functies.

## Risico's

- **Gegevens kwijt.** Gecontroleerde automatische kopie vooraf, twee keer
  een ruimtecontrole, een samenvatting die bij bevestigen opnieuw wordt
  nagegaan, vervanging in één transactie als laatste stap.
- **Een kwaadaardig bestand.** Komt nooit zelf in de live database: alleen
  bekende tabellen en kolommen met gecontroleerde waarden, in een verse
  database uit de eigen `SCHEMA`, met vaste SQL; lezen met `immutable`,
  `trusted_schema=OFF` en een authorizer per fase.
- **Persoonlijke gegevens in de download.** Waarschuwing in scherm en
  README; alleen door de app zelf te starten; tijdelijk bestand 0600, direct
  weg.
- **Vastlopen.** Deadlines op elke kopie en op de upload, busy-timeouts, één
  terugzetting tegelijk, `wait_idle` begrensd.
- **Geheugen bij de leesproef.** Gemeten in PR 2; waarden en datums worden
  vóór de berekening gecontroleerd.
- **Een tweede FinApp op dezelfde map.** Niet ondersteund; het opruimen
  raakt alleen het exacte patroon.

## Scherm

*Instellingen › Opslag*. In het bestaande paneel wordt "Maak hier af en toe
een back-up van." "Maak af en toe een back-up, hieronder." Daaronder een
nieuw paneel. Voorbeeldwaarden zijn verzonnen.

### Paneel Back-up

Kop (h2) **Back-up**. Tekst (muted): "Een back-up is een kopie van al je
gegevens in FinApp: transacties, categorieën en regels, labels, vakanties,
vermogen, hypotheek en instellingen. Bewaar hem op een veilige plek."

Waarschuwing (`.notice`): "Het bestand bevat al je financiële gegevens, met
rekeningnummers en namen van tegenpartijen. Deel het niet en bewaar het niet
onversleuteld in de cloud."

Knop (primair) **Back-up downloaden**; tijdens het maken uitgeschakeld,
"Back-up maken…"; daarna toast "Download gestart" en de browser slaat
`finapp-backup-2026-12-24-1405.db` op.

*Vanaf PR 2:* tussenkop (h3) **Back-up terugzetten**. Tekst (muted):
"Vervangt alle gegevens in FinApp door die uit een eerder gedownloade
back-up. Vlak daarvoor bewaart de app zelf een kopie van de huidige
gegevens naast de database. Je wachtwoord en de manier waarop de app
bereikbaar is, veranderen niet." Knop **Bestand kiezen…** (`.db`); tijdens
uploaden en controleren "Bestand controleren…".

### Samenvatting vóór bevestigen

In een omlijnd vak, kop (h3) **Dit bestand terugzetten?**

| | In het bestand | Nu in FinApp |
|---|---|---|
| Bestandsnaam | finapp-backup-2026-11-30-2114.db (9,0 MB) | |
| Transacties | 4.812 | 5.032 |
| Periode | 3 januari 2017 – 28 november 2026 | 3 januari 2017 – 23 december 2026 |
| Imports | 118, laatste op 29 november 2026 | 121, laatste op 23 december 2026 |
| Eigen regels | 12 | 14 |
| Databaseversie | 2 | 2 |

Varianten: oudere back-up, *Databaseversie* "1, wordt bij terugzetten
omgezet naar versie 2"; lege database, *Transacties* "0", *Periode* "–".

Waarschuwing (`.notice`): "Alle gegevens die nu in FinApp staan, worden
vervangen. Wat je na het maken van deze back-up hebt ingevoerd of
geïmporteerd, staat daarna alleen nog in de kopie die de app vlak voor het
terugzetten maakt." Muted: "Eigen rekeningen, het woongebied en de andere
instellingen in de app komen uit de back-up. Deze controle blijft 15 minuten
geldig."

Knoppen **Terugzetten** (`button.danger`; tijdens het terugzetten beide
uitgeschakeld, "Terugzetten…") en **Annuleren** (terug naar het begin).

*Verouderd* (`restore_changed`): het vak blijft, met de nieuwe kolom "Nu in
FinApp" en erboven: "De gegevens in FinApp zijn intussen veranderd. Kijk de
samenvatting opnieuw na en bevestig nog een keer."

### Na succes

`.notice.info`, tot je een ander tabblad kiest: "**Back-up teruggezet.**
FinApp toont nu de gegevens uit finapp-backup-2026-11-30-2114.db. De
gegevens van daarvoor staan in
/data/finapp.backup-v2-20261224-140512-voor-terugzetten.db (12,3 MB); de app
gooit die kopie niet weg. Heb je FinApp nog in een ander venster of op een
ander apparaat open, ververs dat dan." Bij een oudere back-up: "De back-up is
omgezet naar databaseversie 2." Toast "Back-up teruggezet". Mislukt het
verversen: "**Back-up teruggezet**, maar het verversen van deze pagina is
mislukt. Ververs de pagina." met de rest van de melding.

### Foutmeldingen

In het paneel (`.notice`), daarna weer de begintoestand. "(…)" is de
technische oorzaak; `/data` de map van de database.

| Geval | Melding |
|---|---|
| Geen database | "Dit is geen back-up van FinApp: het bestand is geen database. Er is niets veranderd." |
| Beschadigd | "Dit bestand is beschadigd: de controle van de database is mislukt. Er is niets veranderd." |
| Tabellen of kolommen kloppen niet | "Dit is geen back-up van FinApp: de tabel transactions ontbreekt. Er is niets veranderd." (de eerste afwijking) |
| Triggers, views, virtuele tabellen | "Dit bestand bevat onderdelen die FinApp zelf nooit maakt en wordt daarom niet teruggezet. Er is niets veranderd." |
| Waarden, instellingen of leesproef | "De gegevens in dit bestand kan FinApp niet lezen (…). Er is niets veranderd." |
| Nieuwere versie | "Deze back-up heeft databaseversie 3; deze FinApp kent versie 2. Werk FinApp eerst bij en zet de back-up daarna terug. Er is niets veranderd." |
| Omzetten mislukt | "De back-up kon niet worden omgezet naar databaseversie 2 (…). Er is niets veranderd." |
| Te groot | "Het bestand is groter dan 200 MiB; zo'n groot bestand kan FinApp niet terugzetten. In de README staat hoe het met de hand kan." |
| Upload afgebroken of te traag | "Het bestand is niet helemaal aangekomen. Probeer het opnieuw." |
| `restore_busy` | "Er wordt al een back-up gecontroleerd of teruggezet, misschien in een ander venster. Wacht tot dat klaar is en probeer het opnieuw." |
| Te weinig ruimte | "Er is te weinig vrije ruimte op de schijf van de database om veilig terug te zetten: nodig is ongeveer 48 MB, vrij is 31 MB. Er is niets veranderd." |
| Controle verlopen | "De controle van het bestand is verlopen. Kies het bestand opnieuw." |
| Automatische kopie mislukt | "Er kon geen kopie van de huidige gegevens worden gemaakt (…), dus er is niets teruggezet. Controleer de schijfruimte en de schrijfrechten op /data." |
| Mislukt vóór de vervanging (ook `wait_idle` of een slot) | "Het terugzetten is mislukt (…). Je gegevens zijn niet veranderd." |
| `restore_replaced_check_failed` | "De back-up is teruggezet, maar de controle daarna is mislukt (…). De gegevens van vóór het terugzetten staan in /data/finapp.backup-v2-20261224-140512-voor-terugzetten.db (12,3 MB)." Is die kopie kleiner dan 200 MiB, dan erbij: "Die kopie kun je hier op dezelfde manier terugzetten." |
| `restore_uncertain` | "Het terugzetten is mogelijk gelukt, maar dat kon niet worden vastgesteld (…). De gegevens van vóór het terugzetten staan in /data/finapp.backup-v2-20261224-140512-voor-terugzetten.db (12,3 MB)." Kleiner dan 200 MiB: dezelfde zin over terugzetten via dit scherm. |
| Download mislukt | "De back-up kon niet worden gemaakt (…). Controleer de schijfruimte en de schrijfrechten op /data." |
| Download: database of slot te lang bezet | "De database bleef te lang bezet. Probeer het over enkele ogenblikken opnieuw." (zonder Engelse foutnaam) |

## Open keuzes

Besloten door de eigenaar op 2026-12-24:

1. **Tijdstip in de bestandsnaam**: `finapp-backup-JJJJ-MM-DD-UUMM.db`. De
   download blijft een logische kopie zonder extra rij; de samenvatting
   toont bestandsnaam, periode, laatste import en aantallen.
2. **Twee pull requests**: eerst downloaden, terugzetten pas na het
   foutenlog (#65 PR 2).

## Review

**Eerste review** (Codex, op 5f467f2; historisch), verwerkt in 34cee88:

| Bevinding | Verwerkt |
|---|---|
| Geüpload bestand zelf in de live database | Alleen-lezen, werkkopie, verse database uit eigen `SCHEMA` |
| Na `backup()` | Drie uitkomsten, vervangen als laatste stap |
| Oneindig wachten | `copy_db` met deadline |
| Foutenlog zonder `Store.lock` | Vlag `restoring` |
| Uploads, ruimte, verouderde samenvatting, crashes | Strenge lengte, `409`, ruimtecontrole, nieuwe samenvatting, tijdelijke namen |
| Download, volgorde in `do_POST`, wachtwoord, frontend | `X-FinApp` op `GET`, check vóór de lezer, drie modi, `response.ok` en `esc()` |

**Hercontrole** (Codex, op 34cee88), verwerkt in deze versie:

| Bevinding | Verwerkt |
|---|---|
| Splitsen | PR 1 downloaden, PR 2 terugzetten na #65 PR 2 |
| Kolommen en waarden | `table_info` als referentie, `HISTORICAL_COLUMN_EXCEPTIONS`, waardecontrole (§3) |
| `sqlite_sequence` | Buiten de lus, teller op max (§3) |
| `SQLITE_DONE` | Nooit afbreken bij `remaining == 0`, commitmoment (§1, §4); bij de eindcontrole herzien |
| Verouderde samenvatting | `revision` met `writes_in_flight` (§5) |
| Fouten in de frontend | `status` en `data`, eigen veld `reason` naast `code` van #65 (§8) |
| Unieke veiligheidskopie | Gedeelde naamgeving met `_backup()`, nooit overschrijven (§4) |
| Leesproef | Ook JSON zonder NaN en UTF-8; `Store(vers)` zonder migratieback-up |
| Geheugen | Meting in PR 2; waarden eerst |
| Schema | `table_list` met terugval, authorizer per fase, `trusted_schema` nalezen |
| Uploaddeadline | `read1` met resterende tijd, beide routes |
| Ruimte | Per fase, werkelijke groottes, `ENOSPC`-test |
| Tweede opruimronde | Vervallen; exact patroon bij het starten |
| #65 | `restoring.set()`, `wait_idle`, kopie, vervangen, `clear()` in `finally`; 503 bij `/api/errors` (§6) |
| JS-tests | Klasse `BackupUITests` in `tests/test_trends.py`; async na de jsdriver van #65 |
| Hersteltest, WAL, README | Toegevoegd (*Testen*, §5, §9) |

**Eindcontrole** (Codex, op 03202cd): goedgekeurd op voorwaarde van vier
punten voor PR 2, verwerkt in deze versie:

| Bevinding | Verwerkt |
|---|---|
| `remaining == 0` bewijst geen commit | `SQLITE_DONE` of een `backup()` zonder fout als criterium; nagelezen in de broncode van Python 3.9 tot en met 3.12 en uitgeprobeerd; vierde uitkomst `restore_uncertain` (§1, §4, *Scherm*) |
| `table_list` toont geen triggers; authorizer te krap voor de omzettingen | Altijd ook `sqlite_master`; de handelingen en functies van `MIGRATIONS` (zoals `like`) uitdrukkelijk toegestaan; alle omzettingen getest onder de authorizer (§3) |
| Publiceren van de veiligheidskopie | `os.link`, anders `O_CREAT\|O_EXCL` en `os.replace` over het eigen gereserveerde bestand, anders afbreken; geen `os.rename` na een bestaanscontrole (§4) |
| Ruimte voor de groei van het live bestand | max(0, vers − live), journaal of `-wal` tot de grootte van vers, kopie en marge; checkpoint na het terugzetten; test met een veel grotere back-up (§4, §5) |

**Codereview PR 1** (Codex): akkoord na acht punten, verwerkt in de commit
"fix: back-up downloaden na review (#17)":

| Bevinding | Verwerkt |
|---|---|
| Een verdwenen database werd als lege database aangemaakt | Bron `mode=ro`, doel `mode=rw`; regressietest (§1) |
| Deadline en `Store.lock` | Deadline vóór het slot, `acquire(timeout=…)`, tijdelijk bestand pas onder het slot; test met een vastgehouden slot (§2) |
| Opruimpatroon op de stam | Volledige naam: `finapp.db.tmp-…`; test met `finapp.db` en `finapp.sqlite` (§1) |
| Fouten bij het opruimen | Per bestand, gooit nooit; `os.close` in `tmp_file` beschermd (§1) |
| Tests | WAL-test leest echt, afbreektest gesynchroniseerd, paginagrootte gelezen, wachten op opruimen na een geslaagde download |
| Melding bij bezet | Eigen Nederlandse melding (*Scherm*) |
| `frame-ancestors` in de CSP | Niet in deze PR; ligt apart bij de eigenaar |

## Acceptatiecriteria

PR 1:
- *Back-up downloaden* levert `finapp-backup-JJJJ-MM-DD-UUMM.db`, een
  geldige logische kopie (test), zonder het bewaarde antwoord van
  `/api/data` ongeldig te maken (test); zonder `X-FinApp` geweigerd (test).
- Geen kopie wacht langer dan de deadline (test); geen tijdelijk bestand
  achter (test).
- De route staat achter dezelfde `_guard` als de rest, getest met en zonder
  wachtwoord en in thuisnetwerkmodus.
- Paneel en README zoals beschreven; alle tests groen.

PR 2:
- Eerst de samenvatting; niets verandert tot je bevestigt; is er intussen
  iets veranderd, dan eerst een nieuwe samenvatting (test).
- Elk weigergeval uit *Testen* geeft de melding uit *Scherm* en verandert
  niets (test); versie 0 en 1 worden teruggezet en omgezet (test).
- In de live database komen alleen tabellen en kolommen uit de eigen
  `SCHEMA`, met gecontroleerde waarden (test).
- Vóór elke terugzetting een gecontroleerde automatische kopie met unieke
  naam; zonder kopie, ruimte of `wait_idle` geen terugzetting (test).
- "Ongewijzigd" alleen als vaststaat dat de vervanging niet is vastgelegd;
  na `SQLITE_DONE` nooit, en bij twijfel `restore_uncertain` (test).
- Deze pagina toont daarna de teruggezette gegevens; wachtwoord en toegang
  zijn ongewijzigd (test).
- README beschrijft terugzetten, opruimen en de handmatige weg; alle tests
  groen.
