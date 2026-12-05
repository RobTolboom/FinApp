"""Versie van FinApp en de codehash.

VERSION verandert alleen in een release-PR, met
`python3 tools/release.py --versie X.Y.Z`. Zie docs/release.md.

De codehash berekent de app bij het starten zelf over haar eigen bestanden.
Vergelijk hem met de hash bij de release op GitHub om na te gaan of er
precies de code van die release draait. Omdat dit bestand meetelt, zit de
versie in de hash.
"""
import hashlib
from pathlib import Path

VERSION = "1.0.0"

APP_DIR = Path(__file__).resolve().parent


def code_files(root=APP_DIR):
    """De bestanden die meetellen voor de codehash, als relatieve paden,
    gesorteerd. Zonder __pycache__, gecompileerde Python en verborgen
    bestanden zoals .DS_Store: die horen niet bij de code."""
    root = Path(root)
    out = []
    for p in root.rglob("*"):
        rel = p.relative_to(root)
        if (not p.is_file() or p.suffix in (".pyc", ".pyo")
                or any(part == "__pycache__" or part.startswith(".") for part in rel.parts)):
            continue
        out.append(rel)
    return sorted(out, key=lambda r: r.as_posix())


def code_hash(root=APP_DIR):
    """SHA-256 over een regel '<sha256 van het bestand>  <pad>' per bestand,
    in de volgorde van code_files. Hetzelfde op elk systeem zolang de
    bestanden byte voor byte gelijk zijn."""
    root = Path(root)
    h = hashlib.sha256()
    for rel in code_files(root):
        digest = hashlib.sha256((root / rel).read_bytes()).hexdigest()
        h.update(("%s  %s\n" % (digest, rel.as_posix())).encode("utf-8"))
    return h.hexdigest()
