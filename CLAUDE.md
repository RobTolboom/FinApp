# FinApp — werkafspraken

Eigenaar: Rob Tolboom. De gebruiker heeft het laatste woord; is een regel
onduidelijk, vraag dan in plaats van te gokken.

## 1. Goedkeuring

### Vrij: geen goedkeuring nodig
- Bestanden lezen en doorzoeken, git-geschiedenis, logs en documentatie.
- Alleen-lezen commando's: `git status`, `git log`, `git diff`, bestanden
  tonen, `python3 -m py_compile`.
- Dingen opzoeken op het web.

### Eerst een plan, dan uitvoeren
- Presenteer voor elke wijziging een kort plan: wat verandert, in welke
  bestanden, en welke git-commando's erbij horen. Wacht op akkoord.
- Een goedgekeurd plan mag op een topic-branch worden uitgevoerd zonder
  per bewerking opnieuw te vragen.
- Stop en vraag opnieuw zodra het werk afwijkt van het plan: andere
  bestanden, een andere aanpak, grotere omvang, of een onverwachte fout die
  een ontwerpkeuze vraagt.
- Wijzig een goedgekeurd plan nooit op eigen houtje.

### Altijd apart vragen, elke keer opnieuw
- `git commit`, `git push`, een pull request openen of mergen.
- Bestanden of branches verwijderen, geschiedenis herschrijven,
  force-operaties.
- Een externe dependency toevoegen. FinApp draait bewust op alleen de
  Python-standaardbibliotheek en platte HTML/CSS/JS; dat is een
  ontwerpprincipe, geen toeval.
- Het databaseschema wijzigen (`SCHEMA` in `app/app.py`) of bestaande
  gegevens migreren.
- Repository-instellingen of GitHub-workflows aanpassen.
- Alles buiten deze repository, inclusief de productie-installatie op de
  NAS. Uitzondering: werken op het ontwerpcanvas *FinApp – Schermen*
  volgens `docs/ui/ontwerpcanvas.md` valt onder een goedgekeurd plan.

Goedkeuring voor de ene actie geldt niet automatisch voor de volgende.

### Nooit
- Direct op `main` committen.
- Persoonlijke gegevens lezen, tonen of committen: de database in `data/`,
  bankexports (`.xml`, `.csv`), IBAN's, namen van personen of werkgevers.
  Dit geldt ook voor voorbeelden in code, tests en documentatie.
- Persoonsgebonden herkenningsregels in `app/rules.py` zetten. Zie
  "Projectcontext".
- Tags of releases maken. Dat doet alleen de eigenaar; zie
  `docs/release.md`.

## 2. Workflows

Begin van een sessie
1. `git switch main && git pull origin main`

UI-ontwerp
- Grotere UI-wijzigingen en nieuwe schermen eerst op het ontwerpcanvas
  *FinApp – Schermen*, volgens [`docs/ui/ontwerpcanvas.md`](docs/ui/ontwerpcanvas.md).
  Alleen verzonnen gegevens; de link naar het canvas komt niet in de
  repository. In een PR die de UI raakt, houdt Claude het voorstel op het
  canvas gelijk aan de code; direct na de merge werkt wie de PR schreef
  het scherm op *Ontwikkelversie (main)* bij.
- Kleine schermpunten gaan als issue via het formulier *Schermpunt*
  (label `ui`), zonder voorstel op het canvas; Ontwikkelversie (main)
  wordt na de merge wel bijgewerkt.
- Alleen de eigenaar maakt het canvas aan. Vind je het niet, of meer dan
  één, stop dan en vraag het na; maak nooit zelf een nieuw canvas.

Na een codewijziging
1. `python3 -m py_compile app/*.py`
2. De tests draaien: `python3 -m unittest discover -s tests`. Dezelfde
   tests draaien op GitHub bij elke pull request.
3. De app starten met een wegwerpdatabase en de wijziging in de browser
   controleren:
   `python3 app/app.py --db /tmp/finapp-test.db --port 8766 --no-browser`
4. Bij wijzigingen in `rules.py`: controleren dat alle patronen compileren
   (`re.compile` met `re.I`) en dat elke categorienaam in `CATEGORIES`
   voorkomt.

Voor een commit
1. `git status` nalopen: staat er niets uit `data/` of een bankexport bij?
2. `git diff --staged` lezen.
3. `python3 tools/privacy_check.py`: zoekt in de gevolgde en gestagede
   bestanden naar bankexports, databases en geldige IBAN's. Dezelfde
   controle draait op GitHub bij elke pull request. Namen van personen of
   werkgevers herkent het script niet; die blijf je zelf nalopen.

Voor een push
1. Controleren dat de branch op `main` gebaseerd is en geen conflicten heeft.

Een release (alleen als de eigenaar erom vraagt; zie `docs/release.md`)
1. Release-PR op `chore/release-X.Y.Z` met
   `python3 tools/release.py --versie X.Y.Z`; dat toont ook het concept
   voor de releasetekst met de nieuwe versie en codehash.
