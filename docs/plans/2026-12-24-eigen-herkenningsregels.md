# Eigen herkenningsregels, met regels-editor

Datum: 2026-12-24
Branch: `feat/eigen-regels`
Status: voorstel, nog niet goedgekeurd
Issue: #50
Vervangt: `docs/plans/2026-11-14-regels-in-database.md` (branch
`feat/regels-in-database`, niet gemerged) en verwerkt de review daarvan in
#50. Sinds dat plan zijn #60/#61 (schemaversie en `MIGRATIONS`) en #95
(vaste categorieën in hoofdgroepen) gemerged; daardoor is een groot deel
ervan achterhaald.
Ontwerp: nog te maken, als voorstel *#50* op het ontwerpcanvas
*FinApp – Schermen* (zie `docs/ui/ontwerpcanvas.md`).

## Doel

Herkenning is nu op twee manieren aan te passen: per transactie
(`tx_overrides`) of per exacte tegenpartij (`merchant_rules`). Wat
ontbreekt, is een regel op tekst: "alles met *X* in de omschrijving is
*categorie Y*". Die kan nu alleen in `app/rules.py`, en daar horen alleen
algemene regels; persoonlijke patronen zijn op 2026-11-12 bewust
verwijderd. Op de NAS is `app/` bovendien niet schrijfbaar.

Na dit plan kun je in de app **eigen regels** maken, testen, ordenen en
verwijderen. Ze staan in de eigen database, gaan voor de standaardregels
en zijn zichtbaar in een editor. De bestaande tegenpartij-regels worden in
diezelfde editor zichtbaar en te verwijderen.

## Uitgangspunten

- **De standaardregels blijven code in `app/rules.py`.** Het oude plan
  wilde ze naar JSON en de database verplaatsen. Dat had twee redenen:
  persoonlijke patronen uit de code houden en aanpassen op de NAS mogelijk
  maken. Eigen regels in de database lossen beide op. Code houden betekent:
  geen synchronisatie tussen bestand en database (het grootste risico uit
  het oude plan, reviewpunt 5), en `tests/test_categories.py` blijft de
  regels exact bewaken. De categorieën staan sinds #95 al vast in de code.
- **De categorie blijft een afgeleide.** Bij elke `GET /api/data` wordt
  alles opnieuw gecategoriseerd, zoals nu. Een regelwijziging werkt dus
  meteen door in alle transacties, ook in oudere. Tijdelijk bewaren voor
  snelheid hoort bij #45, niet hier.
- **Eigen keuzes gaan voor afgeleide uitkomsten.** Een eigen regel is een
  bewuste keuze, net als handmatig en een tegenpartij-regel. Een vakantie
  overschrijft hem dus niet, en de Amex-uitzondering raakt hem niet (zie
  *Redenen*).

## Omvang

### Volgorde van toetsen

1. handmatig per transactie (`tx_overrides`), reden `handmatig`
2. tegenpartij-regel (`merchant_rules`), reden `tegenpartij-regel`
3. eigen rekening of eigen naam (zoals nu)
4. **eigen regels**, van boven naar beneden, reden `eigen regel`
5. standaardregels uit `rules.py`, reden `standaardregel`
6. terugvaltekst (`terugbetaling`, `geen regel`), zoals nu

Eigen regels toetsen op dezelfde tekst als de standaardregels:
tegenpartij plus omschrijving.

### Redenen

De reden is nu ook een stuursignaal. De tekst `eigen regel` betekent nu
"tegenpartij-regel" en wordt op twee plekken gebruikt om te beslissen
(reviewpunt 2):

- `engine.py`, `Categorizer.categorize`: een vakantie overschrijft alleen
  `standaardregel`, `geen regel` en `terugbetaling`;
- `app.py`, `Store.data`: de Amex-aflossing zonder Amex-gegevens slaat
  `handmatig` en `eigen regel` over.

Wijziging:

- In `engine.py` komt één constante `USER_REASONS = ("handmatig",
  "tegenpartij-regel", "eigen regel")`; de Amex-controle in `app.py`
  gebruikt die in plaats van een eigen lijst. Daarmee vallen eigen regels
  onder de Amex-uitzondering.
- De vakantiecontrole blijft een lijst van wat wél overschreven mag
  worden. Eigen regels staan daar niet in, dus een vakantie laat ze staan.
