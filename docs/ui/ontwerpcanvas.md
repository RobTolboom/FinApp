# Ontwerpcanvas: schermen samen ontwerpen

Grotere UI-wijzigingen en nieuwe schermen ontwerpen we eerst op een
ontwerpcanvas (een Design-artifact op claude.ai). Daar kun je zelf teksten
aanpassen, blokken verschuiven en opmerkingen plaatsen, zonder alles in
woorden te beschrijven. Het canvas is een **referentie, geen code**: de app
blijft platte HTML/CSS/JS en verandert pas na een issue, een plan en een
pull request.

Overgenomen uit een ander project; zie het
[plan](../plans/2026-11-26-ontwerpcanvas-en-versies.md) en #73.

## Het canvas

- Naam: **FinApp – Schermen**. Er is één canvas voor het hele project.
- **Alleen de eigenaar maakt het canvas aan.** Vindt een sessie het canvas
  niet, of meer dan één met deze naam, dan stopt ze en vraagt het na bij de
  eigenaar; ze maakt nooit zelf een nieuw canvas.
- Het staat buiten de repository, op het account van de eigenaar van de
  repository, en is **privé**. De eigenaar deelt het met **bewerkrechten**
  met wie aan de UI werkt. De link staat bewust niet in deze (openbare)
  repository, ook niet in plannen of issues; noem het canvas op naam.
- Claude vindt het canvas op naam: in een sessie van de eigenaar bij de eigen
  artifacts, in een sessie van een andere bijdrager bij de artifacts die met
  hem of haar gedeeld zijn. Zonder bewerkrechten kan zo'n sessie het canvas
  alleen lezen en zet ze geen voorstellen op het canvas; beschrijf het
  ontwerp dan in het issue.
- Pagina's:
  - **Ontwikkelversie (main)**: alle schermen zoals ze op `main` staan, in
    de volgorde van de tabbladen (Overzicht, Trends, Jaaroverzicht,
    Projecten, Vermogen, Vaste lasten, Transacties, Importeren,
    Instellingen) en daarna de
    subtabbladen van Instellingen (Rekeningen, Vakanties, Woongebied,
    Categorieën, Regels, Opslag). Dit is dezelfde code als in het image `:dev`
    ("ontwikkelversie" in de app), niet per se wat er in een release of op
    een NAS draait: een voorstel moet uitgaan van de nieuwste code. (Tot
    december 2026 heette deze pagina *Productie*; de interne id van de
    pagina is nog `productie`.)
    Elk scherm heeft in de titel de versie waarin het voor het laatst
    veranderde, bijvoorbeeld *Vaste lasten – 1.2.0*; schermen die niet
    veranderen, houden hun versie. Is een scherm veranderd na de laatste
    release, dan staat er *– na X.Y.Z* (de laatste release); bij de
    volgende release krijgt het dat nieuwe versienummer (zie
    `docs/release.md`). Zo zie je per scherm of het afwijkt van de
    release.
  - **Voorstellen**: ontwerpen in uitvoering, met het issuenummer in de
    titel, bijvoorbeeld *#23 Overzicht – voorstel*.
  - **Archief**: afgeronde en afgewezen voorstellen, per issue een blok:
    de artboards van het voorstel, ook de afgewezen varianten, met hun
    uitleg en opmerkingsdraden, en een korte notitie (issuenummer, wat er
    besloten is, in welke versie het op Ontwikkelversie (main) kwam). Zo
    blijft terug te zien hoe een voorstel eruitzag. Oude versies van de
    schermen op Ontwikkelversie (main) worden niet bewaard; daarvoor is de
    versiegeschiedenis van het canvas.
