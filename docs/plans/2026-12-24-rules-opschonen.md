# Plan: persoonlijke patronen uit rules.py naar eigen regels

Datum: 2026-12-24. Hoort bij #50 (eigen herkenningsregels, PR #106).

## Doel

`app/rules.py` bevat alleen nog regels die voor iedereen in Nederland
bruikbaar zijn: landelijke ketens, banken, overheid en grote diensten.
Regionale publieke diensten (waterschappen, regionale belastinginning,
waterbedrijven, stadsvervoer) blijven: iedereen in die regio betaalt ze.
Lokale en persoonlijke patronen (restaurants en uitjes in één regio, een
eigen lening, beroepsverenigingen, vakantiebestemmingen, kleine
webwinkels) gaan eruit. Wie ze gebruikte, voegt ze waar nodig toe als eigen
regel in de eigen database.

## Omvang

- `app/rules.py`: 101 alternatieven weg uit 19 regels, waarvan er drie
  helemaal wegvallen (62 naar 59 regels). Er komt niets bij. Van de 101
  worden er 97 een eigen regel; vier vervallen omdat een andere eigen regel
  ze al dekt of omdat de letterlijke tekst te veel zou raken. Na de review
  (#107) zijn Evi en de regionale waterschappen en belastinginning gebleven,
  en is TREKPLEISTER (een drogisterijketen, stond bij de horeca) eruit
  gegaan.
- `tests/test_categories.py`: dezelfde alternatieven weg uit de bevroren
  kopie `OLD_RULES` en uit `PLAN`; een oude regel die daardoor leeg wordt,
  staat er als `None`, zodat de nummers van `PLAN`, `EXTRA_BEFORE` en `ADDED`
  gelijk blijven. De vergelijking blijft even streng: de oude regels min wat
  er weg is, verdeeld volgens `PLAN`, zijn precies de huidige regels.
- `docs/plans/2026-12-06-categorieen-hoofdgroepen.md`: twee vermeldingen van
  een beroepsverzekeraar algemeen gemaakt.
- `CLAUDE.md`: de valkuil over `rules.py` noemt deze opschoning.
- De lijst met eigen regels en het script dat ze via `POST /api/rules`
  invoert, staan bewust niet in de repository: ze verraden dezelfde
  gegevens.

## Wat er verandert voor wie de patronen gebruikte

Eigen regels zoeken letterlijk en gaan vóór alle standaardregels; een
standaardregel was een reguliere expressie op een vaste plek. Daarom:

- `\b`, `^` en lookaheads vervallen. Waar dat een woord ook midden in andere
  tekst laat passen, beslist de gebruiker per regel (overnemen, een langere
  tekst kiezen of weglaten).
- Specifieke regels staan in de invoer boven algemene (een schadeverzekeraar
  boven de beroepsvereniging met dezelfde naam).
- Zonder eigen regels vallen deze transacties terug op een andere
  standaardregel of op *Overig*. Er gaat niets verloren: categorieën worden
  bij elke weergave opnieuw berekend, en handmatige keuzes en
  tegenpartij-regels blijven voorgaan.

## Volgorde van uitrollen

Het opschonen en de eigen regels (#106) gaan in dezelfde release. Direct na
het bijwerken van de productie voert de eigenaar de eigen regels in met het
script, eerst in de proefstand (die test elke regel en slaat niets op).

## Taken

1. [x] Lijst van alternatieven: blijft, wordt eigen regel, of vervalt (buiten
   de repository; elke eigen regel door `validate_own_rule`).
2. [x] `rules.py` en `tests/test_categories.py` opschonen.
3. [x] Invoerscript met proefstand, overslaan van dubbele regels,
   conflicten, stoppen bij een fout en inloggen; getest op een
   wegwerpdatabase met demogegevens.
4. [ ] Pull request, review, merge.
5. [ ] Na de release: eigen regels invoeren op de productie (eigenaar).

## Risico's

- Een alternatief dat toch landelijk is, verdwijnt voor andere gebruikers.
  Beperkt: de review heeft de lijst nagelopen (Evi en de regionale
  publieke diensten zijn daardoor gebleven), en wie er een mist, maakt een
  eigen regel of vraagt hem aan met een issue.
- Zonder de eigen regels vallen enkele omschrijvingen in een bredere
  standaardregel (bijvoorbeeld *Stichting …* naar *Goede doelen*). Na het
  invoeren gaan de eigen regels voor; voor andere gebruikers verandert er
  niets.
- De geschiedenis van git bevat de oude patronen nog. Herschrijven vraagt een
  force-push op een beschermde `main`; dat doen we niet. Het doel is dat ze
  vanaf nu niet meer in de repository staan.

## Acceptatiecriteria

- Alle tests slagen; elk patroon in `RULES` compileert met `re.I` en elke
  categorie bestaat in `CATEGORIES`.
- `git grep` op de weggehaalde namen vindt niets meer buiten de geschiedenis.
- De invoer van de eigen regels is op een wegwerpdatabase getest: alles
  toegevoegd, bij een tweede keer alles overgeslagen, een conflict met een
  bestaande regel geeft exitcode 1, bij een fout stopt de invoer, en een
  verkeerd wachtwoord geeft een duidelijke melding.
