"""Controleert dat er geen persoonlijke gegevens in de repository staan.

Faalt als een door git gevolgd of gestaged bestand:
- een database, bankexport of .env is: .db, .sqlite, .xml, .csv, ook met een
  extra achtervoegsel zoals finapp.db.bak, de bijbestanden -journal, -wal en
  -shm, .env en varianten zoals .env.local (.env.example mag), en alles in data/;
- een geldige IBAN bevat, in hoofd- of kleine letters. Verzonnen IBAN's met
  een ongeldig controlegetal, zoals NL00DEMO0000000001, zijn toegestaan.

De inhoud komt uit de index van git, niet uit de werkmap. Lokaal is dat wat
klaarstaat voor de commit, ook als je het bestand daarna al hebt opgeschoond;
op GitHub is het de uitgecheckte commit. De controle bekijkt dus alleen wat
gestaged is: stage eerst en commit daarna zonder -a.

Namen van personen of werkgevers zijn niet automatisch te herkennen; die
blijf je zelf nalopen. De gevonden IBAN wordt niet getoond, alleen de plek.

Gebruik:
    python3 tools/privacy_check.py
"""
import os
import re
import subprocess
import sys

FORBIDDEN_SUFFIXES = (
    ".db", ".db-journal", ".db-wal", ".db-shm",
    ".sqlite", ".sqlite-journal", ".sqlite-wal", ".sqlite-shm",
    ".sqlite3", ".sqlite3-journal", ".sqlite3-wal", ".sqlite3-shm",
    ".xml", ".csv",
)
# Een database met een extra achtervoegsel, zoals finapp.db.bak of x.sqlite.1
FORBIDDEN_INFIXES = (".db.", ".sqlite.", ".sqlite3.")
FORBIDDEN_NAMES = (".env",)
# .env.local, .env.production enzovoort
FORBIDDEN_PREFIXES = (".env.",)
ALLOWED_NAMES = (".env.example",)
ALLOWED_IN_DATA = ("data/.gitkeep",)

# Lengte van de IBAN per land, uit het IBAN-register van SWIFT (release 103).
# Bij een bekende landcode neemt de controle precies zoveel tekens, in hoofd-
# of kleine letters. Zo telt een woord erachter niet mee ("... 7034 van"), en
# vallen hashes als "fd07bdd2..." af, die anders 1 op 97 keer het
# controlegetal halen.
IBAN_LENGTHS = {
    "AD": 24, "AE": 23, "AL": 28, "AT": 20, "AZ": 28, "BA": 20, "BE": 16, "BG": 22,
    "BH": 22, "BI": 27, "BR": 29, "BY": 28, "CH": 21, "CR": 22, "CY": 28, "CZ": 24,
    "DE": 22, "DJ": 27, "DK": 18, "DO": 28, "EE": 20, "EG": 29, "ES": 24, "FI": 18,
    "FK": 18, "FO": 18, "FR": 27, "GB": 22, "GE": 22, "GI": 23, "GL": 18, "GR": 27,
    "GT": 28, "HN": 28, "HR": 21, "HU": 28, "IE": 22, "IL": 23, "IQ": 23, "IS": 26,
    "IT": 27, "JO": 30, "KW": 30, "KZ": 20, "LB": 28, "LC": 32, "LI": 21, "LT": 20,
    "LU": 20, "LV": 21, "LY": 25, "MC": 27, "MD": 24, "ME": 22, "MK": 19, "MN": 20,
    "MR": 27, "MT": 31, "MU": 30, "NI": 28, "NL": 18, "NO": 15, "OM": 23, "PK": 24,
    "PL": 28, "PS": 29, "PT": 25, "QA": 29, "RO": 24, "RS": 22, "RU": 33, "SA": 24,
    "SC": 31, "SD": 18, "SE": 24, "SI": 19, "SK": 24, "SM": 27, "SO": 23, "ST": 25,
    "SV": 28, "TL": 23, "TN": 24, "TR": 26, "UA": 29, "VA": 22, "VG": 24, "XK": 20,
    "YE": 30,
}

# Begin van een IBAN bij een bekende landcode: landcode en controlegetal
IBAN_START_RE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{2})\d{2}")
_ALNUM = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789")

# Het patroon van vroeger, alleen in hoofdletters: landcode, controlegetal en
# 11 tot 30 tekens, aaneen of in groepjes van vier. Het draait altijd mee,
# zodat de controle nooit minder vindt dan voorheen: ook een onbekende
# landcode, en een IBAN met een afwijkende lengte, zoals een extra nul na het
# controlegetal (dan klopt het controlegetal nog en staat het rekeningnummer
# er nog in).
LEGACY_IBAN_RE = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?(?![A-Za-z0-9])")


def valid_iban(s):
    """True als het controlegetal klopt (mod 97), dus mogelijk een echte IBAN."""
    s = s.replace(" ", "").upper()
    if not 15 <= len(s) <= 34:
        return False
    digits = "".join(str(int(c, 36)) for c in s[4:] + s[:4])
    return int(digits) % 97 == 1


