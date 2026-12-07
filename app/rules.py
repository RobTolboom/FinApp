"""Standaardcategorieën, hoofdgroepen en herkenningsregels.

De categorieën liggen vast: ze zijn niet bewerkbaar in de app. Mis je een
categorie, vraag die dan aan met een issue. Een hernoemde categorie vraagt
naast een wijziging hier ook een omzetting in `MIGRATIONS` (app.py) voor
bestaande keuzes in de database. Een nieuwe categorie kan zonder omzetting,
mits niemand een eigen categorie met dezelfde naam en een andere soort heeft
(die zou anders stil anders gaan meetellen); noem haar dan in
`ADDED_AFTER_V2` in tests/test_categories.py.

Regels worden van boven naar beneden getoetst; de eerste match wint. Een
patroon is een reguliere expressie die wordt toegepast op 'tegenpartij +
omschrijving' (hoofdletterongevoelig). Tip: gebruik \\b voor woordgrenzen,
zodat 'HUUR' niet ook 'KOSTUUMVERHUUR' raakt.

Soorten (per hoofdgroep):
  expense  = uitgave (telt mee in je uitgaven)
  income   = inkomsten
  transfer = geld verplaatsen (telt nergens mee: eigen rekeningen,
             creditcardaflossingen waarvan je de details al importeert,
             vermogensmutaties zoals beleggen of de verkoop van een huis)
"""

# Hoofdgroepen in de volgorde van de app (en van onder naar boven in de
# gestapelde maandgrafiek): naam, soort, kleur. Palet "Diep fjord" (#95).
GROUPS = [
    ("Wonen",            "expense",  "#007798"),
    ("Zorg",             "expense",  "#78b2ea"),
    ("Financieel",       "expense",  "#656970"),
    ("Media & software", "expense",  "#a291da"),
    ("Huishouden",       "expense",  "#00889e"),
    ("Vervoer",          "expense",  "#b792d5"),
    ("Vrije tijd",       "expense",  "#5968ac"),
    ("Vakantie",         "expense",  "#c6ad5c"),
    ("Overige uitgaven", "expense",  "#7665a7"),
    ("Niet ingedeeld",   "expense",  "#9fa4ab"),
    ("Inkomsten",        "income",   "#4a5560"),  # de inkomstenlijn zelf gebruikt --ink
    ("Overboekingen",    "transfer", "#8b95a1"),
]

# Zelf toegevoegde categorieën (uit oudere versies) horen bij de groep van
# hun soort.
OWN_SECTION = {"expense": "Overige uitgaven", "income": "Inkomsten", "transfer": "Overboekingen"}

