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
`.js`, `.css`), die de app bij het starten zelf berekent. Hij hoort dus bij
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

3. **Release op GitHub**: *Releases → Draft a new release*, tag `vX.Y.Z`,
   als *Target* **de commit van de release-PR** (niet zomaar de nieuwste
   `main`: is er na de release-PR nog iets in `app/` gemerged, dan klopt de
   codehash in de releasetekst anders niet), titel `FinApp X.Y.Z`, en de
   herschreven releasetekst.

4. **Controleren** op de computer of NAS waar FinApp draait: na bijwerken en
   herstarten moeten versie en codehash in de app gelijk zijn aan die in de
   release.

**De eerste release (`1.0.0`)** heeft geen release-PR: `app/version.py`
staat al op `1.0.0`. Draai `python3 tools/release.py` op de commit die de
release wordt, en zet de tag in stap 3 op diezelfde commit.

Het publiceren van een Docker-image bij een release volgt in een volgende
stap; zie `docs/plans/2026-12-05-releases-en-docker.md`.