def _take_iban(line, start, length):
    """Precies `length` letters en cijfers vanaf `start`, of None.

    Tussen groepjes van vier mag één spatie staan. Daarna mag geen letter of
    cijfer volgen; een spatie met een woord erachter mag wel.
    """
    chars = []
    i = start
    while i < len(line) and len(chars) < length:
        c = line[i]
        if c in _ALNUM:
            chars.append(c)
        elif (c == " " and chars and len(chars) % 4 == 0
              and i + 1 < len(line) and line[i + 1] in _ALNUM):
            pass    # spatie tussen twee groepjes
        else:
            break
        i += 1
    if len(chars) != length or (i < len(line) and line[i] in _ALNUM):
        return None
    return "".join(chars), i


def find_ibans(line):
    """De geldige IBAN's in een regel, zonder spaties.

    Twee manieren, en een treffer van een van beide telt: precies de lengte
    van het land (alle schrijfwijzen), en het patroon van vroeger (alleen
    hoofdletters). Vinden ze dezelfde IBAN, dan telt die één keer.
    """
    found = []      # (begin, einde, iban)
    end = 0
    for m in IBAN_START_RE.finditer(line):
        if m.start() < end:
            continue    # binnen een IBAN die al gevonden is
        length = IBAN_LENGTHS.get(m.group(1).upper())
        if not length:
            continue
        taken = _take_iban(line, m.start(), length)
        if taken and valid_iban(taken[0]):
            found.append((m.start(), taken[1], taken[0]))
            end = taken[1]
    exact = list(found)
    for m in LEGACY_IBAN_RE.finditer(line):
        if any(m.start() < e and b < m.end() for b, e, _ in exact):
            continue    # zelfde plek als een exacte treffer
        if valid_iban(m.group(0)):
            found.append((m.start(), m.end(), m.group(0).replace(" ", "")))
    return [iban for _, _, iban in sorted(found)]


def forbidden_name(name):
    """True als de bestandsnaam op een database, bankexport of .env wijst."""
    base = os.path.basename(name).lower()
    if base in ALLOWED_NAMES:
        return False
    return (base.endswith(FORBIDDEN_SUFFIXES)
            or any(i in base for i in FORBIDDEN_INFIXES)
            or base in FORBIDDEN_NAMES
            or base.startswith(FORBIDDEN_PREFIXES))


def indexed_files(root):
    """Paden en blob-hashes uit de index: wat gevolgd wordt of klaarstaat."""
    out = subprocess.run(["git", "ls-files", "-s", "-z"], cwd=root, check=True,
                         stdout=subprocess.PIPE).stdout
    files = []
    seen = set()
    for entry in out.decode("utf-8", "surrogateescape").split("\0"):
        if not entry:
            continue
        meta, name = entry.split("\t", 1)
        mode, sha = meta.split()[:2]
        if name in seen:
            continue    # bij een conflict staat een pad er meerdere keren in
        seen.add(name)
        # 160000 is een submodule: die heeft hier geen inhoud
        files.append((name, None if mode == "160000" else sha))
    return files


def read_blobs(root, shas):
    """Inhoud van blobs uit de git-database, in één aanroep van git cat-file."""
    if not shas:
        return {}
    proc = subprocess.run(["git", "cat-file", "--batch"], cwd=root, check=True,
                          input=("\n".join(shas) + "\n").encode("ascii"),
                          stdout=subprocess.PIPE)
    data = proc.stdout
    blobs = {}
    pos = 0
    while pos < len(data):
        end = data.index(b"\n", pos)
        header = data[pos:end].decode("ascii").split()
        pos = end + 1
        if len(header) < 3 or header[1] == "missing":
            continue
        size = int(header[2])
        blobs[header[0]] = data[pos:pos + size]
        pos += size + 1     # inhoud plus afsluitende regeleinde
    return blobs


def check(root):
    problems = []
    to_read = []
    for name, sha in indexed_files(root):
        if name.startswith("data/") and name not in ALLOWED_IN_DATA:
            problems.append("%s: bestanden in data/ horen niet in de repository" % name)
            continue
        if forbidden_name(name):
            problems.append("%s: databases, bankexports en .env horen niet in de repository" % name)
            continue
        if sha:
            to_read.append((name, sha))
    blobs = read_blobs(root, sorted({sha for _, sha in to_read}))
    for name, sha in to_read:
        try:
            lines = blobs.get(sha, b"").decode("utf-8").splitlines()
        except UnicodeDecodeError:
            continue    # binair bestand
        for n, line in enumerate(lines, 1):
            for iban in find_ibans(line):
                problems.append("%s:%d: geldige IBAN (%s…); gebruik een verzonnen IBAN die met NL00 begint"
                                % (name, n, iban[:4]))
    return problems


def main():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    problems = check(root)
    for p in problems:
        print(p)
    if problems:
        print("\n%d probleem/problemen gevonden. Zie 'De belangrijkste regel' in CONTRIBUTING.md."
              % len(problems))
        return 1
    print("Geen persoonlijke gegevens gevonden in de gevolgde en gestagede bestanden.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
