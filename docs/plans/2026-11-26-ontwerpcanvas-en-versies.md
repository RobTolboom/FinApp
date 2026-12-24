# Ontwerpcanvas voor schermen en een versienummer voor de app

Datum: 2026-11-26
Branch: `ccr-48fe9574-w6o29d` (deel 1, PR #74)
Status: deel 1 in uitvoering (PR #74); canvas aangemaakt en Productie gevuld
op 2026-12-03 (taak 4). Deel 2 is overgenomen door
`docs/plans/2026-12-05-releases-en-docker.md`; zie de opmerking bij *Deel 2*.
Issue: #73

## In het kort

In een ander project van een van de bijdragers wordt op twee manieren
gewerkt die in FinApp ontbreken:

1. **Schermen eerst ontwerpen op een canvas.** Een grotere wijziging aan een
   scherm wordt eerst getekend op een gedeeld ontwerpcanvas op claude.ai.
   Daar kun je zelf teksten aanpassen, blokken verschuiven en opmerkingen
   plaatsen, in plaats van alles in woorden te beschrijven. Pas als het
   ontwerp klaar is, komt er een issue, een plan en een pull request.
2. **Elke versie van de app heeft een nummer en een vingerafdruk.** In de app
   staat welke versie er draait (bijvoorbeeld *0.3.0*) en een codehash, een
   controlegetal over alle programmabestanden. Na elke merge volgt een
   release op GitHub met hetzelfde nummer en dezelfde hash. Zo zie je op de
   NAS in één oogopslag of daar de nieuwste code staat, en welk scherm in
   welke versie veranderde.

Dit plan beschrijft hoe we beide naar FinApp halen, aangepast aan wat FinApp
is: een app voor een breed scherm, op de eigen computer of NAS, zonder
service worker en met meerdere bijdragers.

## Open issues nagelopen

| Issue | Relatie |
|---|---|
| #23 Mobiele weergave | Geraakt: het eerste grotere UI-werk dat via het canvas loopt. Zie #23 |
| #24 Startwizard | Geraakt: nieuw scherm, kandidaat voor het canvas. Zie #24 |
| #44 Bediening met het toetsenbord | Geraakt: het canvas is visueel; toegankelijkheid blijft in de code en de review. Zie #44 |
| #72 Laatste label van de vermogensgrafiek afgekapt | Klein schermpunt, geen canvas nodig (zie *Regels*). Zie #72 |
| #42 Geautomatiseerde tests | Geraakt: de tests voor `tools/release.py` zijn de eerste geautomatiseerde test in CI. Zie #42 |
| #50 Regels-editor, #41 vaste namen in teksten | Geraakt: toekomstige schermen die op het canvas beginnen |

Geen van deze issues gaat dicht met dit werk. Het plan sluit alleen het nog
aan te maken issue voor deze werkwijze.

## Doel

- Grotere UI-wijzigingen en nieuwe schermen worden ontworpen op één canvas
  *FinApp – Schermen*, met een vaste ronde van voorstel tot productie.
- Het canvas toont altijd de schermen zoals ze op `main` staan, met per
  scherm de versie waarin het voor het laatst veranderde.
- De app heeft een versienummer en een codehash, zichtbaar in de app en in
  de terminal bij het starten, en gelijk aan de release op GitHub.
- Na elke merge die `app/` wijzigt, geeft Claude de releasetekst; de
  eigenaar maakt de release.

## Wat we uit dat project overnemen, en wat niet

| Ander project | FinApp |
|---|---|
| Eén canvas met pagina's Productie, Voorstellen, Archief | Overnemen: *FinApp – Schermen*, dezelfde drie pagina's |
| Telefoonmaat 390 × 844 | Laptopmaat 1280 × 800 als hoofdmaat (de app is breed, `max-width: 1240px`); 390 × 844 alleen voor #23 |
| Schermen per lint-tabblad | Per tabblad uit `index.html` (Overzicht, Trends, Projecten, Vermogen, Vaste lasten, Transacties, Importeren, Instellingen) en per subtabblad van Instellingen |
| Alleen verzonnen gegevens | Overnemen; de gegevens komen uit `tools/demo_data.py` (IBAN's `NL00…`, *Demo Gebruiker*) |
| Canvas privé, link niet in de repository | Overnemen. De artifact-link in het plan *woongebied* is op 2026-12-05 weggehaald; plannen noemen alleen de naam van het canvas |
| `VERSION` en `CODE_HASH` in `app/sw.js`, bijgewerkt door `tools/release.py` | Overnemen zonder service worker: `VERSION` en `CODE_HASH` in een nieuw bestand `app/version.py` |
| Pre-commit-hook die `sw.js` bijwerkt | Overnemen als optie: `.githooks/pre-commit` die `release.py --check` draait |
| Release via tag `vX.Y.Z`, `pages.yml` publiceert | Alleen de release met tag; er is niets te publiceren. Geen nieuwe workflow, wel een stap in `controle.yml` |
| *Meer → Over deze app* | *Instellingen → Over FinApp* (nieuw subtabblad of blok), plus een regel in de terminal bij het starten |

## Omvang

### Deel 1: werkwijze met het canvas (alleen documentatie)

- Nieuw: `docs/ui/ontwerpcanvas.md`, naar het voorbeeld van dat project: het
  canvas, de pagina's, de maten, de stijlbronnen (`app/static/style.css`,
  teksten in `app/static/app.js`), de regels en de ronde (voorstel,
  opmerkingen, vastleggen, bouwen en bijhouden, na de merge).
- `CLAUDE.md` §2: een kopje *UI-ontwerp* met de verwijzing naar dat document,
  en de afspraak dat Claude in een PR die de UI raakt het voorstel op het
  canvas gelijk houdt aan de code.
- `.github/ISSUE_TEMPLATE/`: een formulier *Schermpunt* (label `ui`) voor
  kleine punten, en het label `ui` op GitHub (eigenaar).
- `.github/pull_request_template.md`: een regel *Geraakte schermen op het
  canvas*.
- Eenmalig, buiten de repository: het canvas aanmaken en de pagina Productie
  vullen met alle schermen van `main`, gemaakt uit de echte app met een
  wegwerpdatabase en de demogegevens. Het hulpscript daarvoor (Playwright)
  blijft buiten de repository, net als in dat project.

### Deel 2: versienummer en codehash (code)

> **Overgenomen** door `docs/plans/2026-12-05-releases-en-docker.md`, dat
> ook een Docker-image en een release-workflow omvat. Daar gelden de
> besluiten van 2026-12-05: een release komt er wanneer de eigenaar daartoe
> besluit (niet na elke merge), een omzetting van de database is een
> minor-versie, en er komt een image voor amd64 en arm64. De tekst hieronder
> blijft staan als achtergrond.

- Nieuw: `app/version.py` met alleen `VERSION` en `CODE_HASH`, geschreven
  door het script en niet met de hand.
- Nieuw: `tools/release.py` (standaardbibliotheek): berekent de SHA-256 van
  elk bestand onder `app/` behalve `version.py`, en daaruit de codehash over
  `finapp <versie>\n` plus een regel `<sha256>  <pad>` per bestand,
  gesorteerd. Opties: zonder argument (hash bijwerken), `--versie X.Y.Z`,
  `--check` (faalt als `version.py` niet klopt).
- `app/app.py`: versie en codehash in `/api/data` en in de startregel in de
  terminal ("FinApp 0.1.0, codehash 1a2b3c4d…").
- `app/static/app.js`: versie en verkorte codehash onder *Instellingen*,
  met de volledige hash bij aanwijzen of uitklappen.
- `controle.yml`: een stap `python3 tools/release.py --check` in de job
  Python, en de tests van `tools/release.py` (`tests/test_release.py`,
  `unittest`).
- `.githooks/pre-commit` als hulpmiddel, eenmalig aan te zetten met
  `git config core.hooksPath .githooks` (zie *Besluiten*).
- Nieuw: `docs/release.md`: wat een versie is (SemVer: patch voor fixes,
  minor voor functies, major bij een schema- of gedragsbreuk), hoe je een
  release maakt (*Releases → Draft a new release*, tag `vX.Y.Z` op `main`,
  codehash in de notities) en hoe je op de NAS controleert wat er draait.
- `CLAUDE.md` §2 en §3: `release.py` na elke wijziging in `app/`, en na de
  merge de releasetekst door Claude. Claude maakt zelf geen tags of
  releases.
- `README.md`: bij *Bijwerken* een zin over het versienummer in de app.

Het **schemaversienummer** (`PRAGMA user_version`) blijft los van het
appversienummer. `docs/release.md` legt het verschil uit; de releasetekst
noemt het als een versie de database omzet.

Buiten de omvang: automatisch bijwerken op de NAS, een Docker-image (#25),
een changelog-bestand (de releases op GitHub zijn de changelog).

## Taken

1. Besluiten van de eigenaar ophalen (zie *Te beslissen*).
2. Issue aanmaken met de tekst onderaan (na akkoord).
3. PR 1 (`docs/ontwerpcanvas`): deel 1, alleen documentatie en het
   issueformulier.
4. Canvas aanmaken op het account van de eigenaar, delen met bewerkrechten, en
   Productie vullen met de huidige schermen (versie *0.1.0* in de titels,
   als het canvas na PR 2 komt; anders zonder versie en na PR 2 bijwerken).
5. PR 2 (`feat/versienummer`): deel 2, met versie `0.1.0`.
6. Na de merge van PR 2: releasetekst door Claude, release `v0.1.0` door de
   eigenaar, controle op de NAS (`docker compose restart`, versie in de app).
7. Eerste proef van de ronde met een echt UI-issue, bijvoorbeeld #23 of #72.

## Besluiten (2026-11-28)

- **Canvas op het account van de eigenaar** (van de repository). De eigenaar maakt
  het canvas aan of laat het aanmaken in een eigen sessie, en deelt het met
  **bewerkrechten** met wie aan de UI werkt. Een Claude-sessie van een
  andere bijdrager vindt het canvas dan op naam onder de met hem of haar
  gedeelde artifacts, niet onder de eigen artifacts; `ontwerpcanvas.md`
  noemt dat. Zonder bewerkrechten kan zo'n sessie alleen lezen en maakt ze
  geen voorstellen op het canvas.
- **Maat** 1280 × 800; 390 × 844 alleen voor schermen van #23.
- **Eerste versie** `0.1.0`.
- **Pre-commit-hook als hulpmiddel**, de controle in CI is de echte
  controle. Een hook in `.githooks/` werkt pas na
  `git config core.hooksPath .githooks` in elke checkout; git zet hem niet
  vanzelf aan. Daarom:
  - CI (`release.py --check`) maakt een PR met een verouderde
    `app/version.py` rood;
  - de hook werkt `version.py` bij en stopt de commit, zodat je de
    wijziging ziet en toevoegt voordat je pusht;
  - `CLAUDE.md` §2 vraagt de hook aan te zetten bij het begin van een
    sessie, `CONTRIBUTING.md` raadt hem aan;
  - de hook zoekt `python3`, `py` en `python` (Windows) en gebruikt alleen
    `sh`, dat Git voor Windows meelevert.
- **Label `ui` en formulier *Schermpunt***: voor kleine punten aan een
  scherm (een tekst, een knop, een uitlijning, zoals #72) die geen
  canvasronde nodig hebben. Het formulier zet het label vanzelf. `akkoord`
  en `bespreken` blijven ernaast: zij zeggen of iets besloten is, `ui` zegt
  waar het over gaat. Het label maakt de eigenaar aan op GitHub.

## Risico's

| Risico | Maatregel |
|---|---|
| Echte gegevens op het canvas of in schermafbeeldingen | Alleen de demogegevens uit `tools/demo_data.py`, een wegwerpdatabase (`/tmp/finapp-test.db`) en de regel uit `CLAUDE.md` §1 *Nooit* in `ontwerpcanvas.md` |
| Canvas loopt achter op `main` | Versie in de titel per scherm; vergelijken met de versie in de app; bijwerken is een vaste stap na elke merge |
| Canvas wordt een tweede bron van waarheid | Het canvas is een referentie, geen code; wat in de app komt gaat via issue, plan en PR |
| Bijdragers zonder toegang tot het canvas | Besluit over account en delen; het issue beschrijft het ontwerp altijd ook in tekst |
| Versie vergeten op te hogen | `release.py --check` in CI; de PR-sjabloon vraagt om de versie |
| Verwarring tussen appversie en schemaversie | Uitleg in `docs/release.md`; aparte regel in de releasetekst |
| Hash verschilt tussen Windows, macOS en Linux door regeleinden | Hashen over de bytes zoals git ze uitcheckt; `.gitattributes` met `* text=auto eol=lf` voor `app/` (apart vragen: dit raakt alle bestanden) |

## Acceptatiecriteria

- `docs/ui/ontwerpcanvas.md` staat op `main` en `CLAUDE.md` verwijst ernaar.
- Het canvas *FinApp – Schermen* bestaat met Productie, Voorstellen en
  Archief; Productie toont elk tabblad en elk subtabblad van Instellingen
  met demogegevens en de versie in de titel.
- `python3 tools/release.py --check` slaagt op `main` en faalt na een
  wijziging in `app/` zonder `release.py`; CI controleert dat.
- De app toont onder Instellingen dezelfde versie en codehash als de
  terminal bij het starten en als `app/version.py`.
- `tests/test_release.py` draait in CI op Python 3.9 en 3.12.
- Release `v0.1.0` bestaat met de codehash in de notities; op de NAS is na
  een herstart dezelfde versie te zien.
- Een eerste UI-issue heeft de ronde doorlopen: voorstel, opmerkingen,
  issue, PR met de geraakte schermen, en na de merge het scherm op
  Productie vervangen.

## Tekst voor het issue

Formulier *Idee of wens*, label `enhancement`.

**Titel**: Werkwijze: schermen ontwerpen op een canvas en een versienummer
voor de app

**Welk probleem lost het op?**
Een wijziging aan een scherm beschrijven we nu in woorden in een issue. Dat
is omslachtig en leidt tot misverstanden over hoe iets eruit moet zien. Ook
heeft de app geen versienummer: op de NAS is niet te zien welke code er
draait, en bij een melding weten we niet in welke versie iets veranderde.

**Wat stel je voor?**
1. Een ontwerpcanvas *FinApp – Schermen* (privé, op claude.ai, op het
   account van de eigenaar en gedeeld met wie aan de UI werkt) met de
   schermen zoals ze op `main` staan, een pagina voor voorstellen en een
   archief. Grotere UI-wijzigingen worden daar eerst ontworpen en
   besproken; daarna volgen issue, plan en pull request zoals altijd. Alleen
   verzonnen gegevens uit `tools/demo_data.py`.
2. Een versienummer en een codehash in de app (onder Instellingen en bij het
   starten in de terminal), bijgehouden met `tools/release.py` en
   gecontroleerd in CI. Na elke merge die de app wijzigt een release op
   GitHub met hetzelfde nummer en dezelfde hash.

Beide zijn overgenomen uit een ander project waar dit goed werkt. Plan:
`docs/plans/2026-11-26-ontwerpcanvas-en-versies.md`.

**Alternatieven**
Schetsen of schermafbeeldingen in het issue (geen opmerkingen per onderdeel,
snel verouderd); de commit-hash als versie (niet leesbaar in de app zonder
git op de NAS).

**Wil je er zelf aan meebouwen?** Ja, met hulp.
