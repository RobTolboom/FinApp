# Bijdragen aan FinApp

Fijn dat je meebouwt. FinApp is een klein project van vrienden; deze
afspraken houden het overzichtelijk en voorkomen dat er per ongeluk
persoonlijke financiële gegevens op GitHub belanden.

## De belangrijkste regel: geen persoonlijke gegevens

Commit nooit:
- je database (`data/finapp.db` of een andere `.db`);
- bankexports (`.xml`, `.csv`);
- IBAN's, namen van personen, werkgevers of je adres, ook niet in
  voorbeelden, comments of herkenningsregels.

De `.gitignore` vangt de bekende bestandstypen af, maar kijk zelf ook altijd
even naar `git status` voordat je commit. Wat eenmaal gepusht is, staat voor
altijd in de geschiedenis.

Herkenningsregels in `app/rules.py` moeten voor iedereen bruikbaar zijn:
landelijke winkels, banken, overheidsinstanties. Regels voor je eigen
werkgever, familie of lokale zaken stel je in de app in als eigen regel
(Instellingen › Regels) of als tegenpartij-regel; die staan dan alleen in
jouw database.

De categorieën en hoofdgroepen liggen vast in `app/rules.py`. Mis je een
categorie, open dan een issue. Een nieuwe of hernoemde categorie vraagt ook
een omzetting in `MIGRATIONS` voor de keuzes die al in databases staan:
de categorie in `tx_overrides`, `merchant_rules` en `own_rules`.
Voeg je een herkenningsregel toe, verplaats je er een of haal je er een weg,
leg dat dan vast in `EXTRA_BEFORE`, `ADDED` of `REMOVED` in
`tests/test_categories.py`; die test vergelijkt de regels exact.

## Licentie van je bijdrage

FinApp staat onder de PolyForm Noncommercial 1.0.0-licentie (zie `LICENSE`).
Door een pull request in te dienen ga je akkoord met het volgende:

- Je bijdrage valt onder dezelfde PolyForm Noncommercial-licentie als de rest
  van FinApp.
- Je geeft de FinApp-ontwikkelaars daarnaast een eeuwigdurend, onherroepelijk,
  wereldwijd en royaltyvrij recht om je bijdrage te gebruiken, aan te passen
  en te verspreiden onder elke licentie, ook commercieel. Dit maakt het
  mogelijk om FinApp later als betaalde of donatie-gebaseerde applicatie aan
  te bieden zonder dat elke bijdrager daar opnieuw voor om toestemming moet
  worden gevraagd.
- Je blijft zelf auteursrechthebbende van je bijdrage en mag die elders
  gebruiken zoals je wilt.
- Je verklaart dat je het recht hebt om de bijdrage onder deze voorwaarden te
  leveren: het is je eigen werk, of je hebt toestemming van degene die het
  gemaakt heeft.

Wie structureel meebouwt, kan toetreden tot de FinApp-ontwikkelaars; daarover
maken we onderling afspraken buiten deze repository om.

## Ontwerpprincipes

- **Geen dependencies.** De backend gebruikt alleen de
  Python-standaardbibliotheek (3.9+), de frontend platte HTML, CSS en
  JavaScript. Dat houdt installeren triviaal en de app jarenlang draaiend.
  Wil je toch iets toevoegen, bespreek het eerst in een issue.
- **Niets naar internet.** Geen externe API's, geen CDN's, geen telemetrie.
- **Geld in centen.** Bedragen zijn altijd integers in centen, nooit floats.
- **Bestaande databases blijven werken.** Een nieuwe tabel komt in `SCHEMA`
  (`CREATE TABLE IF NOT EXISTS`), een nieuwe instelling via `setdefault`.
  Een nieuwe kolom, een wijziging van bestaande gegevens of een hernoemde
  categorie is een nieuwe genummerde omzetting in `MIGRATIONS` in
  `app/app.py`. Die draait bij
  iedereen één keer, na een automatische back-up. Pas een omzetting die al
  op `main` staat nooit meer aan, en voeg een test toe in
  `tests/test_migrations.py`.

## Zo werk je

1. Haal `main` op: `git switch main && git pull`.
2. Maak een branch: `git switch -c feat/korte-omschrijving`. Prefixen:
   `feat/`, `fix/`, `docs/`, `refactor/`, `chore/`.
   Hoort je werk bij een issue? Wijs het issue dan aan jezelf toe en maak
   de branch vanuit het issue aan, zodat iedereen ziet wie eraan werkt en
   welke branch erbij hoort. Dat kan op de issuepagina onder "Development"
   ("Create a branch"), of met:
   ```bash
   gh issue edit 12 --add-assignee "@me"
   gh issue develop 12 --base main --name fix/korte-omschrijving --checkout
   ```