- De tegenpartij-regel krijgt de reden `tegenpartij-regel`. De reden staat
  alleen in de hovertekst bij de categorie in de transactielijst en wordt
  niet opgeslagen; er is dus geen omzetting nodig.

### Database

Additieve schemawijziging. Die vraagt aparte goedkeuring volgens
`CLAUDE.md`. Een nieuwe tabel in `SCHEMA`, zonder omzetting in
`MIGRATIONS`:

```sql
CREATE TABLE IF NOT EXISTS own_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mode TEXT NOT NULL,        -- 'contains' of 'regex'
    pattern TEXT NOT NULL,
    category TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT '',  -- '', 'bank' of 'amex'
    sign TEXT NOT NULL DEFAULT '',    -- '', 'in' of 'out'
    sort INTEGER NOT NULL
);
```

- Een oudere versie van de app negeert de tabel.
- Een latere hernoeming van een categorie (een omzetting in `MIGRATIONS`)
  moet ook `own_rules.category` bijwerken (reviewpunt 4). Dat komt in
  `CONTRIBUTING.md` bij de uitleg over omzettingen.
- Bij het laden wordt een regel met een categorie die niet (meer) in de
  catalogus staat, overgeslagen. De editor toont zo'n regel met een
  waarschuwing, zodat je hem kunt aanpassen.

### Validatie op de server

Bij toevoegen en bewerken (reviewpunt 11):

- `mode` is `contains` of `regex`; `source` is `''`, `bank` of `amex`;
  `sign` is `''`, `in` of `out`.
- `pattern` is niet leeg na trimmen en hooguit 200 tekens.
- `contains` wordt intern `re.escape(tekst)`. De gebruiker hoeft geen
  regex te kennen; dat is de standaard in de editor.
- `regex` moet compileren met `re.I`.
- `category` staat in de catalogus (standaard plus eigen) en is geen
  categorie uit `TX_ONLY` (*Declaraties werkgever* geldt alleen per
  transactie, net als bij tegenpartij-regels).
- Een fout komt terug als `ValueError` met een Nederlandse melding; er
  wordt dan niets opgeslagen.

### Een trage regex

Een regex voert geen code uit, maar een patroon met veel terugzoekwerk kan
een verzoek minutenlang bezighouden. Omdat elke `GET /api/data` alle
regels draait, kom je dan ook de editor niet meer in (reviewpunt 3). Twee
maatregelen:

1. **Controle bij opslaan.** Een regex wordt bij opslaan en bij Testen in
   een apart proces (`subprocess` met `sys.executable`, alleen de
   standaardbibliotheek) losgelaten op de tekst van alle huidige
   transacties, met een tijdslimiet van 2 seconden. Duurt het langer, dan
   wordt de regel geweigerd met de melding dat het patroon te traag is.
   Het hoofdproces raakt het patroon pas aan als die controle geslaagd is.
2. **Nooduitgang.** Met de omgevingsvariabele `FINAPP_NO_OWN_RULES=1` past
   de app geen eigen regels toe. De editor toont dan een melding, en
   verwijderen en bewerken werken gewoon. Dat vangt het geval op dat een
   latere import alsnog een trage tekst bevat. De variabele komt in de
   README (bij de omgevingsvariabelen) en in `CLAUDE.md`.

### API

- `GET /api/data` levert `own_rules`: per regel `id`, `mode`, `pattern`,
  `category`, `source`, `sign`, `sort`, `hits` en `valid`, plus
  `merchant_rules` als lijst (`key`, `category`, `hits`, een leesbare
  tegenpartij uit de eerste transactie met die sleutel). Daarnaast
  `own_rules_off` (de nooduitgang staat aan).
- `hits` telt alleen de transacties die een regel daadwerkelijk bepaalt.
  Dat komt gratis mee uit de categorisering (reviewpunt 8); er wordt niet
  elke regel tegen elke transactie getoetst.
