"""Tests voor het versienummer, de codehash en tools/release.py (#73).

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

import version  # noqa: E402

_spec = importlib.util.spec_from_file_location("release", ROOT / "tools" / "release.py")
release = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(release)


class VersionTest(unittest.TestCase):
    def test_version_has_the_form_x_y_z(self):
        self.assertRegex(version.VERSION, r"^\d+\.\d+\.\d+$")

    def test_app_reports_the_same_version_and_hash(self):
        import app
        self.assertIs(app.app_version, version)
        self.assertEqual(app._code_hash(), version.code_hash())
        self.assertRegex(app._code_hash(), r"^[0-9a-f]{64}$")


class CodeHashTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        (self.dir / "static").mkdir()
        (self.dir / "app.py").write_text("print('hallo')\n")
        (self.dir / "static" / "app.js").write_text("// js\n")

    def test_stable(self):
        self.assertEqual(version.code_hash(self.dir), version.code_hash(self.dir))
        self.assertRegex(version.code_hash(self.dir), r"^[0-9a-f]{64}$")

    def test_changes_when_a_code_file_changes(self):
        before = version.code_hash(self.dir)
        (self.dir / "static" / "app.js").write_text("// js, aangepast\n")
        self.assertNotEqual(version.code_hash(self.dir), before)

    def test_changes_when_the_logo_changes(self):
        (self.dir / "static" / "logo.svg").write_text("<svg/>")
        before = version.code_hash(self.dir)
        (self.dir / "static" / "logo.svg").write_text("<svg></svg>")
        self.assertNotEqual(version.code_hash(self.dir), before)

    def test_changes_when_a_code_file_is_added_or_renamed(self):
        before = version.code_hash(self.dir)
        (self.dir / "extra.py").write_text("")
        added = version.code_hash(self.dir)
        self.assertNotEqual(added, before)
        os.rename(self.dir / "extra.py", self.dir / "ander.py")
        self.assertNotEqual(version.code_hash(self.dir), added)

    def test_ignores_everything_that_is_not_code(self):
        # Cache, verborgen bestanden, wat een Synology aanmaakt, en losse
        # bestanden die geen code zijn (een .orig, een kopie van de database).
        before = version.code_hash(self.dir)
        (self.dir / "__pycache__").mkdir()
        (self.dir / "__pycache__" / "app.cpython-312.pyc").write_bytes(b"\x00")
        (self.dir / ".DS_Store").write_bytes(b"\x00")
        (self.dir / "static" / ".verborgen.js").write_text("x")
        for d in ("@eaDir", "#recycle", ".git"):
            (self.dir / d).mkdir()
            (self.dir / d / "app.py").write_text("x")
        (self.dir / "static" / "@eaDir").mkdir()
        (self.dir / "static" / "@eaDir" / "app.js@SynoResource").write_text("x")
        (self.dir / "app.py.orig").write_text("x")
        (self.dir / "finapp.db").write_bytes(b"SQLite")
        self.assertEqual(version.code_hash(self.dir), before)

    def test_docker_image_gets_every_kind_of_code_file(self):
        # Het image en tools/docker_check.sh volgen CODE_SUFFIXES; een nieuw
        # bestandstype dat daar ontbreekt, ontbreekt anders in het image (#92).
        copies = [line for line in (ROOT / "Dockerfile").read_text().splitlines()
                  if line.startswith("COPY app/")]
        check = (ROOT / "tools" / "docker_check.sh").read_text()
        for suffix in version.CODE_SUFFIXES:
            self.assertTrue(any("*" + suffix in line for line in copies), suffix)
            self.assertIn("-name '*%s'" % suffix, check)

    def test_unreadable_file_gives_unknown(self):
        # Met mock: in CI draaien de tests als root, die alles mag lezen.
        with mock.patch.object(Path, "read_bytes", side_effect=PermissionError("geen toegang")):
            self.assertEqual(version.code_hash(self.dir), version.UNKNOWN)

    def test_name_that_is_not_utf8(self):
        # Kan op een Linux-NAS met een andere tekenset; macOS staat zo'n naam
        # niet toe, dan wordt de test overgeslagen.
        name = os.fsdecode(b"oud\xe9.py")
        try:
            (self.dir / name).write_text("x = 1\n")
        except (OSError, UnicodeError):
            self.skipTest("bestandssysteem staat geen naam toe die geen UTF-8 is")
        first = version.code_hash(self.dir)
        self.assertRegex(first, r"^[0-9a-f]{64}$")
        self.assertEqual(version.code_hash(self.dir), first)

    def test_release_tool_uses_the_same_hash(self):
        self.assertIs(release.version, version)


class SetVersionTest(unittest.TestCase):
    def setUp(self):
        fd, name = tempfile.mkstemp(suffix=".py")
        os.close(fd)
        self.path = Path(name)
        self.addCleanup(self.path.unlink)
        self.path.write_text('"""doc"""\nVERSION = "1.2.3"\n\nX = 1\n')

    def test_higher_version(self):
        self.assertEqual(release.set_version(self.path, "1.3.0"), "1.2.3")
        self.assertEqual(self.path.read_text(), '"""doc"""\nVERSION = "1.3.0"\n\nX = 1\n')

    def test_whitespace_is_stripped(self):
        release.set_version(self.path, " 1.3.0 ")
        self.assertIn('VERSION = "1.3.0"\n', self.path.read_text())

    def test_keeps_windows_line_endings(self):
        self.path.write_bytes(b'"""doc"""\r\nVERSION = "1.2.3"\r\n\r\nX = 1\r\n')
        self.assertEqual(release.read_version(self.path), "1.2.3")
        release.set_version(self.path, "1.3.0")
        self.assertEqual(self.path.read_bytes(), b'"""doc"""\r\nVERSION = "1.3.0"\r\n\r\nX = 1\r\n')

    def test_compares_as_numbers(self):
        release.set_version(self.path, "1.10.0")
        self.assertIn('VERSION = "1.10.0"', self.path.read_text())

    def test_lower_or_equal_version_refused(self):
        for new in ("1.2.3", "1.2.2", "0.9.9"):
            with self.assertRaises(ValueError, msg=new):
                release.set_version(self.path, new)
        self.assertIn('VERSION = "1.2.3"', self.path.read_text())

    def test_wrong_form_refused(self):
        for new in ("1.3", "v1.3.0", "1.3.0-beta", "", "abc"):
            with self.assertRaises(ValueError, msg=new):
                release.set_version(self.path, new)


class SchemaVersionTest(unittest.TestCase):
    def test_simple_list(self):
        self.assertEqual(release.schema_version("MIGRATIONS = [_migrate_1]\n"), 1)
        self.assertEqual(release.schema_version("MIGRATIONS = []\n"), 0)

    def test_multiline_with_comments(self):
        src = "MIGRATIONS = [\n    _migrate_1,\n    _migrate_2,  # kolom a, b toevoegen ]\n]\n"
        self.assertEqual(release.schema_version(src), 2)

    def test_missing_is_an_error(self):
        with self.assertRaises(ValueError):
            release.schema_version("X = 1\n")

    def test_this_app(self):
        import app
        src = (ROOT / "app" / "app.py").read_text(encoding="utf-8")
        self.assertEqual(release.schema_version(src), len(app.MIGRATIONS))


class ReleaseNotesTest(unittest.TestCase):
    def test_first_release(self):
        text = release.release_notes("1.0.0", "ab" * 32, [], None, 1, None)
        self.assertIn("## FinApp 1.0.0", text)
        self.assertIn("ab" * 32, text)
        self.assertIn("Eerste release.", text)
        self.assertIn(release.CONCEPT_NOTE, text)
        self.assertNotIn("Let op", text)

    def test_groups_by_type(self):
        subjects = ["fix: bedragen goed lezen (#76)", "feat: versienummer (#83)",
                    "docs: plan (#82)", "chore(ci): tests draaien (#75)", "zomaar iets"]
        text = release.release_notes("1.1.0", "0" * 64, subjects, 1, 1, "v1.0.0")
        nieuw, opgelost, overig = text.index("### Nieuw"), text.index("### Opgelost"), text.index("### Overig")
        self.assertLess(nieuw, opgelost)
        self.assertLess(opgelost, overig)
        self.assertLess(text.index("feat: versienummer"), opgelost)
        self.assertLess(opgelost, text.index("fix: bedragen"))
        self.assertGreater(text.index("docs: plan"), overig)
        self.assertGreater(text.index("zomaar iets"), overig)
        self.assertNotIn("Let op", text)

    def test_database_conversion_under_let_op(self):
        text = release.release_notes("1.1.0", "0" * 64, ["feat: x"], 1, 2, "v1.0.0")
        self.assertLess(text.index("### Let op"), text.index("zet de database om"))
        self.assertIn("1 naar 2", text)
        self.assertLess(text.index("### Let op"), text.index("### Nieuw"))

    def test_major_version_under_let_op(self):
        text = release.release_notes("2.0.0", "0" * 64, ["feat!: x"], 1, 1, "v1.4.2")
        self.assertIn("### Let op", text)
        self.assertIn("major-versie", text)

    def test_no_changes(self):
        text = release.release_notes("1.0.1", "0" * 64, [], 1, 1, "v1.0.0")
        self.assertIn("Geen wijzigingen sinds v1.0.0", text)


@unittest.skipUnless(shutil.which("git"), "git niet beschikbaar")
class GitTest(unittest.TestCase):
    """Tegen een tijdelijke repository, zonder signeren en zonder de eigen
    git-instellingen van wie de tests draait (zoals hooks of
    status.showUntrackedFiles)."""

    def setUp(self):
        env = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.app = self.dir / "app"
        self.app.mkdir()
        (self.app / "version.py").write_text('VERSION = "1.0.0"\n')
        (self.app / "app.py").write_text("MIGRATIONS = [_m1]\n")
        self.run_git("init", "-q")
        self.commit("feat: basis")
        for name, value in (("ROOT", self.dir), ("APP", self.app)):
            patcher = mock.patch.object(release, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_git(self, *args):
        subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false"] + list(args),
                       cwd=self.dir, check=True, capture_output=True)

    def commit(self, message):
        self.run_git("add", "-A")
        self.run_git("commit", "-q", "--allow-empty", "-m", message)

    def test_no_tag_yet(self):
        self.assertIsNone(release.previous_tag("1.0.0"))
        self.assertIn("Eerste release.", release.concept())

    def test_highest_version_tag(self):
        for tag in ("v0.9.0", "v0.10.0", "v0.2.0", "niet-een-versie"):
            self.run_git("tag", tag)
        self.commit("fix: daarna")
        self.assertEqual(release.previous_tag("1.0.0"), "v0.10.0")

    def test_between_releases_the_last_tag_is_the_previous_release(self):
        # Na v1.0.0 en een paar commits, met VERSION nog op 1.0.0: de vorige
        # release is v1.0.0, niet 'eerste release'.
        self.run_git("tag", "v1.0.0")
        self.commit("fix: iets na de release")
        self.assertEqual(release.previous_tag("1.0.0"), "v1.0.0")
        text = release.concept()
        self.assertIn("fix: iets na de release", text)
        self.assertNotIn("Eerste release.", text)

    def test_tagged_head_is_not_its_own_previous_release(self):
        self.run_git("tag", "v1.0.0")
        (self.app / "app.py").write_text("MIGRATIONS = [_m1, _m2]\n")
        (self.app / "version.py").write_text('VERSION = "1.1.0"\n')
        self.commit("feat: omzetting")
        self.run_git("tag", "v1.1.0")
        self.assertEqual(release.previous_tag("1.1.0"), "v1.0.0")
        text = release.concept()
        self.assertIn("### Let op", text)
        self.assertIn("feat: omzetting", text)

    def test_new_version_on_a_tagged_commit(self):
        # Op een commit met tag v1.0.0 een nieuwe versie zetten: v1.0.0 is
        # dan de vorige release, niet 'eerste release'.
        self.run_git("tag", "v1.0.0")
        old, text = release.bump("2.0.0")
        self.assertEqual(old, "1.0.0")
        self.assertNotIn("Eerste release.", text)
        self.assertIn("Geen wijzigingen sinds v1.0.0", text)
        self.assertIn("major-versie", text)

    def test_release_commit_is_not_listed(self):
        self.run_git("tag", "v1.0.0")
        self.commit("fix: echte wijziging (#90)")
        (self.app / "version.py").write_text('VERSION = "1.0.1"\n')
        self.commit("chore: release 1.0.1 (#91)")
        text = release.concept()
        self.assertIn("fix: echte wijziging", text)
        self.assertNotIn("chore: release 1.0.1", text)

    def test_empty_version_argument_is_refused(self):
        with mock.patch.object(sys, "argv", ["release.py", "--versie", ""]):
            with self.assertRaises(SystemExit) as ctx:
                release.main()
        self.assertIn("X.Y.Z", str(ctx.exception.code))
        self.assertEqual(release.read_version(self.app / "version.py"), "1.0.0")

    def test_clean_and_dirty(self):
        release.check_clean()
        (self.app / "app.py").write_text("MIGRATIONS = [_m1]  # gewijzigd\n")
        with self.assertRaises(release.ReleaseError):
            release.check_clean()

    def test_untracked_file_refused(self):
        (self.app / "nieuw.orig").write_text("")
        with self.assertRaises(release.ReleaseError):
            release.check_clean()

    def test_ignored_code_file_refused(self):
        # git status toont genegeerde bestanden niet, maar de hash telt ze wel
        (self.dir / ".gitignore").write_text("venv/\n")
        self.commit("chore: gitignore")
        (self.app / "venv").mkdir()
        (self.app / "venv" / "lib.py").write_text("")
        with self.assertRaises(release.ReleaseError) as ctx:
            release.check_clean()
        self.assertIn("venv/lib.py", str(ctx.exception))

    def test_ignored_cache_is_fine(self):
        (self.dir / ".gitignore").write_text("__pycache__/\n")
        self.commit("chore: gitignore")
        (self.app / "__pycache__").mkdir()
        (self.app / "__pycache__" / "app.cpython-312.pyc").write_bytes(b"\x00")
        release.check_clean()

    def test_tracked_name_that_is_not_utf8_is_clean(self):
        name = os.fsdecode(b"oud\xe9.py")
        try:
            (self.app / name).write_text("x = 1\n")
        except (OSError, UnicodeError):
            self.skipTest("bestandssysteem staat geen naam toe die geen UTF-8 is")
        self.commit("feat: bestand met vreemde naam")
        release.check_clean()

    def test_bump(self):
        old, text = release.bump(" 1.1.0 ")
        self.assertEqual(old, "1.0.0")
        self.assertEqual(release.read_version(self.app / "version.py"), "1.1.0")
        self.assertIn("## FinApp 1.1.0", text)

    def test_bump_not_above_existing_tag(self):
        self.run_git("tag", "v1.2.0")
        with self.assertRaises(release.ReleaseError):
            release.bump("1.1.0")
        self.assertEqual(release.read_version(self.app / "version.py"), "1.0.0")

    def test_bump_restores_version_when_concept_fails(self):
        (self.app / "app.py").write_text("X = 1\n")   # geen MIGRATIONS: concept faalt
        self.commit("refactor: weg")
        with self.assertRaises(ValueError):
            release.bump("1.1.0")
        self.assertEqual(release.read_version(self.app / "version.py"), "1.0.0")
        release.check_clean()

    def test_bump_restores_version_on_interrupt(self):
        with mock.patch.object(release, "concept", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                release.bump("1.1.0")
        self.assertEqual(release.read_version(self.app / "version.py"), "1.0.0")

    def test_git_failure_is_an_error(self):
        with self.assertRaises(release.ReleaseError):
            release._git("show", "v9.9.9:app/app.py")

if __name__ == "__main__":
    unittest.main()
