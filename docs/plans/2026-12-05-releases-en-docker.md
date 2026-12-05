# Releases, versienummer en een kant-en-klaar Docker-image

Datum: 2026-12-05
Branch: `docs/plan-releases-docker` (dit plan); uitvoering in drie PR's, zie *Takenlijst*
Status: alle besluiten van 2026-12-05 verwerkt; deel A in PR #83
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

## Omvang

### Deel A: versienummer en codehash (#73)

- **`app/version.py`**: alleen `VERSION = "1.0.0"`.
- **Codehash** (zie *Besluiten*): een functie `code_hash()` in
  `app/version.py` die bij het starten de SHA-256 berekent over per bestand
  onder `app/` (zonder `__pycache__` en `.pyc`) een regel
  `<sha256>  <pad>`, gesorteerd op pad. Omdat `version.py` meetelt, zit de
  versie in de hash. `tools/release.py` gebruikt dezelfde functie, zodat de
  uitkomst gelijk is.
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
  - `FROM python:3.12-slim@sha256:…`, vastgezet op een digest; bijwerken is
    een bewuste wijziging in een PR;
  - een gebruiker `finapp` (UID/GID 1000), `WORKDIR /app`, `COPY app/` en
    `LICENSE`;
  - `ENV FINAPP_DB=/data/finapp.db FINAPP_HOST=0.0.0.0
    PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1`;
  - `VOLUME /data`, `EXPOSE 8765`, `USER finapp`;
  - `HEALTHCHECK` met Python zelf (er zit geen `curl` in het slim-image):
    een verzoek naar `http://127.0.0.1:8765/`; elk HTTP-antwoord, ook 401
    bij een wachtwoord, telt als gezond, geen verbinding niet. `127.0.0.1`
    komt langs de controle op host en privé-adres;
  - `CMD ["python", "app.py", "--no-browser"]`;
  - OCI-labels voor versie, commit, bron en licentie, gevuld via
    `--build-arg` in de workflow.
- **`.dockerignore`**: alles weigeren, alleen `app/` en `LICENSE` toelaten,
  `__pycache__` weer weigeren.
- **`docker-compose.yml`**: `image: ghcr.io/robtolboom/finapp:1` in plaats
  van een gekoppelde map; `user:` uit `.env` (zie *Besluiten*);
  `read_only: true` met een `tmpfs` voor `/tmp`, omdat de app alleen in
  `/data` schrijft. Een opmerking legt uit hoe je lokaal bouwt
  (`docker build -t finapp .`) en hoe je een vaste versie kiest.
- **`.env.example`**: `FINAPP_UID` en `FINAPP_GID`.

### Deel C: release-workflow en uitleg (#25)

- **`.github/workflows/release.yml`**, `on: release: types: [published,
  released]`, `permissions: contents: read, packages: write`:
  1. *controle*: de tag heeft de vorm `vX.Y.Z` en is gelijk aan `VERSION`
     in `app/version.py`; `tools/privacy_check.py` slaagt;
  2. *bouwen*, per platform op een eigen runner (`ubuntu-24.04` en
     `ubuntu-24.04-arm`): code ophalen zoals in `controle.yml`, inloggen op
     `ghcr.io` met `GITHUB_TOKEN`, `docker build` en `docker push` als
     `X.Y.Z-amd64` en `X.Y.Z-arm64`;
  3. *samenvoegen*: `docker buildx imagetools create` maakt `X.Y.Z` voor
     beide platforms;
  4. *tags verplaatsen*: alleen bij een gewone release (geen prerelease)
     ook `X.Y`, `X` en `latest`. Wordt een prerelease later een gewone
     release (`released`), dan verplaatst de workflow alleen deze tags.
  5. de workflow toont de codehash van de getagde code in zijn log.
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
  - installeren met het image (map `data/`, `.env`, `docker compose up -d`);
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

## Takenlijst

1. Dit plan goedkeuren.
2. **PR A** `feat/versienummer` (deel A). Branch met een gewone
   `git switch -c`, niet met `gh issue develop`: #73 bevat ook het
   canvasdeel en mag bij deze merge niet dicht.
