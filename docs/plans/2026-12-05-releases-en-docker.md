# Releases, versienummer en een kant-en-klaar Docker-image

Datum: 2026-12-05
Branch: `docs/plan-releases-docker` (dit plan); uitvoering in drie PR's, zie *Takenlijst*
Status: deel A (#83), B (#84) en C (#85) gemerged; deel D (ontwikkelimage `:dev`) toegevoegd op 2026-12-06, nog uit te voeren
Issues: #73 (deel 2: versienummer), #25 (kant-en-klaar image), #43 (niet als root, healthcheck)

Dit plan neemt het deel over versies uit
`docs/plans/2026-11-26-ontwerpcanvas-en-versies.md` (PR #74) over en vult het
aan met een Docker-image en een release-workflow. Deel 1 van dat plan (de
werkwijze met het ontwerpcanvas) blijft daar.

## Doel

- De app heeft een **versienummer** en een **codehash**, zichtbaar in de app
  en in de terminal, zodat je op de NAS ziet welke code er draait.
- Er komt een **release** wanneer de eigenaar daartoe besluit. Bij elke
  release verschijnt automatisch een **Docker-image** op GHCR, voor amd64
  (zoals de DS920+) en arm64.
- Wie FinApp in Docker draait, kan **zonder git** installeren en bijwerken,
  met de hand of **automatisch** via de taakplanner van de NAS.
- De container draait **niet als root** en heeft een **healthcheck**.
- Bijwerken blijft veilig: omzettingen van de database maken vooraf een
  back-up en de app start niet als het omzetten mislukt (#61). Teruggaan
  naar een vorige versie is beschreven.

## Uitgangspunten en grenzen

- **Niets gaat naar internet.** De app kijkt zelf niet of er een nieuwe
  versie is. Bijwerken gebeurt altijd buiten de app: door de gebruiker, de
  NAS of een tool naar keuze.
- **Geen dependencies.** De app blijft standaardbibliotheek. Het image is
  `python:3.12-slim` plus de map `app/`.
- **GitHub Actions staat op `local_only`.** De workflow gebruikt alleen
  gewone `docker`- en `git`-commando's en het ingebouwde token; geen
  actions van buiten, ook niet `actions/checkout`.
- **Geen persoonlijke gegevens in het image.** Een `.dockerignore` laat
  alleen `app/` en `LICENSE` door; `data/`, bankexports en databases kunnen
  er zo nooit in komen.

## Besluiten (2026-12-05)

- **Platforms:** amd64 (DS920+ van de eigenaar) en arm64, zodat ook
  ARM-NAS'en en bijvoorbeeld een Raspberry Pi werken.
- **Wanneer een release:** alleen als de eigenaar daartoe besluit. Claude
  stelt de releasetekst op; de eigenaar publiceert de release. Claude maakt
  zelf geen tags of releases.
- **Versies (SemVer):** patch voor fixes, minor voor nieuwe functies **én
  voor een omzetting van de database**. Een omzetting is additief, getest
  (`tests/test_migrations.py`), maakt vooraf een back-up en weigert bij een
  fout. Een major-versie is voor wijzigingen waarbij de gebruiker zelf iets
  moet doen (een andere map, een nieuwe verplichte instelling).
- **Workflow:** een nieuwe workflow `release.yml` met `packages: write`,
  die alleen start bij een gepubliceerde release. Geen herkomstbewijs
  (`attest`) voor nu: dat vraagt een action van buiten.
- **Codehash bij het starten berekenen**, niet opslaan. Het plan in #74
  sloeg `CODE_HASH` op in `app/version.py`, met een controle in CI en een
  pre-commit-hook; dan moest elke PR die `app/` raakt dat bestand bijwerken.
  Nu berekent de app de hash zelf over haar eigen bestanden.
  `app/version.py` verandert alleen in een release-PR; geen hook en geen
  extra controle per PR. De releasetekst noemt de hash van de getagde code;
  de gebruiker vergelijkt die met de hash in de app.
- **Gebruiker in de container instelbaar via `.env`**: het image maakt een
  gebruiker `finapp` (UID/GID 1000), en `docker-compose.yml` zet
  `user: "${FINAPP_UID:-1000}:${FINAPP_GID:-1000}"`. Op een Synology vul je
  je eigen DSM-gebruiker in (`id` in een SSH-sessie; meestal UID 1026 en
  GID 100). Dan schrijft de container als jij: de database en de back-ups
  in `data/` zijn gewoon van jou en blijven bereikbaar via File Station of
  een netwerkschijf, en de rechten van de gedeelde map in DSM gelden. Niet
  gekozen: een vaste UID 1000 (hoort op een Synology bij geen gebruiker),
  starten als root en dan wisselen (extra software in het image, en toch
  root bij het starten).
- **Eerste versie `1.0.0`** (op 2026-11-28 was `0.1.0` gekozen). De app is
  in gebruik en de database heeft al versiebeheer; met `1.0.0` betekent de
  tag `1` voor automatisch bijwerken wat je verwacht. Binnen 0.x mag volgens
  SemVer elke minor brekend zijn.
- **Standaard de tag `1`, niet `latest`** (besloten bij deel C): een
  major-versie vraagt per definitie handwerk, en met `latest` haalt een NAS
  die automatisch bijwerkt zo'n versie ongemerkt binnen. Nadeel van `1`: de
  app kijkt niet op internet, dus wie op `1` staat merkt een versie 2 niet.
  Daarom komt er **bij een release `2.0.0` ook een laatste patch `1.x.y`**
  met een melding in de app dat versie 2 er is, met instructies; zo ook bij
  elke volgende major. Vastgelegd in `docs/release.md`.
- **Changelog = de releases op GitHub.** Bij elke release hoort een
  releasetekst; die ís de changelog. `tools/release.py` maakt een concept
  uit de commits, maar de tekst wordt herschreven in gewone taal voor
  gebruikers, met de kopjes *Nieuw* en *Opgelost* en een vast kopje
  **Let op** zodra je als gebruiker iets moet weten of doen (een omzetting
  van de database, een major-versie). Wie het image gebruikt, ziet de
  repository nooit; daarom verwijzen de README en de app naar de pagina
  *Releases*. In de app is dat een gewone link waarop je zelf klikt; de app
  haalt niets op. Geen apart `CHANGELOG.md`: dezelfde tekst op twee plekken
  bijhouden levert alleen verschillen op.

- **Ontwikkelimage heet `:dev`** (besloten 2026-12-06): bij elke merge
  naar `main` die de code of het image raakt. Niet `:nightly` (er wordt
  niet op een vast tijdstip gebouwd) en niet `:main` (zegt niet dat het
  onaf kan zijn). Alleen om te testen, op een kopie van de database. Geen
  versienummer: het versielabel is `dev`, de commit staat in het label
  `revision`, en de app toont *ontwikkelversie (abc1234)*. Niet
  `X.Y.Z-dev`: volgens SemVer komt dat vóór `X.Y.Z`, terwijl het nieuwere
  code is. Ook niet "na X.Y.Z" met de versie uit `app/version.py`: die is
  op `main` niet altijd een uitgebrachte release.
- **Vaste poorten** (besloten 2026-12-06): de app luistert in de container
  op 8765; `FINAPP_PORT` zet je in de compose niet. De poort op de NAS kies
  je met `ports: "<poort>:8765"`.

  | Poort | Wat | Containernaam | Map op de NAS |
  |---|---|---|---|
  | 8765 | Productie (`:1`) | `finapp` | `/volume1/docker/finapp` |
  | 8766 | Ontwikkelversie (`:dev`) | `finapp-dev` | `/volume1/docker/finapp-dev` |
  | 8767 | Tijdelijke test van een branch | `finapp-test` | `/volume1/docker/finapp-test` |

  8766 is op de Mac ook de poort voor de app uit de broncode met een
  wegwerpdatabase (`CLAUDE.md`): 8766 betekent overal "ontwikkelversie,
  niet je productiedatabase". Let op: `:dev` draait op een **kopie** van
  je echte database, dus wel met echte gegevens. De app uit de broncode
  toont geen *ontwikkelversie* (zonder Docker ontbreekt
  `FINAPP_BUILD_VERSION`).

## Omvang

### Deel A: versienummer en codehash (#73)

- **`app/version.py`**: `VERSION = "1.0.0"` en de functie `code_hash()`
  (zie hieronder).
- **Codehash** (zie *Besluiten*): een functie `code_hash()` in
  `app/version.py` die bij het starten de SHA-256 berekent over per
  bestand een regel `<sha256>  <pad>` (pad relatief en met `/`), gesorteerd
  op pad. Alleen **codebestanden** tellen mee (`.py`, `.html`, `.js`,
  `.css`), en mappen én bestanden die met `.`, `@` of `#` beginnen worden
  overgeslagen (`__pycache__`, `.DS_Store`, `._app.py` van een Mac, `@eaDir`
  van Synology, `#recycle`). Zo hangt de hash niet
  af van losse bestanden in een werkmap of op een NAS. Een bestand dat niet
  te lezen is, laat de app niet vastlopen: de hash wordt dan *onbekend*.
  Omdat `version.py` meetelt, zit de versie in de hash. `tools/release.py`
  gebruikt dezelfde functie en weigert als er in `app/` iets niet gecommit
  is, zodat de hash in de releasetekst die van de getagde code is.
- **Uitzondering op `gh issue develop` in `CLAUDE.md` §3**: lost een branch
  een issue maar gedeeltelijk op, maak hem dan niet vanuit het issue aan.
  GitHub sluit een issue bij de merge van een gekoppelde branch, ook als de
  PR alleen `Zie #nr` noemt (zo ging #42 onbedoeld dicht). Zo'n branch komt
  met `git switch -c`, en de PR noemt het issue met `Zie #nr`.
- **Zichtbaar**: in de startregel in de terminal
  (`FinApp 1.0.0, codehash 1a2b3c4d…`), in `/api/data` en in de app onder
  *Instellingen → Opslag* (verkorte hash, de volledige bij aanwijzen).
  Raakt het scherm Opslag op het canvas *FinApp – Schermen*.
- **`tools/release.py`** (standaardbibliotheek):
  - `--versie X.Y.Z` zet de versie in `app/version.py` (voor de release-PR);
  - zonder argument: toont versie en codehash, en stelt een concept voor de
    releasetekst op uit de commits sinds de vorige tag (`git log`), met een
    kopje **Let op** als er een omzetting van de database in zit.
- **`docs/release.md`**: wat een versie is, het verschil met de
  schemaversie (`PRAGMA user_version`), hoe een release gemaakt wordt en
  hoe je controleert wat er draait. De releasetekst is de changelog (zie
  *Besluiten*): in gewone taal, met *Nieuw*, *Opgelost* en waar nodig
  **Let op**.
- **Link in de app**: onder *Instellingen → Opslag*, bij versie en
  codehash, een link *Wat is er veranderd?* naar
  `https://github.com/RobTolboom/FinApp/releases`. Een gewone link in een
  nieuw tabblad; de app haalt zelf niets op.
- **Tests**: `tests/test_version.py` (vorm van de versie, de hash is
  stabiel en verandert als een bestand verandert, `release.py --versie`).

### Deel B: Docker-image (#25, #43)

- **`Dockerfile`** in de hoofdmap:
  - `FROM python:3.12-slim@sha256:…`, vastgezet op de digest van de
    **index voor alle platforms** (uit `docker buildx imagetools inspect
    python:3.12-slim`), niet die van één platform: anders bouwt een van de
    twee runners op het verkeerde basisimage. Bijwerken is een bewuste
    wijziging in een PR; `docs/release.md` noemt de controle;
  - een gebruiker `finapp` (UID/GID 1000), `WORKDIR /app`, `COPY app/` en
    `LICENSE`;
  - `ENV FINAPP_DB=/data/finapp.db FINAPP_HOST=0.0.0.0
    PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1`;
  - `RUN mkdir /data && chown finapp:finapp /data` vóór `VOLUME /data`,
    zodat ook een container zonder gekoppelde map kan schrijven; daarna
    `EXPOSE 8765`, `USER finapp`;
  - `HEALTHCHECK` met Python zelf (er zit geen `curl` in het slim-image):
    een verzoek naar `http://127.0.0.1:<poort>/`, met de poort uit
    `FINAPP_PORT` (standaard 8765), net als de app zelf; elk HTTP-antwoord,
    ook 401 bij een wachtwoord, telt als gezond, geen verbinding niet.
    `127.0.0.1` komt langs de controle op host en privé-adres;
  - `CMD ["python", "app.py", "--no-browser"]`;
  - OCI-labels voor versie, commit, bron en licentie, gevuld via
    `--build-arg` in de workflow.
- **Wat erin gaat staat in de `Dockerfile`**: `COPY app/*.py` en
  `COPY app/static/*.html *.js *.css`, precies de codebestanden, net als de
  codehash. Niet met uitzonderingen in `.dockerignore` (`!app/**/*.js`): de
  oudere builder van Docker, zoals op de DS920+, slaat dan `app/static/`
  over (bij de test op de NAS gevonden). Komt er een map in `app/` bij, dan
  hoort die bij de COPY-regels; `tools/docker_check.sh` vergelijkt de lijst.
- **`.dockerignore`**: alles weigeren, alleen `app/` en `LICENSE` toelaten,
  en daarbinnen weer weigeren wat niet bij de code hoort: `**/__pycache__`,
  `**/.*` (zoals `.DS_Store`), `**/@eaDir`, `**/#recycle` en bestanden met
  gegevens (`**/*.db`, `**/*.xml`, `**/*.csv`). **Let op:** in een
  `.dockerignore` is een regel die met `#` begint commentaar; daarom het
  voorvoegsel `**/`.
- **Controle bij het starten** (`app/app.py`): is de map van de database,
  of de database zelf, niet schrijfbaar, dan stopt de app direct met een
  melding die zegt welke gebruiker (UID/GID) schrijfrechten nodig heeft en
  hoe je dat regelt. Nu merk je dat pas bij de eerste wijziging, als een 500
  *readonly database*; alleen een omzetting met back-up meldt het al. Ook
  buiten Docker nuttig. Geen recursieve `chown` in het advies (de map kan
  breed zijn), en in een container geen commando met een pad: dat pad
  bestaat alleen in de container.
- **`tools/docker_check.sh`** (besloten tijdens de uitvoering): bouwt het
  image en controleert de acceptatiecriteria van deel B (inhoud, niet als
  root, gezond met en zonder gekoppelde map, andere gebruiker en poort,
  melding bij een map zonder schrijfrechten). Draait als job *Docker* in
  `controle.yml` bij elke pull request, en met de hand op de NAS
  (`sudo bash tools/docker_check.sh`); raakt geen bestaande installatie.
- **Nog niet in deel B**: `docker-compose.yml`, `.env.example` en de README
  blijven zoals ze zijn, met de gekoppelde map. Zouden ze nu al naar het
  image wijzen, dan wees `main` naar een image dat nog niet bestaat (of nog
  privé is) en beschreef de README een andere opzet. Ze gaan om in deel C,
  samen met de workflow die het image maakt. Deel B is te testen met
  `docker build -t finapp .` en `docker run`.

### Deel C: release-workflow, compose en uitleg (#25)

Bij de uitvoering goedgekeurd (2026-12-05), naast wat hieronder staat:
- *tags verplaatsen* berekent bij elke run **alle** verplaatsbare tags
  opnieuw uit de volledige lijst met gewone releases, en verplaatst een tag
  alleen naar een hogere versie dan waar hij nu naar wijst (het label
  `org.opencontainers.image.version` van het image). GitHub houdt per
  `concurrency`-groep maar één wachtende run en annuleert een oudere; met
  alleen de eigen versie zou een geannuleerde run zijn tags nooit krijgen;
- die rekenlogica staat in `tools/release_tags.py`, met tests in
  `tests/test_release_tags.py`;
- het image is instelbaar met `FINAPP_IMAGE` in `.env`
  (`image: ${FINAPP_IMAGE:-ghcr.io/robtolboom/finapp:1}`): een vaste versie
  kiezen of een zelf gebouwd image testen zonder de compose te wijzigen;
- `docs/release.md`: de stappen met de prerelease, een hoofdstuk over het
  image en de controle van de digest van het basisimage;
- de workflow draait vóór het bouwen `tools/docker_check.sh` op elk
  platform, zodat arm64 ook gecontroleerd wordt.

- **`docker-compose.yml`**: `image: ghcr.io/robtolboom/finapp:1` in plaats
  van een gekoppelde map; `user:` uit `.env` (zie *Besluiten*);
  `read_only: true` met een `tmpfs` voor `/tmp`, omdat de app alleen in
  `/data` schrijft. **Blijft staan:** het doorgeven van `FINAPP_PASSWORD`,
  `FINAPP_USER`, `FINAPP_NO_PASSWORD` en `FINAPP_ALLOWED_HOSTS` uit `.env`
  (zonder wachtwoord start de app niet in thuisnetwerkmodus, en het image
  luistert op `0.0.0.0`), de koppeling van `/etc/localtime` (anders staan
  datums en namen van back-ups in UTC), en `restart: unless-stopped`. Een
  opmerking legt uit hoe je lokaal bouwt (`docker build -t finapp .`) en
  hoe je een vaste versie kiest.
- **`.env.example`**: `FINAPP_UID` en `FINAPP_GID` erbij; het wachtwoord en
  de andere instellingen blijven zoals nu.
- **`CLAUDE.md`**, projectcontext: `docker-compose.yml` gebruikt het image
  van GHCR; bijwerken gaat met `docker compose pull` en `up -d` in plaats
  van `docker compose restart`.

- **`.github/workflows/release.yml`**, `on: release: types: [published,
  released]`, `permissions: contents: read, packages: write`. Bouwen heeft
  een `concurrency`-groep per tag; **tags verplaatsen** heeft één
  `concurrency`-groep voor de hele repository, zodat ook twee verschillende
  releases kort na elkaar hun tags na elkaar verplaatsen en nooit op een
  verouderde lijst beslissen. De imagenaam staat vast als `ghcr.io/robtolboom/finapp`,
  in kleine letters (`GITHUB_REPOSITORY` is `RobTolboom/FinApp`, en een
  imagenaam met hoofdletters wordt geweigerd).
  - Code ophalen gaat zoals in `controle.yml` (alleen de commit van de tag).
    Wat er verder nodig is, komt van GitHub zelf: de lijst met releases via
    `gh api repos/RobTolboom/FinApp/releases --paginate` met het ingebouwde
    token (`gh` staat op de runners), zonder concepten. Versies worden als
    getallen vergeleken (`1.10.0` is hoger dan `1.9.0`).
  - Bij **`published`** (een prerelease of een gewone release):
    1. *controle*: de tag heeft de vorm `vX.Y.Z` en is gelijk aan `VERSION`
       in `app/version.py`; `tools/privacy_check.py` slaagt;
    2. *bouwen*, per platform op een eigen runner (`ubuntu-24.04` en
       `ubuntu-24.04-arm`): code ophalen zoals in `controle.yml`, inloggen
       op `ghcr.io` met `GITHUB_TOKEN`, `docker build` en `docker push` als
       `X.Y.Z-amd64` en `X.Y.Z-arm64`;
    3. *samenvoegen*: `docker buildx imagetools create` maakt `X.Y.Z` voor
       beide platforms;
    4. is het geen prerelease: *tags verplaatsen* (zie hieronder);
    5. de workflow toont de codehash van de getagde code in zijn log.
  - Bij **`released`** (een gewone release, of een prerelease die gewoon
    wordt): wachten tot `X.Y.Z` op GHCR staat, hoogstens 30 minuten (bij
    een gewone release bouwt de run voor `published` het intussen), en dan
    *tags verplaatsen*. Staat het image er na 30 minuten nog niet, dan
    wordt de run **rood**: bijvoorbeeld een prerelease waarvan de build
    mislukte en die toch gewoon is gemaakt. Zo blijft niemand ongemerkt op
    een oude versie. Het event zegt niet of een release eerst een
    prerelease was, en de volgorde van de runs ligt niet vast; daarom is
    *tags verplaatsen* idempotent: twee keer uitvoeren geeft hetzelfde
    resultaat.
  - **Tags verplaatsen** haalt de lijst met releases pas binnen de eigen
    `concurrency`-groep op, vlak voor het verplaatsen, en gebeurt alleen
    naar een **hogere** versie, en
    alleen gewone releases tellen mee (geen prereleases, geen concepten):
    `X.Y` alleen als `X.Y.Z` de hoogste gewone release in `X.Y.*` is, `X`
    alleen als het de hoogste in `X.*` is, `latest` alleen als het de
    hoogste van alle is. Een prerelease die nog getest wordt, houdt zo een
    fix voor gebruikers op `1` niet tegen. Een patch op een oudere lijn (bijvoorbeeld `1.0.1` na `1.1.0`) krijgt
    zo alleen zijn eigen tags en trekt `1` en `latest` niet terug; anders
    zou een NAS die automatisch bijwerkt een versie krijgen die een al
    omgezette database weigert.
- **De tag hoort op de commit van de release-PR** (de squash-commit
  `chore: release X.Y.Z`), niet op een latere `main`: is er na de release-PR
  nog iets in `app/` gemerged, dan klopt de hash in de releasetekst anders
  niet. `docs/release.md` (deel A) zegt dat zo; de workflow toont de hash
  van de getagde code als controle.
- **Proefrelease**: zo kan de eigenaar een versie eerst als *prerelease*
  publiceren, op de eigen NAS de vaste tag `X.Y.Z` testen, en pas daarna de
  release *gewoon* maken. Pas dan krijgen gebruikers op `1` de nieuwe
  versie.
- **Instellingen op GitHub** (eigenaar, apart goed te keuren):
  - een ruleset die het maken, wijzigen en verwijderen van `v*`-tags
    beperkt tot beheerders;
  - het package `finapp` na de eerste publicatie **openbaar** maken (GHCR
    maakt het eerst privé).
- **`README.md`**, hoofdstuk Docker herschreven:
  - installeren met het image (map `data/`, `.env` met het wachtwoord en
    `FINAPP_UID`/`FINAPP_GID`, `docker compose up -d`);
  - **overstappen** vanaf een installatie met een gekoppelde map: container
    stoppen, de eigenaar van `data/` wijzigen
    (`sudo chown -R <uid>:<gid> data`), de nieuwe `docker-compose.yml`
    gebruiken, starten;
  - **bijwerken met de hand**: `docker compose pull && docker compose up -d`,
    of in Container Manager;
  - **automatisch bijwerken**: een geplande taak in de taakplanner van DSM
    (als root, bijvoorbeeld wekelijks) met die twee commando's in de map
    van het project. Tools van anderen die containers bijwerken kunnen ook;
    FinApp hangt er niet van af;
  - **welke tag**: `1` voor automatisch bijwerken binnen versie 1, `X.Y.Z`
    om vast te zetten, `latest` afgeraden (gaat ook mee naar een nieuwe
    major);
  - **teruggaan**: de vorige vaste tag kiezen; heeft de nieuwe versie de
    database omgezet, dan eerst de back-up van voor het omzetten
    terugzetten (`finapp.backup-v<n>-….db`);
  - **controleren**: versie en codehash in de app vergelijken met de
    release op GitHub;
  - **wat er veranderd is**: de pagina *Releases* op GitHub; elke release
    heeft daar een tekst in gewone taal, met **Let op** als je zelf iets
    moet doen.

### Deel D: ontwikkelimage `:dev` van `main`

Doel: de nieuwste stand van `main` als image op GHCR, om te testen vóór een
release, zonder zelf te bouwen. Alleen voor testen, nooit voor dagelijks
gebruik.

- **Eén herbruikbare workflow voor het image**:
  `.github/workflows/image.yml` met `on: workflow_call`. Invoer: de tag,
  het versielabel en `vast` (waar of niet waar). Daarin wat in deel C voor
  `release.yml` is gebouwd en gehard: per platform op een eigen runner
  (`ubuntu-24.04`, `ubuntu-24.04-arm`) eerst `tools/docker_check.sh`, dan
  bouwen en pushen als `<tag>-amd64` en `<tag>-arm64`, en samenvoegen tot
  `<tag>` met de controle dat beide images van deze commit zijn.
  `release.yml` en `dev.yml` roepen hem allebei aan.
  - **`vast: true`** (releases): een bestaande tag met een andere commit
    wordt geweigerd, en bestaat de tag al met deze commit, dan worden
    bouwen en samenvoegen overgeslagen (zoals nu in `release.yml`).
    **`vast: false`** (`dev`): de tag wordt elke keer overschreven; alleen
    de controle dat beide platforms van dezelfde commit zijn, blijft.
  - **Concurrency-groepen** in `image.yml` op basis van `inputs.tag` (niet
    `github.event.release.tag_name`, dat bij een push leeg is), met een
    eigen naam die niet gelijk is aan een groep in de aanroeper; anders
    kunnen aanroeper en aangeroepen workflow op elkaar wachten.
  - **Echt op één plek**: `env:` op workflowniveau gaat niet mee naar een
    herbruikbare workflow, en `release.yml` heeft dezelfde shell nodig voor
    *Wachten* en *Tags verplaatsen*. Daarom komen `CHECKOUT`, `LOGIN` en
    `image_label` in een script `tools/ghcr.sh`, dat elke stap na
    *Code ophalen* inleest (`source tools/ghcr.sh`); het ophalen van de
    code zelf blijft een korte regel per workflow.
  - Bij de uitvoering controleren dat `local_only` een herbruikbare
    workflow uit dezelfde repository toestaat; zo niet, dan eerst terug
    naar de eigenaar.
- **`.github/workflows/dev.yml`** (nieuw), `on: push: branches: [main]` en
  `workflow_dispatch`, alleen in deze repository en alleen vanaf `main`
  (`if: github.repository == 'RobTolboom/FinApp' && github.ref ==
  'refs/heads/main'`; met de hand starten vanaf een andere branch zou code
  zonder review onder `:dev` zetten), met
  `permissions: contents: read, packages: write`. Code ophalen zoals in
  `controle.yml`, `tools/privacy_check.py`, dan `image.yml` met tag `dev`
  en versielabel `dev`, `vast: false`.
  - Alleen bouwen als er iets verandert in `app/`, `Dockerfile`,
    `.dockerignore`, `LICENSE`, `tools/docker_check.sh`,
    `tools/release_tags.py`, `tools/ghcr.sh` of de workflowbestanden zelf
    (`paths:`); met `workflow_dispatch` kan het altijd (vanaf `main`).
  - `concurrency: dev-image` met `cancel-in-progress: true`: alleen de
    nieuwste `main` telt. Een afgebroken run laat geen mengsel achter:
    samenvoegen controleert dat beide platforms van dezelfde commit zijn.
- **Zichtbaar in de app** dat het geen release is:
  - het `Dockerfile` zet de build-args ook in de omgeving:
    `FINAPP_BUILD_VERSION=${VERSION}` en `FINAPP_BUILD_REVISION=${REVISION}`
    (niet `FINAPP_IMAGE`: die naam gebruikt de compose al);
  - wijkt `FINAPP_BUILD_VERSION` af van `VERSION` in `app/version.py`, dan
    is het geen release-image. De app toont dan *ontwikkelversie
    (abc1234)* in plaats van het versienummer: in de startregel, in
    `/api/data` en onder *Instellingen → Opslag*, met de codehash zoals
    altijd. De commit is daar een gewone link naar die commit op GitHub
    (nieuw tabblad; de app haalt niets op). Korte hash en link alleen als
    `FINAPP_BUILD_REVISION` een echte commit-hash is (40 hextekens); anders,
    zoals bij een zelf gebouwd image (`REVISION=unknown`), alleen
    *ontwikkelversie*. Zonder Docker, of met een
    release-image, blijft alles zoals nu. Ook een zelf gebouwd image
    (`docker build` zonder build-args, versie `dev`) toont zo
    *ontwikkelversie*;
  - raakt het scherm Opslag, dus ook het canvas *FinApp – Schermen*.
- **Raakt de releases niet**: *Tags verplaatsen* maakt alleen tags uit de
  lijst `doelen`, en die komt uit de gewone releases op GitHub; een image
  `:dev` komt daar nooit in. `1`, `X.Y` en `latest` krijgen dus nooit een
  ontwikkelversie.
- **Hetzelfde package** `finapp`: zodra dat openbaar is, is `:dev` dat ook.
  Daarom een duidelijke waarschuwing in de README.
- **`README.md`**, kort kopje *Ontwikkelversie (`:dev`)*: wat het is, dat
  het onaf kan zijn, alleen op een **kopie** van je database (een
  omzetting in `main` die nog niet in een release zit, maakt de database
  onbruikbaar voor de releaseversie), en hoe: een aparte map
  `/volume1/docker/finapp-dev`, met in de `.env`
  `FINAPP_IMAGE=ghcr.io/robtolboom/finapp:dev`, en in de compose
  `container_name: finapp-dev` en poort `8766:8765` (zie *Besluiten*).
- **`docs/release.md`**: één alinea dat `:dev` bij elke merge naar `main`
  verschijnt en niets met releases te maken heeft.
- **Tests**: de weergave van de ontwikkelversie in `app.py` (wel of geen
  release-image, met en zonder omgevingsvariabelen);
  `tests/test_release_tags.py` krijgt een geval dat een release met tag
  `dev` niet meetelt (extra; de echte garantie is hierboven beschreven).
- **Bekend punt**: elke build maakt de vorige `:dev` tot een versie zonder
  tag op GHCR. Die blijven voorlopig staan (een openbaar package kost geen
  opslag); opruimen kan later met `gh api`, als `GITHUB_TOKEN` dat mag.

## Takenlijst

1. Dit plan goedkeuren.
2. **PR A** `feat/versienummer` (deel A). Branch met een gewone
   `git switch -c`, niet met `gh issue develop`: #73 bevat ook het
   canvasdeel en mag bij deze merge niet dicht.
3. **PR B** `feat/docker-image` (deel B): `Dockerfile`, `.dockerignore`,
   de controle op schrijfrechten, `tools/docker_check.sh` en de job
   *Docker* in `controle.yml`; noemt #25 en #43 met `Zie`. Getest in CI en
   op de DS920+ (eigenaar); de compose blijft nog zoals hij is.
4. **PR C** `feat/release-workflow` (deel C): workflow, compose,
   `.env.example`, README en projectcontext in `CLAUDE.md`; sluit #25 en
   #43 (pas dan draait de container in de praktijk niet meer als root).
   Aparte goedkeuring voor de workflow en voor de ruleset op `v*`-tags.
5. Eerste release: geen release-PR nodig, `app/version.py` staat al op
   `1.0.0`. Concept voor de releasetekst met `tools/release.py`.
6. Eigenaar publiceert `v1.0.0` als prerelease, test `1.0.0` op de NAS en
   maakt de release daarna gewoon; package openbaar maken.
7. Eigenaar stapt op de NAS over naar het image; bijwerken doet voorlopig
   Watchtower (of een geplande taak). Let op: Watchtower heeft de
   Docker-socket nodig (rechten gelijk aan root op de NAS) en de repository
   `containrrr/watchtower` is sinds december 2025 gearchiveerd (laatste
   release v1.7.1, november 2023). Een alternatief zoeken is een los
   project van de eigenaar; de geplande taak in de README werkt zonder.
8. Andere gebruikers van een bestaande installatie informeren over de
   overstap.
9. **Docs-PR** `docs/plan-dev-image`: deel D en de vaste poorten in dit
   plan en in `CLAUDE.md`.
10. **PR D** `feat/dev-image` (deel D): `image.yml`, `dev.yml`, `release.yml`
    via `image.yml`, de weergave in de app (met het canvas), README en
    `docs/release.md`. Aparte goedkeuring voor de workflows. Daarna een
    release opnieuw proberen als prerelease, omdat `release.yml` verandert.

## Risico's

| Risico | Maatregel |
|---|---|
| Een kapotte release wordt automatisch uitgerold | Eerst een prerelease met alleen een vaste tag, testen op de eigen NAS, dan pas de verplaatsbare tags; omzettingen maken een back-up en de app start niet als het mislukt |
| Een patch op een oudere lijn trekt `1` of `latest` terug naar een versie die een al omgezette database weigert | Tags alleen naar een hogere versie verplaatsen; zie *Deel C* |
| Runs lopen door elkaar: `published` en `released` van één release, of twee releases kort na elkaar | Tags verplaatsen in één `concurrency`-groep voor de hele repository, met de lijst met releases vlak ervoor opgehaald; het verplaatsen is idempotent; `released` wacht op het image en wordt rood als het er niet komt |
| Persoonlijke gegevens in het image via een map die de `.dockerignore` mist | Patronen met `**/` (een regel die met `#` begint is commentaar); de acceptatiecriteria controleren de inhoud van het image |
| Wie releases kan maken, draait code op andermans NAS | Alleen de eigenaar publiceert; ruleset op `v*`-tags; de workflow start alleen bij een gepubliceerde release; codehash in app en releasetekst |
| Persoonlijke gegevens in het image | `.dockerignore` die alleen `app/` en `LICENSE` toelaat; `privacy_check.py` in de workflow vóór het bouwen |
| Bestaande installaties starten niet na de overstap naar een gebruiker die niet root is | Overstapstappen in de README; een nieuwe controle bij het starten stopt met een duidelijke melding als `data/` of de database niet schrijfbaar is (deel B) |
| `main` wijst naar een image dat nog niet bestaat | Compose en README gaan pas om in deel C, samen met de workflow die het image maakt |
| Basisimage veroudert tussen releases (beveiligingsupdates) | Digest bewust bijwerken in een PR en een patch-release uitbrengen; in `docs/release.md` als vaste controle bij elke release |
| De runner voor arm64 werkt anders dan verwacht | Eerste proef op een prerelease; lukt arm64 niet, dan eerst alleen amd64 en arm64 in een vervolg |
| Codehash verschilt tussen besturingssystemen door regeleinden | In Docker en op Linux gelijk; voor een git-kloon op Windows noemt `docs/release.md` dit; `.gitattributes` alleen als het nodig blijkt (apart vragen) |
| Automatisch bijwerken over een omzetting heen is niet terug te draaien zonder back-up | De back-up gebeurt vanzelf; de README beschrijft teruggaan stap voor stap |
| Iemand gebruikt `:dev` voor dagelijks gebruik en krijgt een onaffe versie of een omzetting die de release weigert | De app toont *ontwikkelversie*; waarschuwing in README en `docs/release.md`; `:dev` staat nooit als standaard in de compose; alleen op een kopie van de database testen |
| `:dev` komt per ongeluk in `1` of `latest` | *Tags verplaatsen* maakt alleen tags uit de gewone releases op GitHub; `:dev` is geen release |
| Twee workflows lopen uit elkaar bij een fix | Bouwen en samenvoegen staan op één plek: `image.yml` |

## Acceptatiecriteria

- De app toont onder *Instellingen → Opslag* en in de terminal dezelfde
  versie en codehash; `tools/release.py` geeft voor dezelfde code dezelfde
  hash.
- `docker build` op de Mac levert een image dat start, niet als root
  draait, `healthy` wordt, en alleen in `/data` schrijft (ook met
  `read_only: true`), zowel met een gekoppelde map als zonder.
- Een prerelease `v1.0.0` levert op GHCR `1.0.0` voor amd64 en arm64,
  zonder `1`, `1.0` of `latest`; de release gewoon maken verplaatst die drie
  tags. Een gewone release publiceren levert één build op, geen twee.
- Een release van een lagere versie dan de hoogste (een patch op een
  oudere lijn) verplaatst `X`, `X.Y` en `latest` niet naar beneden.
- De codehash is gelijk in een schone kloon, in een werkmap met losse
  bestanden (`.DS_Store`, `@eaDir`) en in het image.
- Op de DS920+ draait FinApp vanaf `ghcr.io/robtolboom/finapp:1` met de
  bestaande database; Watchtower (of een geplande taak) werkt het bij
  zonder handwerk.
- Het image bevat geen bestanden buiten `app/` en `LICENSE`
  (`docker run --rm --entrypoint find … /app`).
- De README beschrijft installeren, overstappen, bijwerken (met de hand en
  gepland), teruggaan en controleren, en verwijst naar de pagina
  *Releases*.
- Elke release op GitHub heeft een tekst in gewone taal met *Nieuw* en/of
  *Opgelost*, en **Let op** bij een omzetting van de database of een
  major-versie. De link *Wat is er veranderd?* in de app opent die pagina.

- Na een merge naar `main` die `app/` raakt, staat
  `ghcr.io/robtolboom/finapp:dev` voor amd64 en arm64 op GHCR, met als
  revisie die commit; `1`, `X.Y` en `latest` zijn niet veranderd.
- Een container van `:dev` toont in de startregel en onder *Instellingen →
  Opslag* *ontwikkelversie (abc1234)*; een container van een release toont
  het versienummer, zoals nu.

## Buiten de omvang

- Een melding in de app dat er een nieuwe versie is (dat zou de app naar
  internet laten gaan).
- Herkomstbewijs (`attest`) en ondertekende images; kan later met een
  aparte goedkeuring voor een action van buiten.
- Images voor andere platforms dan amd64 en arm64.
- Een apart `CHANGELOG.md`: de releases op GitHub zijn de changelog (zie
  *Besluiten*). Is er later behoefte aan de geschiedenis zonder GitHub, dan
  kan `tools/release.py` zo'n bestand in de release-PR bijwerken.
