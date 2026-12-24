# Plan: foutenlog voor onverwachte fouten op de server (#65)

Datum: 2026-12-24. Concept, bijgewerkt na de review door Codex (zie
*Review*); nog niet goedgekeurd door de eigenaar. Het scherm komt eerst als
voorstel op het canvas *FinApp – Schermen*; de sectie *Scherm* hieronder is
daarvoor de beschrijving.

## Doel

Gaat er op de server iets onverwachts mis, dan is dat nu achteraf niet na te
gaan, zeker niet op de NAS, en krijgt de browser de tekst van de
uitzondering te zien. Voortaan:

1. komt elke onverwachte fout met foutcode, tijdstip, verzoek en de plek in
   de code op `stderr`, dus in de terminal en in `docker logs`;
2. bewaart de app de laatste 200 fouten in de database en zijn ze te zien
   onder Instellingen, met een knop om ze te wissen;
3. krijgt de browser een algemene melding met een korte foutcode, dezelfde
   code die bij de fout in het log staat.

Wat je invult, importeert of als wachtwoord gebruikt, komt nooit in het log.

## Wat er nu gebeurt

- **POST** (`do_POST` → `_post` in `make_handler`, `app/app.py`): de
  afhandeling van de route staat in één `try`.
  - `parsers.ImportFout` → 400 met de tekst van de fout (bijvoorbeeld
    "Rekening … : …; dit afschrift is niet geïmporteerd", soms met een
    IBAN).
  - `ValueError` en `KeyError` → 400 met de tekst. Dat zijn de meldingen
    voor de gebruiker uit de controles (`validate_own_rule`, `_cents` en de
    acties van `Store`; 47 keer `raise ValueError`), ongeldige JSON (ook
    `UnicodeDecodeError`) en een ontbrekend veld. Maar ook een `ValueError`
    of `KeyError` door een fout in de code wordt zo een 400.
  - Elke andere `Exception` → 500 met `"Interne fout: <tekst>"`. Er komt
    niets op `stderr`: de fout is afgevangen en `log_message` staat uit.
    Een JSON-array waar een object hoort (`[1, 2]` naar `/api/exclude`)
    geeft zo een `TypeError` en dus een 500.
  - Vóór die `try` staan het lezen van de lengte en `rfile.read()`. Alleen
    `/api/rules` controleert `Content-Length` streng (precies één kop,
    alleen cijfers, hooguit 8, grens 64 kB → 413). De andere routes doen
    `int(Content-Length or 0)`: een ontbrekende lengte telt als 0 (dus
    `{}`), een ongeldige (`abc`, `-1`) geeft een `ValueError` die nergens
    wordt afgevangen (zie GET). Boven 50 MB → 413.
  - Na het uitvoeren maakt `do_POST` altijd het bewaarde antwoord van
    `/api/data` ongeldig (`cache.invalidate()`), ook bij een fout.
- **GET** (`do_GET`): geen `try`. Een fout in `/api/data` (`DataCache.get`
  → `Store.data`) of bij een statisch bestand (`read_bytes`) gaat naar
  `socketserver.BaseServer.handle_error`. Die schrijft "Exception occurred
  during processing of request from (ip, poort)" en de volledige traceback
  naar `stderr`; de browser krijgt geen antwoord, alleen een afgebroken
  verbinding. Bij het openen vervangt de frontend dan heel `main` door
  "Kan de gegevens niet laden" met "Load failed" of "Failed to fetch", en
  de tabbladen werken niet meer (`S.data` is leeg).
- **Versturen** (`_send`): JSON maken, UTF-8, gzip, kopregels en schrijven
  zitten in één functie; een fout daarin valt buiten elke `try`.
- **Import** loopt via `POST /api/import`. De bestandsnaam komt uit de kop
  `X-Filename`; namen van bankexports bevatten vaak een IBAN. In de
  frontend staat de afsluitende `await reload()` van `importFiles()` buiten
  elke `try`: mislukt die, dan verdwijnen de uitkomsten per bestand.
- **Vooruit rekenen** na het starten (`DataCache.warm`) schrijft bij een
  fout één regel met de tekst van de uitzondering naar `stderr`.
- **Starten**: een `DatabaseFout` stopt de app vóór de server luistert. Dat
  blijft een melding in de terminal.
- **De frontend**: `api()` gooit een `Error` met `j.error` of "Er ging iets
  mis"; de klikhandlers tonen `err.message` in een toast die 2,6 seconden
  zichtbaar is.
- Querystrings: de frontend gebruikt ze nergens, en de server leest ze niet
  (`urlparse(self.path).path`). Wie er een meestuurt, kan er wel iets in
  zetten; daarom komt alleen het pad in het log.

## Besluiten van de eigenaar

- Onverwachte fouten gaan naar `stderr` en naar een **nieuwe tabel** in de
  database. **Dit is een schemawijziging**: één `CREATE TABLE IF NOT
  EXISTS` in `SCHEMA`, zonder omzetting in `MIGRATIONS`. `SCHEMA` draait bij
  elke start, dus een bestaande database krijgt de tabel vanzelf, zonder
  handwerk, zonder back-up en zonder nieuwe `user_version`. Goedgekeurd door
  de eigenaar.
- Alleen de laatste 200 fouten blijven bewaard; er is een knop *Wissen*.
- Het log is te zien onder Instellingen.
- Nooit de inhoud van verzoeken, wachtwoorden of kopteksten (zoals
  `Authorization`, `Cookie`, `X-Filename`). Alleen tijdstip, methode, route
  zonder querystring, type uitzondering, melding en traceback.
- De browser krijgt een algemene melding in plaats van de tekst van de
  uitzondering.

Na de review door Codex zijn de orchestrator en Codex het eens met de zes
aanbevelingen uit het eerste concept (eigen subtabblad, IBAN's vervangen,
versie bij elke fout, UTC, toast van 10 seconden alleen bij een foutcode,
strenge `Content-Length`). Wat de eigenaar nog moet kiezen, staat onder
*Open keuzes*; de belangrijkste is hoeveel van de foutmelding wordt bewaard
(optie A of B).

