# Plan: foutenlog voor onverwachte fouten op de server (#65)

Datum: 2026-12-24. Concept, nog niet goedgekeurd. Het scherm komt eerst als
voorstel op het canvas *FinApp – Schermen*; de sectie *Scherm* hieronder is
daarvoor de beschrijving.

## Doel

Gaat er op de server iets onverwachts mis, dan is dat nu achteraf niet na te
gaan, zeker niet op de NAS, en krijgt de browser de tekst van de
uitzondering te zien. Voortaan:

1. komt elke onverwachte fout met tijdstip, verzoek en traceback op
   `stderr`, dus in de terminal en in `docker logs`;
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
    acties van `Store`), ongeldige JSON (ook `UnicodeDecodeError`) en een
    ontbrekend veld.
  - Elke andere `Exception` → 500 met `"Interne fout: <tekst>"`. Er komt
    niets op `stderr`: de fout is afgevangen en `log_message` staat uit.
  - Vóór die `try` staan `int(Content-Length)` en `rfile.read()`. Een
    ongeldige `Content-Length` (geen getal) geeft daar een `ValueError` die
    nergens wordt afgevangen (zie hieronder).
  - Na het uitvoeren maakt `do_POST` altijd het bewaarde antwoord van
    `/api/data` ongeldig (`cache.invalidate()`), ook bij een fout.
- **GET** (`do_GET`): geen `try`. Een fout in `/api/data` (`DataCache.get`
  → `Store.data`) of bij een statisch bestand (`read_bytes`) gaat naar
  `socketserver.BaseServer.handle_error`. Die schrijft "Exception occurred
  during processing of request from (ip, poort)" en de traceback naar
  `stderr`; de browser krijgt geen antwoord, alleen een afgebroken
  verbinding. Bij het openen staat er dan "Kan de gegevens niet laden" met
  "Load failed" of "Failed to fetch", en de tabbladen werken niet meer
  (`S.data` is leeg).
- **Import** loopt via `POST /api/import` en valt dus onder POST. De
  bestandsnaam komt uit de kop `X-Filename`; namen van bankexports bevatten
  vaak een IBAN.
- **Vooruit rekenen** na het starten (`DataCache.warm`) schrijft bij een
  fout één regel naar `stderr`. Dat blijft zo: de eerste `GET /api/data`
  daarna komt in het log.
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

## Ontwerp

### 1. Welke fouten in het log komen

Verwacht, **niet** in het log (gedrag blijft gelijk):

