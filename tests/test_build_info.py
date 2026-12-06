"""Tests voor de ontwikkelversie: build_info en de regels bij het starten
(deel D van docs/plans/2026-12-05-releases-en-docker.md).

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))

import app  # noqa: E402
import version  # noqa: E402

COMMIT = "0123456789abcdef0123456789abcdef01234567"


class BuildInfoTest(unittest.TestCase):
    def test_without_docker_is_no_development_version(self):
        self.assertEqual(app.build_info({}), {"dev": False, "commit": None})

    def test_release_image_is_no_development_version(self):
        env = {"FINAPP_BUILD_VERSION": version.VERSION, "FINAPP_BUILD_REVISION": COMMIT}
        self.assertEqual(app.build_info(env), {"dev": False, "commit": None})

    def test_dev_image_with_commit(self):
        env = {"FINAPP_BUILD_VERSION": "dev", "FINAPP_BUILD_REVISION": COMMIT}
        self.assertEqual(app.build_info(env), {"dev": True, "commit": COMMIT})

    def test_commit_in_capitals_is_accepted(self):
        env = {"FINAPP_BUILD_VERSION": "dev", "FINAPP_BUILD_REVISION": COMMIT.upper()}
        self.assertEqual(app.build_info(env)["commit"], COMMIT)

    def test_self_built_image_has_no_commit(self):
        # docker build zonder build-args: VERSION=dev, REVISION=unknown
        env = {"FINAPP_BUILD_VERSION": "dev", "FINAPP_BUILD_REVISION": "unknown"}
        self.assertEqual(app.build_info(env), {"dev": True, "commit": None})

    def test_short_or_strange_revision_is_no_commit(self):
        for rev in ("abc1234", COMMIT + "0", "g" * 40, ""):
            env = {"FINAPP_BUILD_VERSION": "dev", "FINAPP_BUILD_REVISION": rev}
            self.assertIsNone(app.build_info(env)["commit"], rev)

    def test_reads_the_environment_by_default(self):
        with mock.patch.dict(os.environ, {"FINAPP_BUILD_VERSION": "dev",
                                          "FINAPP_BUILD_REVISION": COMMIT}):
            self.assertTrue(app.build_info()["dev"])


class VersionLinesTest(unittest.TestCase):
    def test_release(self):
        self.assertEqual(app.version_lines({"dev": False, "commit": None}, "h" * 64),
                         ["FinApp %s, codehash %s" % (version.VERSION, "h" * 64)])

    def test_development_version_with_commit(self):
        lines = app.version_lines({"dev": True, "commit": COMMIT}, "h" * 64)
        self.assertEqual(lines[0], "FinApp ontwikkelversie (0123456), codehash " + "h" * 64)
        self.assertIn("kopie van je database", lines[1])

    def test_development_version_without_commit(self):
        lines = app.version_lines({"dev": True, "commit": None}, "h" * 64)
        self.assertEqual(lines[0], "FinApp ontwikkelversie, codehash " + "h" * 64)

    def test_first_line_still_matches_docker_check(self):
        # tools/docker_check.sh zoekt '^FinApp .*, codehash ' en haalt de hash
        # erachter weg; dat moet ook bij een ontwikkelversie werken
        import re
        for build in ({"dev": False, "commit": None}, {"dev": True, "commit": COMMIT},
                      {"dev": True, "commit": None}):
            first = app.version_lines(build, "abc")[0]
            self.assertRegex(first, r"^FinApp .*, codehash ")
            self.assertEqual(re.sub(r"^FinApp .*, codehash ", "", first), "abc")


class ApiDataTest(unittest.TestCase):
    def test_data_has_build(self):
        with tempfile.TemporaryDirectory() as d:
            store = app.Store(os.path.join(d, "finapp.db"))
            with mock.patch.dict(os.environ, {"FINAPP_BUILD_VERSION": "dev",
                                              "FINAPP_BUILD_REVISION": COMMIT}):
                self.assertEqual(store.data()["build"], {"dev": True, "commit": COMMIT})



class LogoTest(unittest.TestCase):
    """Een ontwikkelversie krijgt het oranje logo (#92)."""

    def test_release_gets_the_green_logo(self):
        self.assertEqual(app.static_name("/static/logo.svg", False), "logo.svg")

    def test_development_version_gets_the_orange_logo(self):
        self.assertEqual(app.static_name("/static/logo.svg", True), "logo-dev.svg")

    def test_other_files_stay_the_same(self):
        self.assertEqual(app.static_name("/static/app.js", True), "app.js")

    def test_both_logos_exist(self):
        for name in ("logo.svg", "logo-dev.svg"):
            self.assertTrue((app.STATIC / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