3. Bouw en test lokaal met een wegwerpdatabase, zodat je eigen gegevens
   buiten schot blijven:
   ```bash
   python3 app/app.py --db /tmp/finapp-test.db --port 8766
   ```
   Je kunt daar een geanonimiseerd testbestand in importeren, of een
   verzonnen dataset (zie "Testen met nepdata" hieronder).
4. Commit in kleine stappen met een duidelijke boodschap:
   `feat: vakanties per jaar tonen`, `fix: Amex-bedragen met komma parsen`.
5. Push je branch en open een pull request. Beschrijf wat er verandert,
   waarom, en hoe je het hebt getest; het formulier van de pull request
   geeft de kopjes. Lost je pull request een issue op, zet dan
   `Closes #12` in de beschrijving. Het issue sluit dan vanzelf bij het
   mergen. GitHub herkent alleen de Engelse woorden `closes`, `fixes` en
   `resolves`; met "Sluit #12" gebeurt er niets. Bij meerdere issues
   herhaal je het woord: `Closes #12, closes #13`.
   Wijs ook de pull request aan jezelf toe, rechts onder "Assignees" of
   met `gh pr create --assignee "@me"`.
   Stop je met een issue of pull request zonder het af te maken, haal je
   naam er dan weer af, zodat een ander het kan oppakken.
6. Iemand anders kijkt mee en merget. Werk nooit direct op `main`: GitHub
   laat wijzigingen daar alleen toe via een pull request met een
   goedkeuring.

## Testen met nepdata

`tools/demo_data.py` maakt een jaar aan verzonnen transacties: salaris,
huur, incasso's voor vaste lasten, boodschappen, een spaarrekening, een
Amex-kaart en een vakantie in juli. Alle namen en IBAN's zijn nep (de
IBAN's beginnen met `NL00` en zijn dus ongeldig). De bestanden komen buiten
de repository terecht; het script weigert in de repository te schrijven.

```bash
python3 tools/demo_data.py
python3 app/app.py --db /tmp/finapp-test.db --port 8766
```

Importeer daarna `/tmp/finapp-demo/demo-bank.xml` en
`/tmp/finapp-demo/demo-amex.csv` via de importknop. Voeg de vakantie die
het script noemt in de app toe om de vakantieherkenning te zien. Met
`--eind JJJJ-MM-DD` en `--seed` krijg je steeds exact dezelfde bestanden;
zie `python3 tools/demo_data.py --help`. Opnieuw beginnen doe je door
`/tmp/finapp-test.db` te verwijderen.

### Een echte export pseudonimiseren

Werkt de import met jouw bank niet goed, dan helpt de structuur van een echt
bestand. Deel nooit de echte export zelf. `tools/anonimiseer.py` maakt een
kopie met dezelfde opbouw:

```bash
python3 tools/anonimiseer.py ~/Downloads/export.xml ~/Downloads/activity.csv
```

Wat het script doet:

- **Namen, omschrijvingen, kenmerken en adressen.** Elk woord wordt een vast
  nepwoord van dezelfde lengte: letters blijven letters in dezelfde hoofd- of
  kleine letter, cijfers blijven cijfers. Dezelfde tegenpartij krijgt zo
  steeds dezelfde nepnaam. Losse letters en getallen tot drie cijfers gaan
  door een vaste, door elkaar gehusselde tabel, zodat de afstanden tussen
  getallen niet bewaard blijven.
- **Markeringen** die de import nodig heeft, blijven alleen op hun plek
  staan: `BEA Nr`, `GEA Nr`, `DD:` voor een datum, en labels zoals `/TRTP/`
  tussen schuine strepen.
- **IBAN's** worden ongeldig: de landcode blijft, het controlegetal wordt
  `00`.
- **Datums** schuiven een vast aantal hele weken terug, ook datums in de
  omschrijving. Een tijd na een datum wordt `T00:00:00`.
- **Bedragen** gaan maal een vaste factor, met per bedrag een kleine vaste
  afwijking. Een afschrift sluit daarna nog: beginsaldo plus boekingen is het
  eindsaldo. Een afschrift dat eerst niet sloot, sluit ook nu niet, en een
  gat tussen afschriften blijft een gat.
- **Codes** blijven alleen staan als ze op een lijst van toegestane waarden
  per plek in het bestand staan.
- **Weggelaten** worden onbekende XML-elementen (met hun naam), elementen
  uit een andere namespace, attributen behalve de valuta, `TxsSummry` en
  onbekende Amex-kolommen (kop en al).