# naam, hoofdgroep; de volgorde binnen een groep bepaalt de tint
CATEGORIES = [
    ("Huur & hypotheek",                 "Wonen"),
    ("VvE & servicekosten",              "Wonen"),
    ("Energie",                          "Wonen"),
    ("Water",                            "Wonen"),
    ("Telecom & internet",               "Wonen"),
    ("Gemeentelijke belastingen",        "Wonen"),
    ("Huis & tuin",                      "Wonen"),
    ("Laden & tanken",                   "Vervoer"),
    ("Parkeren",                         "Vervoer"),
    ("Auto & onderhoud",                 "Vervoer"),
    ("Openbaar vervoer & taxi",          "Vervoer"),
    ("Boodschappen",                     "Huishouden"),
    ("Persoonlijke verzorging",          "Huishouden"),
    ("Huisdieren",                       "Huishouden"),
    ("Zorgverzekering",                  "Zorg"),
    ("Zorgkosten",                       "Zorg"),
    ("Tandarts",                         "Zorg"),
    ("Brillen & lenzen",                 "Zorg"),
    ("Software & apps",                  "Media & software"),
    ("Streaming",                        "Media & software"),
    ("Kranten & tijdschriften",          "Media & software"),
    ("Boeken & luisterboeken",           "Media & software"),
    ("Uit eten & drinken",               "Vrije tijd"),
    ("Bezorging & afhaal",               "Vrije tijd"),
    ("Cultuur & uitjes",                 "Vrije tijd"),
    ("Sport & wellness",                 "Vrije tijd"),
    ("Hobby & spellen",                  "Vrije tijd"),
    ("Reizen",                           "Vakantie"),
    ("Overnachtingen",                   "Vakantie"),
    ("Uitgaven op vakantie",             "Vakantie"),
    ("Verzekeringen",                    "Financieel"),
    ("Leningen & studieschuld",          "Financieel"),
    ("Belastingen & overheid",           "Financieel"),
    ("Bank- & kaartkosten",              "Financieel"),
    ("Winkelen",                         "Overige uitgaven"),
    ("Cadeaus & attenties",              "Overige uitgaven"),
    ("Goede doelen",                     "Overige uitgaven"),
    ("Loterijen",                        "Overige uitgaven"),
    ("Beroep & lidmaatschappen",         "Overige uitgaven"),
    ("Declaraties werkgever",            "Overige uitgaven"),  # zelf toekennen, zie TX_ONLY
    ("Overig",                           "Niet ingedeeld"),
    ("Betalingen aan personen",          "Niet ingedeeld"),
    ("Contant geld",                     "Niet ingedeeld"),
    ("Creditcard (ongespecificeerd)",    "Niet ingedeeld"),
    ("Salaris",                          "Inkomsten"),
    ("Belastingdienst & toeslagen",      "Inkomsten"),
    ("Rente & dividend",                 "Inkomsten"),
    ("Terugbetalingen (Tikkie e.d.)",    "Inkomsten"),
    ("Schenkingen & giften",             "Inkomsten"),
    ("Overige inkomsten",                "Inkomsten"),
    ("Interne overboeking",              "Overboekingen"),
    ("Creditcard aflossing",             "Overboekingen"),
    ("Sparen & beleggen",                "Overboekingen"),
    ("Aflossing hypotheek",              "Overboekingen"),
]

# Hoogstens zoveel wit wordt door de kleur van een groep gemengd voor de
# lichtste categorie; lichter valt weg tegen de lege baan van een balk.
MAX_TINT = 0.40


def tint(color, share):
    """Mengt een kleur (#rrggbb) met wit; share 0 = de kleur zelf."""
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    mix = lambda v: round(v + (255 - v) * share)  # noqa: E731
    return "#%02x%02x%02x" % (mix(r), mix(g), mix(b))


# Categorieën die alleen voor één transactie gelden, nooit als regel voor de
# hele tegenpartij: een hotel of vlucht voor je werk ziet er hetzelfde uit als
# een privéreis bij dezelfde partij (#101).
TX_ONLY = {"Declaraties werkgever"}


def catalog():
    """De standaardcategorieën als lijst van dicts, met soort, kleur en
    volgorde afgeleid van hun hoofdgroep."""
    groups = {name: (i, kind, color) for i, (name, kind, color) in enumerate(GROUPS)}
    members = {}
    for name, section in CATEGORIES:
        members.setdefault(section, []).append(name)
    out = []
    for i, (name, section) in enumerate(CATEGORIES):
        _, kind, color = groups[section]
        siblings = members[section]
        pos = siblings.index(name)
        share = MAX_TINT * pos / (len(siblings) - 1) if len(siblings) > 1 else 0
        out.append({"name": name, "kind": kind, "color": tint(color, share), "sort": i, "section": section})
    return out


def sections():
    return [{"name": name, "kind": kind, "color": color, "sort": i}
            for i, (name, kind, color) in enumerate(GROUPS)]


# Categorieën die nooit meetellen in overzicht en gemiddelden (eenmalige
# meevallers). Ze blijven zichtbaar bij Transacties.
EXCLUDE_FROM_AVERAGES = {"Schenkingen & giften"}

