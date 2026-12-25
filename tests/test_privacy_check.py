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


def grouped(iban):
    return " ".join(iban[i:i + 4] for i in range(0, len(iban), 4))


def mixed(text):
    return "".join(c.lower() if i % 2 else c.upper() for i, c in enumerate(text))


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

    def test_iban_met_tekst_erachter(self):
        # Een woord erachter mag niet als laatste groepje meetellen: dan klopt
        # het controlegetal niet meer en zou de IBAN gemist worden.
        ibans = [make_iban("BE", "123456789012"), make_iban("NL", "DEMO0123456789"),
                 make_iban("DE", "123456781234567890")]
        lines = []
        for iban in ibans:
            for form in (iban, grouped(iban)):
                for case in (str.upper, str.lower, mixed):
                    for after in (" van de klant", " op", " is", ".", ", en", ""):
                        lines.append("rekening %s%s\n" % (case(form), after))    # "": regeleinde
        self.add("notitie.txt", "".join(lines))
        reported = {int(p.split(":")[1]) for p in self.problems()}
        missed = [lines[n - 1].strip() for n in range(1, len(lines) + 1) if n not in reported]
        self.assertEqual(missed, [])

    def test_iban_met_letter_of_cijfer_erachter_telt_niet(self):
        # Langer dan de lengte van het land, en het controlegetal klopt niet
        # meer: een ander nummer.
        self.add("notitie.txt", "%s7 en %sx\n" % (self.iban, self.iban.lower()))
        self.assertEqual(self.problems(), [])

    def test_iban_met_letter_of_cijfer_ervoor_telt_niet(self):
        # Vastgeplakt aan een ander woord of nummer: zoals vroeger geen treffer.
        self.add("notitie.txt", "x%s 7%s x%s 7%s\n"
                 % (self.iban, self.iban, self.iban.lower(), self.iban.lower()))
        self.assertEqual(self.problems(), [])

    def test_extra_nul_na_het_controlegetal(self):
        # Het controlegetal klopt nog en het rekeningnummer staat er nog in.
        extra = self.iban[:4] + "0" + self.iban[4:]
        self.add("notitie.txt", "rekening %s\n" % extra)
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

    def test_bestandsnaam_met_tab_of_regeleinde(self):
        self.add("met\ttab.txt", "rekening %s\n" % self.iban)
        self.add("regel\neinde.txt", "rekening %s\n" % self.iban)
        self.add("met\ttab.db.bak")
        problems = self.problems()
        for name in ("met\ttab.txt", "regel\neinde.txt", "met\ttab.db.bak"):
            self.assertTrue(any(p.startswith(name + ":") for p in problems),
                            "%r niet gemeld: %r" % (name, problems))


@unittest.skipUnless(shutil.which("git"), "git is niet beschikbaar")
class Gitignore(unittest.TestCase):
    """De .gitignore van FinApp houdt de nieuwe bestandsnamen tegen, zonder -f."""

    def ignored(self, root, name):
        r = subprocess.run(["git", "check-ignore", "-q", "--", name], cwd=root)
        self.assertIn(r.returncode, (0, 1), name)
        return r.returncode == 0

    def test_patronen(self):
        with tempfile.TemporaryDirectory() as root:
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            shutil.copy(str(ROOT / ".gitignore"), os.path.join(root, ".gitignore"))
            for name in ("finapp.db", "finapp.db.bak", "backup/finapp.db.2026-12-25",
                         "finapp.db-journal", "finapp.db-wal", "finapp.db-shm",
                         "finapp.sqlite.old", "finapp.sqlite-wal", "finapp.sqlite3.1",
                         "finapp.sqlite3-shm", ".env", ".env.local", ".env.production",
                         "app/.env.local", "data/finapp.db"):
                self.assertTrue(self.ignored(root, name), "%s niet genegeerd" % name)
            for name in (".env.example", "app/.env.example", "data/.gitkeep",
                         "README.md", "app/dbtools.py"):
                self.assertFalse(self.ignored(root, name), "%s genegeerd" % name)


class PrivacyCheckFuncties(unittest.TestCase):
    def test_valid_iban_kleine_letters(self):
        iban = make_iban("NL", "DEMO0123456789")
        self.assertTrue(privacy_check.valid_iban(iban.lower()))
        self.assertEqual(privacy_check.find_ibans("x %s y" % iban.lower()), [iban.lower()])

    def test_be_nl_de_aaneen_en_in_groepjes(self):
        for iban in (make_iban("BE", "123456789012"), make_iban("NL", "DEMO0123456789"),
                     make_iban("DE", "123456781234567890")):
            for form in (iban, grouped(iban)):
                for case in (str.upper, str.lower, mixed):
                    line = "rekening %s van de klant" % case(form)
                    found = [f.upper() for f in privacy_check.find_ibans(line)]
                    self.assertEqual(found, [iban], line)

    def test_verkeerde_lengte_bij_bekende_landcode(self):
        good = make_iban("NL", "DEMO0123456789")
        iban = good[:4] + "0" + good[4:]    # extra nul: 19 tekens, NL heeft er 18
        self.assertTrue(privacy_check.valid_iban(iban))
        # In hoofdletters vindt het patroon van vroeger hem, zoals op main.
        self.assertEqual(privacy_check.find_ibans("x %s y" % iban), [iban])
        # In kleine letters niet: zo blijven hex-hashes buiten de meldingen.
        self.assertEqual(privacy_check.find_ibans("x %s y" % iban.lower()), [])

    def test_exacte_en_oude_treffer_tellen_een_keer(self):
        iban = make_iban("NL", "DEMO0123456789")
        self.assertEqual(privacy_check.find_ibans(iban), [iban])
        self.assertEqual(privacy_check.find_ibans(grouped(iban)), [iban])

    def test_onbekende_landcode_zoals_vroeger(self):
        # Alleen in hoofdletters, met het oude patroon.
        iban = make_iban("QQ", "DEMO0123456789")
        self.assertEqual(privacy_check.find_ibans("x %s y" % iban), [iban])
        self.assertEqual(privacy_check.find_ibans("x %s y" % iban.lower()), [])

    def test_twee_ibans_op_een_regel(self):
        a = make_iban("NL", "DEMO0123456789")
        b = make_iban("BE", "123456789012")
        self.assertEqual(privacy_check.find_ibans("%s en %s" % (grouped(a), b.lower())),
                         [a, b.lower()])

    def test_forbidden_name(self):
        for name in ("finapp.db.bak", "x.db-wal", "x.db-shm", ".env.local", "sub/.ENV.production"):
            self.assertTrue(privacy_check.forbidden_name(name), name)
        for name in (".env.example", "sub/.env.example", "README.md", "dbtools.py",
                     "envoy.txt", "app/app.py"):
            self.assertFalse(privacy_check.forbidden_name(name), name)


if __name__ == "__main__":
    unittest.main()
