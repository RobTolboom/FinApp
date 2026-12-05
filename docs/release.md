# Versies en releases

FinApp heeft een versienummer, bijvoorbeeld `1.2.0`, en een codehash. Beide
staan in de app onder *Instellingen → Opslag* en in de terminal (of in
`docker compose logs`) bij het starten:

```
FinApp 1.2.0, codehash 3f9a…
```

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
omzetten. De releasetekst zegt het als een versie de database omzet.

## Codehash

De codehash is een SHA-256 over alle bestanden in `app/`, die de app bij het
starten zelf berekent. Is de hash in de app gelijk aan die bij de release op
GitHub, dan draait er precies de code van die release. Een andere hash
betekent dat er iets anders draait: een ontwikkelversie van `main`, een
aangepast bestand, of een kopie met andere regeleinden (bijvoorbeeld een
git-kloon op Windows).

Uitgesloten: `__pycache__`, gecompileerde Python (`.pyc`) en verborgen
bestanden zoals `.DS_Store`.

## Een release maken

Alleen de eigenaar van de repository besluit over een release en maakt de
tag en de release. Claude stelt de releasetekst op, maar maakt zelf geen
tags of releases.

1. **Releasetekst opstellen.** Op een bijgewerkte `main`:

   ```bash
   python3 tools/release.py
   ```

   Dat geeft een concept met de versie, de codehash, of de database wordt
   omgezet, en de commits sinds de vorige tag, ingedeeld in *Nieuw*,
   *Opgelost* en *Overig*. Bepaal daarmee de nieuwe versie.

2. **Release-PR.** Op een branch `chore/release-X.Y.Z`:

   ```bash
   python3 tools/release.py --versie X.Y.Z
   ```

   Commit dit als `chore: release X.Y.Z` en open een pull request. Het
   script weigert een versie die niet hoger is dan de huidige.

3. **Na de merge** op GitHub: *Releases → Draft a new release*, tag
   `vX.Y.Z` op `main`, titel `FinApp X.Y.Z`, en als tekst het concept uit
   stap 1. Draai `python3 tools/release.py` nog een keer op de bijgewerkte
   `main`: de codehash moet nu die van de release zijn.

4. **Controleren** op de computer of NAS waar FinApp draait: na bijwerken en
   herstarten moeten versie en codehash in de app gelijk zijn aan die in de
   release.

Het publiceren van een Docker-image bij een release volgt in een volgende
stap; zie `docs/plans/2026-12-05-releases-en-docker.md`.
