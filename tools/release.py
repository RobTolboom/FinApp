#!/usr/bin/env python3
"""Hulpmiddel bij een release van FinApp. Zie docs/release.md.

    python3 tools/release.py                  versie, codehash en een concept
                                              voor de releasetekst
    python3 tools/release.py --versie 1.2.0   nieuwe versie in app/version.py
                                              (voor de release-PR), daarna
                                              het concept met die versie

Weigert als er in app/ iets niet gecommit is, of als er codebestanden in
app/ staan die niet in git staan: de codehash in de releasetekst moet die
van de getagde code zijn. Alleen standaardbibliotheek. Maakt zelf geen tags
of releases: dat doet de eigenaar op GitHub.
"""
import argparse
import ast
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"
sys.path.insert(0, str(APP))

import version  # noqa: E402

VERSION_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")
VERSION_LINE_RE = re.compile(r'^VERSION = "([^"]*)"(\r?)$', re.M)
RELEASE_COMMIT_RE = re.compile(r"chore: release \d+\.\d+\.\d+\b")

# Conventional Commits naar een kopje in de releasetekst
SECTIONS = [("feat", "Nieuw"), ("fix", "Opgelost")]
OTHER = "Overig"
CONCEPT_NOTE = ("<!-- Concept uit tools/release.py. Herschrijf de punten in gewone taal "
                "voor gebruikers en haal deze regel weg. -->")


class ReleaseError(Exception):
    pass


def parse_version(text):
    """'1.2.3' naar (1, 2, 3); ValueError bij een andere vorm."""
    m = VERSION_RE.fullmatch(text or "")
    if not m:
        raise ValueError("Versie '%s' heeft niet de vorm X.Y.Z" % text)
    return tuple(int(x) for x in m.groups())


def _read(path):
    """Tekst zonder omzetting van regeleinden (ook CRLF van een
    Windows-kloon blijft staan)."""
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def read_version(path):
    """De VERSION uit version.py; ValueError als die er niet precies één
    keer in staat."""
    found = VERSION_LINE_RE.findall(_read(path))
    if len(found) != 1:
        raise ValueError("%s bevat niet precies één regel VERSION = \"...\"" % path)
    return found[0][0]


def set_version(path, new):
    """Zet VERSION in version.py op new. Weigert een versie die niet hoger
    is dan de huidige: een versie gaat nooit terug of blijft gelijk."""
    new = (new or "").strip()
    path = Path(path)
    old = read_version(path)
    if parse_version(new) <= parse_version(old):
        raise ValueError("Nieuwe versie %s is niet hoger dan %s" % (new, old))
    src = _read(path)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(VERSION_LINE_RE.sub(lambda m: 'VERSION = "%s"%s' % (new, m.group(2)), src))
    return old


def schema_version(app_source):
    """Aantal omzettingen in MIGRATIONS volgens de bron van app.py: de
    schemaversie die deze code achterlaat (PRAGMA user_version). Gelezen
    met ast, dus commentaar of een lijst over meerdere regels maakt niet
    uit. ValueError als MIGRATIONS niet als lijst te vinden is."""
    for node in ast.parse(app_source).body:
        if (isinstance(node, ast.Assign) and isinstance(node.value, ast.List)
                and any(isinstance(t, ast.Name) and t.id == "MIGRATIONS" for t in node.targets)):
            return len(node.value.elts)
    raise ValueError("MIGRATIONS = [...] niet gevonden in app.py")


def release_notes(ver, digest, subjects, schema_old, schema_new, previous_tag):
    """Concept voor de releasetekst, die tevens de changelog is (zie
    docs/release.md). subjects: onderwerpregels van de commits sinds de
    vorige tag, nieuwste eerst."""
    lines = [CONCEPT_NOTE, "", "## FinApp %s" % ver, ""]
    attention = []
    if schema_old is not None and schema_new != schema_old:
        attention.append("Deze versie zet de database om (schemaversie %d naar %d). FinApp maakt "
                         "vooraf vanzelf een back-up naast de database; een oudere versie kan de "
                         "omgezette database niet meer openen." % (schema_old, schema_new))
    if previous_tag and parse_version(ver)[0] > parse_version(previous_tag[1:])[0]:
        attention.append("Nieuwe major-versie: [beschrijf wat je als gebruiker zelf moet doen].")
    if attention:
        lines += ["### Let op", ""] + ["- %s" % a for a in attention] + [""]
    if previous_tag is None:
        lines += ["Eerste release.", ""]
    else:
        groups = {}
        for s in subjects:
            kind = re.match(r"(\w+)(\(.*?\))?!?:", s)
            title = dict(SECTIONS).get(kind.group(1) if kind else "", OTHER)
            groups.setdefault(title, []).append(s)
        for title in [t for _, t in SECTIONS] + [OTHER]:
            if groups.get(title):
                lines += ["### %s" % title, ""] + ["- %s" % s for s in groups[title]] + [""]
        if not subjects:
            lines += ["Geen wijzigingen sinds %s." % previous_tag, ""]
    lines += ["Schemaversie van de database: %d." % schema_new, "", "Codehash: `%s`" % digest]
    return "\n".join(lines) + "\n"