- Maat: 1280 × 800 (laptop). 390 × 844 (telefoon) alleen voor schermen van
  de mobiele weergave (#23).
- Stijl: kleuren uit `app/static/style.css` (licht thema; het donkere
  thema alleen als een voorstel daar iets aan verandert), teksten en
  opbouw uit `app/static/app.js` en `app/static/index.html`.

## Regels

- **Alleen verzonnen gegevens**, net als in code, tests en issues
  (`CLAUDE.md` §1 *Nooit*): de demogegevens uit `tools/demo_data.py`
  (IBAN's `NL00DEMO…`, *Demo Gebruiker*). Geen eigen
  transacties, bedragen, IBAN's, namen van personen, werkgevers of
  plaatsen, ook niet als voorbeeld. Ook schermafbeeldingen van het canvas in
  issues volgen die regel.
- Het canvas verandert niets aan de app. Wat er in de app komt, gaat via
  issue, plan, PR en review, zoals altijd.
- In de app komen geen fonts, scripts of andere verbindingen van buiten, ook
  als een ontwerp daar om lijkt te vragen; het ontwerp past zich aan de app
  aan.
- Kleine punten (een tekst, een knop, een uitlijning) gaan als issue via het
  formulier *Schermpunt* (label `ui`); daarvoor is geen voorstel op het
  canvas nodig. Ontwikkelversie (main) wordt na de merge wel bijgewerkt
  (stap 5).

## De ronde

1. **Voorstel**: Claude kopieert het huidige scherm van Ontwikkelversie
   (main) naar Voorstellen en ontwerpt daar, met het issuenummer in de
   titel. Een nieuw scherm begint direct op Voorstellen.
2. **Opmerkingen**: de gebruiker past zelf aan of plaatst een opmerking op
   een onderdeel en stuurt die naar Claude. Claude verwerkt de opmerking op
   het canvas en antwoordt in de draad; de gebruiker sluit de draad.
3. **Vastleggen**: is het ontwerp klaar, dan beschrijft Claude het in een
   issue (met plan, risico's en acceptatiecriteria) of in het bestaande
   issue, in tekst, zodat ook wie het canvas niet kan openen het ontwerp
   kent. Afwijkingen van het ontwerp die bij het bouwen nodig blijken,
   vraagt Claude eerst aan de gebruiker.
4. **Bouwen en bijhouden**: op een topic-branch, volgens `CLAUDE.md` §2–§5.
   In een PR die de UI raakt, houdt Claude het voorstel op het canvas gelijk
   aan de code: wijkt de bouw af van het ontwerp (een tekst, een melding),
   dan past Claude het voorstel aan. De PR-beschrijving noemt de geraakte
   schermen op het canvas.
5. **Na de merge**: wie de PR schreef, werkt Ontwikkelversie (main) direct
   bij. Het nieuwe scherm vervangt het oude daar (zelfde plek, *– na X.Y.Z*
   in de titel); het oude scherm wordt weggehaald. Alleen de geraakte
   schermen veranderen. De artboards van het voorstel, ook de afgewezen
   varianten, gaan met hun uitleg, de opmerkingsdraden en een korte notitie
   van Voorstellen naar Archief. Ook bij een klein schermpunt zonder
   voorstel wordt het geraakte scherm op Ontwikkelversie (main) bijgewerkt,
   zodat die altijd gelijk is aan `main`.

**Uitzondering**: raakt een PR iets wat op alle schermen staat (kop,
tabbladen, kleuren), dan werkt Claude alle schermen op Ontwikkelversie
(main) in één keer bij. Dat gebeurt met een hulpscript dat de schermen uit de echte app haalt,
met een wegwerpdatabase (`/tmp/finapp-test.db`) en de demogegevens. Het
script staat buiten de repository; de PR noemt dat.

Het canvas is een kopie van de app en kan dus achterlopen. Twijfel je,
vergelijk dan de versie in de titel met de versie in de app (*Instellingen
→ Opslag*).

## Beginnen in een nieuwe chat

Voorbeeld van een eerste bericht:

> Lees `CLAUDE.md` en `docs/ui/ontwerpcanvas.md`. Open het canvas
> *FinApp – Schermen* en maak op Voorstellen een voorstel voor #nn.