## Ontwerp

### 1. De grens tussen 400 en 500

Een nieuwe uitzondering `InvoerFout(ValueError)` in `app/app.py` voor
invoer die de gebruiker of de browser moet aanpassen. Dan:

- **400, niet in het log:**
  - `InvoerFout`: alle huidige `raise ValueError("<melding>")` in `Store`,
    `validate_own_rule` en `_cents` worden `raise InvoerFout(...)`. Omdat
    `InvoerFout` een `ValueError` is, blijven bestaande `except ValueError`
    in de code werken.
  - JSON en velden, dicht bij het inlezen: ongeldige JSON (ook
    `UnicodeDecodeError` en te diep genest) → "Ongeldig verzoek: geen
    geldige JSON"; geen object (een array, een getal) → "Ongeldig verzoek:
    verwacht een JSON-object"; een ontbrekend of verkeerd soort veld →
    "Ongeldig verzoek: veld <naam> ontbreekt of is ongeldig". Een kleine
    hulpfunctie `_field(body, naam, soort)` doet dat in `_post` en in de
    methoden van `Store` die velden uit `body` lezen (`int(...)`, datums,
    lijsten). Elke plek wordt nagelopen; zie Taken.
  - `parsers.ImportFout`: blijft 400 met de eigen tekst.
  - De lengte van het verzoek (zie 2): 400 of 413.
- **401, 403, 404**: zoals nu, niet in het log.
- **500, in het log**: al het andere, ook een `ValueError` of `KeyError`
  die niet als `InvoerFout` is bedoeld. Bijvoorbeeld `TypeError`,
  `IndexError`, `sqlite3.OperationalError` ("database is locked",
  "database or disk is full"), `sqlite3.DatabaseError` (beschadigde
  database) of een `OSError` bij een statisch bestand.
- **Een verbroken verbinding** (`ConnectionError`: `BrokenPipeError`,
  `ConnectionResetError`, `ConnectionAbortedError`) bij het lezen van het
  verzoek of het schrijven van het antwoord: niet in het log en geen
  antwoord meer. Alleen bij die netwerk-I/O; een `ConnectionError` ergens
  anders is gewoon onverwacht.

### 2. De lengte van een POST

Voor alle POST-routes de strenge controle die `/api/rules` nu heeft, vóór
`rfile.read()`:

- precies één kop `Content-Length`, alleen cijfers (`[0-9]{1,12}`, dus niet
  negatief, geen `+`, geen `1e3`, niet leeg); anders 400 "Ongeldige lengte
  van het verzoek";
- **ontbreekt de lengte, dan 400** met dezelfde melding. De frontend stuurt
  bij elk POST een lengte mee (`fetch` met een body). Nu telt een
  ontbrekende lengte buiten `/api/rules` als 0;
- grenzen, daarna 413: `/api/rules` 64 kB ("Verzoek te groot"),
  `/api/import` 50 MB ("Bestand te groot"), de andere routes 50 MB
  ("Verzoek te groot"), zoals nu;
- een lengte groter dan wat er werkelijk komt: `rfile.read()` wacht dan tot
  de browser de verbinding sluit; dat is nu ook zo en blijft buiten deze
  wijziging.

### 3. Het antwoord in fasen

`do_GET` en `do_POST` krijgen dezelfde vier fasen:

1. **Controleren** (`_guard`, `X-FinApp`): zoals nu.
2. **Uitvoeren**: de route afhandelen; voor POST ook de lengte en het
   lezen van de body.
3. **Voorbereiden**: van het antwoord bytes maken (`_prepare`: JSON, UTF-8,
   gzip, kopregels). Fase 2 en 3 staan samen in één `try` met één
   `except Exception` die `self._fail(e)` aanroept (zie 5). Een
   `ConnectionError` uit `rfile.read()` wordt in fase 2 apart afgevangen:
   dan stopt de afhandeling zonder antwoord en zonder log.
4. **Versturen** (`_write`): `send_response`, kopregels, `wfile.write`. Is
   het versturen begonnen, dan wordt er **nooit een tweede antwoord**
   gestuurd. Een `ConnectionError` hier wordt genegeerd; een andere fout
   wordt vastgelegd (zie 5), zonder antwoord.

De bestaande `except Exception` in `_post()` verdwijnt; de algemene
afhandeling zit op één plek in `do_GET`/`do_POST`. `do_POST` maakt het
bewaarde antwoord van `/api/data` nog steeds ongeldig in `finally` na
fase 2, ook bij een 400 of 500, en vóór het versturen.

### 4. Wat er wordt vastgelegd

Tabel (in `SCHEMA`):

```sql
CREATE TABLE IF NOT EXISTS error_log (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL,
    code TEXT NOT NULL, method TEXT NOT NULL, route TEXT NOT NULL, error_type TEXT NOT NULL,
    message TEXT NOT NULL DEFAULT '', traceback TEXT NOT NULL, version TEXT NOT NULL DEFAULT '');
```

- `at`: tijdstip in UTC, `datetime.now(timezone.utc)`, als
  `2026-12-24T13:05:09Z`. De browser toont het in de eigen tijd.
- `code`: de foutcode (zie 5).
- `method`: `GET` of `POST`; leeg bij werk op de achtergrond.
- `route`: `urlparse(self.path).path`, zonder querystring en fragment,
  hooguit 200 tekens; bij werk op de achtergrond een vaste naam, zoals
  `achtergrond: opwarmen`.
- `error_type`: `type(e).__name__`, bijvoorbeeld `OperationalError`.
- `traceback`: alleen **plekken in de code**, opgebouwd met
  `traceback.extract_tb`: per regel bestand, regelnummer en functie, in de
  vorm `File "app.py", line 1650, in _post`, zonder de regel broncode en
  zonder lokale variabelen. Een bestand in `app/` staat er als `app.py`;
  een bestand van Python zelf als `<python>/sqlite3/…`; anders alleen de
  bestandsnaam. Zo komt er geen thuismap (met een gebruikersnaam) in het
  log. Hooguit 100 regels; bij meer blijven de laatste staan. Met de
  versie erbij is de broncode bij elke regel terug te vinden.
