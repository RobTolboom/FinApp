"""Tests voor tools/privacy_check.py: verboden bestandsnamen, IBAN's in
hoofd- en kleine letters, en inhoud uit de index in plaats van de werkmap (#140).

Elke test werkt in een eigen, tijdelijke git-repository. Een geldige IBAN
staat nergens letterlijk in deze repository: de test rekent het controlegetal
pas tijdens het draaien uit.

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import importlib.util
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools" / "privacy_check.py"

_spec = importlib.util.spec_from_file_location("privacy_check", SCRIPT)
privacy_check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(privacy_check)


def make_iban(country, bban):
    """Een IBAN met een kloppend controlegetal, pas tijdens de test gemaakt."""
    digits = "".join(str(int(c, 36)) for c in (bban + country + "00").upper())
    return "%s%02d%s" % (country, 98 - int(digits) % 97, bban)


def hash_like_false_positive():
    """Een hash van 20 hex-tekens die het controlegetal toevallig haalt.

    Zulke hashes staan in de fixtures (zoals "bank:fd07..."); met kleine
    letters vallen ze onder het IBAN-patroon.
    """
    for n in range(100000):
        h = "fd%02d%016x" % (n % 100, n * 2654435761 % (1 << 64))
        if privacy_check.valid_iban(h):
            return h
    raise AssertionError("geen hash gevonden")


@unittest.skipUnless(shutil.which("git"), "git is niet beschikbaar")
class PrivacyCheckRepo(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name
        self.git("init", "-q")
        self.iban = make_iban("NL", "DEMO0123456789")
        self.assertTrue(privacy_check.valid_iban(self.iban))

    def tearDown(self):
        self._tmp.cleanup()

    def git(self, *args):
        subprocess.run(["git"] + list(args), cwd=self.root, check=True,
                       stdout=subprocess.DEVNULL)

    def write(self, name, text):
        path = os.path.join(self.root, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def add(self, name, text="niets bijzonders\n"):
        self.write(name, text)
        self.git("add", "-f", "--", name)    # -f: ook wat .gitignore zou tegenhouden

    def problems(self):
        return privacy_check.check(self.root)

    def assertReported(self, name):
        self.assertTrue(any(p.startswith(name + ":") for p in self.problems()),
                        "%s niet gemeld: %r" % (name, self.problems()))

    # Bestandsnamen

    def test_verboden_namen_worden_gemeld(self):
        names = ["finapp.db", "finapp.db.bak", "backup/finapp.db.2026-12-25",
                 "finapp.db-journal", "finapp.db-wal", "finapp.db-shm",
                 "finapp.sqlite.old", "finapp.sqlite3-wal",
                 ".env", ".env.local", ".env.production", "app/.env.local",
                 "OUD.DB.BAK", "export.xml", "export.csv", "data/finapp.db"]
        for name in names:
            self.add(name)
        problems = self.problems()
        for name in names:
            self.assertTrue(any(p.startswith(name + ":") for p in problems),
                            "%s niet gemeld" % name)

    def test_env_example_is_toegestaan(self):
        self.add(".env.example", "FINAPP_PASSWORD=\n")
        self.add("data/.gitkeep", "")
        self.add("docs/database.md", "Over finapp.db en .env.local\n")
        self.add("app/dbtools.py", "print('ok')\n")
        self.assertEqual(self.problems(), [])

    # IBAN's

    def test_iban_in_hoofdletters(self):
        self.add("notitie.txt", "rekening %s\n" % self.iban)
        self.assertReported("notitie.txt")

    def test_iban_in_kleine_letters(self):
        self.add("notitie.txt", "rekening %s\n" % self.iban.lower())
        self.assertReported("notitie.txt")

    def test_iban_in_kleine_letters_in_groepjes(self):
        s = self.iban.lower()
        grouped = " ".join(s[i:i + 4] for i in range(0, len(s), 4))
        self.add("notitie.txt", "rekening %s\n" % grouped)
        self.assertReported("notitie.txt")

    def test_melding_toont_de_iban_niet(self):
        self.add("notitie.txt", "rekening %s\n" % self.iban)
        joined = "\n".join(self.problems())
        self.assertNotIn(self.iban, joined)
        self.assertNotIn(self.iban[4:], joined)

    def test_verzonnen_iban_is_toegestaan(self):
        self.add("voorbeeld.md", "NL00DEMO0000000001 en nl00demo0000000001\n")
        self.assertEqual(self.problems(), [])

    def test_hash_met_toevallig_controlegetal_is_geen_iban(self):
        h = hash_like_false_positive()
        self.add("fixture.json", '{"bank:%s": 1}\n' % h)
        self.assertEqual(self.problems(), [])

    # Inhoud uit de index

    def test_gestagede_iban_na_opschonen_van_de_werkmap(self):
        self.add("notitie.txt", "rekening %s\n" % self.iban)
        self.write("notitie.txt", "rekening NL00DEMO0000000001\n")    # niet opnieuw toegevoegd
        self.assertReported("notitie.txt")

    def test_gestagede_iban_na_verwijderen_uit_de_werkmap(self):
        self.add("notitie.txt", "rekening %s\n" % self.iban)
        os.remove(os.path.join(self.root, "notitie.txt"))
        self.assertReported("notitie.txt")

    def test_alleen_in_de_werkmap_telt_niet(self):
        # Wat niet klaarstaat, gaat ook niet mee in de commit.
        self.add("notitie.txt", "niets bijzonders\n")
        self.write("notitie.txt", "rekening %s\n" % self.iban)
        self.assertEqual(self.problems(), [])

    def test_gecommitte_iban_wordt_gevonden(self):
        # Zo staat het op GitHub: een verse checkout van een commit.
        self.add("notitie.txt", "rekening %s\n" % self.iban)
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                 "-c", "commit.gpgsign=false", "commit", "-q", "-m", "test")
        self.assertReported("notitie.txt")

    def test_binair_bestand_wordt_overgeslagen(self):
        path = os.path.join(self.root, "plaatje.png")
        with open(path, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n\xff\xfe" + self.iban.encode("ascii"))
        self.git("add", "plaatje.png")
        self.assertEqual(self.problems(), [])

    def test_lege_repository(self):
        self.assertEqual(self.problems(), [])


class PrivacyCheckFuncties(unittest.TestCase):
    def test_valid_iban_kleine_letters(self):
        iban = make_iban("NL", "DEMO0123456789")
        self.assertTrue(privacy_check.valid_iban(iban.lower()))
        self.assertTrue(privacy_check.looks_like_iban(iban.lower()))

    def test_kleine_letters_met_verkeerde_lengte(self):
        iban = make_iban("NL", "DEMO01234567890")    # 19 tekens, NL heeft er 18
        self.assertTrue(privacy_check.valid_iban(iban))
        self.assertTrue(privacy_check.looks_like_iban(iban))           # hoofdletters: als vroeger
        self.assertFalse(privacy_check.looks_like_iban(iban.lower()))  # kleine letters: lengte telt

    def test_forbidden_name(self):
        for name in ("finapp.db.bak", "x.db-wal", "x.db-shm", ".env.local", "sub/.ENV.production"):
            self.assertTrue(privacy_check.forbidden_name(name), name)
        for name in (".env.example", "sub/.env.example", "README.md", "dbtools.py",
                     "envoy.txt", "app/app.py"):
            self.assertFalse(privacy_check.forbidden_name(name), name)


if __name__ == "__main__":
    unittest.main()
