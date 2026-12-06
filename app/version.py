"""Versie van FinApp en de codehash.

VERSION verandert alleen in een release-PR, met
`python3 tools/release.py --versie X.Y.Z`. Zie docs/release.md.

De codehash berekent de app bij het starten zelf over haar eigen
codebestanden. Vergelijk hem met de hash bij de release op GitHub om na te
gaan of er precies de code van die release draait. Omdat dit bestand
meetelt, zit de versie in de hash.
"""
import hashlib
import os
from pathlib import Path

VERSION = "1.1.0"

APP_DIR = Path(__file__).resolve().parent

# Alleen deze bestanden zijn code. Losse bestanden in een werkmap of op een
# NAS (.orig, een kopie van de database) tellen zo niet mee.
CODE_SUFFIXES = (".py", ".html", ".js", ".css", ".svg")

UNKNOWN = "onbekend"


def _skipped(name):
    """Mappen en bestanden die niet bij de code horen: verborgen (.git,
    .DS_Store), en wat een Synology aanmaakt (@eaDir, #recycle).
    __pycache__ valt af omdat er geen codebestanden in staan."""
    return name.startswith((".", "@", "#"))


def code_files(root=APP_DIR):
    """De codebestanden die meetellen voor de codehash, als relatieve paden,
    gesorteerd op hun vorm met '/'."""
    root = Path(root)
    out = []
    for p in root.rglob("*"):
        rel = p.relative_to(root)
        if (p.is_file() and p.suffix in CODE_SUFFIXES
                and not any(_skipped(part) for part in rel.parts)):
            out.append(rel)
    return sorted(out, key=lambda r: r.as_posix())


def code_hash(root=APP_DIR):
    """SHA-256 over een regel '<sha256 van het bestand>  <pad>' per
    codebestand, in de volgorde van code_files. Het pad telt mee als de
    ruwe bytes van de naam op schijf (os.fsencode), zodat de hash niet
    afhangt van de taalinstelling van het systeem en ook een naam die geen
    geldige UTF-8 is een vaste hash geeft. Hetzelfde op elk systeem zolang
    de bestanden byte voor byte gelijk zijn. Is een bestand niet te lezen,
    dan UNKNOWN: de app moet daardoor nooit vastlopen."""
    root = Path(root)
    h = hashlib.sha256()
    try:
        for rel in code_files(root):
            digest = hashlib.sha256((root / rel).read_bytes()).hexdigest()
            h.update(digest.encode("ascii") + b"  " + os.fsencode(rel.as_posix()) + b"\n")
    except OSError:
        return UNKNOWN
    return h.hexdigest()