2. De releasetekst is de changelog: herschrijf het concept in gewone taal,
   met *Nieuw*, *Opgelost* en waar nodig **Let op**.
3. Na de merge: `python3 tools/release.py` op `main` ter controle van
   versie en codehash. Daarna maakt de eigenaar de tag `vX.Y.Z` en de
   release op GitHub.

## 3. Branches en commits

- `main` is de uitgangsbasis en is op GitHub beschermd: wijzigingen komen
  alleen binnen via een pull request met één goedkeuring, commits moeten
  gesigneerd zijn en de geschiedenis blijft lineair (squash merge).
  Beheerders kunnen die bescherming omzeilen; niet direct op `main`
  committen blijft daarom ook een afspraak.
- Werk op kortlevende topic-branches: `feat/...`, `fix/...`, `docs/...`,
  `refactor/...`, `chore/...`.
- Hoort het werk bij een issue, maak de branch dan vanuit dat issue aan,
  zodat hij bij het issue onder "Development" staat:
  `gh issue develop <nr> --base main --name fix/onderwerp --checkout`.
  Dit maakt de branch ook op GitHub aan. Lost één branch meerdere issues
  op, koppel hem dan aan het eerste issue; de andere worden via de pull
  request gekoppeld.
- Uitzondering: lost de branch een issue maar **gedeeltelijk** op, maak hem
  dan niet vanuit het issue aan, maar met `git switch -c`, en noem het
  issue in de pull request met `Zie #nr`. GitHub sluit een issue bij de
  merge van een gekoppelde branch, ook als de pull request alleen
  `Zie #nr` zegt.
- Wijs alles waar je aan werkt toe aan wie eraan werkt, zodat niemand er
  dubbel aan begint en zichtbaar is wie waarmee bezig is:
  - een issue zodra het werk begint:
    `gh issue edit <nr> --add-assignee "@me"`;
  - een pull request bij het openen: `gh pr create --assignee "@me"`, of
    achteraf `gh pr edit <nr> --add-assignee "@me"`.
  Is een issue of pull request al aan iemand anders toegewezen, vraag dan
  eerst na. Stop je met het werk zonder het af te maken, haal de
  toewijzing dan weg (`--remove-assignee "@me"`).
- Conventional Commits met Nederlandse omschrijving: `feat: vakanties per
  jaar tonen`, `fix: Amex-bedragen met komma parsen`.
- Commit in kleine, samenhangende stappen.

## 4. Plannen

- Kleine wijzigingen: het plan in het gesprek is genoeg.
- Features en refactors: een plan met doel, omvang, takenlijst, risico's en
  acceptatiecriteria in `docs/plans/JJJJ-MM-DD-onderwerp.md`.
- De implementatie begint pas na expliciete goedkeuring van het plan.

## 5. Wat een pull request moet bevatten

Controleer dit één keer per pull request, niet per bewerking.
- Een beschrijving van wat er verandert, waarom, en hoe het is getest:
  welke tests erbij kwamen en wat je met de hand hebt gecontroleerd.
- Een koppeling met elk issue dat de pull request oplost, zodat het issue
  bij het mergen vanzelf sluit. Zet in de beschrijving per issue een
  Engels sleutelwoord: `Closes #12, closes #13`. GitHub herkent alleen
  `closes`, `fixes` en `resolves`; "Sluit #12" koppelt niets. Controleer
  na het openen dat alle issues gekoppeld zijn:
  `gh pr view <nr> --json closingIssuesReferences`.
- Een issue dat de pull request alleen raakt maar niet oplost, noem je
  zonder sleutelwoord: `Zie #12`.
- `README.md` alleen bijwerken als de tekst daar niet meer klopt.
- Bij schemawijzigingen: bestaande databases blijven zonder handwerk
  werken. Een nieuwe tabel komt in `SCHEMA` (`CREATE TABLE IF NOT
  EXISTS`), een instelling via `setdefault`. Een nieuwe kolom, een
  wijziging van bestaande gegevens of een hernoemde categorie is een
  nieuwe functie achteraan in `MIGRATIONS` (`app/app.py`), met de
  kolom ook in `SCHEMA` en een test in `tests/test_migrations.py`. De app
  maakt vóór het omzetten zelf een back-up en houdt de versie bij in
  `PRAGMA user_version`.

## 6. Rapporteren

- Zeg voor een actie die aparte goedkeuring vraagt in één regel wat je gaat
  doen en waarom.
- Rapporteer resultaten zoals ze zijn: fouten met hun uitvoer,
  overgeslagen stappen als overgeslagen, ongeverifieerde beweringen als
  ongeverifieerd.
- Gesprek, code-commentaar, documentatie, commitberichten en
  gebruikersteksten in het Nederlands. Identifiers (functies, variabelen,
  databasekolommen) in het Engels, zoals nu al het geval is.

## 7. Projectcontext

