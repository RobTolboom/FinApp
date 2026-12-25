"""Tests voor de vaste indeling in hoofdgroepen (#95): de catalogus, de
herkenningsregels na het splitsen, de lader, de controle bij categoriseren en
de rekenlogica die op vaste categorienamen leunt. Alle gegevens zijn verzonnen.

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import http.client
import json
import os
import re
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app"))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))

import app  # noqa: E402
import engine  # noqa: E402
import parsers  # noqa: E402
import rules  # noqa: E402
import telling  # noqa: E402


def split_top(p):
    """Splitst een patroon op | op het hoogste niveau: niet binnen haakjes
    (ook lookarounds), niet in een tekenklasse en niet na een backslash."""
    out, buf, depth, in_class, esc = [], "", 0, False, False
    for ch in p:
        if esc:
            buf += ch; esc = False; continue
        if ch == "\\":
            buf += ch; esc = True; continue
        if in_class:
            buf += ch
            if ch == "]":
                in_class = False
            continue
        if ch == "[":
            in_class = True
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == "|" and depth == 0:
            out.append(buf); buf = ""; continue
        buf += ch
    out.append(buf)
    return out


# ---------------------------------------------------------------- bevroren
# De herkenningsregels zoals ze tot en met versie 1 waren (app/rules.py vóór
# #95), zonder de persoonlijke en lokale patronen die daarna naar eigen
# regels zijn gegaan (#50); een regel die daardoor leeg werd, staat er als
# None, zodat de nummers gelijk blijven. Verder niet aanpassen: dit is het
# vergelijkingspunt voor het splitsen.
OLD_RULES = [
    # --- overboekingen, aflossingen, vermogen
    (r"SPAARREKENING|SENT FROM N26", "Interne overboeking", {}),
    (r"INZAKE EVI|EVIREKENING|DERDENGELDEN .*NOTARIS|NOTARIS.*DERDENGELDEN|BELEGGERSGIRO|BELEGGINGSREKENING", "Vermogen & beleggen", {}),
    None,  # leeg na het opschonen van persoonlijke patronen
    (r"AMERICAN EXPRESS|\bAMEX\b", "Creditcard aflossing", {"source": "bank"}),
    (r"HARTELIJK BEDANKT VOOR UW BETALING|BETALING ONTVANGEN|UW BETALING", "Creditcard aflossing", {"source": "amex"}),
    (r"INTERNATIONAL CARD SERVICES|INT CARD SERVICES|ICS CARDS|\bICS\b", "Creditcard ICS (ongespecificeerd)", {"source": "bank", "sign": "out"}),

    # --- inkomsten
    (r"SALARIS|\bLOON\b", "Salaris", {"sign": "in"}),
    (r"TIKKIE|BETAALVERZOEK|WIEBETAALTWAT|RESERVERING", "Terugbetalingen (Tikkie e.d.)", {"sign": "in"}),

    # --- specifieke uitzonderingen die anders door een bredere regel worden gepakt
    (r"KOSTUUMVERHUUR", "Winkelen", {}),
    (r"MAXI ZOO|DIERENKLINIEK|KATTENKLINIEK|DIERENARTS|DIERENSPECIAAL|ZOOPLUS|PETS PLACE|\bDIERENLOT\b", "Huisdieren", {}),
    (r"FITNESS|WEFITNESS|BASIC.FIT|SPORTSCHOOL|SAUNA|THERMEN|WELLNESS|ZWEMBAD|YOGA|PADEL|TENNIS|GOLF", "Sport & wellness", {}),
    (r"SMYTHS|INTERTOYS|BART SMIT|GREETZ|TOPBLOEMEN|TOPGESCHENKEN|BLOEMEN|BLOEMIST|FLEUROP|KAARTJE2GO|CADEAU|\bKADO\b", "Cadeaus & attenties", {"sign": "out"}),
    None,  # leeg na het opschonen van persoonlijke patronen
    (r"\bONVZ\b", "Verzekeringen", {}),
    (r"GAMEFOUND|KICKSTARTER|BOARDGAMEARENA|999 GAMES|SPELLENWINKEL|BORDSPEL|PEAKDESIGN|PEAK DESIGN|VERREKIJKER|CAMERANU|KAMERA EXPRESS", "Hobby & spellen", {"sign": "out"}),
    (r"\bCNV\b|\bFNV\b|CONGRES|GENOOTSCHAP", "Beroep & lidmaatschappen", {"sign": "out"}),
    (r"WERELDPAS|BANKKOSTEN|KOSTEN BETAALPAKKET|KAARTLIDMAATSCHAPSBIJDRAGE|BIJDRAGE EXTRA KAART|JAARLIJKSE BIJDRAGE", "Bank- & kaartkosten", {}),

    # --- betalingsverzoeken aan personen (niet zakelijk)
    (r"(TIKKIE|BETAALVERZOEK).*\b(DINER|DINNER|ETEN|ETENTJE|LUNCH|BORREL|FRIET|FRIETTENT|BBQ|PIZZA|SUSHI|DRANKJES|BIER)\b", "Horeca & uit eten", {"sign": "out"}),
    (r"(TIKKIE|BETAALVERZOEK).*\b(PROMOTIE|AFSCHEID|VERJAARDAG|JUBILEUM|BRUILOFT|GEBOORTE|PENSIOEN|GESCHENK)\b", "Cadeaus & attenties", {"sign": "out"}),
    (r"VIA TIKKIE(?! ZAKELIJK)|(?<!ZAKELIJK )BETAALVERZOEK", "Betalingen aan personen", {"sign": "out"}),

    # --- vaste lasten
    (r"HYPOTHE|VVE |VERENIGING VAN EIGENAARS|\bHUUR\b|HUURPENNING|WONINGCORPORATIE|SERVICEKOSTEN|VERHUIZING", "Wonen", {}),
    (r"ENECO|VATTENFALL|ESSENT|GREENCHOICE|BUDGET ENERGIE|ENERGIEDIRECT|FRANK ENERGIE|TIBBER|VAANSTER|THREEFORCE|WATERBEDRIJF|VITENS|WATERLEIDING|\bWMD\b|EVIDES|\bPWN\b|OASEN", "Energie & water", {}),
    (r"VODAFONE|ZIGGO|\bKPN\b|T-MOBILE|ODIDO|TELE2|SIMYO|BEN NEDERLAND|YOUFONE|DELTA FIBER|CAIWAY|FREEDOM INTERNET", "Telecom & internet", {}),
    (r"VERZEKER|\bONVZ\b|BALOISE|CENTRAAL BEHEER|NATIONALE.NEDERLANDEN|\bASR\b|ACHMEA|INTERPOLIS|OHRA|UNIVE|FBTO|ZILVEREN KRUIS|MENZIS|CZ GROEP|CZ ZORG|\bVGZ\b|\bDSW\b|ALLIANZ|AEGON|MOTORVOERTUIGEN", "Verzekeringen", {}),
    (r"APOTHEEK|HUISARTS|TANDARTS|FYSIO|ZIEKENHUIS|OPTICIEN|HANS ANDERS|PEARLE|SPECSAVERS|LENSPLAZA|VISION DIRECT|LENSON|PHARMA", "Zorg & apotheek", {}),
    (r"\bDUO\b|STUDIESCHULD|\bLENING\b|KREDIET|FINANCIERING|SANTANDER CONSUMER", "Leningen & studieschuld", {}),
    (r"SCHENKING|GEFELICITEERD MET JE VERJAARDAG|PRETTIGE FEESTDAGEN", "Schenkingen & giften", {"sign": "in"}),
    (r"BELASTINGDIENST.*\b(?=[A-Z0-9-]*[A-Z])[A-Z0-9]{1,3}-[A-Z0-9]{2,3}-[A-Z0-9]{1,3}\b|MOTORRIJTUIGENBELASTING", "Auto, laden & parkeren", {"sign": "out"}),
    (r"BELASTINGDIENST|TERUGGAAF", "Overige inkomsten", {"sign": "in"}),
    (r"BELASTINGDIENST|BELASTINGKANT|BELASTINGKANTOOR|BELASTINGSAMENWERKING|LOKALE BELASTINGEN|GEMEENTE|GEM\. |WATERSCHAP|NOORDERZIJLVEST|HUNZE EN AAS|\bCJIB\b|KADASTER|MINISTERIE|\bRDW\b|\bBSGR\b|NOORDENBELASTING", "Belastingen & overheid", {}),

    # --- digitale abonnementen en media
    (r"CLAUDE\.AI|ELEVENLABS|\bSUNO\b|ANTHROPIC|OPENAI|CHATGPT|1PASSWORD|BACKBLAZE|TODOIST|SIGNAL FOUNDATION|MIJNDOMEIN|CLOUDFLARE|GITHUB|DROPBOX|MICROSOFT|GOOGLE|NOTION|ADOBE|\bSPARK\b|READDLE|SYNOLOGY|CULTUREDCODE|SETAPP|ICLOUD|MONEYBIRD", "Software & abonnementen", {}),
    (r"AMZN DIGITAL|NETFLIX|HBOMAX|HBO MAX|DISNEY|SPOTIFY|NLZIET|VIDEOLAND|KINDLE|AUDIBLE|AMZNPRIME|PRIME VIDEO|YOUTUBE|APPLE\.COM/BILL|STORYTEL|\bNRC\b|VOLKSKRANT|DAGBLAD|TROUW|DE CORRESPONDENT|DPG MEDIA|MEDIAHUIS|PLEX|TRAKT|NINTENDO|PLAYSTATION|STEAM", "Streaming & media", {}),

    # --- reizen (voor horeca/overheid, zodat hotels niet elders belanden)
    (r"\bKLM\b|TRANSAVIA|RYANAIR|EASYJET|LUFTHANSA|AIRLINE|AIRPORT|AIRSIDE|\bAIR\b|AIRWAYS|AIRLINES|DERTOUR|MELIA|MELIÁ|EUROSTAR|12GO|\bUKVI\b|AIRALO|BANYAN|BOOKING\.COM|AIRBNB|HOTEL|RADISSON|HILTON|MARRIOTT|\bIBIS\b|HERTZ|\bAVIS\b|EUROPCAR|\bSIXT\b|CAR RENTAL|RIKSJA|SCHIPHOL|LANDAL|CENTER PARCS|SUNWEB|TUI |CORENDON|WAGENBORG|DOEKSEN|TESO|LODGE|SAFARI|DIVERS|VAKANTIE|CAMPING", "Reizen & vakantie", {}),

    # --- horeca (voor boodschappen: 'pizzabakker' is geen bakker)
    (r"CAFE|CAFÉ|RESTAURANT|RESTAUTANT|VERMAAT|\bREST\. |STARBUCKS|MC ?DONALD|BURGER|THUISBEZORGD|TAKEAWAY|UBER ?EATS|DELIVEROO|PIZZA|SUSHI|BISTRO|BRASSERIE|LUNCH|VENDING|STADSCAFE|\bBAR\b|TAPAS|BODEGA|\bPHO\b|FUSION|AFGHAANS|FRIETTENT|SNACKBAR|IJSSALON|GRAND CAFE|EETCAFE|KEBAB|SHOARMA|WOK|HERBERG|DOMINO|SITEDISH|HMSHOST|SOEPBOER|PAVILJOEN|KITCHEN|RISTORANTE|\bREST A\b|EETWINKEL|PRET A MANGER|GASTRONO", "Horeca & uit eten", {}),

    # --- dagelijks
    (r"MARLEY ?SPOON|HELLOFRESH|GRUTTO|ALBERT HEIJN|\bAH\b|JUMBO|LIDL|ALDI|\bPLUS\b|\bDIRK\b|DEKAMARKT|\bCOOP\b|\bSPAR\b|PICNIC|EKOPLAZA|VOMAR|HOOGVLIET|MARQT|CRISP|KAUFLAND|HANOS|MAKRO|VERSHAL|BAKKERIJ|\bBAKKER\b|SLAGER|KAASHANDEL|GROENTEBOER|MARKET|MERCADO|CHAMPAGNE|\bCHAMP |WIJNHANDEL|GALL & GALL|SLIJTERIJ", "Boodschappen", {}),
    (r"PLUGSURFING|SHELL RECHARGE|SHELL EV|FASTNED|IONITY|ALLEGO|VATTENFALL INCHARGE|TESLA|POLESTAR|CARSUB|BROEKHUIS|\bESSO\b|\bSHELL\b|\bBP\b|\bTOTAL\b|\bTINQ\b|\bTANGO\b|Q-PARK|PARKEER|PARKING|PARKMOBILE|YELLOWBRICK|EASYPARK|INTERPARKING|APCOA|\bANWB\b|KWIK.FIT|GARAGE|WASSTRAAT|AANHANGWAGEN|BANDEN|CARWASH|\bEV\d{3,5}\b|\bENI\b|ENGEN|AUTO PARCS", "Auto, laden & parkeren", {}),
    (r"OVPAY|NS GROEP|NS REIZIGERS|\bNS\b|ARRIVA|QBUZZ|KEOLIS|CONNEXXION|\bGVB\b|\bRET\b|\bHTM\b|METRO|OV-CHIPKAART|TRANSLINK|UBER(?! ?EATS)|\bUBR\b|\bBOLT\b|TAXI|\bTFL\b", "Openbaar vervoer", {}),
    (r"FEVER\*|FLAMENCO|MUSEUM|MUSEO|MUSEE|THEATER|THEATRE|THEATR|TICKETING|ZOOPARC|DIERENPARK|PHANTASIALAND|EFTELING|PRETPARK|LASER GAME|SCHOUWBURG|BIOSCOOP|PATHE|KINEPOLIS|\bVUE\b|CONCERT|TICKETMASTER|TICKETCOUNTER|WEEZEVENT|JARDIN|DIERENTUIN|\bZOO\b|BOULDERS|RIJKSMUSEUM|FESTIVAL|ESCAPE", "Cultuur & uitjes", {}),
    (r"STAATSLOTERIJ|POSTCODE LOTERIJ|LOTERIJ ORGANISATIE|NEDERLANDSE LOTERIJ|LOTTO|VRIENDENLOTERIJ|GROTE CLUBACTIE|GOEDE DOEL|\bKWF\b|UNICEF|RODE KRUIS|ARTSEN ZONDER|GREENPEACE|\bWNF\b|NATUURMONUMENTEN|SPOEDEISENDE HULP BIJ KIN|AMNESTY|HARTSTICHTING|KINDERPOSTZEGELS", "Loterijen & goede doelen", {}),
    (r"GELDAUTOMAAT|GELDMAAT|\bGEA\b|\bATM\b|GELDOPNAME", "Contant geld", {}),
    (r"BAUHAUS|VENTILATIE|INTRATUIN|TUINWERELD|PLANTJES|TUINCENTRUM|KWANTUM|\bJYSK\b|HOME24|LOODS 5|LEENBAKKER|IKEA|GAMMA|PRAXIS|KARWEI|HORNBACH|HUBO|DELOOX|ZUIVER|LINNEN|SCHILDERWERK|BEVER|FLINDERS|FONQ|WOONWINKEL", "Huis & tuin", {}),
    (r"BOLDKING|BARBERSHOP|BARBIER|KAPSALON|KAPPER|VISAGIE|HAIR|NAGELSTUDIO|SCHOONHEID|DM-DROGERIE|\bDM\b|KRUIDVAT|\bETOS\b|DOUGLAS|RITUALS|PARFUM|PERFUMERIA|EASYCOSMETIC|LUSH|\bBOOTS\b|SEPHORA", "Persoonlijke verzorging", {}),
    (r"APPLE\.COM/(?!BILL)|WEFASHION|ON CLOUD|\bETSY\b|ONLINEWINKEL|SUUNTO|ACTION|HEMA|BOL\.COM|BOLCOM|COOLBLUE|AMAZON|TEMU|WEHKAMP|ZALANDO|OTTO B\.?V|\bOTTO\b|ADIDAS|NIKE|DECATHLON|\bSCORE\b|WE FASHION|HILFIGER|DEDOLES|MEDIA MARKT|APPLE STORE|CAMERANU|BLOKKER|XENOS|PRIMARK|H&M|UNIQLO|BOEKHANDEL|BRUNA|TOPBLOEMEN|TOPGESCHENKEN|BLOEMEN|SURFSPOT|FIETS|BIKE|GREETZ|KAMERA EXPRESS|PLUTO SPORT|SPELLENWINKEL|APPLE\.COM NL|PRIMERA", "Winkelen", {}),
    # vangnet: overige stichtingen zijn meestal goede doelen (maar niet
    # betaaldienstverleners zoals 'Stichting Mollie Payments')
    (r"STICHTING (?!MOLLIE|DERDENGELDEN|PAY|BELEGGERS|KOSTUUM)", "Loterijen & goede doelen", {"sign": "out"}),
]


# Verwachte indeling per oude regel (index in OLD_RULES): de nieuwe categorie
# voor de overige alternatieven, per alternatief een afwijking, en de volgorde
# van de categorieën binnen het blok. Niet genoemde regels krijgen alleen de
# nieuwe naam uit de omzetting (app._V2_RENAMES).
# oude index -> (standaard nieuwe categorie, {alternatief: categorie}, volgorde van categorieën in het blok)
PLAN = {
    1: ("Sparen & beleggen", {}, None),
    5: ("Creditcard (ongespecificeerd)", {}, None),
    13: ("Verzekeringen", {r"\bONVZ\b": "Zorgverzekering"}, ["Zorgverzekering", "Verzekeringen"]),
    17: ("Uit eten & drinken", {}, None),
    20: ("Huur & hypotheek", {"VVE ": "VvE & servicekosten", "VERENIGING VAN EIGENAARS": "VvE & servicekosten",
                              "SERVICEKOSTEN": "VvE & servicekosten", "VERHUIZING": "Huis & tuin"},
         ["Huur & hypotheek", "VvE & servicekosten", "Huis & tuin"]),
    21: ("Energie", {a: "Water" for a in ["WATERBEDRIJF", "VITENS", "WATERLEIDING", r"\bWMD\b", "EVIDES", r"\bPWN\b", "OASEN"]},
         ["Energie", "Water"]),
    23: ("Verzekeringen", {a: "Zorgverzekering" for a in [r"\bONVZ\b", "ZILVEREN KRUIS", "MENZIS", "CZ GROEP", "CZ ZORG", r"\bVGZ\b", r"\bDSW\b"]},
         ["Zorgverzekering", "Verzekeringen"]),
    24: ("Zorgkosten", dict([("TANDARTS", "Tandarts")] + [(a, "Brillen & lenzen") for a in
                       ["OPTICIEN", "HANS ANDERS", "PEARLE", "SPECSAVERS", "LENSPLAZA", "VISION DIRECT", "LENSON"]]),
         ["Tandarts", "Brillen & lenzen", "Zorgkosten"]),
    27: ("Auto & onderhoud", {}, None),
    28: ("Belastingdienst & toeslagen", {"TERUGGAAF": "Overige inkomsten"}, ["Belastingdienst & toeslagen", "Overige inkomsten"]),
    29: ("Belastingen & overheid", {a: "Gemeentelijke belastingen" for a in
                                    ["BELASTINGSAMENWERKING", "LOKALE BELASTINGEN", "WATERSCHAP",
                                     "NOORDERZIJLVEST", "HUNZE EN AAS", r"\bBSGR\b", "NOORDENBELASTING"]},
         ["Gemeentelijke belastingen", "Belastingen & overheid"]),
    30: ("Software & apps", {}, None),
    31: ("Streaming", dict([(a, "Boeken & luisterboeken") for a in ["KINDLE", "AUDIBLE", "STORYTEL"]] +
                           [(a, "Kranten & tijdschriften") for a in [r"\bNRC\b", "VOLKSKRANT", "DAGBLAD", "TROUW",
                                                                     "DE CORRESPONDENT", "DPG MEDIA", "MEDIAHUIS"]]),
         ["Boeken & luisterboeken", "Kranten & tijdschriften", "Streaming"]),
    32: ("Reizen", dict([(a, "Overnachtingen") for a in ["MELIA", "MELIÁ", "BANYAN", r"BOOKING\.COM", "AIRBNB", "HOTEL", "RADISSON",
                                                        "HILTON", "MARRIOTT", r"\bIBIS\b", "LANDAL", "CENTER PARCS", "LODGE",
                                                        "CAMPING"]] +
                        [(a, "Uitgaven op vakantie") for a in ["SAFARI", "DIVERS", "VAKANTIE"]]),
         ["Overnachtingen", "Reizen", "Uitgaven op vakantie"]),
    33: ("Uit eten & drinken", {a: "Bezorging & afhaal" for a in ["THUISBEZORGD", "TAKEAWAY", "UBER ?EATS", "DELIVEROO", "DOMINO", "SITEDISH"]},
         ["Bezorging & afhaal", "Uit eten & drinken"]),
    35: ("Laden & tanken", dict([(a, "Parkeren") for a in ["Q-PARK", "PARKEER", "PARKING", "PARKMOBILE", "YELLOWBRICK", "EASYPARK",
                                                          "INTERPARKING", "APCOA", "AUTO PARCS"]] +
                                [(a, "Auto & onderhoud") for a in ["TESLA", "POLESTAR", "CARSUB", "BROEKHUIS", r"\bANWB\b", "KWIK.FIT",
                                                                  "GARAGE", "WASSTRAAT", "AANHANGWAGEN", "BANDEN", "CARWASH"]]),
         ["Laden & tanken", "Parkeren", "Auto & onderhoud"]),
    36: ("Openbaar vervoer & taxi", {}, None),
    38: ("Goede doelen", {a: "Loterijen" for a in ["STAATSLOTERIJ", "POSTCODE LOTERIJ", "LOTERIJ ORGANISATIE", "NEDERLANDSE LOTERIJ",
                                                   "LOTTO", "VRIENDENLOTERIJ", "GROTE CLUBACTIE"]},
         ["Loterijen", "Goede doelen"]),
    43: ("Goede doelen", {}, None),
}
# Bewuste wijzigingen bovenop het verdelen (review van #97). Wie later regels
# toevoegt, verplaatst of opruimt, legt dat hier vast.
# Nieuwe regels vóór het blok van oude regel i:
EXTRA_BEFORE = {
    20: [(r"HYPOTHE", "Huur & hypotheek", {"sign": "out"})],  # alleen afschrijvingen (#135)
    21: [(r"VATTENFALL INCHARGE", "Laden & tanken", {})],   # laadpas niet als energie
}
# Nieuwe alternatieven in het blok van oude regel i, met hun categorie:
ADDED = {
    6: {"VAKANTIEGELD": "Salaris"},                         # #135
    23: {"ZORGVERZEKER": "Zorgverzekering"},
    27: {"MOTORVOERTUIGENBELASTING": "Auto & onderhoud"},   # #135
    29: {r"(GEMEENTE|GEM\. )[\s\S]*\b(AANSLAG|OZB|AFVALSTOFFEN|AFVALHEFFING|RIOOLHEFFING|RIOOLRECHT)": "Gemeentelijke belastingen"},
    35: {"SUPERCHARG": "Laden & tanken"},
}
# Bewust weggehaalde alternatieven: {(i, alternatief)}
REMOVED = {
    (20, "HYPOTHE"),    # staat nu als eigen regel in EXTRA_BEFORE[20] (#135)
}
# Bewust aangescherpte alternatieven: (i, oud alternatief) -> nieuw
# alternatief, in hetzelfde blok en met dezelfde categorie. Vooral
# woordgrenzen, zodat een korte naam niet midden in een woord past (#135).
REPLACED = {
    (21, "ESSENT"): r"\bESSENT\b",                          # niet ESSENTIALS
    (23, "UNIVE"): r"\bUNIV[EÉ]\b",                         # niet UNIVERSITEIT; wel Univé
    (23, "MOTORVOERTUIGEN"): r"MOTORVOERTUIGEN(?!BELASTING)",
    (31, "PLEX"): r"\bPLEX\b",                              # niet SPORTCOMPLEX
    (31, "TRAKT"): r"\bTRAKT\b",                            # niet TRAKTATIE
    (31, "TROUW"): r"\bTROUW\b",                            # niet TROUWRINGEN
    (32, "MELIA"): r"\bMELIA",                              # niet AMELIA
    (32, "MELIÁ"): r"\bMELIÁ",
    (32, "DIVERS"): r"\bDIVERS\b",                          # niet DIVERSE(N)
    (32, "VAKANTIE"): r"VAKANTIE(?!GELD)",
    (33, "UBER ?EATS"): r"\bUBER ?EATS",
    (34, "ALDI"): r"\bALDI",                                # niet RINALDI; wel ALDI123
    (34, "MARKET"): r"MARKET(?!ING|PLACE)",
    (35, "ENGEN"): r"\bENGEN\d*\b",                         # niet TERUGBRENGEN
    (36, "UBER(?! ?EATS)"): r"\bUBER(?! ?EATS)",            # niet HUBERT, AUBERGE
    (40, "ZUIVER"): r"\bZUIVER\b",                          # niet ZUIVERINGSHEFFING
    (40, "BEVER"): r"\bBEVER\d*\b",                         # niet BEVERS
    (41, "LUSH"): r"\bLUSH\d*\b",                           # niet BLUSH
    (42, "ACTION"): r"\bACTION\d*\b",                       # niet TRANSACTION
    (42, "HEMA"): r"\bHEMA\d*\b",                           # niet SCHEMA, THEMA
}


# Na #95 mogen er regels en alternatieven bijkomen; een alternatief uit
# OLD_RULES weghalen of naar een andere categorie verplaatsen vraagt een
# bewuste aanpassing van deze test.
RENAMED = dict(app._V2_RENAMES)


def first_match(rule_list, text, source="bank", sign="out"):
    for pat, cat, opt in filter(None, rule_list):
        if opt.get("source") and opt["source"] != source:
            continue
        if opt.get("sign") and opt["sign"] != sign:
            continue
        if re.search(pat, text, re.I):
            return cat
    return None


class CatalogTest(unittest.TestCase):
    def test_every_category_has_a_known_section(self):
        groups = {g[0] for g in rules.GROUPS}
        names = [c[0] for c in rules.CATEGORIES]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(len(names), 54)
        for name, section in rules.CATEGORIES:
            self.assertIn(section, groups, name)
        self.assertFalse(groups & set(names), "een hoofdgroep heet als een categorie")

    def test_kinds_follow_the_section(self):
        kinds = {g[0]: g[1] for g in rules.GROUPS}
        for c in rules.catalog():
            self.assertEqual(c["kind"], kinds[c["section"]])
            self.assertRegex(c["color"], r"^#[0-9a-f]{6}$")
        self.assertEqual(set(rules.OWN_SECTION), {"expense", "income", "transfer"})

    # Vaste categorieën die na omzetting 2 zijn toegevoegd zonder eigen
    # omzetting. Dat kan alleen als niemand een eigen categorie met dezelfde
    # naam en een andere soort heeft; anders gaat die stil anders meetellen
    # (zie _migrate_2). Bewust zo besloten bij #101.
    ADDED_AFTER_V2 = {"Declaraties werkgever": "expense"}

    def test_frozen_v2_list_matches_the_code(self):
        # een toevoeging mag niet ook in de bevroren lijst staan: dan zou
        # _migrate_2 een gelijknamige eigen categorie stil verwijderen
        self.assertFalse(set(self.ADDED_AFTER_V2) & set(app._V2_KINDS))
        self.assertEqual({c["name"]: c["kind"] for c in rules.catalog()},
                         dict(app._V2_KINDS, **self.ADDED_AFTER_V2))

    def test_rules_compile_and_point_to_categories(self):
        names = {c[0] for c in rules.CATEGORIES}
        for pat, cat, opt in rules.RULES:
            re.compile(pat, re.I)
            self.assertIn(cat, names, pat[:40])
            self.assertLessEqual(set(opt), {"source", "sign"})

    def test_fixed_names_exist(self):
        names = {c[0] for c in rules.CATEGORIES}
        fixed = {"Overig", "Overige inkomsten", "Betalingen aan personen", "Interne overboeking",
                 "Creditcard aflossing", "Aflossing hypotheek", "Creditcard (ongespecificeerd)",
                 app.MORTGAGE_CAT, engine.TRAVEL_CAT, "Salaris", "Terugbetalingen (Tikkie e.d.)",
                 "Schenkingen & giften"}
        self.assertLessEqual(fixed, names)
        self.assertLessEqual(engine.Categorizer.VACATION_CATS, names)
        self.assertLessEqual(rules.EXCLUDE_FROM_AVERAGES, names)

    def test_every_old_name_is_kept_or_renamed(self):
        kept = {c[0] for c in rules.CATEGORIES}
        for old in app._V1_DEFAULTS:
            self.assertTrue(old in kept or old in RENAMED, old)
            self.assertIn(RENAMED.get(old, old), kept)

    def test_tints_stay_readable(self):
        for c in rules.catalog():
            r, g, b = (int(c["color"][i:i + 2], 16) for i in (1, 3, 5))
            self.assertLess(min(r, g, b), 230, c["name"])


class SplitTest(unittest.TestCase):
    def test_split_top(self):
        self.assertEqual(split_top(r"A|B\|C"), ["A", r"B\|C"])
        self.assertEqual(split_top("(A|B).*X|Y"), ["(A|B).*X", "Y"])
        self.assertEqual(split_top("X(?!A|B)|[|]"), ["X(?!A|B)", "[|]"])

    def expected_rules(self):
        """De regels zoals ze na #95 horen te zijn: de oude regels verdeeld
        volgens PLAN, met de bewuste wijzigingen hierboven."""
        olds = {(i, a) for i, r in enumerate(OLD_RULES) if r for a in split_top(r[0])}
        self.assertLessEqual(set(REPLACED) | REMOVED, olds, "onbekend oud alternatief")
        out = []
        for i, old in enumerate(OLD_RULES):
            out += EXTRA_BEFORE.get(i, [])
            if old is None:
                continue
            pat, cat, opt = old
            default, over, order = PLAN.get(i, (RENAMED.get(cat, cat), {}, None))
            by = {}
            for alt in split_top(pat):
                if (i, alt) not in REMOVED:
                    by.setdefault(over.get(alt, default), []).append(REPLACED.get((i, alt), alt))
            for alt, c in ADDED.get(i, {}).items():
                by.setdefault(c, []).append(alt)
            self.assertLessEqual(set(by), set(order or [default]), "regel %d" % i)
            for c in (order or [default]):
                if c in by:
                    out.append(("|".join(by[c]), c, opt))
        return out

    def test_rules_are_the_old_rules_divided(self):
        """Per regel exact dezelfde alternatieven (met aantallen), categorie en
        opties als de oude regels verdeeld volgens PLAN, in dezelfde volgorde;
        een extra of verplaatste regel valt dus op."""
        norm = lambda lst: [(Counter(split_top(p)), c, o) for p, c, o in lst]  # noqa: E731
        self.assertEqual(norm(rules.RULES), norm(self.expected_rules()))

    def test_examples_where_order_matters(self):
        cases = [
            ("ZILVEREN KRUIS ZORGVERZEKERING PREMIE", "out", "Zorgverzekering"),
            ("ONVZ ZORGVERZEKERAAR", "out", "Zorgverzekering"),
            ("OHRA SCHADEVERZEKERING", "out", "Verzekeringen"),
            ("GEMEENTE VOORBEELDSTAD AANSLAG OZB", "out", "Gemeentelijke belastingen"),
            ("GEMEENTE VOORBEELDSTAD PASPOORT", "out", "Belastingen & overheid"),
            ("GEMEENTE VOORBEELDSTAD\nAANSLAG OZB", "out", "Gemeentelijke belastingen"),
            ("GEM. VOORBEELDSTAD AANSLAGBILJET 2026", "out", "Gemeentelijke belastingen"),
            ("GEMEENTE VOORBEELDSTAD AFVALSTOFFENHEFFING", "out", "Gemeentelijke belastingen"),
            ("GEM. VOORBEELDSTAD AFVALPAS VERVANGEN", "out", "Belastingen & overheid"),
            ("FBTO ZORGVERZEKERING PREMIE", "out", "Zorgverzekering"),
            ("ZORGVERZEKERING PREMIE", "out", "Zorgverzekering"),
            ("TESLA SUPERCHARGER", "out", "Laden & tanken"),
            ("VATTENFALL INCHARGE FACTUUR MET KREDIET", "out", "Laden & tanken"),
            ("VATTENFALL KLANTENSERVICE VATTENFALL INCHARGE", "out", "Laden & tanken"),
            ("BELASTINGDIENST AANSLAG", "out", "Belastingen & overheid"),
            ("BELASTINGDIENST TOESLAGEN", "in", "Belastingdienst & toeslagen"),
            ("TERUGGAAF ENERGIEBELASTING", "in", "Overige inkomsten"),
            ("THUISBEZORGD.NL", "out", "Bezorging & afhaal"),
            ("RESTAURANT VOORBEELD", "out", "Uit eten & drinken"),
            ("VATTENFALL INCHARGE LAADSESSIE", "out", "Laden & tanken"),
            ("VATTENFALL KLANTENSERVICE", "out", "Energie"),
            ("VITENS", "out", "Water"),
            ("HYPOTHEEK TERMIJN", "out", "Huur & hypotheek"),
            ("VVE VOORBEELDHOF", "out", "VvE & servicekosten"),
            ("VERHUIZING", "out", "Huis & tuin"),
            ("TANDARTSPRAKTIJK VOORBEELD", "out", "Tandarts"),
            ("PEARLE OPTICIENS", "out", "Brillen & lenzen"),
            ("APOTHEEK VOORBEELD", "out", "Zorgkosten"),
            ("AIRPORT HOTEL VOORBEELD", "out", "Overnachtingen"),
            ("KLM ROYAL DUTCH", "out", "Reizen"),
            ("SAFARI TOURS VOORBEELD", "out", "Uitgaven op vakantie"),
            ("KINDLE UNLIMITED", "out", "Boeken & luisterboeken"),
            ("NRC ABONNEMENT", "out", "Kranten & tijdschriften"),
            ("NETFLIX", "out", "Streaming"),
            ("STAATSLOTERIJ", "out", "Loterijen"),
            ("KWF KANKERBESTRIJDING", "out", "Goede doelen"),
            ("STICHTING VOORBEELD", "out", "Goede doelen"),
            ("Q-PARK VOORBEELD", "out", "Parkeren"),
            ("FASTNED", "out", "Laden & tanken"),
            ("TESLA", "out", "Auto & onderhoud"),
            ("INT CARD SERVICES", "out", "Creditcard (ongespecificeerd)"),
        ]
        for text, sign, want in cases:
            self.assertEqual(first_match(rules.RULES, text, sign=sign), want, text)

    def test_demo_data_per_uid(self):
        """De demogegevens geven per transactie, teruggeteld naar de
        gemeenschappelijke naam, dezelfde uitkomst als de oude regels."""
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable, os.path.join(HERE, "..", "tools", "demo_data.py"), "--uit", tmp,
                            "--eind", "2026-10-31", "--seed", "42"], check=True, capture_output=True)
            txs = []
            for f in sorted(os.listdir(tmp)):
                with open(os.path.join(tmp, f), "rb") as fh:
                    txs += parsers.detect_and_parse(f, fh.read())
        self.assertGreater(len(txs), 100)
        key = lambda c: telling.VERGELIJK.get(c, c)  # noqa: E731
        for t in txs:
            hay = "%s %s" % (t["counterparty"], t["description"])
            sign = "in" if t["amount"] > 0 else "out"
            old = first_match(OLD_RULES, hay, t["source"], sign)
            new = first_match(rules.RULES, hay, t["source"], sign)
            self.assertEqual(key(old) if old else None, key(new) if new else None, hay)


class TellingTest(unittest.TestCase):
    def test_merge_only_across_versions(self):
        old = {"indeling": 1, "per categorie": {"Verzekeringen": 3, "eigen categorie 1": 2}}
        new = {"indeling": 2, "per categorie": {"Verzekeringen": 1, "Zorgverzekering": 2, "eigen categorie 1": 2}}
        now_cats, old_cats, merged = telling.per_category(new, old)
        self.assertTrue(merged)
        self.assertEqual(now_cats, old_cats)
        # zonder versie (een telling van de oude code) geldt indeling 1
        self.assertTrue(telling.per_category(new, {"per categorie": {}})[2])

    def test_no_merge_within_a_version(self):
        a = {"indeling": 2, "per categorie": {"Energie": 2, "Water": 3}}
        b = {"indeling": 2, "per categorie": {"Energie": 5}}
        now_cats, old_cats, merged = telling.per_category(b, a)
        self.assertFalse(merged)
        self.assertNotEqual(now_cats.get("Water", 0), old_cats.get("Water", 0))


class VacationTest(unittest.TestCase):
    def test_delivery_on_vacation_counts_as_vacation(self):
        cats = rules.catalog()
        vac = [{"name": "Zomer", "start": "2026-07-04", "end": "2026-07-17"}]
        tx = {"uid": "v1", "source": "bank", "tx_type": "pin", "date": "2026-07-10", "amount": -1850,
              "counterparty": "Thuisbezorgd", "counterparty_iban": "", "merchant_key": "THUISBEZORGD",
              "description": "Thuisbezorgd  VERWEGSTAD  BEA Nr 1AB234 10.07.26 19.00", "country": ""}
        cz = engine.Categorizer(cats, {}, {}, [], [], vac)
        cz.prepare([tx])
        self.assertEqual(cz.categorize(tx), (engine.TRAVEL_CAT, "vakantie: Zomer"))

    def test_own_choice_beats_vacation(self):
        # Een betaling die je bij je werkgever declareert, kies je zelf (#101);
        # die keuze blijft staan, ook tijdens een vakantie. Zonder eigen keuze
        # valt deze betaling (geen bekende winkel) onder de vakantie.
        cats = rules.catalog()
        vac = [{"name": "Zomer", "start": "2026-07-04", "end": "2026-07-17"}]
        tx = {"uid": "w1", "source": "bank", "tx_type": "pin", "date": "2026-07-10", "amount": -14900,
              "counterparty": "Zaalverhuur Voorbeeld", "counterparty_iban": "", "merchant_key": "ZAALVERHUUR VOORBEELD",
              "description": "Zaalverhuur Voorbeeld  VERWEGSTAD  BEA Nr 1AB234 10.07.26 19.00", "country": ""}
        for own, merchant, expect in (
                ({}, {}, (engine.TRAVEL_CAT, "vakantie: Zomer")),
                ({"w1": "Declaraties werkgever"}, {}, ("Declaraties werkgever", "handmatig")),
                ({"w1": "Declaraties werkgever"}, {"ZAALVERHUUR VOORBEELD": "Overig"}, ("Declaraties werkgever", "handmatig"))):
            cz = engine.Categorizer(cats, own, merchant, [], [], vac)
            cz.prepare([tx])
            self.assertEqual(cz.categorize(tx), expect)
        self.assertIn("Declaraties werkgever", {c["name"] for c in cats if c["section"] == "Overige uitgaven"})


class RuleMemoTest(unittest.TestCase):
    """#45: de uitkomst van de standaardregels wordt per (zoektekst, richting,
    bron) onthouden. De terugval zonder regel gebruikt ook tx_type en blijft
    per transactie; de uitkomst moet gelijk zijn aan een Categorizer die
    niets onthoudt."""

    def tx(self, uid, amount, tx_type, counterparty, description, source="bank", d="2026-03-10"):
        return {"uid": uid, "source": source, "tx_type": tx_type, "date": d, "amount": amount,
                "counterparty": counterparty, "counterparty_iban": "",
                "merchant_key": (counterparty or "").upper(), "description": description, "country": ""}

    def test_richting_bron_en_tekst(self):
        """Vaste verwachtingen, los van de nieuwe code: richting (Salaris alleen
        bij een bijschrijving), bron (een Amex-aflossing alleen bij de bank),
        None tegenover de tekst 'None', hoofdletters en Unicode, en dezelfde
        tekst binnen en buiten een vakantie."""
        cats = rules.catalog()
        vac = [{"name": "Zomer", "start": "2026-07-04", "end": "2026-07-17"}]
        pin = " VERWEGSTAD  BEA Nr 1AB234 10.07.26 19.00"     # opmaak van een pinbetaling
        cases = [
            (self.tx("s1", 320000, "overboeking", "Voorbeeld BV", "salaris maart"), ("Salaris", "standaardregel")),
            (self.tx("s2", -320000, "overboeking", "Voorbeeld BV", "salaris maart"),
             ("Overig", "geen regel")),
            (self.tx("x1", -50000, "overboeking", "American Express", "aflossing"),
             ("Creditcard aflossing", "standaardregel")),
            (self.tx("x2", -50000, "", "American Express", "aflossing", source="amex"), ("Overig", "geen regel")),
            (self.tx("n1", -1000, "pin", None, "voorbeeld"), ("Overig", "geen regel")),
            (self.tx("n2", -1000, "pin", "None", "voorbeeld"), ("Overig", "geen regel")),
            (self.tx("u1", -4599, "pin", "ALBERT HEIJN 1234", "Straße İ"), ("Boodschappen", "standaardregel")),
            (self.tx("u2", -4599, "pin", "albert heijn 1234", "Straße İ"), ("Boodschappen", "standaardregel")),
            (self.tx("v1", -1850, "pin", "Thuisbezorgd", "Thuisbezorgd " + pin, d="2026-07-10"),
             (engine.TRAVEL_CAT, "vakantie: Zomer")),
            (self.tx("v2", -1850, "pin", "Thuisbezorgd", "Thuisbezorgd " + pin, d="2026-08-10"),
             ("Bezorging & afhaal", "standaardregel")),
        ]
        txs = [t for t, _ in cases]
        cz = engine.Categorizer(cats, {}, {}, [], [], vac)
        cz.prepare(txs)
        for t, want in cases:
            self.assertEqual(cz.categorize(t), want, t["uid"])

    def test_zelfde_sleutel_eigen_terugval(self):
        cats = rules.catalog()
        # dezelfde tekst, richting en bron; alleen tx_type verschilt
        txs = [self.tx("a", 2500, "overboeking", "Voorbeeld Persoon", "nummer 12 voorbeeld"),
               self.tx("b", 2500, "terugboeking kaart", "Voorbeeld Persoon", "nummer 12 voorbeeld"),
               self.tx("c", -2500, "overboeking", "Voorbeeld Persoon", "nummer 12 voorbeeld"),
               self.tx("d", -2500, "pin", "Voorbeeld Persoon", "nummer 12 voorbeeld"),
               # een standaardregel past: voor beide tx_types dezelfde uitkomst
               self.tx("e", -4599, "pin", "Albert Heijn 1234", "boodschappen"),
               self.tx("f", -4599, "ideal", "Albert Heijn 1234", "boodschappen"),
               self.tx("g", -4599, "pin", "Albert Heijn 1234", "boodschappen", source="amex")]
        cz = engine.Categorizer(cats, {}, {}, [], [], [])
        cz.prepare(txs)
        got = [cz.categorize(t) for t in txs]
        fresh = []
        for t in txs:
            one = engine.Categorizer(cats, {}, {}, [], [], [])
            one.prepare(txs)
            fresh.append(one.categorize(t))
        self.assertEqual(got, fresh)
        self.assertEqual(got[0], ("Overige inkomsten", "geen regel"))
        self.assertEqual(got[1], ("Overig", "terugbetaling"))
        self.assertEqual(got[2], ("Betalingen aan personen", "geen regel"))
        self.assertEqual(got[3], ("Overig", "geen regel"))
        self.assertEqual(got[4], got[5])
        self.assertEqual(got[4][1], "standaardregel")
        # één sleutel per (tekst, richting, bron)
        self.assertEqual(len(cz._rule_memo), 4)


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def add_tx(db, uid, date, amount, counterparty, description, source="bank", tx_type="overboeking"):
    c = sqlite3.connect(db)
    c.execute("INSERT INTO transactions (uid, source, account, date, amount, counterparty, counterparty_iban, "
              "description, tx_type, creditor_id, mandate_id, cardholder, foreign_amt, merchant_key, import_id) "
              "VALUES (?,?,?,?,?,?,'',?,?,'','','','',?,1)",
              (uid, source, "NL00DEMO0000000001", date, amount, counterparty, description, tx_type,
               counterparty.upper()))
    c.commit()
    c.close()


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.db = os.path.join(self.dir.name, "finapp.db")
        self.store = app.Store(self.db)

    def sql(self, q, args=()):
        c = sqlite3.connect(self.db)
        try:
            r = c.execute(q, args).fetchall()
            c.commit()
            return r
        finally:
            c.close()

    def test_loader_skips_rows_with_a_standard_name_or_bad_kind(self):
        self.sql("INSERT INTO categories VALUES ('Water','transfer','#000000',100)")
        self.sql("INSERT INTO categories VALUES ('Oppas','expense','#000000',101)")
        self.sql("INSERT INTO categories VALUES ('Raar','onzin','#000000',102)")
        self.sql("INSERT INTO categories VALUES ('Bijbaan','income','#000000',103)")
        cats = {c["name"]: c for c in self.store.catalog()}
        self.assertEqual(sum(1 for c in self.store.catalog() if c["name"] == "Water"), 1)
        self.assertEqual(cats["Water"]["kind"], "expense")
        self.assertNotIn("Raar", cats)
        self.assertEqual((cats["Oppas"]["section"], cats["Oppas"]["kind"]), ("Overige uitgaven", "expense"))
        self.assertEqual(cats["Bijbaan"]["section"], "Inkomsten")
        self.assertTrue(cats["Oppas"]["own"])

    def test_categorize_accepts_only_known_names(self):
        add_tx(self.db, "t1", "2026-03-01", -500, "Winkel Voorbeeld", "aankoop")
        self.store.categorize("t1", "Boodschappen", "tx")
        for bad in ("Bestaat niet", False, 3, ["Boodschappen"]):
            with self.assertRaises(ValueError):
                self.store.categorize("t1", bad, "tx")
            with self.assertRaises(ValueError):
                self.store.categorize("t1", bad, "merchant")
        self.assertEqual(self.sql("SELECT category FROM tx_overrides WHERE uid='t1'"), [("Boodschappen",)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM merchant_rules"), [(0,)])
        self.store.categorize("t1", "", "tx")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM tx_overrides"), [(0,)])
        self.store.categorize("t1", "Boodschappen", "tx")
        self.store.categorize("t1", None, "tx")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM tx_overrides"), [(0,)])

    def test_tx_only_category_never_becomes_a_merchant_rule(self):
        # #101: ook met "voor de hele tegenpartij" geldt Declaraties werkgever
        # alleen voor deze ene transactie; een bestaande regel blijft staan.
        add_tx(self.db, "t1", "2026-03-01", -14900, "Hotel Voorbeeld", "overnachting")
        self.store.categorize("t1", "Winkelen", "merchant")
        r = self.store.categorize("t1", "Declaraties werkgever", "merchant")
        self.assertEqual(r["scope"], "tx")
        self.assertEqual(self.sql("SELECT category FROM tx_overrides WHERE uid='t1'"), [("Declaraties werkgever",)])
        self.assertEqual(self.sql("SELECT category FROM merchant_rules"), [("Winkelen",)])
        self.assertEqual(self.store.categorize("t1", "Overnachtingen", "merchant")["scope"], "merchant")

    def test_clearing_a_merchant_rule(self):
        add_tx(self.db, "t1", "2026-03-01", -500, "Winkel Voorbeeld", "aankoop")
        self.store.categorize("t1", "Winkelen", "merchant")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM merchant_rules"), [(1,)])
        self.store.categorize("t1", "", "merchant")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM merchant_rules"), [(0,)])

    def post(self, path, body):
        port = _free_port()
        srv = app.Server(("127.0.0.1", port), app.make_handler(self.store, port))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        self.addCleanup(c.close)
        c.request("POST", path, body=json.dumps(body), headers={
            "Host": "127.0.0.1:%d" % port, "X-FinApp": "1", "Content-Type": "application/json",
            "X-FinApp-Generation": self.store.gen_token})
        r = c.getresponse()
        return r.status, json.loads(r.read().decode("utf-8"))

    def test_categorize_route(self):
        add_tx(self.db, "t1", "2026-03-01", -500, "Winkel Voorbeeld", "aankoop")
        self.assertEqual(self.post("/api/categorize", {"uid": "t1", "category": "Bestaat niet"})[0], 400)
        self.assertEqual(self.post("/api/categorize", {"uid": "t1", "category": False})[0], 400)
        self.assertEqual(self.post("/api/categorize", {"uid": "t1", "category": "Winkelen"})[0], 200)
        self.assertEqual(self.sql("SELECT category FROM tx_overrides"), [("Winkelen",)])
        self.assertEqual(self.post("/api/categorize", {"uid": "t1"})[0], 200)   # zonder categorie: wissen
        self.assertEqual(self.sql("SELECT COUNT(*) FROM tx_overrides"), [(0,)])
        self.assertEqual(self.post("/api/categories", {"name": "Oppas", "kind": "expense"})[0], 404)

    def test_categorize_accepts_own_category(self):
        self.sql("INSERT INTO categories VALUES ('Oppas','expense','#000000',100)")
        add_tx(self.db, "t1", "2026-03-01", -500, "Oppas Voorbeeld", "oppas")
        self.store.categorize("t1", "Oppas", "merchant")
        self.assertEqual(self.sql("SELECT category FROM merchant_rules"), [("Oppas",)])

    def test_data_has_sections_and_one_catalog(self):
        d = self.store.data()
        names = [c["name"] for c in d["categories"]]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual([g["name"] for g in d["sections"]], [g[0] for g in rules.GROUPS])

    def test_amex_repayment_without_amex_data(self):
        add_tx(self.db, "b1", "2026-03-20", -45000, "American Express", "Incasso creditcard")
        t = {x["uid"]: x for x in self.store.data()["transactions"]}["b1"]
        self.assertEqual((t["category"], t["reason"]),
                         ("Creditcard (ongespecificeerd)", "geen Amex-gegevens voor deze periode"))
        self.assertEqual(t["kind"], "expense")

    def test_amex_repayment_with_amex_data(self):
        add_tx(self.db, "a1", "2026-02-10", -2500, "Winkel Voorbeeld", "Winkel Voorbeeld VOORBEELDSTAD",
               source="amex", tx_type="")
        add_tx(self.db, "b1", "2026-03-20", -45000, "American Express", "Incasso creditcard")
        t = {x["uid"]: x for x in self.store.data()["transactions"]}["b1"]
        self.assertEqual(t["category"], "Creditcard aflossing")

    def test_mortgage_split_uses_new_name(self):
        self.sql("INSERT INTO mortgage_parts (name, principal, rate, term_months, start, kind) "
                 "VALUES ('Deel 1', 20000000, 3.0, 360, '2026-01-01', 'annuitair')")
        add_tx(self.db, "h1", "2026-02-01", -84321, "Hypotheekbank Voorbeeld", "HYPOTHEEK TERMIJN")
        txs = {x["uid"]: x for x in self.store.data()["transactions"]}
        self.assertEqual(txs["h1"]["category"], "Huur & hypotheek")
        rep = txs.get("h1#aflossing")
        self.assertIsNotNone(rep)
        self.assertEqual(rep["category"], "Aflossing hypotheek")
        self.assertIsInstance(rep["amount"], int)
        self.assertEqual(txs["h1"]["amount"] + rep["amount"], -84321)


if __name__ == "__main__":
    unittest.main()
