# Plan: invoerfouten en foutenlog (#65)

Datum: 2026-12-24. Twee keer beoordeeld door Codex (zie *Review*) en
goedgekeurd door de eigenaar op 2026-12-24 (zie *Besloten*). De sectie
*Scherm* is de beschrijving voor het voorstel op het canvas *FinApp –
Schermen*.

## Doel

Gaat er op de server iets onverwachts mis, dan is dat nu achteraf niet na te
gaan, en krijgt de browser de tekst van de uitzondering te zien. Voortaan
krijgt de browser een algemene melding met een foutcode, komt de fout zonder
gegevens uit het verzoek op `stderr` (dus in `docker logs`), en bewaart de
app de laatste 200 fouten in de database, te zien onder Instellingen.

Daarvoor moet eerst de grens tussen invoerfout (400) en onverwachte fout
(500) kloppen. Dat is deel 1; het foutenlog is deel 2.

## Wat er nu gebeurt

- `_post` (`make_handler`, `app/app.py`): `ImportFout`, `ValueError` en
  `KeyError` → 400 met de tekst; al het andere → 500 `"Interne fout: <tekst>"`,
  zonder iets op `stderr`. Ook een `ValueError` of `KeyError` door een fout in
  de code wordt een 400, en een JSON-array als body (`[1, 2]` naar
  `/api/exclude`) een 500 (`TypeError`).
- Conversies die nu een 500 geven bij vreemde invoer: `int(body["id"])` met
  een lijst of een getal buiten het bereik van SQLite; `fromisoformat` met
  iets anders dan tekst; `float()` in `mortgage_action` met `inf` of `nan`
  (`OverflowError`, `ValueError` bij `round`); `re.compile` van het
  hypotheekpatroon (`re.error`); `save_settings` met een lijst die geen tekst
  bevat (`AttributeError`); `_cents` met een heel lange cijferreeks (`int()`
  weigert die vanaf Python 3.11 met een `ValueError` die nu als 400 doorgaat,
  maar met een interne tekst).
- `_own_rules()` vangt `ValueError` af; dat moet alleen de validatie zijn.
- Lengte: alleen `/api/rules` controleert `Content-Length` streng (één kop,
  `[0-9]{1,8}`, 64 kB → 413). De andere routes doen `int(... or 0)`: zonder
  lengte een lege body (`{}`), `-1` leest tot de browser de verbinding
  sluit, `abc` geeft een `ValueError` buiten elke `try`. Boven 50 MB → 413.
  Of er echt zoveel bytes binnenkwamen, wordt niet nagegaan.
- `do_GET` heeft geen `try`: een fout in `/api/data` of bij een statisch
  bestand gaat naar `socketserver.handle_error` (volledige traceback op
  `stderr`) en de browser krijgt een afgebroken verbinding. Bij het openen
  vervangt de frontend dan heel `main` en werken de tabbladen niet meer.
- `_guard()` en `_send()` versturen zelf; een fout in `_send()` (JSON, gzip,
  schrijven) valt buiten elke `try`.
- `DataCache.warm()` schrijft bij een fout de tekst van de uitzondering op
  `stderr`.
- De frontend toont fouten in een toast van 2,6 seconden; in `importFiles()`
  staat de afsluitende `reload()` buiten elke `try`.

## Besluiten van de eigenaar

- Fouten naar `stderr` en naar een **nieuwe tabel** in de database. **Dit is
  een schemawijziging** (deel 2): één `CREATE TABLE IF NOT EXISTS` in
  `SCHEMA`, zonder omzetting in `MIGRATIONS`. Bestaande databases krijgen de
  tabel bij de start vanzelf, zonder handwerk, back-up of nieuwe
  `user_version`.
- Hooguit 200 fouten bewaren, een knop *Wissen*, zichtbaar onder
  Instellingen.
- Nooit inhoud van verzoeken, wachtwoorden of kopteksten.
- Een algemene melding in de browser.

Eens na de review (Codex en orchestrator): eigen subtabblad *Foutenlog*;
versie bij elke fout; tijdstip in UTC, getoond in de tijd van de browser;
een toast van 10 seconden alleen bij een foutcode; strenge `Content-Length`
voor alle POST-routes.

## Deel 1: invoerafhandeling (PR 1)

Branch `fix/invoerfout`, met `git switch -c` vanaf `main` (lost #65 maar
gedeeltelijk op); in de pull request `Zie #65`. Geen schemawijziging.

### Splitsing in 1A en 1B (besloten op 2026-12-24)

De eigenaar vond PR #122 te groot. Na een volledige review door Codex is
deel 1 in twee PR's gesplitst:

