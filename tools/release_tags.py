#!/usr/bin/env python3
"""Bepaalt waar de verplaatsbare tags van het Docker-image naartoe moeten.
Gebruikt door .github/workflows/release.yml en, via tools/ghcr.sh, door
image.yml; zie
docs/plans/2026-12-05-releases-en-docker.md.

    python3 tools/release_tags.py doelen < releases.json
        Leest de releases zoals `gh api repos/.../releases --paginate` ze
        geeft en toont per verplaatsbare tag de versie waar die naartoe
        hoort, een regel per tag: "1 1.2.0", "1.2 1.2.0", "latest 1.2.0".

    python3 tools/release_tags.py label NAAM < image.json
        Toont het label NAAM uit de uitvoer van
        `docker buildx imagetools inspect IMAGE --format '{{json .Image}}'`;
        code 2 met een melding als het label of de JSON niet klopt.

    python3 tools/release_tags.py hoger NIEUW [HUIDIG]
        Slaagt (code 0) als de tag van HUIDIG naar NIEUW mag: HUIDIG is leeg
        of NIEUW is hoger. Code 1 als NIEUW niet hoger is, code 2 als een
        van de twee geen versie X.Y.Z is.

Alleen gewone releases tellen mee: geen concepten en geen prereleases. Een
tag gaat nooit naar een lagere versie: een NAS die automatisch bijwerkt, zou
anders een versie krijgen die een al omgezette database weigert. Elke run
berekent alle tags opnieuw uit de volledige lijst; zo maakt het niet uit als
GitHub een wachtende run annuleert omdat er een nieuwere is. Alleen
standaardbibliotheek.
"""
import json
import re
import sys

TAG_RE = re.compile(r"v(\d+)\.(\d+)\.(\d+)")
VERSION_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")


def parse_version(text):
    """'1.2.3' naar (1, 2, 3); None bij een andere vorm."""
    m = VERSION_RE.fullmatch(text or "")
    return tuple(int(x) for x in m.groups()) if m else None


def fmt(v):
    return "%d.%d.%d" % v


def read_releases(text):
    """De releases uit de uitvoer van `gh api --paginate`: één of meer
    JSON-lijsten achter elkaar (een per pagina), of losse objecten."""
    dec = json.JSONDecoder()
    out, pos = [], 0
    while True:
        while pos < len(text) and text[pos].isspace():
            pos += 1
        if pos >= len(text):
            return out
        value, pos = dec.raw_decode(text, pos)
        out.extend(value if isinstance(value, list) else [value])


def regular_versions(releases):
    """De versies van gewone releases met een tag vX.Y.Z, gesorteerd."""
    found = set()
    for r in releases:
        if r.get("draft") or r.get("prerelease"):
            continue
        m = TAG_RE.fullmatch(r.get("tag_name") or "")
        if m:
            found.add(tuple(int(x) for x in m.groups()))
    return sorted(found)


def targets(versions):
    """{tag: versie} voor de verplaatsbare tags: X en X.Y naar de hoogste
    versie in die lijn, latest naar de hoogste van alle."""
    out = {}
    for v in versions:  # oplopend: de hoogste wint
        out["%d" % v[0]] = v
        out["%d.%d" % v[:2]] = v
    if versions:
        out["latest"] = versions[-1]
    return out


def may_move(new, current):
    """Mag een tag van current naar new? Alleen omhoog, of als hij nog
    nergens naar wijst. ValueError bij een versie met een andere vorm."""
    n = parse_version(new)
    if n is None:
        raise ValueError("Versie '%s' heeft niet de vorm X.Y.Z" % new)
    if not current:
        return True
    c = parse_version(current)
    if c is None:
        raise ValueError("Huidige versie '%s' heeft niet de vorm X.Y.Z" % current)
    return n > c


def image_label(info, name):
    """Het label name uit de uitvoer van imagetools inspect --format
    '{{json .Image}}'. Die geeft voor één image één config, en voor een
    index met meerdere platforms een config per platform; dan telt die van
    linux/amd64, anders een ander linux-platform (de labels zijn op elk
    platform gelijk), en pas daarna iets anders. ValueError als het label
    ontbreekt of leeg is."""
    if not isinstance(info, dict):
        raise ValueError("Geen image-config in de uitvoer van imagetools")
    if "config" not in info:
        configs = [(k, v) for k, v in sorted(info.items())
                   if isinstance(v, dict) and "config" in v]
        configs.sort(key=lambda kv: (kv[0] != "linux/amd64", not kv[0].startswith("linux/")))
        info = configs[0][1] if configs else None
        if info is None:
            raise ValueError("Geen image-config in de uitvoer van imagetools")
    value = ((info.get("config") or {}).get("Labels") or {}).get(name)
    if not value:
        raise ValueError("Label %s ontbreekt in het image" % name)
    return value


def _sort_key(tag):
    # eerst de majors, dan de minors, latest als laatste
    return (tag == "latest", [int(p) for p in tag.split(".") if p.isdigit()])


def main(argv):
    if len(argv) == 1 and argv[0] == "doelen":
        doel = targets(regular_versions(read_releases(sys.stdin.read())))
        for tag in sorted(doel, key=_sort_key):
            print("%s %s" % (tag, fmt(doel[tag])))
        return 0
    if len(argv) == 2 and argv[0] == "label":
        try:
            print(image_label(json.loads(sys.stdin.read()), argv[1]))
            return 0
        except ValueError as e:  # ook ongeldige JSON (JSONDecodeError)
            print(e, file=sys.stderr)
            return 2
    if argv and argv[0] == "hoger" and len(argv) in (2, 3):
        try:
            return 0 if may_move(argv[1], argv[2] if len(argv) == 3 else "") else 1
        except ValueError as e:
            print(e, file=sys.stderr)
            return 2
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