# (patroon, categorie, opties)
# opties: source = 'bank'|'amex', sign = 'in'|'out'
RULES = [
    # --- overboekingen, aflossingen, vermogen
    (r"SPAARREKENING|SENT FROM N26", "Interne overboeking", {}),
    # Evi-beleggingsrekening: stortingen via iDEAL aan 'Van Lanschot N.V.' en
    # onttrekkingen 'Van Lanschot Kempen inzake EVI'
    (r"INZAKE EVI|EVIREKENING|^VAN LANSCHOT N\.V\.|DERDENGELDEN .*NOTARIS|NOTARIS.*DERDENGELDEN|BELEGGERSGIRO|BELEGGINGSREKENING", "Sparen & beleggen", {}),
    (r"OPEN BANK", "Leningen & studieschuld", {"sign": "out"}),
    (r"AMERICAN EXPRESS|\bAMEX\b", "Creditcard aflossing", {"source": "bank"}),
    (r"HARTELIJK BEDANKT VOOR UW BETALING|BETALING ONTVANGEN|UW BETALING", "Creditcard aflossing", {"source": "amex"}),
    (r"INTERNATIONAL CARD SERVICES|INT CARD SERVICES|ICS CARDS|\bICS\b", "Creditcard (ongespecificeerd)", {"source": "bank", "sign": "out"}),

    # --- inkomsten
    (r"SALARIS|\bLOON\b", "Salaris", {"sign": "in"}),
    (r"TIKKIE|BETAALVERZOEK|WIEBETAALTWAT|RESERVERING", "Terugbetalingen (Tikkie e.d.)", {"sign": "in"}),

    # --- specifieke uitzonderingen die anders door een bredere regel worden gepakt
    (r"KOSTUUMVERHUUR", "Winkelen", {}),
    (r"MAXI ZOO|DIERENKLINIEK|KATTENKLINIEK|DIERENARTS|DIERENSPECIAAL|ZOOPLUS|PETS PLACE|\bDIERENLOT\b", "Huisdieren", {}),
    (r"FITNESS|WEFITNESS|BASIC.FIT|SPORTSCHOOL|SAUNA|THERMEN|BAD NIEUWESCHANS|WELLNESS|ZWEMBAD|YOGA|PADEL|TENNIS|GOLF", "Sport & wellness", {}),
    (r"SMYTHS|INTERTOYS|BART SMIT|GREETZ|TOPBLOEMEN|TOPGESCHENKEN|BLOEMEN|BLOEMIST|FLEUROP|KAARTJE2GO|CADEAU|\bKADO\b", "Cadeaus & attenties", {"sign": "out"}),
    (r"SPROOKJESHOF", "Cultuur & uitjes", {}),
    (r"\bONVZ\b", "Zorgverzekering", {}),
    (r"VVAA SCHADE", "Verzekeringen", {}),
    (r"GAMEFOUND|KICKSTARTER|BOARDGAMEARENA|999 GAMES|MANTICGAMES|SPELLENWINKEL|BORDSPEL|PEAKDESIGN|PEAK DESIGN|KASE FILTERS|VERREKIJKER|CAMERANU|KAMERA EXPRESS", "Hobby & spellen", {"sign": "out"}),
    (r"EUROPEAN SOCIETY|NEDERLANDSE VERE\b|ANESTHESIOLOGIE|ANESTHE|VVAA(?! SCHADE)|VEREN?IGING VVAA|MEDISCHE GESCHIEDENIS|\bCNV\b|\bFNV\b|\bKNMG\b|\bLAD\b|KURSUSPORTALEN|CONGRES|BIG-REGISTER|GENOOTSCHAP|MYSCRUBS", "Beroep & lidmaatschappen", {"sign": "out"}),
    (r"WERELDPAS|BANKKOSTEN|KOSTEN BETAALPAKKET|KAARTLIDMAATSCHAPSBIJDRAGE|BIJDRAGE EXTRA KAART|JAARLIJKSE BIJDRAGE", "Bank- & kaartkosten", {}),

    # --- betalingsverzoeken aan personen (niet zakelijk)
    (r"(TIKKIE|BETAALVERZOEK).*\b(DINER|DINNER|ETEN|ETENTJE|LUNCH|BORREL|FRIET|FRIETTENT|BBQ|PIZZA|SUSHI|DRANKJES|BIER)\b", "Uit eten & drinken", {"sign": "out"}),
    (r"(TIKKIE|BETAALVERZOEK).*\b(PROMOTIE|AFSCHEID|VERJAARDAG|JUBILEUM|BRUILOFT|GEBOORTE|PENSIOEN|GESCHENK)\b", "Cadeaus & attenties", {"sign": "out"}),
    (r"VIA TIKKIE(?! ZAKELIJK)|(?<!ZAKELIJK )BETAALVERZOEK", "Betalingen aan personen", {"sign": "out"}),

    # --- vaste lasten
    (r"HYPOTHE|\bHUUR\b|HUURPENNING|WONINGCORPORATIE", "Huur & hypotheek", {}),
    (r"VVE |VERENIGING VAN EIGENAARS|SERVICEKOSTEN", "VvE & servicekosten", {}),
    (r"VERHUIZING|JAN DE JONG VERHUIZ", "Huis & tuin", {}),
    # laadpas van een energieleverancier: vóór de energieregel (#95)
    (r"VATTENFALL INCHARGE", "Laden & tanken", {}),
    (r"ENECO|VATTENFALL|ESSENT|GREENCHOICE|BUDGET ENERGIE|ENERGIEDIRECT|FRANK ENERGIE|TIBBER|VAANSTER|THREEFORCE", "Energie", {}),
    (r"WATERBEDRIJF|VITENS|WATERLEIDING|\bWMD\b|EVIDES|\bPWN\b|OASEN", "Water", {}),
    (r"VODAFONE|ZIGGO|\bKPN\b|T-MOBILE|ODIDO|TELE2|SIMYO|BEN NEDERLAND|YOUFONE|DELTA FIBER|CAIWAY|FREEDOM INTERNET", "Telecom & internet", {}),
    (r"\bONVZ\b|ZILVEREN KRUIS|MENZIS|CZ GROEP|CZ ZORG|\bVGZ\b|\bDSW\b|ZORGVERZEKER", "Zorgverzekering", {}),
    (r"VERZEKER|TAF BV|BALOISE|CENTRAAL BEHEER|NATIONALE.NEDERLANDEN|\bASR\b|ACHMEA|INTERPOLIS|OHRA|UNIVE|FBTO|ALLIANZ|AEGON|MOTORVOERTUIGEN", "Verzekeringen", {}),
    (r"TANDARTS", "Tandarts", {}),
    (r"OPTICIEN|HANS ANDERS|PEARLE|SPECSAVERS|LENSPLAZA|VISION DIRECT|LENSON", "Brillen & lenzen", {}),
    (r"APOTHEEK|HUISARTS|FYSIO|ZIEKENHUIS|PHARMA|MDT X-RAY|HIELSPOOR", "Zorgkosten", {}),
    (r"\bDUO\b|STUDIESCHULD|\bLENING\b|KREDIET|FINANCIERING|SANTANDER CONSUMER", "Leningen & studieschuld", {}),
    (r"SCHENKING|GEFELICITEERD MET JE VERJAARDAG|PRETTIGE FEESTDAGEN", "Schenkingen & giften", {"sign": "in"}),
    (r"BELASTINGDIENST.*\b(?=[A-Z0-9-]*[A-Z])[A-Z0-9]{1,3}-[A-Z0-9]{2,3}-[A-Z0-9]{1,3}\b|MOTORRIJTUIGENBELASTING", "Auto & onderhoud", {"sign": "out"}),
    (r"BELASTINGDIENST", "Belastingdienst & toeslagen", {"sign": "in"}),
    (r"TERUGGAAF", "Overige inkomsten", {"sign": "in"}),
    (r"BELASTINGSAMENWERKING|LOKALE BELASTINGEN|WATERSCHAP|NOORDERZIJLVEST|HUNZE EN AAS|\bBSGR\b|NOORDENBELASTING|(GEMEENTE|GEM\. )[\s\S]*\b(AANSLAG|OZB|AFVALSTOFFEN|AFVALHEFFING|RIOOLHEFFING|RIOOLRECHT)", "Gemeentelijke belastingen", {}),
    (r"BELASTINGDIENST|BELASTINGKANT|BELASTINGKANTOOR|GEMEENTE|GEM\. |\bCJIB\b|KADASTER|MINISTERIE|\bRDW\b", "Belastingen & overheid", {}),

    # --- digitale abonnementen en media
    (r"CLAUDE\.AI|ELEVENLABS|\bSUNO\b|HOSTHAVOC|\bTRMNL\b|SOVERIN|MVOS WEBDESIGN|ANTHROPIC|OPENAI|CHATGPT|1PASSWORD|BACKBLAZE|TODOIST|READCUBE|SIGNAL FOUNDATION|CAPTIVATE|MIJNDOMEIN|CLOUDFLARE|GITHUB|DROPBOX|MICROSOFT|GOOGLE|NOTION|ADOBE|\bSPARK\b|READDLE|SYNOLOGY|CULTUREDCODE|SETAPP|ICLOUD|MONEYBIRD", "Software & apps", {}),
    (r"KINDLE|AUDIBLE|WUXIAWORLD|STORYTEL", "Boeken & luisterboeken", {}),
    (r"\bNRC\b|VOLKSKRANT|DAGBLAD|TROUW|DE CORRESPONDENT|DPG MEDIA|MEDIAHUIS", "Kranten & tijdschriften", {}),
    (r"AMZN DIGITAL|NETFLIX|HBOMAX|HBO MAX|DISNEY|SPOTIFY|NLZIET|VIDEOLAND|AMZNPRIME|PRIME VIDEO|YOUTUBE|APPLE\.COM/BILL|PLEX|TRAKT|NINTENDO|PLAYSTATION|STEAM", "Streaming", {}),

    # --- reizen (voor horeca/overheid, zodat hotels niet elders belanden)
    (r"MELIA|MELIÁ|BANYAN|BOOKING\.COM|AIRBNB|HOTEL|RADISSON|HILTON|MARRIOTT|\bIBIS\b|LANDAL|CENTER PARCS|LODGE|CAMPING|SHINGWEDZI", "Overnachtingen", {}),
    (r"\bKLM\b|TRANSAVIA|RYANAIR|EASYJET|LUFTHANSA|AIRLINE|AIRPORT|AIRSIDE|MAYFAIR JET|\bAIR\b|AIRWAYS|AIRLINES|AIRLINK|DERTOUR|EUROSTAR|12GO|\bUKVI\b|AIRALO|MAGLEV|HERTZ|\bAVIS\b|EUROPCAR|\bSIXT\b|BIDVEST|CAR RENTAL|RIKSJA|SCHIPHOL|GUARANT|SUNWEB|SUMMIT TRAVEL|TUI |CORENDON|WAGENBORG|DOEKSEN|TESO|M\.S\.ROTTUM|TRAVELLE", "Reizen", {}),
    (r"WINE TRAM|SAFARI|DIVERS|FUNIVIA|FUNBOOKER|VAKANTIE|SANPARKS|\bKNP\b|BALI|WWW\.DUS\.COM|GAME RES", "Uitgaven op vakantie", {}),

    # --- horeca (voor boodschappen: 'pizzabakker' is geen bakker)
    (r"THUISBEZORGD|TAKEAWAY|UBER ?EATS|DELIVEROO|DOMINO|SITEDISH", "Bezorging & afhaal", {}),
    (r"CAFE|CAFÉ|RESTAURANT|RESTAUTANT|HEERLIJKHEID|VALK WESTERBROEK|VERMAAT|\bREST\. |STARBUCKS|MC ?DONALD|BURGER|PIZZA|SUSHI|BISTRO|BRASSERIE|LUNCH|VENDING|STADSCAFE|\bBAR\b|TAPAS|BODEGA|EATHAI|\bPHO\b|FUSION|AFGHAANS|NEW SIN GUANG|HANA SATO|BOEDDHA|DRIE GEZUSTERS|PIECE OF CAKE|MUCHO MAS|PACHAMAMA|BETERE TIJDEN|FOUR ROSE|\bAMARI\b|BRAKZAND|EPICO|HANZEBORG|FRIETTENT|SNACKBAR|IJSSALON|RINCON|MADRE AMIGA|MISULU|PAKHUUS|GRAND CAFE|EETCAFE|KEBAB|SHOARMA|WOK|HERBERG|HMSHOST|SOEPBOER|NIEUWE KOLK|VILLA OLIVIA|STRAND TIEN|PAVILJOEN|TEROEMBOE|KITCHEN|RISTORANTE|\bREST A\b|EETWINKEL|MOFONGO|DON PABLO|TREKPLEISTER|PRET A MANGER|GASTRONO", "Uit eten & drinken", {}),

    # --- dagelijks
    (r"MARLEY ?SPOON|HELLOFRESH|GRUTTO|ALBERT HEIJN|\bAH\b|JUMBO|LIDL|ALDI|\bPLUS\b|\bDIRK\b|DEKAMARKT|\bCOOP\b|\bSPAR\b|PICNIC|EKOPLAZA|VOMAR|HOOGVLIET|MARQT|CRISP|KAUFLAND|HANOS|MAKRO|VERSHAL|BAKKERIJ|\bBAKKER\b|SLAGER|KAASHANDEL|GROENTEBOER|MARKET|MERCADO|CHAMPAGNE|\bCHAMP |WIJNHANDEL|GALL & GALL|SLIJTERIJ", "Boodschappen", {}),
    (r"PLUGSURFING|SUPERCHARG|SHELL RECHARGE|SHELL EV|FASTNED|IONITY|ALLEGO|VATTENFALL INCHARGE|\bESSO\b|\bSHELL\b|\bBP\b|\bTOTAL\b|\bTINQ\b|\bTANGO\b|\bEV\d{3,5}\b|\bENI\b|ENGEN", "Laden & tanken", {}),
    (r"Q-PARK|PARKEER|PARKING|PARKMOBILE|YELLOWBRICK|EASYPARK|INTERPARKING|APCOA|AUTO PARCS", "Parkeren", {}),
    (r"TESLA|POLESTAR|CARSUB|BROEKHUIS|\bANWB\b|KWIK.FIT|GARAGE|WASSTRAAT|AANHANGWAGEN|BANDEN|CARWASH", "Auto & onderhoud", {}),
    (r"OVPAY|NS GROEP|NS REIZIGERS|\bNS\b|ARRIVA|QBUZZ|KEOLIS|CONNEXXION|\bGVB\b|\bRET\b|\bHTM\b|METRO|OV-CHIPKAART|TRANSLINK|UBER(?! ?EATS)|\bUBR\b|\bBOLT\b|TAXI|\bTFL\b", "Openbaar vervoer & taxi", {}),
    (r"FEVER\*|TABLAO|FLAMENCO|PALACIO REAL|MUSEUM|MUSEO|MUSEE|THEATER|THEATRE|THEATR|TICKETING|ZOOPARC|DIERENPARK|PHANTASIALAND|EFTELING|PRETPARK|LASER GAME|VILLA ROMANA|NOORDERZON|SCHOUWBURG|BIOSCOOP|PATHE|KINEPOLIS|\bVUE\b|CONCERT|TICKETMASTER|TICKETCOUNTER|WEEZEVENT|SPOT GRONINGEN|DE MARKIES|PRINSENHOF|OCEARIUM|JARDIN|DIERENTUIN|\bZOO\b|BOULDERS|PUERTA DE|RIJKSMUSEUM|ZUMMERB|FESTIVAL|ESCAPE", "Cultuur & uitjes", {}),
    (r"STAATSLOTERIJ|POSTCODE LOTERIJ|LOTERIJ ORGANISATIE|NEDERLANDSE LOTERIJ|LOTTO|VRIENDENLOTERIJ|GROTE CLUBACTIE", "Loterijen", {}),
    (r"GOEDE DOEL|\bKWF\b|UNICEF|RODE KRUIS|ARTSEN ZONDER|GREENPEACE|\bWNF\b|NATUURMONUMENTEN|SPOEDEISENDE HULP BIJ KIN|AMNESTY|HARTSTICHTING|KINDERPOSTZEGELS", "Goede doelen", {}),
    (r"GELDAUTOMAAT|GELDMAAT|\bGEA\b|\bATM\b|GELDOPNAME", "Contant geld", {}),
    (r"BAUHAUS|VENTILATIE|INTRATUIN|TUINWERELD|PLANTJES|PRATESI|TUINCENTRUM|GROENOVATIE|GREENOVATION|GROENE REGIO|KWANTUM|\bJYSK\b|HOME24|LOODS 5|LEENBAKKER|IKEA|GAMMA|PRAXIS|KARWEI|HORNBACH|HUBO|KAMPHUIS KOOK|DELOOX|ZUIVER|LINNEN|KUNSTINLIJST|SCHILDERWERK|BEVER|FLINDERS|FONQ|WOONWINKEL", "Huis & tuin", {}),
    (r"BOLDKING|BARBERSHOP|BARBIER|KAPSALON|KAPPER|VISAGIE|HAIR|NAGELSTUDIO|SCHOONHEID|DM-DROGERIE|\bDM\b|KRUIDVAT|\bETOS\b|DOUGLAS|RITUALS|PARFUM|PERFUMERIA|EASYCOSMETIC|LUSH|\bBOOTS\b|SEPHORA", "Persoonlijke verzorging", {}),
    (r"APPLE\.COM/(?!BILL)|WEFASHION|DARN TOUGH|ON CLOUD|\bETSY\b|ALLSAFE|EUROHELL|ONLINEWINKEL|CLOUD STORE|\bINVZI\b|SUUNTO|ACTION|HEMA|BOL\.COM|BOLCOM|COOLBLUE|AMAZON|TEMU|WEHKAMP|ZALANDO|OTTO B\.?V|\bOTTO\b|ADIDAS|NIKE|DECATHLON|\bSCORE\b|WE FASHION|HILFIGER|DEDOLES|MEDIA MARKT|APPLE STORE|CAMERANU|KOOISTRA|BLOKKER|XENOS|PRIMARK|H&M|UNIQLO|BOEKHANDEL|BRUNA|TOPBLOEMEN|TOPGESCHENKEN|BLOEMEN|FRITZSHOP|PROWIN|JAMEY FITZ|SURFSPOT|FIETS|BIKE|GREETZ|KAMERA EXPRESS|PLUTO SPORT|SPELLENWINKEL|BUDGETTROPHY|APPLE\.COM NL|\bCIGO\b|PRIMERA", "Winkelen", {}),
    # vangnet: overige stichtingen zijn meestal goede doelen (maar niet
    # betaaldienstverleners zoals 'Stichting Mollie Payments')
    (r"STICHTING (?!MOLLIE|DERDENGELDEN|PAY|BELEGGERS|KOSTUUM)", "Goede doelen", {"sign": "out"}),
]