- **1A, PR #122** (`fix/invoerfout`): `InvoerFout`, `_field`, de algemene
  conversies, `_read_body`, `_post`, `_safe_trace` en `_report_unexpected`,
  de lengtecontrole en de parserwijzigingen. Voor de hypotheek alleen wat
  nodig is om een gewone conversiefout geen 500 te laten worden: geen getal,
  niet eindig, of een looptijd die bij `* 12` overloopt (`isfinite`, zonder
  grens van 10.000 jaar). De bestaande controle van main ("Controleer
  bedrag, rente en looptijd") blijft. Na de review komen er bij:
  - een losse surrogaat (zoals `\ud800`) in tekst of een sleutel van een
    JSON-verzoek is een 400; opgeslagen liet die `/api/data` blijvend
    mislukken;
  - `_number` zet alleen om; alleen de rente mag één `%` aan het eind
    hebben (`1%5`, `3%%` en een looptijd met `%` zijn een 400);
  - `split` via `_field(..., bool)`;
  - `/api/delete_import` met een eigen `if`; een route zonder afhandeling
    geeft 404;
  - rond `Content-Length` alleen spatie en tab.
- **1B** (`fix/hypotheekgrenzen`, na de merge van 1A): de grenzen
  hieronder onder *Grenzen voor de hypotheek* (looptijd 12–600 maanden,
  rente 0–20 % gecontroleerd vóór het afronden op 4 decimalen, hoofdsom
  groter dan 0, correctie 0 of meer, datums 1900–2200 via `_mortgage_date`),
  de uitzondering voor ongewijzigde historische velden, *Dit leningdeel
  bestaat niet meer* via één helper, en de drempel voor een heel kleine
  rente in `mortgage.py`.

Drie oudere fouten die Codex vond (een vakantiedatum met tijdzone geeft een
500, Vermogen accepteert bij toevoegen een ongeldige datum, een Amex-regel
zonder bedrag wordt € 0) staan in #124 en vallen buiten 1A en 1B.

### Ontwerp

**`InvoerFout(ValueError)`** voor invoer die de gebruiker of de browser moet
aanpassen. Alle `raise ValueError("<melding>")` in `Store`,
`validate_own_rule` en `_cents` worden `InvoerFout`. `except ValueError` in
`_own_rules()` wordt `except InvoerFout`. `_post` vangt alleen nog
`InvoerFout` en `ImportFout` af als 400; een andere `ValueError` of
`KeyError` is onverwacht.

**`_field(body, naam, soort, verplicht=True)`**: alleen of het veld er is en
het eenvoudige type heeft; anders `InvoerFout("Ongeldig verzoek: veld <naam>
ontbreekt of is ongeldig")`. Soorten: `str`, `bool`, `list` van tekst, en
`int`, dat een geheel getal of een tekst met alleen cijfers aanneemt (zoals
`int()` nu), geen `bool` of `float`, binnen het bereik van SQLite (−2⁶³ tot
2⁶³−1). Geen raamwerk: de domeincontroles (bestaat de categorie, ligt de
datum na de start) blijven waar ze nu staan. De body zelf moet een object
zijn: "Ongeldig verzoek: verwacht een JSON-object".

**Conversies bij de conversie zelf afvangen:**

- `_cents`: een cijferreeks langer dan 15 cijfers → "Bedrag … is te groot",
  vóór `int()`.
- `mortgage_action`: rente en looptijd via een kleine `_number()` die
  `ValueError` en `OverflowError` vangt en `inf`/`nan` weigert;
  `re.compile` → `re.error` wordt `InvoerFout("Ongeldig patroon")`. Dit punt
  vervalt zodra PR #120 (#104, het hypotheekpatroon letterlijk) gemerged is;
  dan is er geen `re.compile` meer. (#120 is gemerged en in deze branch
  opgenomen; de lengtegrens van #104 geeft nu een `InvoerFout`.)
- **Grenzen voor de hypotheek** (deel 1B), vóór het opslaan, elk een `InvoerFout`.
  Zonder grens laat `_number()` extreem grote eindige waarden door: dan kan
  `years * 12` overlopen, en een enorme looptijd laat `mortgage.schedule()`
  bij het laden van `/api/data` in de praktijk vastlopen.
  - **Looptijd**: 1 tot en met 50 jaar, in hele maanden (`term_months` 12 tot
    en met 600, `years * 12` afgerond moet binnen 0,01 van een geheel getal
    liggen). Afwijking van "hele jaren": het formulier vult bij bewerken
    `term_months / 12` in, en een bestaand leningdeel met bijvoorbeeld 354
    maanden (29,5 jaar) moet bewerkbaar blijven.
  - **Rente**: 0 tot en met 20 %, bij leningdelen en bij `add_rate`. Nu
    weigert de app bij leningdelen 20 % zelf (`< 20`) en controleert
    `add_rate` niets; 20 % mag voortaan.
  - **Hoofdsom**: groter dan 0 en binnen de grens van `_cents`.
    **Correctie**: 0 of meer, binnen de grens van `_cents`. Afwijking van
    "groter dan 0": een correctie van 0 betekent "helemaal afgelost", wat
    na een extra aflossing kan; een negatieve restschuld blijft geweigerd.
  - **Datums** (`start`, de datum van een renteherziening en van een
    correctie): van 1900-01-01 tot en met 2200-12-31.
  - **Rente afgerond** op 4 decimalen bij het opslaan (leningdelen en
    `add_rate`): bij een heel kleine rente (`1e-14`) is `1 + i == 1` en gaf
    `mortgage.schedule()` een `ZeroDivisionError` bij het laden. Een
    looptijd van 0 is een fout; alleen leeg of weggelaten wordt 30 jaar.
  - **Besluit na de review (2026-12-24): bestaande leningdelen.** Bij
    `update_part` worden velden die gelijk zijn aan de opgeslagen waarde niet
    opnieuw tegen deze grenzen gecontroleerd; een gewijzigd veld moet er wel
    binnen vallen. Zo blijft een ouder deel (bijvoorbeeld 6 maanden of 51
    jaar) bewerkbaar als alleen de naam verandert. De looptijd wordt in
    maanden vergeleken, omdat het formulier jaren stuurt: komt die terug op
    `term_months`, dan telt hij als ongewijzigd.
- `int(body["id"])` overal → `_field(body, "id", int)`.
- `fromisoformat` (vakanties, hypotheek, vermogen): eerst `_field(..., str)`.
- `save_settings`: `own_ibans` en `own_names` als lijst van tekst.

**Wat geldig is per route** (alles wat hier niet staat, blijft zoals nu):

| Route | Velden |
|---|---|
| `/api/categorize` | `uid` tekst; `category` tekst of leeg (optioneel); `scope` tekst (optioneel) |
| `/api/recurring` | `key` tekst; `state` tekst of leeg (optioneel) |
| `/api/settings` | `own_ibans`, `own_names`: lijst van tekst (optioneel) |
| `/api/account` | `source` tekst; `account` tekst of leeg; `closed` (waar/onwaar) |
| `/api/exclude` | `uid` tekst; `exclude` (waar/onwaar) |
| `/api/vacations` | `delete`: `id` getal; anders `name` (optioneel), `start`, `end` tekst |
| `/api/home` | `action` tekst; `name` tekst; `learn` (waar/onwaar) |
| `/api/labels` | `action`; `name` tekst; `id` getal bij `rename` en `delete` |
| `/api/tx_labels` | `label_id` getal; `uids` lijst van tekst; `action` |
| `/api/assets` | `action`; `id` getal; `name`, `side`, `date` tekst; `value` bedrag |
| `/api/mortgage` | `action`; `id` getal; `principal`, `balance` bedrag; `rate`, `years` getal of tekst; `start`, `date`, `kind`, `match` tekst |
| `/api/rules` | eigen controle, ongewijzigd |
| `/api/delete_import` | `id` getal |
| `/api/import` | de body is het bestand |

**Import**: in `parsers.py` nalopen dat verwachte fouten in een bestand
(datum, bedrag, structuur, codering) een `ImportFout` zijn. Een fout in de
parser zelf wordt een 500.

**Lengte**: één gedeelde `_read_body(route)` vóór elk `rfile.read()`, binnen
de foutafhandeling van `_post` (een verbroken verbinding tijdens het lezen
geeft geen antwoord en is geen onverwachte fout):

- een verzoek met `Transfer-Encoding` → 400; bij elke weigering waarbij de
  body ongelezen blijft, sluit de server de verbinding (`close_connection`);

- precies één kop `Content-Length`, `[0-9]{1,12}`; ontbreekt hij, staat hij
  er twee keer of is hij iets anders → 400 "Ongeldige lengte van het
  verzoek";
- boven de grens → 413: `/api/rules` 64 kB, `/api/import` 50 MB ("Bestand
  te groot"), de andere routes 50 MB. Voor `/api/rules` verandert er iets:
  een lengte van 9 tot 12 cijfers was 400 en wordt 413;
- `len(raw) != length` (de browser stuurde te weinig) → 400 "Het verzoek is
  niet volledig ontvangen";
- `Content-Length: 0` is een lege body: een JSON-route leest die als `{}`
  (zoals nu), een import als een leeg bestand (`ImportFout`).

**Een onverwachte fout bij POST** geeft in deze PR al de algemene melding:
500 `{"error": "Er ging iets mis op de server. Probeer het opnieuw; blijft
het misgaan, kijk dan in de uitvoer van FinApp (in Docker: docker logs)."}`.
Op `stderr` komen de methode, de route, het type en de plekken in de code
(`_safe_trace`, die al in deze PR komt; zie deel 2, *Wat er wordt
vastgelegd*), zonder vrije tekst.

### Taken en tests (deel 1)

1. `InvoerFout`, `_field`, `_number`, de conversies, `_own_rules`, `_post`,
   `_safe_trace`.
2. `_read_body` voor alle POST-routes.
3. `parsers.py` nalopen.
4. Tests (bestaande bestanden uitbreiden, plus `tests/test_invoer.py`):
   - per route uit de tabel: een ontbrekend veld, een verkeerd type, een
     array als body → 400 met de Nederlandse melding;
   - per route een geldig verzoek, ook met lege en weggelaten optionele
     velden → 200 en hetzelfde effect als nu (regressie);
   - de conversies hierboven: elk een 400;
   - de grenzen voor de hypotheek: looptijd 0, 51 jaar en `1e300`, rente
     −1, 20,01 en `1e300` (leningdeel en `add_rate`), hoofdsom 0 en
     negatief, een negatieve correctie, en datums 1899-12-31 en 2201-01-01
     → 400, en de tabellen `mortgage_parts`, `mortgage_rates` en
     `mortgage_corrections` zijn byte voor byte gelijk aan ervoor; de
     randwaarden (1 en 50 jaar, 354 maanden, 0 en 20 %, correctie 0,
     1900-01-01 en 2200-12-31) → 200;
   - een `ValueError` en `KeyError` uit een vervangen `Store`-methode → 500
     met de algemene melding, zonder de tekst; op `stderr` het type en geen
     tekst;
   - lengte, met de gevallen uit `tests/test_own_rules.py`
     (`test_size_limit`, `test_missing_or_double_length`) voor een
     JSON-route en `/api/import`: `-1`, `abc`, `1e3`, `+5`, leeg, `"9" *
     5000`, ontbrekend, dubbel → 400; precies de grens → geen 413, één
     byte meer → 413; te weinig bytes → 400; `0` → lege body;
   - een verwachte `ImportFout` → 400; een fout in de parser → 500;
   - na de hercontrole: `update_part`, `delete_part`, `add_rate` en
     `add_corr` voor een leningdeel dat niet (meer) bestaat → 400 *Dit
     leningdeel bestaat niet meer; ververs de pagina*, tabellen ongewijzigd;
     het patroon `a{999…}` (5000 negens) → *Ongeldig patroon* (vervallen
     na de merge van #120: het patroon is nu letterlijk, een te lang
     patroon is een 400 *hooguit 500 tekens*); XML met
     `encoding="shift_jis"` → 400 bij import en `[]` uit `camt_balances`;
     een opgeslagen rente `1e-14` (ook bij een lineair deel dat annuïtair
     wordt) → hetzelfde schema als bij rente 0.

## Deel 2: foutenlog (PR 2)

Branch `feat/foutenlog` (vanuit het issue), `Closes #65`, na deel 1.

### Het antwoord in fasen

`do_GET` en `do_POST`:

1. **Controleren**: `_guard()` geeft `None` of `(status, body, kopteksten)`
   terug in plaats van zelf te versturen; volgorde en `WWW-Authenticate`
   blijven gelijk (thuisnetwerk-IP, host, inlog, bij POST `X-FinApp`).
2. **Uitvoeren**: de route, voor POST met `_read_body`.
3. **Voorbereiden** (`_prepare`): JSON, UTF-8, gzip, kopteksten. Stap 2 en
   3 staan in één `try`; een `except Exception` roept `_fail(e)` aan. Een
   `ConnectionError` uit `rfile.read()` stopt zonder antwoord en zonder log.
4. **Versturen** (`_write`), buiten de `try`. Eenmaal begonnen, komt er nooit
   een tweede antwoord. `ConnectionError` wordt genegeerd; een andere fout
   wordt vastgelegd, zonder antwoord.

De `except Exception` in `_post()` verdwijnt. `do_POST` maakt het bewaarde
antwoord van `/api/data` ongeldig na stap 2, zoals nu.

**Noodantwoord** (`_fail`): eerst de foutcode (zes tekens uit
`ABCDEFGHJKMNPQRSTUVWXYZ23456789`, met `secrets.choice`), dan een vaste,
los opgebouwde JSON-body in UTF-8, zonder gzip:
`{"error": "Er ging iets mis op de server (foutcode K7Q2MX). Kijk voor meer
informatie onder Instellingen → Foutenlog.", "code": "K7Q2MX"}`. De code
bestaat alleen uit die tekens, dus er hoeft niets te worden ontsnapt. Pas
daarna `record` (in een eigen `try`): mislukt het loggen, dan gaat het
noodantwoord toch weg.

### Wat er wordt vastgelegd

```sql
CREATE TABLE IF NOT EXISTS error_log (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL,
    code TEXT NOT NULL, method TEXT NOT NULL, route TEXT NOT NULL, error_type TEXT NOT NULL,
    message TEXT NOT NULL DEFAULT '', traceback TEXT NOT NULL, version TEXT NOT NULL DEFAULT '');
```

- `at`: `datetime.now(timezone.utc)`, als `2026-12-24T13:05:09Z`.
- `method`: `GET`, `POST`, of leeg voor werk op de achtergrond.
- `route`: een vaste naam, nooit het pad zoals het binnenkwam: de bekende
  API-routes bij naam (`/api/exclude`), `/` voor de pagina, `/static/…`
  voor statische bestanden, `(onbekend pad)` voor de rest,
  `achtergrond: opwarmen` voor `DataCache.warm()`.
- `error_type`: `type(e).__name__`.
- `traceback` (`_safe_trace`): per plek alleen bestandsnaam, regel en functie
  (`File "app.py", line 1650, in _post`), met `traceback.extract_tb`: geen
  pad, geen broncode, geen lokale variabelen; hooguit 100 plekken. Een
  keten (`__cause__`, `__context__`) alleen als type en plekken, hooguit vijf
  niveaus, zonder cycli (bijgehouden met `id()`).
- `version`: versie en de eerste 12 tekens van de codehash.
- `message`: nergens vrije tekst van een uitzondering.
  Alleen een vaste melding voor bekende fouten: een `sqlite3.Error` waarvan de
  tekst precies één van deze is: "database is locked" → "De database was
  bezet", "database or disk is full" → "De schijf of de database is vol",
  "attempt to write a readonly database" → "De database is alleen-lezen",
  "disk I/O error" → "Lezen of schrijven op de schijf mislukte",
  "database disk image is malformed" → "De database is beschadigd",
  "unable to open database file" → "De database kon niet worden geopend";
  een `OSError` met alleen de naam van het `errno` (bijvoorbeeld
  `ENOSPC`), zonder pad. Anders leeg. Reden: FinApp draait ook zonder
  wachtwoord, dus het log is niet altijd afgeschermd, en bij vrije tekst
  vangt het vervangen van IBAN's maar een deel af.

Nooit vastgelegd: de body, kopteksten (`Authorization`, `Cookie`,
`X-Filename`, `Host`), de querystring, het IP-adres.

`stderr` krijgt per fout één blok, zonder vrije tekst:

```
FinApp: onverwachte fout K7Q2MX bij POST /api/exclude (2026-12-24T13:05:09Z, versie 1.2.0 · 3f2a9c1b7d4e)
RuntimeError
  File "app.py", line 1650, in _post
  File "app.py", line 1272, in set_exclude
```

### `ErrorLog` en de vergrendelingen

Klasse `ErrorLog` (`store.errors`) met `record(method, route, exc)`,
`list()`, `clear()` en `wait_idle(timeout)`.

- **Nooit `Store.lock`.** Bij het afvangen heeft de eigen thread dat slot al
  losgelaten (alle schrijfacties gebruiken `with`); een andere thread mag het
  hebben, het log wacht er niet op.
- **Een eigen klein slot `ErrorLog._db_lock`**, alleen voor het log. `record`,
  `list` en `clear` nemen het met `acquire(timeout=2)`; lukt dat niet, dan
  alleen `stderr` (bij `list`/`clear` een 500 met code).
- **SQLite**: per aanroep een eigen verbinding, `timeout=1.0`,
  `isolation_level=None`; in `finally` een `ROLLBACK` alleen als
  `c.in_transaction`, daarna altijd sluiten. Zo wacht elke vergrendeling
  begrensd: hooguit 2 seconden op `_db_lock`, hooguit ongeveer 1 seconde op
  SQLite.
- **Volgorde in `record`**: velden opbouwen, `stderr`, dan de tabel; elk in
  een eigen `try`. Mislukt de tabel, dan op `stderr`: "FinApp: fout K7Q2MX
  niet in het foutenlog bewaard (OperationalError)". Nooit een tweede poging,
  nooit een logregel over het loggen. `record` gooit nooit.
- **De grens van 200**, in één transactie (`BEGIN IMMEDIATE`): `INSERT`, dan
  `DELETE FROM error_log WHERE id < (SELECT id FROM error_log ORDER BY id
  DESC LIMIT 1 OFFSET 199)`. Met minder dan 200 regels is de subquery `NULL`
  en wordt niets verwijderd.
- **Fouten in `GET`/`POST /api/errors` zelf** gaan alleen naar `stderr`, niet
  naar de tabel; de browser krijgt het noodantwoord.

**Koppelvlak met het terugzetten (#17).** Deze PR legt
`Store.restoring = threading.Event()` aan, standaard uit.

- `record`, `list` en `clear` lezen de vlag **binnen** `_db_lock`. Staat hij
  aan: `record` schrijft alleen naar `stderr` ("… niet in het foutenlog
  bewaard (er wordt een back-up teruggezet)"); `list` en `clear` geven 503
  "Er wordt een back-up teruggezet; probeer het zo opnieuw".
- #17 doet `store.restoring.set()`, daarna `store.errors.wait_idle(timeout)`
  (neemt `_db_lock` even en laat het los, zodat een lopende logactie eerst
  klaar is), en pas dan de automatische kopie; in `finally`
  `store.restoring.clear()`. Wat #17 doet als `wait_idle` niet op tijd lukt,
  staat in het plan van #17.
- Zonder #17 zet niemand de vlag. Wie als tweede merget, neemt de vlag van
  de ander over (`git merge origin/main`); naam en gedrag zijn gelijk.

### Routes en het bewaarde antwoord

- `GET /api/errors` → `{"errors": [...], "max": 200}`, nieuwste eerst.
- `POST /api/errors` met `{"action": "clear"}` → `{"ok": true}`; een andere
  actie → 400.
- Host, inlog en `X-FinApp` worden gecontroleerd vóór een 503.
- `DataCache`: `record()` roept geen `invalidate()` aan en verhoogt `_gen`
  niet; de sleutel is opgebouwd zoals nu, en een gewijzigd databasebestand
  mag tot een herberekening leiden. Dat komt in de docstring.
- `DataCache.warm()` gebruikt `record("", "achtergrond: opwarmen", e)`.

### Frontend

- `api()` zet `err.code` als de server een code meestuurt. Eén
  `toastError(err)`: 10 seconden met een code, anders 2,6 zoals nu; alle
  `catch (err) { toast(err.message); }` gaan daarlangs.
- `errorLogHtml(state)`: losse, synchrone functie die alleen HTML maakt,
  zonder `S.data`; elk veld door `esc()`. `loadErrorLog()` met een
  volgnummer zoals `reload()`: een ouder antwoord (na *Vernieuwen* of
  *Wissen*, of na het wisselen van subtabblad) wordt niet getoond. De knoppen
  (`data-errlog`) werken zonder `S.data`. *Wissen* na `confirm()`; mislukt
  het, dan de foutmelding en geen "Foutenlog gewist".
- **Mislukte start**: `main` blijft staan. `#boot-error` (in `index.html`,
  verborgen) toont de melding, *Opnieuw proberen* en het paneel
  *Foutenlog*. Navigatie en periodekeuze zijn uitgeschakeld tot de eerste
  gegevens er zijn. *Opnieuw proberen* is uitgeschakeld tijdens een poging;
  een nieuwe fout geeft een nieuwe melding met een nieuwe code. `reload()`
  geeft terug of de gegevens zijn toegepast; `#boot-error` verdwijnt pas
  daarna.
- **Import**: de uitkomst per bestand wordt bewaard; de afsluitende
  `reload()` staat in een `try`, en mislukt die, dan blijven de uitkomsten
  staan met een regel eronder.

### Back-up (#17)

Het log gaat mee in een back-up en komt bij het terugzetten mee terug. Dat
is goed: er staat geen invoer in. Een database van vóór #65 die wordt
teruggezet, krijgt de tabel bij de volgende `SCHEMA` (de start of het
opnieuw openen door #17).

### Taken en tests (deel 2)

1. `SCHEMA`, `ErrorLog`, `Store.errors`, `Store.restoring`.
2. `make_handler`: fasen, `_guard`, `_prepare`, `_write`, `_fail`, routes.
3. `DataCache.warm()` en docstring.
4. Frontend, `index.html`, CSS.
5. `tests/jsdriver.py` uitbreiden, achterwaarts verenigbaar: de gevallen na
   elkaar, met `await` als een uitdrukking een belofte geeft; `__fire` geeft
   een belofte die wacht op de klikhandlers; `__replies` om per aanvraag een
   antwoord van `fetch` in te stellen (zonder blijft `fetch` nooit
   antwoorden, zoals nu).
6. `tests/test_foutenlog.py` (nieuw, Python-job). Server in een thread op
   een vrije poort, wegwerpdatabase; elke `join()`, `wait()` en verbinding
   met een bovengrens; sloten, transacties, vlaggen en vervangen methoden
   vrijgeven in `finally`/`addCleanup`. Een fout komt van een vervangen
   `Store`-methode die meteen gooit, vóór het echte slot.
   - Fout bij POST, bij `GET /api/data` en bij een statisch bestand → 500 met
     code; dezelfde code in tabel en op `stderr`.
   - Noodantwoord: een antwoord dat niet naar JSON kan, een mislukte gzip,
     een `record` die gooit, een fout tijdens het schrijven (geen tweede
     antwoord); een verbroken verbinding bij lezen, bij versturen en tijdens
     een 401 en 403 → niets in het log.
   - Privacy: een herkenbare waarde in de body, in een wachtwoord, `Cookie`,
     `X-Filename`, querystring, pad, en in de tekst van de uitzondering en
     van een onderliggende uitzondering: staat nergens in tabel,
     `stderr` of antwoord.
   - Route: een bekende route, `/static/…`, een onbekend pad.
   - Grens: na 199, 200, 201 en 205 keer `record` 199, 200, 200, 200 regels,
     de nieuwste; 8 threads × 30 aanroepen met een `Barrier`: precies 200.
   - *Wissen*: lege lijst; zonder `X-FinApp` 403 en niets gewist.
   - Vergrendeling, in gewone journalmodus en WAL: met `Store.lock` vast komt
     de fout in de tabel; met `BEGIN EXCLUSIVE` op een andere verbinding
     duurt alleen `record` hooguit de wachttijd plus marge, staat de regel
     "niet bewaard" op `stderr` en wordt de volgende fout na vrijgeven weer
     bewaard.
   - Terugzetten, met twee threads: thread 1 zit in `record` (een vervangen
     `connect` wacht op een `Event`); thread 2 zet `restoring` en roept
     `wait_idle` aan, die pas terugkomt als thread 1 klaar is; een nieuwe
     `record` schrijft dan alleen naar `stderr`; `/api/errors` → 503, maar
     zonder inlog eerst 401.
   - Opwarmen: een eenmalige fout staat in het log, de volgende `GET` slaagt.
   - `record` verandert `DataCache._gen` niet.
7. `tests/test_migrations.py`: de tabel in een nieuwe, een huidige (zonder
   de tabel) en een omgezette database, zonder back-up of nieuwe
   `user_version`; bestaande fouten blijven bij een tweede start staan.
8. JavaScript: een eigen testklasse in `tests/test_transacties_selectie.py`
   (staat al in de JavaScript-job; een nieuw bestand vraagt een wijziging
   van `controle.yml`): `errorLogHtml` (lijst, ontsnapping, `<details>`,
   leeg, laden, fout); volgnummer bij *Vernieuwen*, *Wissen* en wisselen
   van subtabblad; *Wissen* met `confirm` waar en onwaar, en mislukt;
   `toastError`; start: mislukt, mislukt, gelukt (nieuwe code, knop
   uitgeschakeld tijdens de poging, `#boot-error` pas weg na het
   toepassen); `importFiles` met een `ImportFout`, een 500 en een mislukte
   `reload()`.
9. Handmatig in de browser, licht en donker; canvas *Ontwikkelversie
   (main)* na de merge (door de orchestrator).

## Omvang

Wel: `app/app.py`, `app/parsers.py` (alleen nalopen en waar nodig
`ImportFout`), `app/mortgage.py` (alleen deel 1B, zie hieronder),
`app/static/app.js`, `app/static/index.html`,
`app/static/style.css`, `tests/jsdriver.py`, de tests hierboven.

Niet: een logbestand of dependency; een toegangslog; een omzetting in
`MIGRATIONS`; het terugzetten zelf (#17); fouten van JavaScript in de
browser; kopiëren naar het klembord; kleinere grenzen voor JSON-verzoeken;
`README.md`; `.github/workflows/`.

## Risico's

- **Een 400 die een 500 wordt**: een gemiste conversie geeft de algemene
  melding in plaats van een duidelijke. Afgevangen door de tabel per route
  en de tests; een gemiste plek staat daarna in het log.
- **Een ontbrekende `Content-Length` wordt 400**: een ander programma
  zonder lengte werkt niet meer; de frontend stuurt altijd een lengte mee.
- **Vastlopen**: elk slot begrensd, nooit `Store.lock`, nooit een tweede
  antwoord; getest met vastgehouden sloten in beide journalmodi.
- **Samenloop met #17**: dezelfde vlag en `wait_idle` in beide plannen.
- **Eén keer extra rekenen** van `/api/data` na een vastgelegde fout.
- **Python 3.9**: alleen standaardbibliotheek, geen nieuwere syntaxis.

## Review

| Bevinding van Codex | Verwerkt |
|---|---|
| Opruimen hield er 199 over (`<=`) | `<`, één transactie, grenzen en gelijktijdigheid getest |
| Vrije tekst in het log | Keuze A/B, aanbeveling B; plekken zonder pad of broncode |
| Lengte alleen streng bij `/api/rules`; `len(raw)` niet nagegaan | `_read_body` voor alle routes, met `len(raw) == length` |
| Versturen, `_guard` en noodantwoord niet afgeschermd | Fasen, `_guard` geeft terug, los noodantwoord |
| Grens 400/500 vaag; conversies geven 500 | `InvoerFout`, `_field`, conversies per route, tabel |
| Wachten niet begrensd per vergrendeling | `_db_lock` met timeout, SQLite-timeout, rollback alleen bij een transactie |
| Fouten in het loggen zelf | Code en antwoord eerst, alleen `stderr` |
| `warm()` en import in de frontend onbeschermd | Via `record`; uitkomsten per bestand bewaard |
| Samenloop met #17 | `restoring` binnen `_db_lock`, `wait_idle` |
| Herstel na een mislukte start | `#boot-error`, uitgeschakelde navigatie, `reload()` meldt het toepassen |
| JS-tests konden niet asynchroon | `jsdriver.py` uitgebreid |
| Plan te groot voor één PR | Gesplitst in deel 1 en deel 2 |

## Scherm

Alle gegevens zijn verzonnen.

**Subtabblad** achteraan Instellingen: *Rekeningen · Vakanties · Woongebied ·
Categorieën · Regels · Opslag · Foutenlog*.

**Paneel *Foutenlog***

- Kop **Foutenlog**; uitleg (grijs, klein): "Onverwachte fouten op de
  server, nieuwste eerst. FinApp bewaart de laatste 200. Wat je invult of
  importeert en je wachtwoord staan hier nooit in. In Docker staan dezelfde
  fouten ook in `docker logs`."
- Knoppen **Vernieuwen** en **Wissen**, met grijs "3 fouten vastgelegd".
  *Wissen* vraagt "Alle 3 fouten uit het foutenlog wissen?"; daarna de toast
  "Foutenlog gewist".
- Tabel:

| Tijdstip | Foutcode | Verzoek | Fout |
|---|---|---|---|
| 24 dec 2026 14:05:09 | `K7Q2MX` | `POST /api/exclude` | **RuntimeError** ▸ *Details* |
| 23 dec 2026 09:41:52 | `P3WN8A` | `GET /api/data` | **OperationalError**: De database was bezet ▸ *Details* |
| 20 dec 2026 21:17:03 | `HC4T2R` | `achtergrond: opwarmen` | **IndexError** ▸ *Details* |

  - *Tijdstip* in de tijd van de browser; *Foutcode* en *Verzoek* in
    `.mono`.
  - *Fout*: het type vet, met de vaste melding als het een bekende
    databasefout is.
  - *Details* ingeklapt (`<details>`), uitgeklapt in monospace, horizontaal
    scrollbaar:

    ```
    Versie 1.2.0 · 3f2a9c1b7d4e
    RuntimeError
      File "app.py", line 1650, in _post
      File "app.py", line 1272, in set_exclude
    ```

    Een onderliggende uitzondering staat erboven, na een witregel en
    "Daarvoor:".
- Op een telefoon lopen *Verzoek* en *Fout* onder elkaar door.

**Lege toestand** (geen *Wissen*): "**Geen fouten vastgelegd** — Gaat er op
de server iets onverwachts mis, dan zie je het hier, met tijdstip en
foutcode."

**Laden**: "Foutenlog laden…". **Fout bij laden**: "Het foutenlog kon niet
worden geladen (<melding>). In Docker staan de fouten ook in `docker
logs`." Tijdens het terugzetten van een back-up is de melding "Er wordt een
back-up teruggezet; probeer het zo opnieuw".

**Melding in de browser**

- Toast van 10 seconden: "Er ging iets mis op de server (foutcode K7Q2MX).
  Kijk voor meer informatie onder Instellingen → Foutenlog." Invoerfouten
  blijven 2,6 seconden.
- Mislukte start: bovenaan "**Kan de gegevens niet laden**", dezelfde zin,
  de knop **Opnieuw proberen** (tijdens een poging uitgeschakeld) en
  daaronder het paneel *Foutenlog*. Navigatie en periodekeuze zijn grijs.
- Import: per bestand "<bestandsnaam>: <melding>"; lukt het verversen
  daarna niet, dan eronder "De gegevens konden niet opnieuw worden geladen:
  <melding>".

## Acceptatiecriteria

Deel 1:

- Elke route weigert een ontbrekend of verkeerd soort veld en een array met
  400; geldige verzoeken werken zoals nu (tests per route).
- Een interne `ValueError` of `KeyError` geeft 500 met de algemene melding,
  zonder tekst van de uitzondering.
- Alle POST-routes controleren de lengte zoals beschreven.

Deel 2:

- Een onverwachte fout geeft één 500 met foutcode; de browser krijgt nooit
  tekst van de uitzondering.
- Bewaard blijven hooguit de 200 nieuwste fouten die met succes zijn
  opgeslagen. Mislukt het opslaan of loopt er een terugzetting, dan staat de
  fout alleen op `stderr`.
- Body, wachtwoord, kopteksten, querystring, paden en de tekst van een
  uitzondering staan nergens (test per kanaal).
- Elke vergrendeling wordt begrensd afgewacht; `Store.lock` wordt nooit
  genomen; een fout in het loggen geeft geen tweede fout of tweede antwoord.
- `record()` roept geen `invalidate()` aan en verhoogt `_gen` niet.
- De tabel bestaat na de start in elke database, ook een teruggezette van
  vóór #65, zonder omzetting; bestaande fouten blijven staan.
- Het scherm zoals op het canvas goedgekeurd, licht en donker.
- Alle tests slagen; `node --check`; `python3 tools/privacy_check.py`.

## Besloten door de eigenaar op 2026-12-24

1. **Optie B** voor de tekst van de fout: alleen het type, de plekken in de
   code en de vaste meldingen voor bekende fouten; nergens vrije tekst van
   een uitzondering. Optie A (vrije tekst in de tabel) is uit het plan
   gehaald.
2. **Twee PR's**: deel 1 op `fix/invoerfout`, deel 2 op `feat/foutenlog`.
3. **400 bij een POST zonder `Content-Length`**, voor alle POST-routes.
4. **Knop *Opnieuw proberen*** bij een mislukte start.
5. **`mortgage.py` hoort bij deel 1** (na de hercontrole van PR 1). Een
   extreem kleine rente die al in de database staat of via een
   renteherziening binnenkomt, zoals `1e-14`, geeft `1 + i == 1` en dus een
   deling door 0 in de annuïteitenberekening, waardoor `/api/data` niet
   meer laadt. Vlak daarboven is de formule onnauwkeurig (bij `1.4e-13` %
   bleef er 2.430,82 restschuld over). `schedule()` rekent een maandrente
   onder `1e-9` daarom als nulrente, via de bestaande tak voor rente 0;
   daarboven, ook bij de kleinste invoerbare rente van 0,0001 %, blijft de
   gewone formule ongewijzigd. Er is maar één plek met die deling. (Deel 1B.)
6. **Splitsing van deel 1** in 1A (#122) en 1B (`fix/hypotheekgrenzen`);
   zie *Splitsing in 1A en 1B*. Oudere fouten buiten deze PR's: #124.
