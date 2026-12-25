# Plan: hulpmiddel om een bankexport te pseudonimiseren

Datum: 2026-12-25. Hoort bij #63.

## Doel

Een script `tools/anonimiseer.py` dat van een echte export (CAMT.053 of
American Express-CSV) een bestand maakt met dezelfde structuur, maar zonder
namen, IBAN's, omschrijvingen en kenmerken, met verschoven bedragen en
datums. Daarmee kan de import met andere banken getest worden (#9) zonder dat
een echte export de computer van de eigenaar verlaat. De eigenaar draait het
zelf en kijkt het resultaat na voordat het gedeeld wordt.

Het resultaat is **gepseudonimiseerd, niet geanonimiseerd**: wie de gegevens
kent, kan iemand soms herkennen aan het patroon van betalingen. Deel daarom
een zo klein mogelijke selectie en kijk het resultaat altijd zelf na.

## Omvang

- Nieuw: `tools/anonimiseer.py` (alleen standaardbibliotheek, Python 3.9).
  Het leest `app/parsers.py` en `tools/privacy_check.py`, maar wijzigt ze
  niet.
- Nieuw: `tests/test_anonimiseer.py`, alleen met verzonnen gegevens
  (`tools/demo_data.py` en handgemaakte bestanden).
- `CONTRIBUTING.md`: een kopje over het script en zijn grenzen.
- Niets in `app/`.

## Opdrachtregel

```
python3 tools/anonimiseer.py BESTAND [BESTAND ...] [--uit MAP] [--sleutelbestand PAD]
```

- Meerdere bestanden in één run delen dezelfde vervangingen en saldoketen.
- Zonder `--sleutelbestand` een willekeurige sleutel per run, nergens
  bewaard. Met `--sleutelbestand` is de uitvoer herhaalbaar; bestaat het
  bestand niet, dan maakt het script het aan. Het moet van de gebruiker zijn,
  geen symlink, rechten 0600, en niet in een git-repository. Er is bewust
  geen `--sleutel TEKST`: die komt in de shellgeschiedenis en de proceslijst.
- Zonder `--uit` een nieuwe map via `tempfile.mkdtemp(prefix="finapp-anoniem-")`
  (0700). Met `--uit`: geen symlink, eigendom van de gebruiker, niet in een
  git-repository; een nieuwe map wordt met 0700 aangemaakt.
- Uitvoer heet `anoniem-1.xml`, `anoniem-2.csv`: nooit afgeleid van de
  invoernaam. Bestanden krijgen 0600 en worden met `O_EXCL` aangemaakt, zodat
  niets bestaands overschreven wordt. Er wordt pas geschreven als alle
  controles geslaagd zijn.
- Meldingen tonen alleen aantallen, nooit inhoud of een invoerpad. Ook fouten
  van `argparse`, `OSError` en `ImportFout` tonen geen pad en geen inhoud.

## Vervanging

Alle vervangingen zijn vast binnen een run (HMAC-SHA256 met de sleutel, per
soort een eigen domein).

- **Woorden** (aaneengesloten letters en cijfers) in alle tekstvelden worden
  een vast nepwoord van dezelfde lengte: letters worden afwisselend
  medeklinker en klinker in dezelfde hoofd- of kleine letter, cijfers worden
  cijfers, letters met een accent een letter met een accent uit cp1252.
  Spaties en leestekens blijven staan. De vervanging is injectief en nooit
  gelijk aan het origineel, ook bij woorden van 1–3 tekens; woorden vanaf 3
  tekens worden nooit een ander oorspronkelijk woord, en nooit iets met de
  vorm en het controlegetal van een IBAN. Zo blijven
  `normalize_name`, `card_merchant` en `_looks_like_code` hetzelfde werken.
- **Markeringen** blijven alleen in hun context staan: `BEA Nr` en `GEA Nr`,
  `DD:` voor een datum, labels zoals `TRTP` tussen schuine strepen, en bij
  Amex `Foreign Spend Amount:` en `Commission` in het patroon dat de parser
  leest. `www`, `com`, `nl` en `io` worden gewoon vervangen.
- **IBAN's**, ook in vrije tekst, aaneen, in groepjes of met andere
  scheidingstekens, in hoofd- of kleine letters: landcode blijft,
  controlegetal `00`, de rest vast vervangen. Klopt het controlegetal toch
  (dat kan met `00`), dan een nieuwe.
- **Datums** schuiven een geheim aantal hele weken terug (26–156), ook `DD:`-
  en BEA-datums in de tekst. Weekdag en afstanden blijven gelijk. Bij Amex
  moet de parser daarna dezelfde dag/maand-volgorde kiezen; lukt dat niet,
  dan een andere verschuiving.
- **Bedragen**: één geheime factor per run (0,8–1,25) en per oorspronkelijk
  absoluut bedrag een vaste afwijking van hooguit ±3%, in gehele centen. Nul
  blijft nul, een bedrag is nooit gelijk aan het origineel (dan een cent
  erbij), teken en `CdtDbtInd` blijven.
- **Verzamelboekingen**: het totaal volgt de nieuwe delen. Sloot een
  verzameling eerst niet, dan blijft ze ongesplitst.
- **Saldi** per rekening, over alle invoer op datum: het eindsaldo is
  beginsaldo plus de nieuwe geboekte boekingen. Een afschrift dat niet sloot,
  sluit nog steeds niet, en een gat tussen afschriften blijft een gat (#128).
- **`TxsSummry`** wordt herberekend als het origineel klopte en alleen de
  gewone totalen bevat; anders weggelaten.
- **Volgnummers** (`ElctrncSeqNb`, `LglSeqNb`, `PgNb`) schuiven met een
  geheim getal: alleen volgorde en gaten blijven. `Stmt/Id` en `MsgId` worden
  vervangen.
- **Codes** blijven alleen staan bij een expliciete lijst van toegestane
  waarden per XML-pad (zoals `CdtDbtInd`, `Sts`, saldotypen, `BkTxCd`, de
  bekende `Prtry/Cd` van de parser, terugboekredenen). Een onbekende code,
  `Issr` en BIC's worden vervangen.
- **XML**: alleen het attribuut `Ccy` blijft. Commentaar en
  verwerkingsinstructies vallen weg. Een onbekend element valt helemaal weg,
  ook binnen de camt-namespace (zie de review hieronder); wisselkoersen dus
  ook.
- **Amex**: alle tekstkolommen worden vervangen, ook `Rekening #`,
  `Referentie`, adres, postcode en aanvullende informatie. Een onbekende
  kolom valt helemaal weg, kop en al. `Land`: `NETHERLANDS…` wordt precies
  `NETHERLANDS`, elk ander land een vaste verzonnen waarde. Codering,
  kolomvolgorde en de breedte van de winkelnaam (23 tekens) blijven; de
  exacte aanhalingstekens niet.

## Controles vóór het schrijven

1. De uitvoer komt door `detect_and_parse`, met evenveel transacties. Per
   transactie gelijk: bron, soort, teken, en de datum precies het aantal
   weken verschoven. Groeperingen blijven gelijk: twee transacties delen in
   de uitvoer een `merchant_key` (en `uid`, rekening, tegenrekening,
   incassant, machtiging, kaartlid, land) als en alleen als dat in de invoer
   zo was.
2. Per afschrift sluit de uitvoer als de invoer sloot, en sluit de keten
   aan waar de invoer aansloot.
3. `privacy_check.find_ibans` vindt niets in de uitvoer.
4. Lekcontrole per vervangen veld: de oorspronkelijke waarde (vanaf 4
   tekens), haar woorden (vanaf 4 tekens met een letter) en haar
   cijferreeksen (vanaf 5 cijfers) staan niet in de uitvoer van dat veld.
   Lange woorden uit vervangen velden staan nergens in de uitvoer.

Faalt een controle, dan schrijft het script niets en meldt het alleen welke
controle faalde.

## Tests

`tests/test_anonimiseer.py`: niets oorspronkelijks in de uitvoer, door
`detect_and_parse` met dezelfde groeperingen, afschriften sluiten en ketens
en gaten blijven, verzamelboekingen, IBAN's, vaste vervanging en
herhaalbaarheid met een sleutelbestand, kenmerken, markeringen in context,
PDNG blijft overgeslagen, onbekende elementen en kolommen, datums en
bedragen, Amex-codering en dag/maand-volgorde, opslag en rechten, en
meldingen zonder inhoud (via subprocess met herkenbare verzonnen strings).

## Risico's en grenzen

Zie de docstring van het script en `CONTRIBUTING.md`: verhuld, niet
versleuteld (woordlengtes, grootte van bedragen, weekdagen en afstanden en
de structuur blijven zichtbaar); categorieën uit `rules.py` werken niet op de
uitvoer; samenhang tussen bestanden alleen binnen één run of met hetzelfde
sleutelbestand; afschriften lopen niet meer per kalendermaand; alleen
CAMT.053 en Amex-CSV.

## Acceptatiecriteria

- Alle tests slagen op Python 3.9 en de nieuwste Python.
- `python3 tools/privacy_check.py` slaagt.
- Het script is nooit op een echt bestand gedraaid tijdens de bouw.

## Na de review van PR #159

Bedreigingsmodel: een bijdrager draait het script op zijn eigen export en
deelt het resultaat. Een aanvaller op dezelfde computer en vijandige
bestanden vallen erbuiten. De productiecode mocht per saldo niet groeien.

**Aangepast:**
- **Datums met tijd.** Een datum met tijd wordt strikt gelezen
  (`datetime.fromisoformat`, `Z` als `+00:00`) en teruggeschreven als de
  verschoven datum met `T00:00:00`, zonder tijdzone; de parser leest alleen
  de datum. Wat niet te lezen is, breekt de run af.
- **Namespaces.** Alleen precies `urn:iso:std:iso:20022:tech:xsd:camt.053.001.NN`
  wordt aangenomen. Onbekende elementen vallen helemaal weg, ook binnen de
  camt-namespace, en blijven niet meer als lege tag staan: ook een
  elementnaam kan iets verraden. Dit vervangt de eerdere keuze om de tag te
  laten staan.
- **Bedragen.** Geen verzameltotaal en geen saldo dat niet nul is, blijft
  gelijk aan het origineel. Gebeurt dat toch, dan krijgt één deel van de
  verzameling een cent extra, of het beginpunt van de saldoketen van die
  rekening, en wordt opnieuw gerekend.
- **Lekcontrole.** Als vangnet zoekt die nu ook in de hele geserialiseerde
  uitvoer naar woorden uit vervangen velden, naar cijferreeksen vanaf 6
  cijfers (buiten bedragen en datums), en naar IBAN's met punten of
  streepjes.
- **Opslag.**
  - Het sleutelbestand mag niet in de uitvoermap staan.
  - Een bestaande uitvoermap moet 0700 zijn.
  - Een sleutelbestand met meer dan één naam (`nlink`) wordt geweigerd.
  - Rechten worden gezet op de open descriptor.
  - Bij een onderbreking wordt gedeeltelijke uitvoer opgeruimd.
- **Meldingen.** Een nieuw sleutelbestand wordt in de foutmelding genoemd,
  zonder pad.
- **Garanties.** Groepering, datumverschuiving en saldoketen gelden binnen
  één run met alle bestanden samen; de saldocontrole loopt over alle
  bestanden, in de volgorde van de keten. Zijn de nepwoorden op, dan breekt
  het script af. Losse letters en getallen tot drie cijfers gaan daarvoor
  door een vaste permutatie per soort en lengte (samen 1.136 waarden), zodat
  die kleine ruimte nooit opraakt. De volgorde komt uit een HMAC met de
  sleutel; elk vast punt wordt met het volgende geruild. Een verschuiving
  zou de afstanden bewaren: bij `06-12-34-56-78` verraadt dan één bekend
  groepje het hele nummer.
- **Bewaarde markeringen.** Een veld met alleen `BEA Nr` of `/TRTP/` blijft
  gelijk, en de lekcontrole ziet dat niet meer als lek.
- **Melding.** Na een fout tijdens de rapportage zegt het script dat de
  uitvoer al geschreven was.
- **Documentatie.** De verschuiving heet niet meer geheim: er zijn 131
  mogelijkheden.

**Vereenvoudigd:**
- `TxsSummry` valt altijd weg.
- De uitleg staat in `CONTRIBUTING.md`.
- Het XML-pad gaat mee tijdens het doorlopen.
- Saldi en bedragen worden met dezelfde functies gelezen.
- Bij Amex vervalt de exacte opmaak van datums en bedragen; de parser leest
  ze hetzelfde.

**Niet gedaan (bekende beperking):**
- volledige bescherming tegen een lokale aanvaller (race conditions);
- UTF-16 (wordt geweigerd);
- fixtures per bank (hoort bij #9).