- 400: ongeldige JSON, `ValueError`, `KeyError`, `parsers.ImportFout`;
- 401, 403 (host, inlog, ontbrekende `X-FinApp`), 404, 413;
- een ongeldige `Content-Length`: wordt een nette 400 ("Ongeldige lengte
  van het verzoek") in plaats van een afgebroken verbinding;
- een verbroken verbinding (`ConnectionError`, zoals `BrokenPipeError` en
  `ConnectionResetError`) bij lezen of versturen. Die gaat zoals nu naar
  `handle_error` (alleen `stderr`); er valt niets meer te antwoorden.

Onverwacht, **wel** in het log: elke andere `Exception` tijdens het
afhandelen van GET of POST, bijvoorbeeld `TypeError`, `IndexError`,
`sqlite3.OperationalError` ("database is locked", "database or disk is
full"), `sqlite3.DatabaseError` (beschadigde database) of een `OSError` bij
een statisch bestand.

Bekende beperking: een `ValueError` of `KeyError` die door een fout in de
code ontstaat, telt als invoerfout en komt niet in het log. Dat is zo
gebleven omdat `Store` die uitzonderingen bewust gebruikt voor meldingen aan
de gebruiker.

### 2. Afhandelen in de server

- `do_GET` en `do_POST` scheiden uitvoeren en versturen (zoals `do_POST` nu
  al doet): het bepalen van het antwoord staat in een `try`, het versturen
  erbuiten. Zo wordt een fout bij het versturen nooit als fout van de app
  vastgelegd en wordt er nooit twee keer geantwoord.
- In de `try` van GET en POST vangt één `except Exception` de onverwachte
  fouten af en roept `self._fail(e)` aan: die legt de fout vast (zie 3) en
  geeft `(500, {"error": <melding>, "code": <foutcode>})` terug.
- De `Content-Length` wordt binnen de `try` gelezen, zodat een ongeldige
  waarde 400 geeft.
- `do_POST` blijft het bewaarde antwoord van `/api/data` in `finally`
  ongeldig maken, ook bij een 500.

### 3. Vastleggen zonder vastlopen

Een nieuwe klasse `ErrorLog` in `app/app.py` (één per `Store`, als
`store.errors`), met `record(method, route, exc)`, `list()` en `clear()`.

Volgorde in `record`:

1. Een foutcode maken: zes tekens uit `ABCDEFGHJKMNPQRSTUVWXYZ23456789`
   (zonder 0/O, 1/I/L) met `secrets.choice`. Niet uniek afgedwongen; met
   het tijdstip erbij is een regel altijd terug te vinden.
2. De velden opbouwen (zie 4) en ze **eerst naar `stderr`** schrijven, in
   een eigen `try`: lukt `stderr` niet, dan gaat het verder.
3. Daarna pas naar de database, in een eigen `try`. Mislukt dat, dan één
   regel op `stderr`: "FinApp: fout ABC234 niet in het foutenlog bewaard
   (OperationalError: database is locked)". Nooit een tweede poging en
   nooit een nieuwe logregel over het loggen zelf.
4. `record` gooit nooit een uitzondering en geeft altijd de code terug.

Waarom dat niet vastloopt:

- `record` neemt **nooit `Store.lock`**. Op het moment dat de handler de
  fout afvangt, heeft de eigen thread het slot al losgelaten: alle
  schrijfacties gebruiken `with self.lock, self.conn() as c:`, en `with`
  laat het slot los voordat de uitzondering bij de handler aankomt (net zo
  voor `DataCache._calc`). Een andere thread kan het slot wel hebben, bij
  een lange import bijvoorbeeld; `record` wacht daar dan niet op. Ook als
  later iemand `record` aanroept terwijl het slot vastgehouden wordt, kan
  dat met een niet-herintredend slot niet vastlopen.
- `record` opent een eigen verbinding met een korte wachttijd
  (`sqlite3.connect(..., timeout=1.0)`) en sluit die altijd
  (`contextlib.closing`). Heeft een andere verbinding de database op dat
  moment voor schrijven vast, dan wacht `record` hooguit een seconde en
  geeft het op (punt 3). Het antwoord aan de browser is dan hooguit een
  seconde later.
- Is de database zelf de oorzaak (vergrendeld, schijf vol, alleen-lezen,
  beschadigd, de tabel weg), dan mislukt alleen stap 3. De fout staat al op
  `stderr` en de browser krijgt gewoon zijn 500 met code.
- Toevoegen en opruimen in één transactie: `INSERT`, daarna
  `DELETE FROM error_log WHERE id <= (SELECT id FROM error_log ORDER BY id
  DESC LIMIT 1 OFFSET 199)`. Twee gelijktijdige fouten worden door SQLite
  na elkaar geschreven; er blijven er nooit meer dan 200.
- `list()` en `clear()` nemen ook geen `Store.lock`, zodat het log ook te
  lezen is als een lange import het slot heeft.

### 4. Wat er wordt vastgelegd

Tabel (in `SCHEMA`):

```sql
CREATE TABLE IF NOT EXISTS error_log (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL,
    code TEXT NOT NULL, method TEXT NOT NULL, route TEXT NOT NULL, error_type TEXT NOT NULL,
    message TEXT NOT NULL, traceback TEXT NOT NULL, version TEXT NOT NULL DEFAULT '');
```

- `at`: tijdstip in UTC, `2026-12-24T13:05:09Z`. In Docker staat de klok
  van de container vaak op UTC; de browser toont het in de eigen tijd.
- `method`: `GET` of `POST`.
- `route`: `urlparse(self.path).path`, zonder querystring en fragment,
  hooguit 200 tekens.
- `error_type`: `type(e).__name__`, bijvoorbeeld `OperationalError`.
- `message`: `str(e)`, hooguit 500 tekens.
- `traceback`: `traceback.format_exception(type(e), e, e.__traceback__)`,
  zonder lokale variabelen (de standaard; geen `capture_locals`), hooguit
  20.000 tekens. Wordt het ingekort, dan blijft het eind staan: daar staat
  de plek van de fout.
- `version`: versie en de eerste 12 tekens van de codehash, zoals onder
  Opslag (`1.2.0 · 3f2a…`). Zie de open keuzes.

Niet vastgelegd: de inhoud van het verzoek, kopteksten (`Authorization`,
`Cookie`, `X-Filename`, `Host`), de querystring, het IP-adres van de
browser.

Een melding of traceback kan toch een stukje invoer bevatten, omdat Python
sommige waarden in de tekst van een uitzondering zet. Daarom:

- is de melding ingekort;
- worden IBAN's in melding en traceback vervangen door `[IBAN]` (een
  eenvoudig patroon: twee letters, twee cijfers, 11 tot 30 letters of
  cijfers), op `stderr` én in de tabel; zie de open keuzes;
- staat het log alleen in de eigen database, net als de transacties zelf.

`stderr` krijgt dezelfde velden:

```
FinApp: onverwachte fout K7Q2MX bij POST /api/exclude (2026-12-24T13:05:09Z, versie 1.2.0 · 3f2a9c1b7d4e)
Traceback (most recent call last):
  …
RuntimeError: voorbeeldfout bij opslaan
```

### 5. Routes

- `GET /api/errors` → `{"errors": [...], "max": 200}`, nieuwste eerst; elk
  item `{id, at, code, method, route, error_type, message, traceback,
  version}`. Eigen route, dus het log zit niet in `/api/data` en
  `/api/data` hoeft er niet voor opnieuw te rekenen.
- `POST /api/errors` met `{"action": "clear"}` → `{"ok": true}`; een
  andere actie → 400 "Onbekende actie". Zoals elk `POST`: met `X-FinApp: 1`
  en na de controles van host en inlog.

### 6. Het bewaarde antwoord van `/api/data`

- `record` roept `invalidate()` niet aan: de generatie gaat niet omhoog.
- Het schrijven in de tabel verandert wel het databasebestand. De sleutel
  van `DataCache` kijkt ook naar de toestand van dat bestand, dus de eerste
  `GET /api/data` na een vastgelegde fout rekent één keer opnieuw. Dat is
  bewust zo gelaten: fouten zijn zeldzaam, en een uitzondering in die
  controle maakt het vangnet voor wijzigingen buiten de app zwakker.
- *Wissen* is een `POST` en maakt, zoals elk `POST`, het bewaarde antwoord
  ongeldig. Eén keer opnieuw rekenen na het wissen is geen probleem; een
  uitzondering op de regel "elk POST maakt ongeldig" zou meer kosten dan
  opleveren.

### 7. De frontend

- `api()` geeft de melding van de server door, met de code erin; bij een
  500 met `code` zet het ook `err.code`.
- `toast(msg, ms)`: een melding met een foutcode blijft 10 seconden staan
  in plaats van 2,6, zodat de code te lezen is.
- Een nieuw subtabblad *Foutenlog* onder Instellingen (zie *Scherm*). Het
  laadt `/api/errors` pas bij het openen en hangt niet af van `S.data`.
- Lukt het openen van de app niet (`/api/data` geeft een fout), dan staat
  onder "Kan de gegevens niet laden" meteen het foutenlog. Instellingen is
  dan niet te bereiken, omdat de tabbladen `S.data` nodig hebben.

### 8. Back-up (#17)

Het foutenlog staat in de database en gaat dus mee in een back-up, en bij
het terugzetten komt het log van de back-up terug. Dat is goed: het log
bevat geen invoer, en wat er wel in staat (routes, tracebacks, een ingekorte
melding) is minder persoonlijk dan de transacties in hetzelfde bestand. De
fouten van vlak voor het terugzetten staan in de automatische kopie die #17
vooraf maakt, en op `stderr`. Voor #17 één opmerking in dat plan: het
foutenlog gaat mee, en een fout tijdens het terugzetten komt via dit log op
`stderr` en in de tabel (van de database die er op dat moment is).

## Omvang

Eén pull request op `feat/foutenlog` (vanuit het issue aangemaakt), met
`Closes #65`.

Wel:

- `app/app.py`: `SCHEMA` (tabel `error_log`), klasse `ErrorLog`,
  `do_GET`/`do_POST`/`_post` (uitvoeren en versturen gescheiden,
  `_fail`, `Content-Length` binnen de `try`), routes `/api/errors`.
- `app/static/app.js`: `api()`, `toast()`, subtabblad *Foutenlog*, het
  foutenlog bij een mislukte start.
- `app/static/style.css`: de tabel en de ingeklapte traceback.
- Tests (zie Taken).

Niet:

- Geen logbestand, geen `logging`-configuratie, geen dependency.
- Geen toegangslog van gewone verzoeken (`log_message` blijft uit).
- Geen omzetting in `MIGRATIONS`, geen nieuwe `user_version`.
- Fouten van de frontend zelf (JavaScript in de browser) vastleggen.
- Een teller of waarschuwing elders in de app als er fouten zijn.
- Kopiëren naar het klembord: werkt niet over gewone http op het
  thuisnetwerk; de tekst in de traceback is wel te selecteren.
- Wijzigingen in `README.md`: daar staat nu niets over fouten wat niet meer
  klopt.
- `.github/workflows/`: geen wijziging nodig; een nieuw Python-testbestand
  draait vanzelf mee met `unittest discover`.

## Taken

1. Dit plan; Codex beoordeelt het; de eigenaar keurt het plan en het
   voorstel op het canvas goed.
2. `SCHEMA`: tabel `error_log`.
3. `ErrorLog` met `record`, `list`, `clear`, de grens van 200, inkorten,
   IBAN's vervangen; `Store` maakt `self.errors` aan.
4. `make_handler`: `_fail`, `do_GET` en `do_POST` met gescheiden uitvoeren
   en versturen, `Content-Length` binnen de `try`, `ConnectionError`
   doorlaten, de routes `/api/errors`.
5. Frontend: `api()`, `toast()`, subtabblad *Foutenlog* (laden, lege
   toestand, inklappen, *Vernieuwen*, *Wissen* met bevestiging), het log bij
   een mislukte start; CSS.
6. Tests in `tests/test_foutenlog.py` (nieuw). De server draait in een
   thread op een vrije poort met een wegwerpdatabase, zoals in
   `tests/test_laadtijd.py`; elke `join()` en `wait()` heeft een
   bovengrens. Een fout wordt opgewekt door een methode van `Store` te
   vervangen (bijvoorbeeld `set_exclude` of `data`) door een functie die
   `RuntimeError("voorbeeldfout")` gooit; `stderr` wordt opgevangen met
   `contextlib.redirect_stderr`.
   - POST met een fout → 500, `code` van zes tekens, `error` bevat de code
     en niet "voorbeeldfout"; `GET /api/errors` heeft één regel met die
     code, `POST`, `/api/exclude`, `RuntimeError`, "voorbeeldfout" en een
     traceback; dezelfde code staat op `stderr`.
   - GET `/api/data` met een fout → 500 met code in plaats van een
     afgebroken verbinding; een fout bij een statisch bestand idem.
   - Privacy: een verzoek met een herkenbare tekst in de body, een
     wachtwoord via Basic-inlog, een `Cookie`, een `X-Filename` en een
     querystring (`/api/data?iban=…`); geen van die waarden staat in de
     tabel of op `stderr`, de route is zonder querystring.
   - Een IBAN in de melding komt als `[IBAN]` in tabel en `stderr`.
   - Verwachte fouten (ongeldige JSON, een `ValueError` uit `Store`, een
     onbekende route, een ongeldige `Content-Length`, een geweigerde host)
     komen niet in het log; de ongeldige `Content-Length` geeft 400.
   - De grens: 205 keer `record` → 200 regels, de oudste vijf weg.
   - *Wissen*: daarna een lege lijst; zonder `X-FinApp` → 403 en niets
     gewist; een onbekende actie → 400.
   - Vastlopen: terwijl een testthread `Store.lock` vasthoudt, komt het
     500-antwoord binnen de bovengrens en staat de fout in de tabel.
     Terwijl een andere verbinding `BEGIN EXCLUSIVE` heeft, komt het
     500-antwoord binnen een paar seconden, staat "niet in het foutenlog
     bewaard" op `stderr` en werkt de server daarna gewoon verder.
   - De database is de oorzaak: `record` met een verbinding die faalt
     (alleen-lezen of een vervangen `connect`) gooit niets en geeft een
     code terug.
   - De cache: `record` verandert `DataCache._gen` niet.
7. `tests/test_migrations.py`: een nieuwe database heeft `error_log`; een
   bestaande database van de huidige versie zonder de tabel krijgt hem bij
   de start, zonder back-up en met dezelfde `user_version` (zoals
   `test_current_database_without_own_rules_gets_the_table`); een oude
   database na het omzetten ook. `test_new_and_migrated_database_have_the_same_structure`
   dekt de rest.
8. JavaScript-tests in een bestaand bestand uit de JavaScript-job,
   `tests/test_transacties_selectie.py` (dat gebruikt al `__fire` en
   `__fetches`): het subtabblad vraagt `/api/errors` op; een lijst wordt
   getoond met nieuwste eerst, HTML in melding en traceback is ontsnapt en
   de traceback staat in een ingeklapt `<details>`; de lege toestand;
   *Wissen* stuurt `{"action": "clear"}`. Geen nieuw testbestand, want dat
   moet ook in `controle.yml`.
9. Handmatig: de app met een wegwerpdatabase, een fout opwekken met een
   tijdelijke wijziging die niet wordt gecommit, en het scherm in licht en
   donker nalopen; ook de start met een falende `/api/data`.
10. Canvas: voorstel volgens de sectie *Scherm*; na de merge *Ontwikkelversie
    (main)* bijwerken (dat doet de orchestrator; deze agent raakt het canvas
    niet aan).

## Risico's

- **Gegevens in een melding.** Python zet soms waarden in de tekst van een
  uitzondering. Beperkt door: verwachte invoerfouten komen niet in het log,
  geen lokale variabelen, inkorten, IBAN's vervangen, alleen in de eigen
  database. `docker logs` staat buiten de gegevensmap op de NAS en blijft
  daar tot de container wordt verwijderd; daarom gelden dezelfde
  beperkingen ook voor `stderr`.
- **Vastlopen of een tweede fout.** Afgevangen door: nooit `Store.lock`,
  een eigen verbinding met een korte wachttijd, `stderr` eerst, elk deel in
  een eigen `try`, nooit loggen over het loggen. Getest met een vastgehouden
  slot en een vergrendelde database.
- **Een stroom van dezelfde fout** (bijvoorbeeld bij elke keer openen).
  De tabel blijft op 200 regels; `stderr` krijgt per verzoek één blok.
- **Eén keer extra rekenen** na een vastgelegde fout, omdat het
  databasebestand verandert (zie Ontwerp 6). Bewust geaccepteerd.
- **Een `ValueError` door een fout in de code** blijft een 400 zonder log
  (zie Ontwerp 1).
- **Schemawijziging.** Alleen een nieuwe tabel met `CREATE TABLE IF NOT
  EXISTS`; een oudere FinApp negeert de tabel. Terug naar een oudere versie
  kan dus gewoon.
- **Python 3.9.** Alleen standaardbibliotheek (`secrets`, `traceback`,
  `datetime`, `contextlib`); geen nieuwere syntaxis.

## Scherm

Alle gegevens hieronder zijn verzonnen.

### Subtabblad

Instellingen krijgt een zevende subtabblad, achteraan:
*Rekeningen · Vakanties · Woongebied · Categorieën · Regels · Opslag ·
Foutenlog*.

### Paneel *Foutenlog* met fouten

- Kop: **Foutenlog**
- Uitleg (grijs, klein): "Onverwachte fouten op de server, nieuwste eerst.
  FinApp bewaart de laatste 200. Wat je invult of importeert en je
  wachtwoord staan hier nooit in. In Docker staan dezelfde fouten ook in
  `docker logs`."
- Rechts boven het paneel, of onder de uitleg: knoppen **Vernieuwen** en
  **Wissen**. *Wissen* vraagt eerst: "Alle 3 fouten uit het foutenlog
  wissen?" (met het echte aantal). Daarna de toast "Foutenlog gewist".
- Onder de knoppen, grijs: "3 fouten vastgelegd".
- Tabel met vier kolommen:

| Tijdstip | Foutcode | Verzoek | Fout |
|---|---|---|---|
| 24 dec 2026 14:05:09 | `K7Q2MX` | `POST /api/exclude` | **RuntimeError**: voorbeeldfout bij opslaan ▸ *Details* |
| 23 dec 2026 09:41:52 | `P3WN8A` | `GET /api/data` | **OperationalError**: database is locked ▸ *Details* |
| 20 dec 2026 21:17:03 | `HC4T2R` | `POST /api/import` | **IndexError**: list index out of range ▸ *Details* |

  - *Tijdstip*: in de tijd van de browser, als `fmtDate` plus uur, minuut
    en seconde.
  - *Foutcode* en *Verzoek*: in de monospace-letter (`.mono`).
  - *Fout*: het type vet, dan de melding; lange meldingen lopen door op de
    volgende regel.
  - *Details* is ingeklapt (`<details>`); uitgeklapt staat eronder, in
    monospace en horizontaal scrollbaar:

    ```
    Versie 1.2.0 · 3f2a9c1b7d4e
    Traceback (most recent call last):
      File "/app/app.py", line 1650, in _post
        return (200, store.set_exclude(body["uid"], bool(body.get("exclude"))))
      File "/app/app.py", line 1272, in set_exclude
        raise RuntimeError("voorbeeldfout bij opslaan")
    RuntimeError: voorbeeldfout bij opslaan
    ```

- Op een smal scherm (telefoon) lopen *Verzoek* en *Fout* onder elkaar door
  binnen de rij; de traceback scrollt horizontaal.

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

### Melding in de browser

- Bij een onverwachte fout tijdens een actie, als toast (10 seconden):
  "Er ging iets mis op de server (foutcode K7Q2MX). De details staan onder
  Instellingen → Foutenlog."
- Bij het openen van de app, als `/api/data` een fout geeft: het bestaande
  paneel "**Kan de gegevens niet laden**" met dezelfde zin, en daaronder
  meteen het paneel *Foutenlog* zoals hierboven (met *Vernieuwen* en
  *Wissen*), omdat Instellingen dan niet te openen is.
- Bij een import: de bestaande foutregel per bestand ("<bestandsnaam>:
  <melding>") met dezelfde zin als melding.

## Acceptatiecriteria

- Een onverwachte fout bij GET of POST geeft een 500 met
  `{"error": …, "code": …}`; de browser toont nooit de tekst van de
  uitzondering.
- Dezelfde fout staat met dezelfde code op `stderr` en in `error_log`, met
  tijdstip, methode, route zonder querystring, type, melding en traceback.
- Inhoud van verzoeken, wachtwoorden, `Authorization`, `Cookie`,
  `X-Filename` en querystrings staan nergens in het log of op `stderr`
  (test).
- Verwachte fouten (400, 401, 403, 404, 413) komen niet in het log.
- Er blijven hooguit 200 fouten bewaard; *Wissen* maakt het log leeg.
- Vastleggen loopt nooit vast en geeft nooit een tweede fout, ook niet als
  `Store.lock` vastgehouden wordt of de database vergrendeld of onbruikbaar
  is (tests met een bovengrens).
- Vastleggen verandert de generatie van `DataCache` niet.
- Een nieuwe en een bestaande database hebben de tabel na de start, zonder
  omzetting, back-up of nieuwe `user_version` (test).
- Instellingen → *Foutenlog* toont de fouten zoals op het canvas
  goedgekeurd, in licht en donker, met lege toestand; bij een mislukte
  start staat het log onder de foutmelding.
- Alle tests slagen, ook de nieuwe; `node --check app/static/app.js`
  slaagt; `python3 tools/privacy_check.py` slaagt.

## Open keuzes

1. **Plek**: een eigen subtabblad *Foutenlog* (aanbevolen) of een blok bij
   *Opslag*. Eigen tabblad, omdat het log lang kan worden (tot 200 regels
   met tracebacks), het pas laadt als je het opent, en *Opslag* door #17
   al knoppen voor de back-up krijgt.
2. **IBAN's vervangen** door `[IBAN]` in melding en traceback, ook op
   `stderr` (aanbevolen: goedkoop vangnet, zeker voor `docker logs`).
3. **Versie bij elke fout** vastleggen en tonen onder *Details*
   (aanbevolen: na bijwerken zie je of een fout van vóór of na de update
   is). Het is een extra kolom, geen gevoelig gegeven.
4. **Tijdstip in UTC** bewaren en in de tijd van de browser tonen
   (aanbevolen: klopt ook als de container op UTC staat).
5. **Toast met foutcode 10 seconden** in plaats van 2,6 (aanbevolen: anders
   is de code niet te lezen).
6. **Een ongeldige `Content-Length` wordt 400** in plaats van een
   afgebroken verbinding (aanbevolen: klein, en anders kwam die invoerfout
   als onverwachte fout in het log).
