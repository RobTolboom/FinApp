# <img src="app/static/logo.svg" width="40" height="40" alt="" align="top"> FinApp

[![Controle](https://github.com/RobTolboom/FinApp/actions/workflows/controle.yml/badge.svg?branch=main)](https://github.com/RobTolboom/FinApp/actions/workflows/controle.yml)
[![Laatste release](https://img.shields.io/github/v/release/RobTolboom/FinApp?label=release&color=2f6f5e)](https://github.com/RobTolboom/FinApp/releases/latest)
[![Licentie: PolyForm Noncommercial 1.0.0](https://img.shields.io/badge/licentie-PolyForm%20Noncommercial%201.0.0-2f6f5e)](#licentie)
[![Python 3.9 of nieuwer](https://img.shields.io/badge/python-3.9%2B-2f6f5e)](#snel-starten-lokaal)

Lokaal overzicht van je uitgaven, vaste lasten, vermogen en hypotheek. Je
importeert bankafschriften, FinApp categoriseert de transacties en laat zien
waar je geld naartoe gaat. Alles draait op je eigen computer of NAS; er wordt
niets naar internet verstuurd.

![Het overzicht: uitgaven per maand per hoofdgroep met de inkomsten als lijn, de lopende maand licht, en gemiddelden per hoofdgroep](docs/img/overzicht.webp)

## Wat kan het

- Importeren van **CAMT.053-afschriften** (XML, exporteerbaar bij vrijwel elke
  Nederlandse bank) en **American Express CSV-exports**.
- Automatische categorisering in een vaste indeling van hoofdgroepen en
  categorieën, via herkenningsregels (`app/rules.py`), met eigen regels
  (Instellingen › Regels, met een testknop) en handmatige correcties per
  transactie of per tegenpartij.
- Terugkerende lasten herkennen, vakanties apart zetten, projecten toekennen.
- **Trends** over langere tijd: uitgaven, inkomsten en spaarpercentage als
  gemiddelde over 12 maanden, en per hoofdgroep de verandering ten opzichte
  van een jaar eerder.
- Een **jaaroverzicht** per kalenderjaar, met het maandritme naast het vorige
  jaar, de verschillen per hoofdgroep en wat je nodig hebt voor de aangifte.
- Saldo- en vermogensverloop, hypotheekdelen met rentewijzigingen.
- **Back-ups** downloaden en terugzetten vanuit de app.

![Vaste lasten: automatisch herkende posten per categorie, met bedrag per maand en per jaar](docs/img/vaste-lasten.webp)

![Trends: uitgaven en inkomsten als gemiddelde over 12 maanden, het spaarpercentage en kaartjes per hoofdgroep](docs/img/trends.webp)

![Jaaroverzicht: kerncijfers, het maandritme naast het vorige jaar en de verschillen per hoofdgroep](docs/img/jaaroverzicht.webp)

De schermafbeeldingen tonen verzonnen gegevens uit `tools/demo_data.py`:
12 maanden voor Overzicht en Vaste lasten, 36 maanden voor Trends en het
Jaaroverzicht. Van het Jaaroverzicht staat alleen het bovenste deel erin.

## Snel starten (lokaal)

Alleen Python 3.9 of nieuwer is nodig, zonder extra pakketten.

```bash
python3 app/app.py
```

De browser opent op `http://127.0.0.1:8765`. De database komt standaard in
`~/Library/Application Support/FinApp/` (macOS) of `~/.finapp/` (Linux).

Opties:

```bash
python3 app/app.py --port 8765 --db /pad/naar/finapp.db --no-browser
```

### Bijwerken en back-ups

Welke versie je draait, staat onder *Instellingen → Opslag*. Wat er in een
nieuwe versie veranderd is, staat op de pagina
[Releases](https://github.com/RobTolboom/FinApp/releases); zie ook
`docs/release.md`.

Een back-up van al je gegevens download je onder *Instellingen → Opslag*
met *Back-up downloaden*. Je krijgt een kopie van de database, bijvoorbeeld
`finapp-backup-2026-12-24-1405.db` (datum en tijd van het maken), die je
kunt bewaren terwijl FinApp gewoon blijft draaien. Het bestand bevat al je
financiële gegevens, met rekeningnummers en namen van tegenpartijen: deel
het niet en bewaar het niet onversleuteld in de cloud.

Vraagt een nieuwe versie van FinApp om een aanpassing van je database, dan
gebeurt dat vanzelf bij de eerstvolgende start. Vlak daarvoor maakt de app
een kopie naast de database, bijvoorbeeld
`finapp.backup-v1-20261115-203000.db`, en meldt in de terminal waar die
staat. Gaat het omzetten mis, dan blijft je database zoals hij was en
start de app niet.

Een back-up terugzetten doe je ook onder *Instellingen → Opslag*, met
*Bestand kiezen…*. De app controleert het bestand eerst en toont wat erin
staat naast wat er nu in FinApp staat; pas na *Terugzetten* worden alle
gegevens vervangen. Alles in de database komt uit de back-up: transacties,
imports, categorieën en keuzes, regels, labels, vakanties, vermogen,
hypotheek, het foutenlog en de instellingen in de app, zoals eigen
rekeningen en het woongebied. Je wachtwoord, de gebruikersnaam en de
manier waarop de app bereikbaar is (de omgevingsvariabelen) veranderen
niet. Een back-up van een oudere versie wordt daarbij omgezet; een back-up
van een nieuwere versie zet je pas terug na het bijwerken van FinApp.
Draait FinApp op het thuisnetwerk met `FINAPP_NO_PASSWORD=1`, dan kan elk
apparaat dat de app mag bereiken ook een back-up terugzetten.

Vlak voor het terugzetten bewaart de app een kopie van de huidige gegevens
naast de database, bijvoorbeeld
`finapp.backup-v2-20261224-140512-voor-terugzetten.db`, en toont waar die
staat. Heb je FinApp nog in een ander venster of op een ander apparaat
open, ververs dat dan: een wijziging vanuit een pagina van FinApp die nog
van vóór het terugzetten is, voert de app niet uit. Dat geldt ook na een
herstart van de app, bijvoorbeeld na het bijwerken. Een wijziging moet
daarom het token uit `/api/data` meesturen in de kop `X-FinApp-Generation`;
een verzoek zonder die kop voert de app niet uit, ook niet van een ander
programma.

#### Met de hand terugzetten

Bij een bestand groter dan 200 MiB, of als de app niet start:

1. Stop FinApp.
2. Zet `finapp.db` samen met een eventuele `finapp.db-wal`, `finapp.db-shm`
   en `finapp.db-journal` opzij, bijvoorbeeld in een eigen map. Die horen
   bij elkaar: los van elkaar kloppen ze niet.
3. Controleer dat de gekozen back-up niet leeg is (niet 0 bytes).
4. Zet een **kopie** van de back-up neer als `finapp.db` en bewaar het
   origineel.
5. In Docker: controleer dat de gebruiker van de container `finapp.db` en
   de map `data/` kan lezen en schrijven.
6. Start FinApp en controleer onder *Instellingen → Opslag* en in het
   overzicht de aantallen en de periode. Ruim pas daarna iets op.

Gebruik als back-up de download uit de app. Een `finapp.db` die je zelf
kopieert terwijl FinApp draait, kan recente wijzigingen missen: die staan
dan nog in `finapp.db-wal`. Bewerk je de database met een ander programma,
stop FinApp dan ook eerst. De app bewaart het laatst berekende overzicht en
merkt een wijziging buiten de app om niet altijd op.

De app gooit deze kopieën niet weg, ook die van vóór het terugzetten niet;
verwijder ze zelf uit de map van de database (bij Docker `data/`) als
alles goed werkt. Ze bevatten al je gegevens, dus behandel ze net als de
database zelf.

Een database die al is omgezet, werkt niet meer met een oudere versie van
de code. De app meldt dat bij het starten; werk dan de code bij.

## Draaien in Docker (bijvoorbeeld op een Synology NAS)

Bij elke release verschijnt een kant-en-klaar image op
`ghcr.io/robtolboom/finapp`, voor amd64 (zoals een Synology DS920+) en arm64
(ARM-NAS'en, een Raspberry Pi). Je hebt alleen `docker-compose.yml` en
`.env.example` uit deze repository nodig; git is niet nodig. De container
draait niet als root, schrijft alleen in de map `data/` en heeft een
healthcheck. Het image is er vanaf release 1.0.0; zie de pagina
[Releases](https://github.com/RobTolboom/FinApp/releases).

### Installeren

1. Maak een map voor FinApp met daarin een map `data/`, bijvoorbeeld
   `/volume1/docker/finapp/data` (op een Synology met File Station in de
   gedeelde map `docker`).
2. Zet `docker-compose.yml` in die map en kopieer `.env.example` naar `.env`.
   Via SSH:

   ```bash
   cd /volume1/docker/finapp
   curl -LO https://raw.githubusercontent.com/RobTolboom/FinApp/main/docker-compose.yml
   curl -L -o .env https://raw.githubusercontent.com/RobTolboom/FinApp/main/.env.example
   ```

3. Vul in `.env` een wachtwoord in bij `FINAPP_PASSWORD`. Zodra FinApp vanaf
   het thuisnetwerk bereikbaar is, start het niet zonder wachtwoord. Wie
   bewust zonder wachtwoord wil draaien, zet `FINAPP_NO_PASSWORD=1`.
4. Kies in `.env` als welke gebruiker de container draait, met `FINAPP_UID`
   en `FINAPP_GID` (standaard 1000). Op een Synology is dat je eigen
   DSM-gebruiker: typ `id` in een SSH-sessie, meestal is het `uid=1026` en
   `gid=100`. De database en de back-ups in `data/` zijn dan gewoon van jou.
   De map `data/` moet voor die gebruiker schrijfbaar zijn; een map die je
   zelf in File Station maakt, is dat al.
5. Heb je al een database, bijvoorbeeld van je Mac
   (`~/Library/Application Support/FinApp/finapp.db`), zet die dan als
   `data/finapp.db` neer.
6. Start FinApp: `docker compose up -d` in die map, of in Container Manager
   via *Project → Aanmaken* met die map en dit `docker-compose.yml`.

Open daarna `http://<ip-van-je-nas>:8765`. Start FinApp niet, kijk dan in
`docker compose logs`: een ontbrekend wachtwoord of een map `data/` zonder
schrijfrechten staat daar met wat je moet doen.

### Overstappen van een installatie met de map `app/`

Met de oude `docker-compose.yml` zette je de programmabestanden zelf in een
map `app/` naast `data/`, en draaide de container als root. Overstappen naar
het image:

1. Stop FinApp: `docker compose down` (of het project stoppen in Container
   Manager).
2. Vervang `docker-compose.yml` door de nieuwe en zet `FINAPP_UID` en
   `FINAPP_GID` in je `.env` (zie *Installeren*, stap 4). Je wachtwoord in
   `.env` blijft staan.
3. Maak de map `data/` van die gebruiker; de oude container schreef als root.
   Bijvoorbeeld voor uid 1026 en gid 100:

   ```bash
   cd /volume1/docker/finapp
   sudo chown -R 1026:100 data
   ```

4. Start FinApp: `docker compose up -d`. De map `app/` is daarna niet meer
   nodig; haal hem weg als alles werkt.

### Bijwerken

Met de hand, in de map van FinApp:

```bash
docker compose pull && docker compose up -d
```

**Automatisch**: maak in DSM een geplande taak (*Configuratiescherm →
Taakplanner → Maken → Geplande taak → Door gebruiker gedefinieerd script*),
als gebruiker `root`, bijvoorbeeld wekelijks, met als script:

```bash
cd /volume1/docker/finapp && docker compose pull && docker compose up -d
```

Een tool van anderen die containers bijwerkt kan ook; FinApp hangt er niet
van af. Vraagt een nieuwe versie om een omzetting van de database, dan maakt
de app vooraf vanzelf een back-up (zie *Bijwerken en back-ups*).

### Welke versie

| Tag in `FINAPP_IMAGE` | Wat je krijgt |
|---|---|
| `ghcr.io/robtolboom/finapp:1` (standaard) | Steeds de nieuwste versie 1.x. Veilig om automatisch bij te werken. |
| `ghcr.io/robtolboom/finapp:1.2.3` | Precies die versie; bijwerken doe je zelf door de tag te veranderen. |
| `ghcr.io/robtolboom/finapp:latest` | Afgeraden: gaat ook mee naar een nieuwe hoofdversie (2.0), waarbij je zelf iets moet doen. |

Komt er een versie 2, dan verschijnt er ook nog een laatste versie 1.x. Die
meldt in de app dat versie 2 er is en wat je moet doen om over te stappen.

### Teruggaan naar een vorige versie

1. Zet in `.env` de vorige versie vast, bijvoorbeeld
   `FINAPP_IMAGE=ghcr.io/robtolboom/finapp:1.0.0`.
2. Heeft de nieuwe versie de database omgezet (de releasetekst zegt het
   onder **Let op**), stop FinApp dan eerst en zet de back-up van vóór het
   omzetten terug (`data/finapp.backup-v<n>-<datum>-<tijd>.db`), zoals
   onder [Met de hand terugzetten](#met-de-hand-terugzetten): met
   `finapp.db-wal`, `-shm` en `-journal` opzij en een kopie van de back-up.
   Wat je na het bijwerken hebt ingevoerd, zit niet in die back-up.
3. Start FinApp: `docker compose up -d`.

### Controleren wat er draait

De versie en de codehash staan in de app onder *Instellingen → Opslag* en in
de eerste regel van `docker compose logs`. Zijn ze gelijk aan die bij de
release op GitHub, dan draait er precies de code van die release. Wat er in
een versie veranderd is, staat op de pagina
[Releases](https://github.com/RobTolboom/FinApp/releases), met **Let op** als
je zelf iets moet doen. Zie ook `docs/release.md`.

### Zelf bouwen

Vanuit een kloon van deze repository: `docker build -t finapp .`, en dan in
`.env` `FINAPP_IMAGE=finapp` en `docker compose up -d`. Bijwerken gaat dan
niet met `docker compose pull`, maar door opnieuw te bouwen. De app toont
dan *Ontwikkelversie*: een zelf gebouwd image hoort bij geen release.

### Ontwikkelversie (`:dev`)

Bij elke wijziging in `main` die de code raakt, verschijnt
`ghcr.io/robtolboom/finapp:dev`: de nieuwste stand, om te testen vóór een
release. **Niet voor dagelijks gebruik.** Een ontwikkelversie kan onaf zijn,
en zet ze je database om voor een wijziging die nog in geen release zit,
dan werkt die database daarna niet meer met de releaseversie. Test daarom
alleen met een **kopie** van je database, in een eigen map, naast je
gewone FinApp:

1. Maak een map, bijvoorbeeld `/volume1/docker/finapp-dev`, met daarin
   `data/`, `docker-compose.yml` en `.env` zoals bij *Installeren*.
2. Zet in `docker-compose.yml` `container_name: finapp-dev` en de poort op
   `"8766:8765"` (8765 is je gewone FinApp).
3. Zet in `.env` `FINAPP_IMAGE=ghcr.io/robtolboom/finapp:dev`, naast het
   wachtwoord en `FINAPP_UID`/`FINAPP_GID`.
4. Kopieer je database naar `data/finapp.db` en maak de kopie van die
   gebruiker (`sudo chown <uid>:<gid> data/finapp.db`). Stop je gewone
   FinApp tijdens het kopiëren (`docker compose stop` in die map, daarna
   `docker compose start`): een kopie van een database waarin net
   geschreven wordt, kan half zijn.
5. Start met `docker compose pull && docker compose up -d` en open
   `http://<ip-van-je-nas>:8766`.

De app toont onder *Instellingen → Opslag* en bij het starten
*Ontwikkelversie (abc1234)*, met de commit waaruit het image is gebouwd.
`:dev` staat in hetzelfde openbare package als de releases, maar
`1`, `X.Y` en `latest` wijzen er nooit naar.

### Omgevingsvariabelen

| Variabele              | Betekenis                                                     |
|------------------------|---------------------------------------------------------------|
| `FINAPP_DB`            | Pad naar de SQLite-database (`/data/finapp.db` in Docker)     |
| `FINAPP_HOST`          | Adres om op te luisteren (`0.0.0.0` in Docker)                |
| `FINAPP_PORT`          | Poort (standaard 8765)                                        |
| `FINAPP_PASSWORD`      | Wachtwoord voor inloggen; verplicht op het thuisnetwerk       |
| `FINAPP_NO_PASSWORD`   | `1`: bewust zonder wachtwoord draaien op het thuisnetwerk     |
| `FINAPP_USER`          | Gebruikersnaam bij `FINAPP_PASSWORD` (standaard `finapp`)     |
| `FINAPP_ALLOWED_HOSTS` | Extra toegestane hostnamen, kommagescheiden                   |
| `FINAPP_UID`, `FINAPP_GID` | Alleen in `docker-compose.yml`: als welke gebruiker de container draait (standaard 1000) |
| `FINAPP_IMAGE`         | Alleen in `docker-compose.yml`: welk image (standaard `ghcr.io/robtolboom/finapp:1`) |

## Projectstructuur

```
app/
  app.py        HTTP-server, database-schema en API
  engine.py     categorisering en analyses
  parsers.py    CAMT.053- en Amex-parsers
  mortgage.py   hypotheekberekeningen
  rules.py      hoofdgroepen, categorieën en herkenningsregels
  static/       frontend (index.html, app.js, style.css)
data/           je database (staat in .gitignore)
Dockerfile      het image op ghcr.io/robtolboom/finapp
docker-compose.yml
```

## Samen ontwikkelen

Zie `CONTRIBUTING.md` voor de werkwijze (branches, pull requests,
ontwerpprincipes) en vooral de regel dat er nooit persoonlijke gegevens in de
repository komen. Problemen en ideeën: open een issue.

## Licentie

FinApp is beschikbaar onder de [PolyForm Noncommercial 1.0.0](https://polyformproject.org/licenses/noncommercial/1.0.0)-licentie,
zie `LICENSE`. In het kort:

- Je mag de code lezen, de app installeren, draaien en aanpassen voor
  persoonlijk en ander niet-commercieel gebruik, en de software delen zolang
  deze licentie meegaat.
- Commercieel gebruik door anderen is niet toegestaan: niet verkopen, niet
  als betaalde dienst aanbieden, niet verwerken in een commercieel product.
- De FinApp-ontwikkelaars houden het recht om de software zelf tegen betaling
  of tegen een donatie aan te bieden, bijvoorbeeld als kant-en-klare
  applicatie voor wie niet met code wil werken.

Bijdragen zijn welkom; zie `CONTRIBUTING.md` voor de voorwaarden.
