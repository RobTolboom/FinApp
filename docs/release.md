# Versies en releases

FinApp heeft een versienummer, bijvoorbeeld `1.2.0`, en een codehash. Beide
staan in de app onder *Instellingen → Opslag* en in de terminal (of in
`docker compose logs`) bij het starten:

```
FinApp 1.2.0, codehash 3f9a…
```

Wat er in een versie veranderd is, staat op de pagina
[Releases](https://github.com/RobTolboom/FinApp/releases); de app linkt
ernaar onder *Instellingen → Opslag*.

## Versienummer

De versie staat in `app/version.py` en volgt
[Semantic Versioning](https://semver.org/lang/nl/): `MAJOR.MINOR.PATCH`.

| Deel | Wanneer omhoog | Voorbeeld |
|---|---|---|
| Patch | Alleen fouten opgelost | `1.2.0` → `1.2.1` |
| Minor | Nieuwe functies, **of een omzetting van de database** | `1.2.1` → `1.3.0` |
| Major | Een wijziging waarbij je zelf iets moet doen, zoals een andere map of een nieuwe verplichte instelling | `1.3.0` → `2.0.0` |

Een omzetting van de database is een minor-versie: ze voegt alleen toe,
heeft een test, de app maakt vooraf vanzelf een back-up en start niet als
het omzetten mislukt. Zie *Bijwerken en back-ups* in de `README.md`.

### Een nieuwe hoofdversie

Wie het Docker-image gebruikt, staat standaard op de tag `1`: steeds de
nieuwste versie 1.x, maar nooit vanzelf 2.0 (zie *Docker-image*). De app
kijkt niet op internet, dus zonder meer merkt zo iemand niet dat er een
versie 2 is. Daarom geldt: **bij een release `2.0.0` komt er ook een laatste
patch `1.x.y`**, met in de app een melding dat versie 2 er is en wat je moet
doen om over te stappen (of een verwijzing naar die uitleg op de pagina
*Releases*). De melding zit in de code zelf; de app haalt niets op. Zo gaat
het ook bij elke volgende hoofdversie.

### Versie van de app en schemaversie van de database

Dat zijn twee verschillende nummers:

- de **versie van de app** (`1.2.0`) zegt welke code er draait;
- de **schemaversie** van de database (`PRAGMA user_version`, een heel getal)
  zegt hoe de database is opgebouwd. Ze gaat alleen omhoog als een nieuwe
  versie van de app de database omzet.

Een database die een nieuwere versie heeft omgezet, werkt niet meer met een
oudere versie van de app. Teruggaan kan alleen met de back-up van vóór het
omzetten. De releasetekst zegt het onder **Let op** als een versie de
database omzet.

## Codehash

De codehash is een SHA-256 over de codebestanden in `app/` (`.py`, `.html`,
`.js`, `.css`, `.svg`), die de app bij het starten zelf berekent. Hij hoort dus bij
de code waarmee FinApp is gestart: werk je de bestanden bij zonder te
herstarten, dan krijgt de browser al de nieuwe schermen terwijl de hash nog
de oude is. Herstart FinApp na bijwerken (in Docker zit de code in het
image en gebeurt dat vanzelf). Is de hash in de
app gelijk aan die bij de release op GitHub, dan draait er precies de code
van die release. Een andere hash betekent dat er iets anders draait: een
ontwikkelversie van `main`, een aangepast bestand, of een kopie met andere
regeleinden (bijvoorbeeld een git-kloon op Windows).

Niet meegeteld: andere bestanden (een `.orig`, een kopie van de database,
de `.pyc`-bestanden in `__pycache__`) en mappen en bestanden die met `.`,
`@` of `#` beginnen, zoals `.git`, `.DS_Store` en wat een Synology aanmaakt
(`@eaDir`, `#recycle`). Is een bestand niet te lezen, dan toont de app
*onbekend* en start ze gewoon. `tools/release.py` weigert als er
codebestanden in `app/` staan die niet in git staan, bijvoorbeeld in een
genegeerde map als `app/venv/`.

## Releasetekst = changelog

Er is geen apart `CHANGELOG.md`: de tekst bij elke release op GitHub ís de
changelog. Wie FinApp via het Docker-image gebruikt, ziet de repository
nooit; de pagina *Releases* is voor hen de plek om te zien wat er veranderd
is. Daarom heeft elke release een tekst, voor gebruikers geschreven:

- **in gewone taal**: niet `fix: Amex-bedragen met komma parsen (#55)`, maar
  "Bedragen in een Amex-export met een komma worden nu goed gelezen.";
- met de kopjes **Nieuw** en **Opgelost**; wat alleen ontwikkelaars raakt
  (*Overig*) mag kort of weg;
- met **Let op** bovenaan zodra je als gebruiker iets moet weten of doen:
  een omzetting van de database, een major-versie, een nieuwe instelling;
- met onderaan de schemaversie en de codehash.

`tools/release.py` maakt een concept met die opbouw uit de commits; daarin
staat **Let op** al bij een omzetting van de database of een major-versie.

## Een release maken

Alleen de eigenaar van de repository besluit over een release en maakt de
tag en de release. Claude stelt de releasetekst op, maar maakt zelf geen
tags of releases. `tools/release.py` weigert als er in `app/` iets niet
gecommit is, zodat de codehash die van de getagde code is.

1. **Release-PR.** Op een branch `chore/release-X.Y.Z`, vanaf een
   bijgewerkte `main`, met de tags van GitHub opgehaald (een tag die op
   GitHub is gemaakt, staat anders nog niet lokaal):

   ```bash
   git fetch --tags origin
   python3 tools/release.py --versie X.Y.Z
   ```

   Dat zet de versie in `app/version.py` (een lagere of gelijke versie
   wordt geweigerd) en toont direct een concept voor de releasetekst met de
   nieuwe versie: wat er sinds de vorige tag is veranderd, of de database
   wordt omgezet, en de codehash die de release krijgt. Kies de versie met
   de tabel hierboven. Commit als `chore: release X.Y.Z`, open een pull
   request en herschrijf het concept in gewone taal (zie hierboven).

2. **Na de merge**: zoek de commit van de release-PR op `main` (de
   squash-commit `chore: release X.Y.Z`) en controleer op die commit:

   ```bash
   git switch --detach <commit>
   python3 tools/release.py
   git switch main
   ```

   Versie en codehash moeten gelijk zijn aan die in de tekst uit stap 1.

3. **Release op GitHub als prerelease**: *Releases → Draft a new release*,
   tag `vX.Y.Z`, als *Target* **de commit van de release-PR** (niet zomaar
   de nieuwste `main`: is er na de release-PR nog iets in `app/` gemerged,
   dan klopt de codehash in de releasetekst anders niet), titel
   `FinApp X.Y.Z`, de herschreven releasetekst, en **Set as a pre-release**
   aangevinkt. De workflow *Release* bouwt dan het image `X.Y.Z` (zie
   *Docker-image*); controleer dat die run groen is en dat de codehash in
   zijn log gelijk is aan die in de releasetekst.

   **De eerste keer**: maak daarna op GitHub het package `finapp`
   **openbaar** (*Packages → finapp → Package settings → Change
   visibility*). GHCR maakt een nieuw package eerst privé, en dan kan de NAS
   het niet ophalen zonder in te loggen. Dat hoeft maar één keer; zolang de
   release een prerelease is, bestaat alleen de tag `X.Y.Z`.

4. **Testen** op je eigen NAS met de vaste tag. Zet in `.env`

   ```
   FINAPP_IMAGE=ghcr.io/robtolboom/finapp:X.Y.Z
   ```

   en draai `docker compose pull && docker compose up -d`. Versie en
   codehash in de app moeten gelijk zijn aan die in de release. **Laat
   `FINAPP_IMAGE` staan tot na stap 5**: `1` wijst nog naar de vorige
   versie, en heeft de nieuwe versie de database omgezet, dan weigert die
   vorige versie haar. Met de regel erin werkt ook de geplande taak gewoon
   met `X.Y.Z`.

5. **De release gewoon maken**: *Edit release*, **Set as a pre-release** uit,
   *Update release*. De workflow verplaatst dan de tags `X`, `X.Y` en
   `latest`, en pas dan krijgen gebruikers op `1` de nieuwe versie.
   Controleer dat ook die run groen is. Haal daarna de regel
   `FINAPP_IMAGE` op je NAS weer weg; `1` wijst nu naar `X.Y.Z`.

6. **Canvas bijwerken**: op het ontwerpcanvas *FinApp – Schermen*, pagina
   *Ontwikkelversie (main)*, krijgen de schermen met *– na …* in de titel
   het nieuwe versienummer, bijvoorbeeld *Instellingen – Opslag – X.Y.Z*,
   en de notitie bovenaan noemt de release. Zie `docs/ui/ontwerpcanvas.md`.

**De eerste release (`1.0.0`)** heeft geen release-PR: `app/version.py`
staat al op `1.0.0`. Draai `python3 tools/release.py` op de commit die de
release wordt, en zet de tag in stap 3 op diezelfde commit.

## Docker-image

Bij elke gepubliceerde release bouwt de workflow *Release*
(`.github/workflows/release.yml`) het image op `ghcr.io/robtolboom/finapp`,
voor amd64 en arm64, ieder op een eigen runner. Eerst controleert hij dat de
tag de vorm `vX.Y.Z` heeft en gelijk is aan `VERSION` in `app/version.py`,
dat `tools/privacy_check.py` slaagt en dat `tools/docker_check.sh` op elk
platform slaagt. Zijn log toont de codehash van de getagde code. Het bouwen
zelf staat in `.github/workflows/image.yml`, dat ook het ontwikkelimage
`:dev` maakt (zie hieronder); de gedeelde shell staat in `tools/ghcr.sh`.

| Tag | Waar hij naar wijst | Wanneer |
|---|---|---|
| `X.Y.Z` | Precies die versie | Bij elke release, ook een prerelease |
| `X.Y` | De hoogste gewone release in `X.Y.*` | Zodra de release gewoon is |
| `X` | De hoogste gewone release in `X.*` | Zodra de release gewoon is |
| `latest` | De hoogste gewone release | Zodra de release gewoon is |

Een tag gaat **nooit naar een lagere versie**. Een patch op een oudere lijn,
bijvoorbeeld `1.0.1` na `1.1.0`, krijgt alleen `1.0.1` en `1.0`; `1` en
`latest` blijven op `1.1.0`. Anders zou een NAS die automatisch bijwerkt een
versie krijgen die een al omgezette database weigert. Prereleases en
concepten tellen niet mee. `tools/release_tags.py` rekent dit uit, met tests
in `tests/test_release_tags.py`.

Een vaste versie verandert nooit meer: bestaat `X.Y.Z` al met een andere
commit, bijvoorbeeld omdat een release opnieuw is gemaakt met de tag op
andere code, dan weigert de workflow. Maak in dat geval een nieuwe
patch-versie. Bestaat `X.Y.Z` al met dezelfde commit, bijvoorbeeld bij het
opnieuw draaien van een run, dan wordt het niet opnieuw gebouwd; alleen de
tags worden dan nog verplaatst.

Wordt een release gewoon gemaakt terwijl de build nog loopt, dan wacht de
workflow hoogstens 30 minuten op het image `X.Y.Z`. Komt het er niet,
bijvoorbeeld omdat de build van de prerelease mislukte, dan wordt die run
rood en zijn de tags niet verplaatst. Wat dan:

- **Een tijdelijke storing** (runner, netwerk, GHCR): draai eerst de
  mislukte run voor `published` opnieuw (*Re-run failed jobs*), daarna die
  voor `released`.
- **Een fout in de code of het `Dockerfile`**: opnieuw draaien helpt niet,
  want een run gebruikt altijd de commit van de tag. Los de fout op en maak
  een nieuwe patch-versie. Zolang die er niet is, blijven `X`, `X.Y` en
  `latest` op de vorige versie met een image staan; ze gaan niet naar een
  lagere versie die wel een image heeft. De nieuwe patch neemt ze mee.
- **Direct een gewone release** (zonder prerelease) geeft twee runs
  tegelijk. Staat de runner voor arm64 lang in de wachtrij, dan kan de run
  voor `released` na 30 minuten rood worden terwijl die voor `published`
  de tags daarna toch verplaatst. Is de run voor `published` groen, dan is
  er niets mis.

**Ontwikkelimage `:dev`.** Bij elke wijziging in `main` die de code of het
image raakt, bouwt de workflow *Ontwikkelversie* (`.github/workflows/dev.yml`)
`ghcr.io/robtolboom/finapp:dev`, ook met de hand te starten (alleen vanaf
`main`). Het heeft niets met releases te maken: `:dev` wordt elke keer
overschreven, *Tags verplaatsen* kijkt er niet naar, en `1`, `X.Y` en
`latest` wijzen er nooit naar. De app toont *Ontwikkelversie (abc1234)*.
Alleen om te testen, op een kopie van de database; zie de README. Een
oude run die opnieuw wordt gedraaid, zet `:dev` niet terug: de tag gaat
alleen naar een nieuwere commit. Elke build laat de vorige `:dev` zonder
tag achter op GHCR; die blijven voorlopig staan (een openbaar package kost
geen opslag) en zijn met de hand op te ruimen via de pagina van het
package.

**Basisimage bijwerken.** Het `Dockerfile` zet `python:3.12-slim` vast op een
digest, zodat een release niet ongemerkt een ander basisimage krijgt. Kijk
bij elke release of er een nieuwere is:

```bash
docker buildx imagetools inspect python:3.12-slim
```

Neem de digest van de index voor alle platforms (bovenaan, *Digest*), niet
die van één platform. Is hij anders dan in het `Dockerfile`, werk hem dan
bij in een pull request vóór de release-PR. Beveiligingsupdates in het
basisimage zijn een reden voor een patch-release.