3. **PR B** `feat/docker-image` (deel B); sluit #43. Testen met een lokaal
   gebouwd image op de Mac en op de DS920+ (eigenaar).
4. **PR C** `feat/release-workflow` (deel C); sluit #25. Aparte goedkeuring
   voor de workflow en voor de ruleset op `v*`-tags.
5. Release-PR `chore: release 1.0.0` (`tools/release.py --versie 1.0.0`).
6. Eigenaar publiceert `v1.0.0` als prerelease, test `1.0.0` op de NAS en
   maakt de release daarna gewoon; package openbaar maken.
7. Eigenaar stapt op de NAS over naar het image en zet de geplande taak aan.
8. Jeroen informeren over de overstap op zijn installatie.

## Risico's

| Risico | Maatregel |
|---|---|
| Een kapotte release wordt automatisch uitgerold | Eerst een prerelease met alleen een vaste tag, testen op de eigen NAS, dan pas de verplaatsbare tags; omzettingen maken een back-up en de app start niet als het mislukt |
| Wie releases kan maken, draait code op andermans NAS | Alleen de eigenaar publiceert; ruleset op `v*`-tags; de workflow start alleen bij een gepubliceerde release; codehash in app en releasetekst |
| Persoonlijke gegevens in het image | `.dockerignore` die alleen `app/` en `LICENSE` toelaat; `privacy_check.py` in de workflow vóór het bouwen |
| Bestaande installaties starten niet na de overstap naar een gebruiker die niet root is | Overstapstappen in de README; de app meldt al duidelijk als `data/` niet schrijfbaar is |
| Basisimage veroudert tussen releases (beveiligingsupdates) | Digest bewust bijwerken in een PR en een patch-release uitbrengen; in `docs/release.md` als vaste controle bij elke release |
| De runner voor arm64 werkt anders dan verwacht | Eerste proef op een prerelease; lukt arm64 niet, dan eerst alleen amd64 en arm64 in een vervolg |
| Codehash verschilt tussen besturingssystemen door regeleinden | In Docker en op Linux gelijk; voor een git-kloon op Windows noemt `docs/release.md` dit; `.gitattributes` alleen als het nodig blijkt (apart vragen) |
| Automatisch bijwerken over een omzetting heen is niet terug te draaien zonder back-up | De back-up gebeurt vanzelf; de README beschrijft teruggaan stap voor stap |

## Acceptatiecriteria

- De app toont onder *Instellingen → Opslag* en in de terminal dezelfde
  versie en codehash; `tools/release.py` geeft voor dezelfde code dezelfde
  hash.
- `docker build` op de Mac levert een image dat start, niet als root
  draait, `healthy` wordt, en alleen in `/data` schrijft (ook met
  `read_only: true`).
- Een prerelease `v1.0.0` levert op GHCR `1.0.0` voor amd64 en arm64,
  zonder `1`, `1.0` of `latest`; de release gewoon maken verplaatst die drie
  tags.
- Op de DS920+ draait FinApp vanaf `ghcr.io/robtolboom/finapp:1` met de
  bestaande database; de geplande taak werkt het bij zonder handwerk.
- Het image bevat geen bestanden buiten `app/` en `LICENSE`
  (`docker run --rm --entrypoint find … /app`).
- De README beschrijft installeren, overstappen, bijwerken (met de hand en
  gepland), teruggaan en controleren, en verwijst naar de pagina
  *Releases*.
- Elke release op GitHub heeft een tekst in gewone taal met *Nieuw* en/of
  *Opgelost*, en **Let op** bij een omzetting van de database of een
  major-versie. De link *Wat is er veranderd?* in de app opent die pagina.

## Buiten de omvang

- Een melding in de app dat er een nieuwe versie is (dat zou de app naar
  internet laten gaan).
- Herkomstbewijs (`attest`) en ondertekende images; kan later met een
  aparte goedkeuring voor een action van buiten.
- Images voor andere platforms dan amd64 en arm64.
- Een apart `CHANGELOG.md`: de releases op GitHub zijn de changelog (zie
  *Besluiten*). Is er later behoefte aan de geschiedenis zonder GitHub, dan
  kan `tools/release.py` zo'n bestand in de release-PR bijwerken.