- **Controle.** Daarna leest de parser van FinApp het resultaat, en
  vergelijkt het script dat met de invoer: dezelfde soorten, dezelfde
  groepering van tegenpartijen en kenmerken, en sluitende afschriften. Ook
  zoekt het naar IBAN's en naar tekst uit het origineel. Faalt een controle,
  dan schrijft het niets.

De uitvoer komt in een nieuwe tijdelijke map, of met `--uit` in een map van
jou met rechten 0700 die niet in een git-repository staat. De bestanden
heten `anoniem-1.xml`, `anoniem-2.csv` enzovoort, nooit naar het
invoerbestand. Het script overschrijft nooit iets. Na afloop toont het
alleen aantallen en het pad van de uitvoer.

**Eén run met alle bestanden samen.** Dezelfde nepnamen, dezelfde
datumverschuiving en aansluitende saldi zijn alleen gegarandeerd binnen één
run. Geef dus alle exports van een periode in één keer op. Met
`--sleutelbestand PAD` krijg je in een volgende run dezelfde vervangingen.
Het script maakt dat bestand met rechten 0600 als het nog niet bestaat; het
mag niet in de uitvoermap staan. Deel het sleutelbestand nooit.

**Gepseudonimiseerd is niet geanonimiseerd.** Woordlengtes, de grootte van
bedragen, weekdagen, de afstand tussen datums en het aantal boekingen
blijven zichtbaar. Wie jou kent, kan je soms herkennen aan het patroon van je
betalingen. Deel daarom een zo klein mogelijke selectie, bijvoorbeeld één
maand, en kijk het resultaat altijd zelf na voordat je het deelt.

Verder:

- **De datumverschuiving is niet geheim.** Er zijn maar 131 mogelijkheden,
  dus één bekende datum verraadt haar.
- **Korte getallen en losse letters.** Een bekend voorbeeld verraadt alleen
  dat ene getal of die ene letter, niet de rest. Wel krijgt hetzelfde korte
  getal overal hetzelfde nepgetal.
- **Categorieën.** De herkenning van categorieën werkt niet op de uitvoer,
  omdat de namen vervangen zijn.
- **Kalendermaanden.** Afschriften lopen na het verschuiven niet meer per
  kalendermaand.
- **Formaten.** Alleen CAMT.053 en de Amex-CSV in UTF-8 of Windows-1252.
  Andere formaten en coderingen, zoals UTF-16, worden geweigerd.
- **Een lokale aanvaller.** Het script controleert mappen en bestanden
  vlak voordat het ze gebruikt. Wie op dezelfde computer tussendoor een pad
  verwisselt, kan dat omzeilen; daar beschermt het script niet tegen.

## Commits signeren

`main` accepteert alleen gesigneerde commits. Ongesigneerde commits op je
branch kunnen het mergen van je pull request blokkeren, dus stel signeren
één keer in voordat je begint. Met een SSH-sleutel gaat dat zo:

```bash
git config --global gpg.format ssh
git config --global user.signingkey ~/.ssh/id_ed25519.pub
git config --global commit.gpgsign true
```

Voeg dezelfde publieke sleutel daarna toe op GitHub onder Settings, "SSH and
GPG keys", met als type "Signing Key". Gebruik je die sleutel al om in te
loggen, dan voeg je hem daar een tweede keer toe als signing key. Staat er
op GitHub "Verified" bij je commit, dan werkt het.

Heb je al ongesigneerde commits op je branch staan? Signeer ze dan alsnog en
push de branch opnieuw:

```bash
git rebase --force-rebase main
git push --force-with-lease
```

## Code

- Comments, documentatie en teksten in de app zijn in het Nederlands.
  Namen van functies, variabelen en databasekolommen in het Engels.
- Houd de bestaande stijl aan: kleine functies, geen frameworks, geen
  buildstap.
- Werk `README.md` alleen bij als de tekst daar niet meer klopt.

## Ideeën en problemen

Open een issue in deze repository en kies een van de formulieren. Beschrijf
bij een bug welk bestandstype je importeerde en wat je verwachtte, zonder
het bestand zelf bij te voegen.

Nieuwe functies bespreken we in issues, één issue per idee:

- Reageer in het issue met je mening en geef een duimpje als je het idee
  graag gebouwd ziet. De issuelijst is op duimpjes te sorteren.
- Het label laat zien waar een idee staat: `bespreken` (meningen gevraagd),
  `akkoord` (gaan we bouwen) of `later` (goed idee, nu geen prioriteit).
- Een idee dat we niet gaan bouwen, sluiten we met een korte uitleg.
- Na akkoord volgt voor grotere wijzigingen een plan in `docs/plans/`. De
  pull request sluit het issue met `Closes #12` (zie "Zo werk je").