### Wat het is
Een lokale webapp voor persoonlijke financiën: bankafschriften importeren,
transacties categoriseren, vaste lasten, vermogen en hypotheek volgen.
Draait op de eigen computer of in Docker op een NAS. Niets gaat naar
internet.

### Architectuur
- `app/app.py`: `ThreadingHTTPServer` uit de standaardbibliotheek, het
  SQLite-schema (`SCHEMA`), instellingen (JSON per sleutel in tabel
  `settings`) en alle API-routes onder `/api/...`. `GET /api/data` levert
  de volledige dataset aan de frontend; de frontend rekent verder zelf.
- `app/engine.py`: `Categorizer` (regels, handmatige correcties,
  tegenpartij-regels, eigen rekeningen, eigen regels uit de tabel
  `own_rules`: letterlijk zoeken, geen regex), herkenning van terugkerende lasten
  en vakanties. Het woongebied (plaatsen die bij een vakantie als thuis
  gelden) bestaat uit geleerde en zelf toegevoegde plaatsen; er staan geen
  plaatsnamen in de code.
- `app/parsers.py`: CAMT.053 (XML, alle Nederlandse banken) en American
  Express CSV. `detect_and_parse` kiest op basis van bestandsinhoud.
- `app/mortgage.py`: hypotheekdelen, rentewijzigingen, correcties.
- `app/rules.py`: de vaste categorieën in hoofdgroepen (`GROUPS`,
  `CATEGORIES`; niet bewerkbaar in de app, #95) en de herkenningsregels
  (regex, eerste match wint, van boven naar beneden). De tabel `categories`
  bevat alleen nog eigen categorieën uit oudere versies.
- `app/static/`: één `index.html`, één `app.js` (zonder framework, eigen
  SVG-grafieken) en één `style.css`.
- `Dockerfile` en `docker-compose.yml`: het image `ghcr.io/robtolboom/finapp`
  (`python:3.12-slim` plus `app/`, niet als root, alleen `/data`
  schrijfbaar). De workflow `release.yml` bouwt het bij elke release; de
  compose gebruikt standaard de tag `1`. `dev.yml` bouwt `:dev` bij elke
  wijziging in `main` die de code raakt (alleen om te testen; de app toont
  dan "ontwikkelversie"). Het bouwen voor beide staat in `image.yml`, de
  gedeelde shell in `tools/ghcr.sh`. Bijwerken op de NAS gaat met
  `docker compose pull` en `docker compose up -d`. Zie `docs/release.md`.
- Poorten: de app luistert in de container op 8765; `FINAPP_PORT` zet je
  in de compose niet, de poort op de NAS kies je met `ports:`. Op de NAS:
  8765 productie (`finapp`), 8766 ontwikkelversie `:dev` (`finapp-dev`),
  8767 een tijdelijke test van een branch (`finapp-test`), ieder in een
  eigen map onder `/volume1/docker/`. Op de Mac is 8766 de app uit de broncode met
  een wegwerpdatabase (zie *Na een codewijziging*).

### Valkuilen
- Alle bedragen zijn integers in centen (`_cents` in app.py, `eur` in
  app.js). Nooit floats voor geld.
- Transactie-`uid`s zijn hashes van de inhoud; ze maken dubbele imports
  onschadelijk. Wijzig de hash-invoer in `parsers.py` niet zonder
  migratie, anders worden alle bestaande transacties als nieuw gezien.
- Een omzetting in `MIGRATIONS` die op `main` staat, wordt nooit meer
  aangepast of verwijderd: databases die haar al hebben gehad, zien de
  wijziging niet. Een correctie is een nieuwe omzetting.
- `rules.py` moet algemeen bruikbaar blijven: landelijke ketens, banken,
  overheid, en regionale publieke diensten (waterschappen, regionale
  belastinginning, waterbedrijven, stadsvervoer). Regels voor een
  werkgever, familie of eigen adres horen in de app als eigen regel (tabel `own_rules`) of tegenpartij-regel (tabel
  `merchant_rules`) en staan dan alleen in de eigen database. Een
  hernoemde categorie moet in de omzetting ook in die tabellen en in
  `tx_overrides` worden bijgewerkt. Persoonlijke patronen zijn op 2026-11-12 bewust
  verwijderd, lokale en persoonlijke patronen nog eens op 2026-12-24;
  wie ze gebruikte, voegt ze waar nodig toe als eigen regel.
- Omgevingsvariabelen: `FINAPP_DB`, `FINAPP_HOST`, `FINAPP_PORT`,
  `FINAPP_PASSWORD`, `FINAPP_NO_PASSWORD`, `FINAPP_USER`,
  `FINAPP_ALLOWED_HOSTS`. Standaard luistert de app alleen op
  `127.0.0.1`. In thuisnetwerkmodus start de app niet zonder wachtwoord,
  tenzij `FINAPP_NO_PASSWORD=1` is gezet.
- Python 3.9 is de ondergrens (standaard-macOS); gebruik geen nieuwere
  syntaxis zoals `match` of `X | Y` in type-annotaties.