def _git(*args):
    """Uitvoer van een git-commando; ReleaseError als het mislukt. Een
    mislukte stap mag nooit als 'leeg' worden gelezen."""
    try:
        r = subprocess.run(["git"] + list(args), cwd=ROOT, capture_output=True,
                           encoding="utf-8", errors="replace")
    except OSError as e:
        raise ReleaseError("git is niet te starten: %s" % e)
    if r.returncode != 0:
        raise ReleaseError("git %s mislukte: %s" % (" ".join(args), r.stderr.strip()))
    return r.stdout


def _git_paths(*args):
    """Paden uit een git-commando met -z, als bytes gelezen en met
    os.fsdecode omgezet: zo zijn ze gelijk aan wat Path oplevert, ook voor
    een naam die geen geldige UTF-8 is."""
    try:
        r = subprocess.run(["git"] + list(args), cwd=ROOT, capture_output=True)
    except OSError as e:
        raise ReleaseError("git is niet te starten: %s" % e)
    if r.returncode != 0:
        raise ReleaseError("git %s mislukte: %s" % (" ".join(args), os.fsdecode(r.stderr).strip()))
    return {os.fsdecode(p) for p in r.stdout.split(b"\0") if p}


def _version_tags(*extra):
    tags = [t.strip() for t in _git("tag", "--list", "v*", *extra).splitlines()]
    return [t for t in tags if VERSION_RE.fullmatch(t[1:])]


def previous_tag(current):
    """De hoogste tag vX.Y.Z die al in HEAD zit, behalve de tag van de eigen
    versie current als die op HEAD zelf staat: de release-commit ziet
    zichzelf zo niet als vorige release. Tussen twee releases op main is de
    vorige release de laatste tag; en wie op een al getagde commit een
    nieuwe versie zet, krijgt die tag als vorige release. None als er geen
    is."""
    own = "v" + current
    on_head = set(_version_tags("--points-at", "HEAD"))
    tags = [t for t in _version_tags("--merged", "HEAD") if not (t == own and t in on_head)]
    return max(tags, key=lambda t: parse_version(t[1:])) if tags else None


def highest_tag():
    """De hoogste tag vX.Y.Z in de hele repository, of None."""
    tags = _version_tags()
    return max(tags, key=lambda t: parse_version(t[1:])) if tags else None


def check_clean():
    """Weigert als er in app/ iets niet gecommit is, of als er codebestanden
    meetellen voor de codehash die niet in git staan (bijvoorbeeld in een
    genegeerde map als app/venv/)."""
    if _git("status", "--porcelain", "--", "app/").strip():
        raise ReleaseError("Er zijn wijzigingen in app/ die niet gecommit zijn. Commit of verwijder "
                           "ze eerst: de codehash moet die van de getagde code zijn.")
    tracked = _git_paths("ls-files", "-z", "--", "app/")
    extra = [r.as_posix() for r in version.code_files(APP) if "app/" + r.as_posix() not in tracked]
    if extra:
        raise ReleaseError("Deze bestanden tellen mee voor de codehash maar staan niet in git: %s. "
                           "Verwijder ze of verplaats ze buiten app/." % ", ".join(extra[:5]))


def concept():
    ver = read_version(APP / "version.py")
    digest = version.code_hash(APP)
    if digest == version.UNKNOWN:
        raise ReleaseError("De codehash is niet te berekenen: een bestand in app/ is niet te lezen.")
    tag = previous_tag(ver)
    subjects, schema_old = [], None
    if tag:
        # de commit van de release-PR zelf hoort niet bij de wijzigingen
        subjects = [s for s in _git("log", "--no-merges", "--format=%s", "%s..HEAD" % tag).splitlines()
                    if s.strip() and not RELEASE_COMMIT_RE.match(s)]
        schema_old = schema_version(_git("show", "%s:app/app.py" % tag))
    schema_new = schema_version((APP / "app.py").read_text(encoding="utf-8"))
    return release_notes(ver, digest, subjects, schema_old, schema_new, tag)


def bump(new):
    """Nieuwe versie zetten en het concept met die versie maken. Mislukt het
    concept of wordt het afgebroken (ook met Ctrl+C), dan gaat version.py
    terug zoals het was, zodat een nieuwe poging niet op een gewijzigde
    werkmap stuit."""
    new = (new or "").strip()
    highest = highest_tag()
    if highest and parse_version(new) <= parse_version(highest[1:]):
        raise ReleaseError("Nieuwe versie %s is niet hoger dan de bestaande tag %s" % (new, highest))
    path = APP / "version.py"
    original = path.read_text(encoding="utf-8")
    old = set_version(path, new)
    try:
        return old, concept()
    except BaseException:
        path.write_text(original, encoding="utf-8")
        raise


def main():
    ap = argparse.ArgumentParser(description="Hulpmiddel bij een release van FinApp")
    ap.add_argument("--versie", help="nieuwe versie X.Y.Z in app/version.py zetten")
    a = ap.parse_args()
    try:
        check_clean()
        if a.versie is not None:
            old, text = bump(a.versie)
            new = a.versie.strip()
            print("Versie %s -> %s in app/version.py. Commit dit als 'chore: release %s'.\n"
                  % (old, new, new))
            print("Concept voor de releasetekst met de nieuwe versie (de codehash geldt voor de "
                  "commit van deze release-PR):\n")
            print(text)
        else:
            print(concept())
    except (ReleaseError, ValueError) as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
