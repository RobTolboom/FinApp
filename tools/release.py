#!/usr/bin/env python3
"""Hulpmiddel bij een release van FinApp. Zie docs/release.md.

    python3 tools/release.py                  versie, codehash en een concept
                                              voor de releasetekst
    python3 tools/release.py --versie 1.2.0   nieuwe versie in app/version.py
                                              (voor de release-PR)

Alleen standaardbibliotheek. Maakt zelf geen tags of releases: dat doet de
eigenaar op GitHub.
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"
sys.path.insert(0, str(APP))

import version  # noqa: E402

VERSION_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")
VERSION_LINE_RE = re.compile(r'^VERSION = "([^"]*)"$', re.M)
MIGRATIONS_RE = re.compile(r"^MIGRATIONS = \[([^\]]*)\]", re.M)

# Conventional Commits naar een kopje in de releasetekst
SECTIONS = [("feat", "Nieuw"), ("fix", "Opgelost")]
OTHER = "Overig"


def parse_version(text):
    """'1.2.3' naar (1, 2, 3); ValueError bij een andere vorm."""
    m = VERSION_RE.fullmatch((text or "").strip())
    if not m:
        raise ValueError("Versie '%s' heeft niet de vorm X.Y.Z" % text)
    return tuple(int(x) for x in m.groups())


def set_version(path, new):
    """Zet VERSION in version.py op new. Weigert een versie die niet hoger
    is dan de huidige: een versie gaat nooit terug of blijft gelijk."""
    path = Path(path)
    src = path.read_text(encoding="utf-8")
    found = VERSION_LINE_RE.findall(src)
    if len(found) != 1:
        raise ValueError("%s bevat niet precies één regel VERSION = \"...\"" % path)
    old = found[0]
    if parse_version(new) <= parse_version(old):
        raise ValueError("Nieuwe versie %s is niet hoger dan %s" % (new, old))
    path.write_text(VERSION_LINE_RE.sub('VERSION = "%s"' % new, src), encoding="utf-8")
    return old


def schema_version(app_source):
    """Aantal omzettingen in MIGRATIONS, zoals in de bron van app.py staat.
    Dat is de schemaversie die deze code achterlaat (PRAGMA user_version)."""
    m = MIGRATIONS_RE.search(app_source or "")
    if not m:
        return 0
    return len([x for x in m.group(1).split(",") if x.strip()])


def release_notes(ver, digest, subjects, schema_old, schema_new, previous_tag):
    """Concept voor de releasetekst. subjects: onderwerpregels van de commits
    sinds de vorige tag, nieuwste eerst."""
    lines = ["## FinApp %s" % ver, "", "Codehash: `%s`" % digest, ""]
    if schema_old is None:
        lines.append("Schemaversie van de database: %d." % schema_new)
    elif schema_new != schema_old:
        lines.append("**Deze versie zet de database om** (schemaversie %d naar %d). "
                     "FinApp maakt vooraf vanzelf een back-up naast de database; "
                     "een oudere versie kan de omgezette database niet meer openen."
                     % (schema_old, schema_new))
    else:
        lines.append("De database wordt niet omgezet (schemaversie %d)." % schema_new)
    if previous_tag is None:
        lines += ["", "Eerste release."]
        return "\n".join(lines) + "\n"
    groups = {}
    for s in subjects:
        kind = re.match(r"(\w+)(\(.*?\))?!?:", s)
        title = dict(SECTIONS).get(kind.group(1) if kind else "", OTHER)
        groups.setdefault(title, []).append(s)
    for title in [t for _, t in SECTIONS] + [OTHER]:
        if groups.get(title):
            lines += ["", "### %s" % title] + ["- %s" % s for s in groups[title]]
    if not subjects:
        lines += ["", "Geen wijzigingen sinds %s." % previous_tag]
    return "\n".join(lines) + "\n"


def _git(*args):
    r = subprocess.run(["git"] + list(args), cwd=ROOT, capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None


def main():
    ap = argparse.ArgumentParser(description="Hulpmiddel bij een release van FinApp")
    ap.add_argument("--versie", help="nieuwe versie X.Y.Z in app/version.py zetten")
    a = ap.parse_args()

    if a.versie:
        try:
            old = set_version(APP / "version.py", a.versie)
        except ValueError as e:
            sys.exit(str(e))
        print("Versie %s -> %s in app/version.py. Commit dit als 'chore: release %s'."
              % (old, a.versie, a.versie))
        return

    tag = (_git("describe", "--tags", "--abbrev=0", "--match", "v*") or "").strip() or None
    subjects = []
    schema_old = None
    if tag:
        log = _git("log", "--no-merges", "--format=%s", "%s..HEAD" % tag) or ""
        subjects = [s for s in log.splitlines() if s.strip()]
        schema_old = schema_version(_git("show", "%s:app/app.py" % tag))
    schema_new = schema_version((APP / "app.py").read_text(encoding="utf-8"))
    print(release_notes(version.VERSION, version.code_hash(), subjects, schema_old, schema_new, tag))


if __name__ == "__main__":
    main()