- `version`: versie en de eerste 12 tekens van de codehash, zoals onder
  Opslag (`1.2.0 · 3f2a9c1b7d4e`).
- `message`: de **vrije tekst** van de uitzondering. Wat daarin komt,
  hangt af van de keuze van de eigenaar:
  - **Optie A (aanbevolen).** `stderr` en `docker logs` krijgen nooit vrije
    tekst: alleen foutcode, tijdstip, methode, route, type, versie en de
    plekken van de uitzondering zelf (zonder de keten van onderliggende
    uitzonderingen). De tabel krijgt daarnaast de melding: `str(e)`, en van
    elke onderliggende uitzondering (`__cause__`, `__context__`) het type
    met de melding, met IBAN's vervangen door `[IBAN]` (ook met spaties,
    zoals `NL00 ABCD 0123 4567 89`), samen ingekort tot 500 tekens. De
    plekken van de keten staan ook in de tabel. Reden: de database bevat
    al alle gegevens en het log is alleen te zien na inloggen; `docker
    logs` staat buiten de gegevensmap op de NAS en blijft daar tot de
    container verdwijnt.
  - **Optie B.** Nergens vrije tekst, ook niet in de tabel. Alleen het type
    en de plekken, en een vaste melding voor bekende fouten: een
    `sqlite3.Error` waarvan de tekst precies één van een korte lijst is
    ("database is locked", "database or disk is full", "attempt to write a
    readonly database", "disk I/O error", "database disk image is
    malformed"). Al het andere krijgt geen melding. Veiliger, maar bij een
    onbekende fout mis je vaak de aanwijzing die in de melding stond.

Niet vastgelegd, in geen van beide opties: de inhoud van het verzoek,
kopteksten (`Authorization`, `Cookie`, `X-Filename`, `Host`), de
querystring, het IP-adres van de browser, lokale variabelen, broncode.

`stderr` krijgt per fout één blok (optie A en B gelijk):

```
FinApp: onverwachte fout K7Q2MX bij POST /api/exclude (2026-12-24T13:05:09Z, versie 1.2.0 · 3f2a9c1b7d4e)
RuntimeError
  File "app.py", line 1650, in _post
  File "app.py", line 1272, in set_exclude
```

### 5. Vastleggen zonder vastlopen of een tweede fout

Een nieuwe klasse `ErrorLog` in `app/app.py` (één per `Store`, als
`store.errors`) met `record(method, route, exc)`, `list()` en `clear()`.
`_fail(e)` in de handler en `DataCache.warm()` gebruiken `record`.

Volgorde in `_fail` en `record`:

1. **Eerst de foutcode**: zes tekens uit `ABCDEFGHJKMNPQRSTUVWXYZ23456789`
   (zonder 0/O, 1/I/L) met `secrets.choice`. Daarmee staat het antwoord
   aan de browser al vast; het is een vaste tekst met alleen de code erin
   en kan niet mislukken:
   `{"error": "Er ging iets mis op de server (foutcode K7Q2MX). Kijk voor
   meer informatie onder Instellingen → Foutenlog.", "code": "K7Q2MX"}`.
   Niet uniek afgedwongen; met het tijdstip erbij is een regel altijd terug
   te vinden.
2. De velden opbouwen (zie 4), in een eigen `try`. Mislukt dat, dan blijven
   code, tijdstip, methode, route en type over.
3. **`stderr`**, in een eigen `try`.
4. **De tabel**, in een eigen `try`, behalve als er een back-up wordt
   teruggezet (zie 6). Mislukt het, dan één regel op `stderr`: "FinApp:
   fout K7Q2MX niet in het foutenlog bewaard (OperationalError)", zonder
   vrije tekst. Nooit een tweede poging en nooit een logregel in de tabel
   over het loggen zelf.
5. `record` gooit nooit een uitzondering en geeft altijd de code terug.

Een fout in `GET /api/errors` of `POST /api/errors` zelf gaat alleen naar
`stderr` (zelfde blok als hierboven), niet naar de tabel: die is op dat
moment waarschijnlijk het probleem. De browser krijgt dezelfde 500 met
code.

**Begrensd wachten op databasevergrendeling:**

- `record`, `list` en `clear` nemen **nooit `Store.lock`**. Op het moment
  dat de handler een fout afvangt, heeft de eigen thread het slot al
  losgelaten: alle schrijfacties gebruiken `with self.lock, self.conn() as
  c:`, en `with` laat het slot los voordat de uitzondering bij de handler
  aankomt (net zo voor `DataCache._calc`). Een andere thread kan het slot
  wel hebben, bij een lange import bijvoorbeeld; het log wacht daar niet
  op. Ook een latere aanroep terwijl het slot vastgehouden wordt, kan met
  dit niet-herintredende slot dus niet vastlopen.
- Elk van de drie opent een **eigen verbinding** met een korte wachttijd
  (`sqlite3.connect(..., timeout=1.0, isolation_level=None)`), doet in
  `finally` een `COMMIT` of `ROLLBACK` en sluit de verbinding expliciet.
  Heeft een andere verbinding de database voor schrijven vast, dan wacht
  het hooguit ongeveer een seconde en geeft het op. Het antwoord aan de
  browser komt dan hooguit zo veel later.
- Is de database zelf de oorzaak (vergrendeld, schijf vol, alleen-lezen,
  beschadigd, de tabel weg), dan mislukt alleen stap 4.

**De grens van 200**, in één transactie (`BEGIN IMMEDIATE`, zodat
gelijktijdige aanroepen na elkaar schrijven):

```sql
INSERT INTO error_log (...) VALUES (...);
DELETE FROM error_log WHERE id < (SELECT id FROM error_log ORDER BY id DESC LIMIT 1 OFFSET 199);
```

Met minder dan 200 regels geeft de subquery `NULL` en wordt er niets
verwijderd; daarna blijven er precies 200, de nieuwste. `AUTOINCREMENT`
zorgt dat een nieuwere fout altijd een hoger `id` heeft, ook na wissen.

### 6. Koppelvlak met het terugzetten van een back-up (#17)

Terwijl #17 een back-up terugzet, mag het log niet om SQLite-vergrendelingen
concurreren, en mag er geen regel verloren gaan tussen de automatische kopie
en het vervangen van de database (een regel die in die tussentijd in de oude
database komt, is na het vervangen weg).

- Deze PR legt de vlag aan: `Store.restoring = threading.Event()`, in
  `Store.__init__`, standaard uit. Een `Event`, omdat lezen (`is_set()`)
  nooit wacht en niets met `Store.lock` te maken heeft.
- #17 zet de vlag met `store.restoring.set()` vóór de automatische kopie en
  haalt hem in een `finally` weg met `store.restoring.clear()` als het
  terugzetten klaar of mislukt is. Wordt #17 eerder gemerged, dan neemt
  #65 de vlag van #17 over in plaats van een tweede te maken (bij `git
  merge origin/main`); de naam en het gedrag blijven gelijk.
- `ErrorLog` krijgt de `Store` mee en leest de vlag met
  `self.store.restoring.is_set()`, zonder te wachten en zonder
  `Store.lock`. Bestaat #17 nog niet, dan zet niemand de vlag en staat hij
  altijd uit.
- Staat de vlag aan:
  - `record` doet stap 1 tot en met 3 zoals altijd, slaat stap 4 over en
    schrijft "FinApp: fout K7Q2MX niet in het foutenlog bewaard (er wordt
    een back-up teruggezet)" op `stderr`. Het wacht niet tot het
    terugzetten klaar is;
  - `list` en `clear` raken de database niet en geven 503 "Er wordt een
    back-up teruggezet; probeer het zo opnieuw". Dat is een verwacht
    antwoord en komt niet in het log.
- Het vlagje is alleen voor het log. Of andere verzoeken tijdens het
  terugzetten moeten wachten of worden geweigerd, bepaalt het plan van #17.

### 7. Werk op de achtergrond

`DataCache.warm()` gebruikt `record("", "achtergrond: opwarmen", e)` in
plaats van de huidige regel met de tekst van de uitzondering. Een
eenmalige fout bij het opwarmen blijft zo in het log zichtbaar; het
volgende `GET /api/data` rekent gewoon opnieuw.

### 8. Routes

- `GET /api/errors` → `{"errors": [...], "max": 200}`, nieuwste eerst; elk
  item `{id, at, code, method, route, error_type, message, traceback,
  version}`. Eigen route, dus het log zit niet in `/api/data`.
- `POST /api/errors` met `{"action": "clear"}` → `{"ok": true}`; een
  andere actie → 400 "Onbekende actie". Zoals elk `POST`: met `X-FinApp: 1`
  en na de controles van host en inlog.
- Tijdens het terugzetten van een back-up allebei 503 (zie 6).

### 9. Het bewaarde antwoord van `/api/data`

- De sleutel van `DataCache` blijft gelijk.
- `record` roept `invalidate()` niet aan: de generatie gaat niet omhoog.
  Dat komt als opmerking in de docstring van `DataCache`: schrijven voor
  diagnose (`error_log`) verandert de gegevens van `/api/data` niet en
  hoeft het bewaarde antwoord niet ongeldig te maken.
- Het schrijven in de tabel verandert wel het databasebestand, en de
  sleutel kijkt ook naar dat bestand. De eerste `GET /api/data` daarna
  rekent dus één keer opnieuw. Bewust zo gelaten: fouten zijn zeldzaam, en
  een uitzondering in die controle zou het vangnet voor wijzigingen buiten
  de app zwakker maken.
- *Wissen* is een `POST` en maakt, zoals elk `POST`, het bewaarde antwoord
  ongeldig; één keer opnieuw rekenen daarna is geen probleem.

### 10. De frontend

- `api()` geeft de melding van de server door en zet bij een antwoord met
  `code` ook `err.code`.
- Eén gedeelde functie `toastError(err)`: toont `err.message`, 10 seconden
  als er een `err.code` is, anders 2,6 seconden zoals nu. Alle
  `catch (err) { toast(err.message); }` gaan daarlangs. `toast(msg, ms)`
  krijgt daarvoor een optionele duur.
- Het subtabblad *Foutenlog* (zie *Scherm*):
  - `errorLogHtml(state)` is een losse, synchrone functie die alleen HTML
    opbouwt uit `{status: "laden" | "fout" | "klaar", errors, message}`;
    elk veld uit de server gaat door `esc()`. Ze hangt niet af van
    `S.data`.
  - `loadErrorLog()` vraagt `/api/errors` op met een volgnummer, zoals
    `reload()`: een antwoord dat binnenkomt na een nieuwere aanvraag (na
    *Vernieuwen* of *Wissen*) wordt weggegooid, en een antwoord dat
    binnenkomt terwijl een ander subtabblad open staat, verandert dat
    tabblad niet.
  - De knoppen (`data-errlog="refresh"`, `data-errlog="clear"`) worden in
    de klikhandler afgehandeld vóór iets dat `S.data` nodig heeft. *Wissen*
    vraagt eerst `confirm()`; daarna `POST /api/errors` en opnieuw laden.
- **Een mislukte start**: niet meer heel `main` vervangen. Een eigen blok
  bovenaan `main` (`#boot-error`) toont de melding, een knop *Opnieuw
  proberen* en daaronder het paneel *Foutenlog*; de tabbladen blijven
  verborgen tot de gegevens geladen zijn. *Opnieuw proberen* roept
  `reload()` aan en haalt het blok weg als dat lukt.
- **Import** (`importFiles()`): de uitkomst per bestand wordt bewaard en
  getoond, ook als de afsluitende `reload()` mislukt; die staat nu ook in
  een `try`. Mislukt hij, dan komt er onder de uitkomsten een regel met de
  melding (met foutcode als die er is).

### 11. Back-up (#17)

Het foutenlog staat in de database en gaat dus mee in een back-up, en bij
het terugzetten komt het log van de back-up terug. Dat is goed: het log
bevat geen invoer, en wat er wel in staat, is minder persoonlijk dan de
transacties in hetzelfde bestand. De fouten van vlak voor het terugzetten
staan in de automatische kopie die #17 vooraf maakt, en op `stderr`; een
fout tijdens het terugzetten komt alleen op `stderr` (zie 6). Voor #17 in
dat plan: het foutenlog gaat mee, en #17 zet en wist `Store.restoring`.

## Omvang

Eén pull request op `feat/foutenlog` (vanuit het issue aangemaakt), met
`Closes #65`.

Wel:

- `app/app.py`: `SCHEMA` (tabel `error_log`), `InvoerFout` en `_field`,
  klasse `ErrorLog`, `Store.restoring`, `make_handler` (fasen, lengte,
  `_fail`, `_prepare`, `_write`, routes `/api/errors`), `DataCache.warm`
  en de docstring van `DataCache`; de `raise ValueError` in `Store`,
  `validate_own_rule` en `_cents` worden `InvoerFout`.
- `app/static/app.js`: `api()`, `toast()`, `toastError()`, subtabblad
  *Foutenlog*, `#boot-error`, `importFiles()`.
- `app/static/style.css`: de tabel, de ingeklapte plekken en het
  startblok.
- Tests (zie Taken).

Niet:

- Geen logbestand, geen `logging`-configuratie, geen dependency.
- Geen toegangslog van gewone verzoeken (`log_message` blijft uit).
- Geen omzetting in `MIGRATIONS`, geen nieuwe `user_version`.
- Het terugzetten zelf en het zetten van `Store.restoring`: dat is #17.
- Fouten van de frontend zelf (JavaScript in de browser) vastleggen.
- Een teller of waarschuwing elders in de app als er fouten zijn.
- Kopiëren naar het klembord: werkt niet over gewone http op het
  thuisnetwerk; de tekst is wel te selecteren.
- Kleinere grenzen voor de grootte van JSON-verzoeken buiten `/api/rules`.
- Wijzigingen in `README.md`: daar staat nu niets over fouten wat niet meer
  klopt.
- `.github/workflows/`: geen wijziging nodig; een nieuw Python-testbestand
  draait vanzelf mee met `unittest discover`.

## Taken

1. Dit plan; Codex beoordeelt het (gedaan, zie *Review*); de eigenaar kiest
   optie A of B en keurt het plan en het voorstel op het canvas goed.
2. `SCHEMA`: tabel `error_log`.
3. `InvoerFout` en `_field`. Elke plek in `_post` en in `Store` die velden
   uit een verzoek leest (`body[...]`, `int()`, datums, lijsten), en elke
   `raise ValueError`, nalopen en omzetten. Per route een test met een
   ontbrekend veld, een verkeerd soort veld en een array als body: 400,
   niet in het log.
4. De lengte van een POST (Ontwerp 2).
5. `ErrorLog` (Ontwerp 4 en 5), `Store.errors` en `Store.restoring`
   (Ontwerp 6).
6. `make_handler`: de fasen, `_fail`, `_prepare`, `_write`, de routes
   `/api/errors`; de `except Exception` uit `_post()` weg.
7. `DataCache.warm()` via `record`; de docstring van `DataCache`.
8. Frontend (Ontwerp 10) en CSS.
9. Tests in `tests/test_foutenlog.py` (nieuw). De server draait in een
   thread op een vrije poort met een wegwerpdatabase, zoals in
   `tests/test_laadtijd.py`. Elke `join()`, `wait()` en verbinding heeft
   een bovengrens, en alles wat een test vastzet (sloten, transacties,
   vervangen methoden, de vlag, de server) wordt in `finally` of met
   `addCleanup` vrijgegeven. `stderr` wordt opgevangen met
   `contextlib.redirect_stderr`. Een fout wordt opgewekt door een methode
   van `Store` te vervangen door een functie die meteen gooit, dus vóór de
   echte methode het slot zou nemen.
   - **Fout bij POST** → 500 met een `code` van zes tekens; `error` is de
     vaste tekst met die code. `GET /api/errors` heeft één regel met die
     code, `POST`, `/api/exclude`, het type en de plekken; dezelfde code
     staat op `stderr`.
   - **Fout bij GET** `/api/data` en bij een statisch bestand → 500 met
     code in plaats van een afgebroken verbinding.
   - **Fout bij het voorbereiden** (een antwoord dat niet naar JSON kan) →
     500 met code; **fout tijdens het versturen** → geen tweede antwoord,
     wel in het log; **een verbroken verbinding** bij lezen en bij
     versturen → niets in het log.
   - **Privacy, per kanaal** (tabel, `stderr`, antwoord aan de browser): een
     verzoek met een herkenbare tekst in de body, een wachtwoord via
     Basic-inlog, een `Cookie`, een `X-Filename` en een querystring
     (`/api/data?iban=…`), en een uitzondering waarvan de melding een
     herkenbare tekst en een IBAN (met en zonder spaties) bevat, ook in een
     onderliggende uitzondering (`raise … from …` en een fout in een
     `except`). Nagaan wat waar wel en niet staat: met optie A staan de
     meldingen alleen in de tabel, met de IBAN's als `[IBAN]`; op `stderr`
     en in de browser geen enkele vrije tekst; nergens body, wachtwoord,
     kopteksten, querystring of een pad buiten `app/`.
   - **De grens van 400 en 500**: ongeldige JSON, een array als body, een
     `InvoerFout` uit `Store`, een ontbrekend veld, een `ImportFout`, een
     onbekende route en een geweigerde host komen niet in het log; een
     `ValueError` en een `KeyError` die geen `InvoerFout` zijn, wel (500).
   - **De lengte**, overgenomen uit `tests/test_own_rules.py`
     (`test_size_limit`, `test_missing_or_double_length`) en nu voor een
     JSON-route en `/api/import`: `-1`, `abc`, `1e3`, `+5`, leeg, `"9" *
     5000`, ontbrekend en dubbel → 400; precies de grens → geen 413, één
     byte erover → 413; niets in het log.
   - **De grens van 200**: na 199, 200, 201 en 205 keer `record` staan er
     199, 200, 200 en 200 regels, steeds de nieuwste. Ook met gelijktijdige
     aanroepen (bijvoorbeeld 8 threads die elk 30 keer `record` doen, met
     een `Barrier` om tegelijk te beginnen): precies 200, de 200 hoogste
     `id`'s.
   - **Wissen**: daarna een lege lijst; zonder `X-FinApp` → 403 en niets
     gewist; een onbekende actie → 400.
   - **Begrensd wachten**: terwijl een testthread `Store.lock` vasthoudt,
     komt het 500-antwoord en staat de fout in de tabel. Terwijl een andere
     verbinding de database met `BEGIN EXCLUSIVE` vasthoudt, duurt alleen
     de aanroep van `record` hooguit de wachttijd plus een ruime marge,
     staat "niet in het foutenlog bewaard" op `stderr`, en na het
     vrijgeven wordt de volgende fout weer bewaard. Beide in de gewone
     journalmodus én met `PRAGMA journal_mode=WAL`.
   - **De database is de oorzaak**: `record` met een `connect` die faalt,
     en met een alleen-lezen database, gooit niets en geeft een code terug;
     `list()` die faalt → 500 met code en alleen een regel op `stderr`.
   - **Terugzetten bezig**: met `store.restoring.set()` en een vervangen
     `sqlite3.connect` die zou falen als hij wordt aangeroepen: `record`
     geeft een code, er komt geen regel in de tabel, wel het blok en
     "er wordt een back-up teruggezet" op `stderr`, en `record` wacht niet
     (binnen een korte bovengrens klaar). `GET` en `POST /api/errors` geven
     503 en komen niet in het log. Na `clear()` van de vlag wordt de
     volgende fout weer bewaard. Standaard staat de vlag uit.
   - **Achtergrond**: `Store.data` die één keer faalt → `warm()` legt de
     fout vast met route `achtergrond: opwarmen`; het volgende `GET
     /api/data` slaagt en de fout staat nog in het log.
   - **De cache**: `record` verandert `DataCache._gen` niet.
   - Tijden in de tests met `datetime.now(timezone.utc)`.
10. `tests/test_migrations.py`: een nieuwe database heeft `error_log`; een
    bestaande database van de huidige versie zonder de tabel krijgt hem bij
    de start, zonder back-up en met dezelfde `user_version` (zoals
    `test_current_database_without_own_rules_gets_the_table`); een oude
    database na het omzetten ook; en fouten die er al staan, blijven bij
    een tweede start bewaard.
11. JavaScript-tests in een bestaand bestand uit de JavaScript-job,
    `tests/test_transacties_selectie.py` (dat gebruikt al `__fire` en
    `__fetches`). Een test die een antwoord nodig heeft, vervangt `fetch`
    en `confirm` in de uitdrukking zelf.
    - `errorLogHtml`: een lijst nieuwste eerst; HTML in elk veld is
      ontsnapt; de plekken staan in een ingeklapt `<details>`; de lege
      toestand; laden; een fout bij laden.
    - Het subtabblad vraagt `/api/errors` op; een ouder antwoord na
      *Vernieuwen* of *Wissen* wordt niet getoond; een antwoord na het
      wisselen van subtabblad verandert dat tabblad niet.
    - *Wissen*: met `confirm` → `true` gaat `{"action": "clear"}` weg, met
      `false` niets.
    - `toastError`: 10 seconden met `err.code`, 2,6 zonder.
    - Een mislukte start: `main` blijft staan, `#boot-error` toont de
      melding en het paneel; de knoppen werken zonder `S.data`.
    - `importFiles`: een verwachte `ImportFout` (400), een onverwachte fout
      in de parser (500 met code) en een mislukte `reload()`: de uitkomst
      per bestand blijft zichtbaar.
    Geen nieuw testbestand, want dat moet ook in `controle.yml`.
12. Handmatig: de app met een wegwerpdatabase, een fout opwekken met een
    tijdelijke wijziging die niet wordt gecommit, en het scherm in licht en
    donker nalopen; ook de start met een falende `/api/data`.
13. Canvas: voorstel volgens de sectie *Scherm*; na de merge
    *Ontwikkelversie (main)* bijwerken (dat doet de orchestrator; deze agent
    raakt het canvas niet aan).

## Risico's

- **Gegevens in een melding.** Python zet soms waarden in de tekst van een
  uitzondering. Beperkt door: invoerfouten komen niet in het log; geen
  lokale variabelen en geen broncode; paden ingekort; met optie A alleen
  in de tabel, met IBAN's vervangen en ingekort; met optie B nergens.
- **Een 400 die een 500 wordt.** Het omzetten naar `InvoerFout` raakt veel
  plekken. Een plek die wordt vergeten, geeft voortaan de algemene
  melding met foutcode in plaats van een duidelijke melding. Afgevangen
  door het nalopen per route en de tests met ontbrekende en verkeerde
  velden; een gemiste plek is daarna zichtbaar in het log.
- **Een ontbrekende `Content-Length` wordt 400.** Een ander programma dat
  FinApp zonder lengte aanroept, werkt dan niet meer. De frontend stuurt
  altijd een lengte mee.
- **Vastlopen of een tweede fout.** Afgevangen door: foutcode en antwoord
  eerst, nooit `Store.lock`, eigen verbindingen met een korte wachttijd,
  elk deel in een eigen `try`, nooit loggen over het loggen, nooit een
  tweede antwoord, niet schrijven tijdens het terugzetten. Getest met een
  vastgehouden slot, een vergrendelde database in beide journalmodi en de
  vlag van #17.
- **Samenloop met #17.** Beide PR's raken `Store`. De vlag heeft in beide
  plannen dezelfde naam en hetzelfde gedrag; wie als tweede merget, neemt
  die van de ander over bij `git merge origin/main`.
- **Een stroom van dezelfde fout** (bijvoorbeeld bij elke keer openen).
  De tabel blijft op 200 regels; `stderr` krijgt per fout één kort blok.
- **Eén keer extra rekenen** na een vastgelegde fout, omdat het
  databasebestand verandert (Ontwerp 9). Bewust geaccepteerd.
- **Schemawijziging.** Alleen een nieuwe tabel met `CREATE TABLE IF NOT
  EXISTS`; een oudere FinApp negeert de tabel. Terug naar een oudere versie
  kan dus gewoon.
- **Python 3.9.** Alleen standaardbibliotheek (`secrets`, `traceback`,
  `datetime`, `contextlib`, `threading`); geen nieuwere syntaxis.

## Review

Codex beoordeelde het eerste concept (c8a741a) op 24 december 2026:
akkoord na aanpassingen. De orchestrator speelde punt 1 en 3 na; beide
klopten. Verwerkt:

1. **Bewaarlimiet**: `id <= … OFFSET 199` hield er 199 over; nu `id <`, in
   één transactie met `BEGIN IMMEDIATE`, getest bij 199, 200, 201 en 205 en
   met gelijktijdige aanroepen.
2. **Privacy van de melding**: de eigenaar kiest tussen optie A (vrije
   tekst alleen in de tabel, nooit op `stderr`) en optie B (nergens vrije
   tekst); aanbeveling A. De traceback bestaat nu uit alleen plekken in de
   code. Toegevoegd door deze agent: paden ingekort, zodat er geen thuismap
   in het log komt. Getest per kanaal, ook met een onderliggende
   uitzondering.
3. **`Content-Length`**: de strenge controle van `/api/rules` geldt nu voor
   alle POST-routes, vóór het lezen, met de grenzen en 413; een ontbrekende
   lengte is 400. De testgevallen komen uit `tests/test_own_rules.py`.
4. **Antwoord in fasen**: controleren, uitvoeren en voorbereiden binnen de
   algemene afhandeling, versturen daarbuiten; nooit een tweede antwoord;
   `ConnectionError` alleen bij netwerk-I/O genegeerd; de `except
   Exception` in `_post()` verdwijnt.
5. **Grens tussen 400 en 500**: `InvoerFout(ValueError)` voor validatie,
   JSON- en veldfouten bij het inlezen, `ImportFout` blijft 400; een interne
   `ValueError` of `KeyError` is nu onverwacht; een array als body geeft
   400.
6. **Wachten**: het criterium is nu "begrensd wachten op
   databasevergrendeling"; `record`, `list` en `clear` met een eigen
   verbinding, korte wachttijd, commit of rollback en expliciet sluiten.
7. **Zelf falen**: de foutcode en het antwoord staan als eerste vast; fouten
   in het loggen en in `/api/errors` alleen als veilige regel op `stderr`;
   de nieuwe tekst voor de browser.
8. **Opwarmen**: `warm()` via dezelfde logger, route `achtergrond:
   opwarmen`, met een test.
9. **Import in de frontend**: de afsluitende `reload()` in de bescherming,
   uitkomsten per bestand bewaard, drie tests.
10. **DataCache**: sleutel ongewijzigd; in de docstring dat schrijven voor
    diagnose niet ongeldig hoeft te maken.
11. **Migratietest**: ook dat bestaande fouten bij een tweede start blijven.
12. **Tests**: fout vóór het slot, alleen de wachttijd van de logger meten,
    beide journalmodi, bovengrenzen en vrijgeven in `finally`, UTC, een
    synchrone `errorLogHtml` en een gesimuleerde bevestiging.
13. **Frontend**: volgnummer bij het laden, één `toastError`, een paneel dat
    zonder `S.data` werkt, `main` niet meer vervangen bij een mislukte
    start, `esc()` om alle velden.

Daarna vroeg de orchestrator om een koppelvlak met #17: tijdens het
terugzetten van een back-up schrijft het log alleen naar `stderr`. Verwerkt
in Ontwerp 6 (`Store.restoring`, een `threading.Event`, gelezen met
`is_set()`, nooit wachten), met een test.

## Scherm

Alle gegevens hieronder zijn verzonnen. Hieronder staat optie A; bij optie
B vervalt de melding na het type in de kolom *Fout* en onder *Details*, en
staat er alleen het type (of de vaste melding voor een bekende
databasefout).

### Subtabblad

Instellingen krijgt een zevende subtabblad, achteraan:
*Rekeningen · Vakanties · Woongebied · Categorieën · Regels · Opslag ·
Foutenlog*.

### Paneel *Foutenlog* met fouten

- Kop: **Foutenlog**
- Uitleg (grijs, klein): "Onverwachte fouten op de server, nieuwste eerst.
  FinApp bewaart de laatste 200. Wat je invult of importeert en je
  wachtwoord staan hier nooit in. In Docker staan de fouten, zonder
  melding, ook in `docker logs`."
- Onder de uitleg: knoppen **Vernieuwen** en **Wissen**. *Wissen* vraagt
  eerst: "Alle 3 fouten uit het foutenlog wissen?" (met het echte aantal).
  Daarna de toast "Foutenlog gewist".
- Naast de knoppen, grijs: "3 fouten vastgelegd".
- Tabel met vier kolommen:

| Tijdstip | Foutcode | Verzoek | Fout |
|---|---|---|---|
| 24 dec 2026 14:05:09 | `K7Q2MX` | `POST /api/exclude` | **RuntimeError**: voorbeeldfout bij opslaan ▸ *Details* |
| 23 dec 2026 09:41:52 | `P3WN8A` | `GET /api/data` | **OperationalError**: database is locked ▸ *Details* |
| 20 dec 2026 21:17:03 | `HC4T2R` | `achtergrond: opwarmen` | **IndexError**: list index out of range ▸ *Details* |

  - *Tijdstip*: in de tijd van de browser, als `fmtDate` plus uur, minuut
    en seconde.
  - *Foutcode* en *Verzoek*: in de monospace-letter (`.mono`). Bij werk op
    de achtergrond staat er geen methode.
  - *Fout*: het type vet, dan de melding; lange meldingen lopen door op de
    volgende regel.
  - *Details* is ingeklapt (`<details>`); uitgeklapt staat eronder, in
    monospace en horizontaal scrollbaar:

    ```
    Versie 1.2.0 · 3f2a9c1b7d4e
    RuntimeError: voorbeeldfout bij opslaan
      File "app.py", line 1650, in _post
      File "app.py", line 1272, in set_exclude
    ```

    Bij een onderliggende uitzondering staat die erboven, met een witregel
    en "Daarvoor:" ervoor, net zo opgebouwd.

- Op een smal scherm (telefoon) lopen *Verzoek* en *Fout* onder elkaar door
  binnen de rij; de plekken scrollen horizontaal.

### Lege toestand

Zelfde kop en uitleg; geen knop *Wissen* (wel *Vernieuwen*). In het paneel,
gecentreerd (`.empty`):

> **Geen fouten vastgelegd**
> Gaat er op de server iets onverwachts mis, dan zie je het hier, met
> tijdstip en foutcode.

### Laden en een fout bij het laden

- Tijdens het laden: "Foutenlog laden…" (grijs).
- Lukt het laden niet: "Het foutenlog kon niet worden geladen (<melding>).
  In Docker staan de fouten ook in `docker logs`."
- Tijdens het terugzetten van een back-up is dat: "Het foutenlog kon niet
  worden geladen (Er wordt een back-up teruggezet; probeer het zo
  opnieuw)."

### Melding in de browser

- Bij een onverwachte fout tijdens een actie, als toast van 10 seconden:
  "Er ging iets mis op de server (foutcode K7Q2MX). Kijk voor meer
  informatie onder Instellingen → Foutenlog."
- Andere meldingen (invoerfouten zonder foutcode) blijven 2,6 seconden.
- Bij het openen van de app, als `/api/data` een fout geeft: bovenaan een
  paneel "**Kan de gegevens niet laden**" met dezelfde zin en een knop
  **Opnieuw proberen**, en daaronder meteen het paneel *Foutenlog* zoals
  hierboven (met *Vernieuwen* en *Wissen*). De tabbladen zijn dan niet te
  gebruiken; de kop van de app blijft staan.
- Bij een import: de bestaande regel per bestand ("<bestandsnaam>:
  <melding>") met dezelfde zin als melding. Lukt het verversen na de
  import niet, dan blijven de regels per bestand staan, met daaronder:
  "De gegevens konden niet opnieuw worden geladen: <melding>".

## Acceptatiecriteria

- Een onverwachte fout bij GET of POST, ook bij het voorbereiden van het
  antwoord, geeft een 500 met `{"error": …, "code": …}` en de vaste tekst;
  de browser krijgt nooit de tekst van de uitzondering en nooit twee
  antwoorden.
- Dezelfde fout staat met dezelfde code op `stderr` en in `error_log`, met
  tijdstip, methode, route zonder querystring, type, plekken en versie;
  met optie A de melding alleen in de tabel, met IBAN's vervangen.
- Inhoud van verzoeken, wachtwoorden, `Authorization`, `Cookie`,
  `X-Filename`, querystrings, lokale variabelen en paden buiten `app/`
  staan nergens in het log of op `stderr` (test, per kanaal).
- Invoerfouten (`InvoerFout`, JSON, velden, `ImportFout`, de lengte) geven
  400 of 413 en komen niet in het log; een interne `ValueError` of
  `KeyError` geeft 500 en komt er wel in.
- Alle POST-routes controleren `Content-Length` zoals `/api/rules`.
- Er blijven precies de laatste 200 fouten bewaard, ook bij gelijktijdige
  fouten; *Wissen* maakt het log leeg.
- Begrensd wachten op databasevergrendeling: vastleggen, lezen en wissen
  nemen nooit `Store.lock` en wachten hooguit ongeveer een seconde op
  SQLite; een fout in het loggen geeft nooit een tweede fout of een
  hangend verzoek (tests, gewone journalmodus en WAL).
- Met `Store.restoring` aan komt een fout wel op `stderr` en niet in de
  tabel, zonder te wachten; standaard staat de vlag uit (test).
- Een fout bij het opwarmen op de achtergrond staat in het log.
- Vastleggen verandert de generatie en de sleutel van `DataCache` niet.
- Een nieuwe en een bestaande database hebben de tabel na de start, zonder
  omzetting, back-up of nieuwe `user_version`; bestaande fouten blijven bij
  een nieuwe start staan (test).
- Instellingen → *Foutenlog* toont de fouten zoals op het canvas
  goedgekeurd, in licht en donker, met lege toestand; bij een mislukte
  start staat het log onder de melding en blijft de rest van de pagina
  staan; na een import blijven de uitkomsten per bestand zichtbaar.
- Alle tests slagen, ook de nieuwe; `node --check app/static/app.js`
  slaagt; `python3 tools/privacy_check.py` slaagt.

## Open keuzes

Voor de eigenaar:

1. **Hoeveel van de foutmelding bewaren**: optie A of B (Ontwerp 4).
   Aanbevolen: **A**. Bij een onbekende fout is de melding vaak de enige
   aanwijzing, en de tabel staat in dezelfde database als alle gegevens,
   achter dezelfde inlog. `docker logs` krijgt in beide opties geen vrije
   tekst.
2. **Een ontbrekende `Content-Length` wordt 400** voor alle POST-routes
   (Ontwerp 2). Aanbevolen: ja; de frontend stuurt altijd een lengte mee,
   en het is gelijk aan `/api/rules`.
3. **Knop *Opnieuw proberen*** bij een mislukte start (Ontwerp 10).
   Aanbevolen: ja; nu moet je de pagina zelf verversen.

Besloten na de review (Codex en de orchestrator eens met de aanbevelingen
uit het eerste concept): eigen subtabblad *Foutenlog*; IBAN's vervangen als
extra bescherming; versie bij elke fout; tijdstip in UTC, getoond in de
tijd van de browser; een toast van 10 seconden alleen bij fouten met een
foutcode; de strenge controle van `Content-Length`.
