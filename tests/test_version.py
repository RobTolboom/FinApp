"""Tests voor het versienummer, de codehash en tools/release.py (#73).

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import importlib.util
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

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
        self.assertIs(app.version, version)
        self.assertEqual(app._code_hash(), version.code_hash())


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

    def test_changes_when_a_file_changes(self):
        before = version.code_hash(self.dir)
        (self.dir / "static" / "app.js").write_text("// js, aangepast\n")
        self.assertNotEqual(version.code_hash(self.dir), before)

    def test_changes_when_a_file_is_added_or_renamed(self):
        before = version.code_hash(self.dir)
        (self.dir / "extra.py").write_text("")
        added = version.code_hash(self.dir)
        self.assertNotEqual(added, before)
        os.rename(self.dir / "extra.py", self.dir / "ander.py")
        self.assertNotEqual(version.code_hash(self.dir), added)

    def test_ignores_cache_and_hidden_files(self):
        before = version.code_hash(self.dir)
        (self.dir / "__pycache__").mkdir()
        (self.dir / "__pycache__" / "app.cpython-312.pyc").write_bytes(b"\x00")
        (self.dir / "los.pyc").write_bytes(b"\x00")
        (self.dir / ".DS_Store").write_bytes(b"\x00")
        (self.dir / "static" / ".verborgen").write_text("x")
        self.assertEqual(version.code_hash(self.dir), before)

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


class ReleaseNotesTest(unittest.TestCase):
    def test_schema_version_from_source(self):
        self.assertEqual(release.schema_version("MIGRATIONS = [_migrate_1]\n"), 1)
        self.assertEqual(release.schema_version("MIGRATIONS = [_migrate_1, _migrate_2]\n"), 2)
        self.assertEqual(release.schema_version("MIGRATIONS = []\n"), 0)
        self.assertEqual(release.schema_version(""), 0)

    def test_schema_version_of_this_app(self):
        import app
        src = (ROOT / "app" / "app.py").read_text(encoding="utf-8")
        self.assertEqual(release.schema_version(src), len(app.MIGRATIONS))

    def test_first_release(self):
        text = release.release_notes("1.0.0", "ab" * 32, [], None, 1, None)
        self.assertIn("## FinApp 1.0.0", text)
        self.assertIn("ab" * 32, text)
        self.assertIn("Eerste release.", text)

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
        self.assertIn("niet omgezet", text)

    def test_database_conversion_is_mentioned(self):
        text = release.release_notes("1.1.0", "0" * 64, ["feat: x"], 1, 2, "v1.0.0")
        self.assertIn("zet de database om", text)
        self.assertIn("1 naar 2", text)

    def test_no_changes(self):
        text = release.release_notes("1.0.1", "0" * 64, [], 1, 1, "v1.0.0")
        self.assertIn("Geen wijzigingen sinds v1.0.0", text)


if __name__ == "__main__":
    unittest.main()