- `POST /api/rules` met `action`:
  - `add` en `update`: valideren, dan opslaan; `add` zet de regel
    onderaan.
  - `delete`.
  - `move`: `up`, `down`, `first` of `last`. Slepen komt er niet
    (reviewpunt 7; ook vanwege toetsenbord en telefoon, #44 en #23).
  - `test`: slaat niets op. Categoriseert alle transacties twee keer,
    zonder en met de voorgestelde regel (bij `update` in plaats van de
    oude versie), en geeft terug hoeveel transacties **van categorie
    veranderen** en de eerste 10 daarvan: datum, tegenpartij, bedrag, oude
    categorie met reden, nieuwe categorie (reviewpunt 10). Apart: hoeveel
    transacties het patroon wel raakt maar niet verandert, omdat een
    handmatige keuze, tegenpartij-regel of hogere eigen regel voorgaat.
- `POST /api/categorize` blijft zoals het is. Een tegenpartij-regel
  verwijderen gaat via een nieuwe actie `delete_merchant` op
  `/api/rules`, met de sleutel.

### Regels-editor

Een nieuwe subtab **Regels** in Instellingen, tussen Categorieën en
Opslag. Het precieze scherm komt eerst op het ontwerpcanvas; deze punten
liggen vast:

- **Eigen regels**: een lijst met volgnummer, patroon met het label
  `bevat` of `regex`, categorie, voorwaarden (alleen bank of Amex, alleen
  af of bij), het aantal treffers en de knoppen omhoog, omlaag, eerste,
  laatste, bewerken en verwijderen. Een regel die niet geladen kan worden
  (onbekende categorie), staat er gemarkeerd tussen.
- **Regel toevoegen of bewerken**: tekstveld, keuze "bevat deze tekst"
  (standaard) of "reguliere expressie", categorie, richting (af, bij of
  beide) en bron (bank, Amex of beide). De knop **Testen** toont het
  resultaat van `test`. Opslaan kan ook zonder testen.
- **Tegenpartij-regels**: de bestaande `merchant_rules` met tegenpartij,
  categorie en aantal transacties, met de knop verwijderen. Omzetten naar
  een eigen regel komt er niet: bij incasso's bestaat de sleutel uit
  incassant en machtiging, waar geen tekst bij hoort (reviewpunt 9).
- **Standaardregels**: een korte uitleg dat ze in `rules.py` staan en dat
  eigen regels voorgaan; geen lijst. De uitleg over herkenningsregels
  verhuist van Categorieën naar deze subtab.
- Alle tekst uit de database gaat door `esc()`.

### Buiten de omvang

- **Standaardregels uitzetten.** Dat vraagt een vaste id per regel in
  `rules.py`. Een eigen regel met hetzelfde patroon en een andere
  categorie heeft hetzelfde effect, omdat die voorgaat. Komt er vraag
  naar, dan in een apart issue.
- **Een eigen regel maken vanuit een transactie** (een knop bij de
  categoriekeuze die de editor voorinvult). Handig, maar los op te pakken.
- **Categorieën bewerken**: ligt sinds #95 vast in de code.
- **De standaardset opschonen** (stap 6.4 uit het oude plan): al gedaan op
  2026-11-12 en bij #95.
- **Snelheid** van `GET /api/data`: #45.

## Takenlijst

Eén branch en één pull request, in kleine commits. Het scherm volgt na
een canvasronde. Wil je liever twee pull requests (eerst de server, dan
het scherm), dan wordt de eerste `Zie #50` en de tweede `Closes #50`.

1. [ ] `app/engine.py`: `USER_REASONS`; `Categorizer` krijgt de eigen
       regels mee (gecompileerd) en houdt per eigen regel en per
       tegenpartij-regel het aantal treffers bij; reden
       `tegenpartij-regel`.
2. [ ] `app/app.py`: tabel `own_rules` in `SCHEMA`; laden in
       `Store.data` met overslaan van ongeldige regels; Amex-controle via
       `USER_REASONS`; `own_rules`, `merchant_rules` en `own_rules_off` in
       de uitvoer; route `POST /api/rules` met validatie, `test` en de
       controle in een apart proces; `FINAPP_NO_OWN_RULES`.
3. [ ] `tests/test_own_rules.py` (zie *Testen*).
4. [ ] Voorstel *#50* op het ontwerpcanvas: de subtab Regels met de
       blokken hierboven, met verzonnen gegevens. Wachten op akkoord van
       de eigenaar.
5. [ ] `app/static/app.js` en `style.css`: de subtab Regels volgens het
       goedgekeurde ontwerp.
6. [ ] `CONTRIBUTING.md`: een hernoeming werkt ook `own_rules` bij;
       persoonlijke patronen horen in een eigen regel, niet in `rules.py`.
       `README.md` en `CLAUDE.md`: `FINAPP_NO_OWN_RULES`, en de zinnen
       die alleen tegenpartij-regels noemen als plek voor eigen herkenning.
7. [ ] Controles: `py_compile`, alle tests, de app met een wegwerpdatabase
       en de nepdata uit `tools/demo_data.py` in de browser.

## Testen

Automatisch (`tests/test_own_rules.py`):

- Volgorde: handmatig > tegenpartij-regel > eigen rekening > eigen regel >
  standaardregel; binnen de eigen regels wint de bovenste.
- `contains` met regextekens (`.`, `+`, `(`) zoekt letterlijk.
- `source` en `sign` beperken een regel.
- Een vakantie laat een eigen regel staan; de Amex-aflossing zonder
  gegevens laat een eigen regel naar *Creditcard aflossing* staan.
- Validatie: lege tekst, te lang, ongeldige regex, onbekende categorie,
  een `TX_ONLY`-categorie, ongeldige `mode`, `source` of `sign`.
- Een traag patroon (zoals `(a+)+$` op een lange reeks `a`'s plus een
  ander teken) wordt binnen de tijdslimiet geweigerd.
- `move` in alle richtingen, ook aan de randen; `delete`; `update` behoudt
  de plek.
- `test` slaat niets op en telt alleen echte wijzigingen als "verandert".
- Een regel met een categorie die niet in de catalogus staat, wordt
  overgeslagen en als ongeldig gemeld.
- `FINAPP_NO_OWN_RULES=1`: eigen regels worden niet toegepast, de editor
  werkt wel.
- Zonder eigen regels geeft de nepdata exact dezelfde categorieën als
  voorheen; alleen de reden van tegenpartij-regels verandert.
- `delete_merchant` verwijdert alleen die sleutel.

Met de hand, met een wegwerpdatabase: een nieuwe database; een database
van de huidige versie (start zonder handwerk); regel toevoegen, testen,
verplaatsen, bewerken en verwijderen; een ongeldige regex; een
tegenpartij-regel verwijderen; de nooduitgang; de subtab met alleen het
toetsenbord.

## Risico's

- **Schemawijziging.** Additief, alleen een nieuwe tabel. Vraagt aparte
  goedkeuring.
- **Gewijzigde reden voor tegenpartij-regels.** Iets buiten de genoemde
  twee plekken dat op de tekst `eigen regel` let, zou breken. Gezocht in
  `app/` en `tests/`: alleen die twee plekken.
- **Trage regex.** Zie *Een trage regex*; de controle in een apart proces
  verkleint de kans, de nooduitgang vangt de rest.
- **Apart proces op de NAS.** Het image draait niet als root en heeft
  alleen `/data` schrijfbaar; een Python-kindproces heeft geen
  schrijfrechten nodig. Wel testen met de `finapp-test`-container.
- **Prestaties.** Eigen regels worden per verzoek gecompileerd, zoals de
  standaardregels. Bij tientallen regels en enkele duizenden transacties
  is dat verwaarloosbaar. `test` doet twee volledige doorlopen; dat is
  een expliciete knop, geen gewoon verzoek.
- **Een eigen regel die te breed is**, verandert ongemerkt veel
  transacties. De testknop en het aantal treffers in de lijst maken dat
  zichtbaar; verwijderen zet alles terug, omdat de categorie een afgeleide
  is.

## Acceptatiecriteria

- Eigen regels kunnen worden toegevoegd, getest, bewerkt, verplaatst en
  verwijderd, en gaan voor de standaardregels.
- Een handmatige keuze en een tegenpartij-regel gaan voor een eigen regel;
  een vakantie en de Amex-uitzondering laten een eigen regel staan.
- Testen toont hoeveel transacties van categorie veranderen, met de eerste
  10, zonder iets op te slaan.
- Ongeldige invoer en een te traag patroon geven een duidelijke melding en
  worden niet opgeslagen.
- Met `FINAPP_NO_OWN_RULES=1` start de app en is de editor bruikbaar.
- Tegenpartij-regels zijn zichtbaar en te verwijderen.
- Een bestaande database start zonder handwerk; zonder eigen regels
  veranderen er geen categorieën.
- Op de NAS (`app/` alleen-lezen) werkt de editor.
- `rules.py` krijgt geen nieuwe patronen; alle tests slagen.
