"""Tests voor tools/release_tags.py: waar de verplaatsbare tags van het
Docker-image naartoe gaan (#25).

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools" / "release_tags.py"

_spec = importlib.util.spec_from_file_location("release_tags", SCRIPT)
release_tags = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(release_tags)


def rel(tag, prerelease=False, draft=False):
    return {"tag_name": tag, "prerelease": prerelease, "draft": draft}


def doelen(releases):
    vs = release_tags.regular_versions(releases)
    return {t: release_tags.fmt(v) for t, v in release_tags.targets(vs).items()}


class TargetsTest(unittest.TestCase):
    def test_no_releases_no_tags(self):
        self.assertEqual(doelen([]), {})

    def test_first_release(self):
        self.assertEqual(doelen([rel("v1.0.0")]),
                         {"1": "1.0.0", "1.0": "1.0.0", "latest": "1.0.0"})

    def test_prerelease_and_draft_do_not_count(self):
        got = doelen([rel("v1.0.0"), rel("v1.1.0", prerelease=True),
                      rel("v1.2.0", draft=True)])
        self.assertEqual(got, {"1": "1.0.0", "1.0": "1.0.0", "latest": "1.0.0"})

    def test_patch_on_older_line_only_moves_its_own_minor(self):
        got = doelen([rel("v1.0.0"), rel("v1.1.0"), rel("v1.0.1")])
        self.assertEqual(got, {"1": "1.1.0", "1.0": "1.0.1", "1.1": "1.1.0",
                               "latest": "1.1.0"})

    def test_versions_compare_as_numbers(self):
        got = doelen([rel("v1.9.0"), rel("v1.10.0")])
        self.assertEqual(got["1"], "1.10.0")
        self.assertEqual(got["latest"], "1.10.0")

    def test_new_major_keeps_old_major_tag(self):
        got = doelen([rel("v1.4.2"), rel("v2.0.0")])
        self.assertEqual(got["1"], "1.4.2")
        self.assertEqual(got["2"], "2.0.0")
        self.assertEqual(got["latest"], "2.0.0")

    def test_other_tag_forms_are_ignored(self):
        got = doelen([rel("v1.0.0"), rel("1.1.0"), rel("v1.2"), rel("v1.3.0-rc1"),
                      rel("v1.4.0 "), rel("dev"), {"tag_name": None}])
        self.assertEqual(got, {"1": "1.0.0", "1.0": "1.0.0", "latest": "1.0.0"})


class ReadReleasesTest(unittest.TestCase):
    def test_pages_one_after_another(self):
        # gh api --paginate zet de lijsten van de pagina's achter elkaar
        text = json.dumps([rel("v1.0.0")]) + "\n" + json.dumps([rel("v1.1.0")])
        tags = [r["tag_name"] for r in release_tags.read_releases(text)]
        self.assertEqual(tags, ["v1.0.0", "v1.1.0"])

    def test_empty(self):
        self.assertEqual(release_tags.read_releases(" \n"), [])
        self.assertEqual(release_tags.read_releases("[]"), [])

    def test_invalid_json_fails(self):
        with self.assertRaises(ValueError):
            release_tags.read_releases("[{")


class MayMoveTest(unittest.TestCase):
    def test_only_upwards(self):
        self.assertTrue(release_tags.may_move("1.1.0", "1.0.0"))
        self.assertTrue(release_tags.may_move("1.10.0", "1.9.0"))
        self.assertFalse(release_tags.may_move("1.0.0", "1.0.0"))
        self.assertFalse(release_tags.may_move("1.0.1", "1.1.0"))

    def test_tag_that_does_not_exist_yet(self):
        self.assertTrue(release_tags.may_move("1.0.0", ""))

    def test_unknown_form_is_an_error(self):
        with self.assertRaises(ValueError):
            release_tags.may_move("1.1.0", "dev")
        with self.assertRaises(ValueError):
            release_tags.may_move("v1.1.0", "1.0.0")


def config(**labels):
    return {"architecture": "amd64", "config": {"Labels": labels}}


class ImageLabelTest(unittest.TestCase):
    KEY = "org.opencontainers.image.version"

    def test_single_image(self):
        self.assertEqual(release_tags.image_label(config(**{self.KEY: "1.0.0"}), self.KEY), "1.0.0")

    def test_index_uses_amd64(self):
        info = {"linux/arm64/v8": config(**{self.KEY: "9.9.9"}),
                "linux/amd64": config(**{self.KEY: "1.2.0"})}
        self.assertEqual(release_tags.image_label(info, self.KEY), "1.2.0")

    def test_index_without_amd64_uses_another_platform(self):
        info = {"linux/arm64": config(**{self.KEY: "1.2.0"})}
        self.assertEqual(release_tags.image_label(info, self.KEY), "1.2.0")

    def test_index_prefers_a_linux_platform(self):
        # een eventuele attestatie (unknown/unknown) heeft geen labels van ons
        info = {"unknown/unknown": config(), "linux/arm64": config(**{self.KEY: "1.2.0"})}
        self.assertEqual(release_tags.image_label(info, self.KEY), "1.2.0")

    def test_missing_label_is_an_error(self):
        for info in (config(), {"config": {"Labels": None}}, {"config": None},
                     config(**{self.KEY: ""}), {}, [], "tekst"):
            with self.assertRaises(ValueError):
                release_tags.image_label(info, self.KEY)


class CommandLineTest(unittest.TestCase):
    def run_script(self, *args, stdin=""):
        return subprocess.run([sys.executable, str(SCRIPT)] + list(args), input=stdin,
                              capture_output=True, text=True)

    def test_doelen(self):
        releases = [rel("v1.0.0"), rel("v1.1.0"), rel("v1.0.1"), rel("v2.0.0", prerelease=True)]
        p = self.run_script("doelen", stdin=json.dumps(releases))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.splitlines(),
                         ["1 1.1.0", "1.0 1.0.1", "1.1 1.1.0", "latest 1.1.0"])

    def test_hoger_exit_codes(self):
        self.assertEqual(self.run_script("hoger", "1.1.0", "1.0.0").returncode, 0)
        self.assertEqual(self.run_script("hoger", "1.0.0").returncode, 0)
        self.assertEqual(self.run_script("hoger", "1.0.0", "1.1.0").returncode, 1)
        self.assertEqual(self.run_script("hoger", "1.0.0", "dev").returncode, 2)

    def test_label(self):
        key = "org.opencontainers.image.revision"
        p = self.run_script("label", key, stdin=json.dumps(config(**{key: "abc123"})))
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "abc123"))
        p = self.run_script("label", key, stdin=json.dumps(config()))
        self.assertEqual(p.returncode, 2)
        self.assertIn("ontbreekt", p.stderr)
        # een waarschuwing op stderr van imagetools mag hier nooit tussen staan
        p = self.run_script("label", key, stdin="WARNING: iets\n{}")
        self.assertEqual(p.returncode, 2)
        self.assertNotIn("Traceback", p.stderr)

    def test_unknown_command(self):
        self.assertEqual(self.run_script("iets").returncode, 2)


if __name__ == "__main__":
    unittest.main()
