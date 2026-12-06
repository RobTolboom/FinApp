"""Tests voor de ontwikkelversie: build_info en de regels bij het starten
(deel D van docs/plans/2026-12-05-releases-en-docker.md).

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import http.client
import os
import socket
import sys
import tempfile
import threading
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
    """Een ontwikkelversie krijgt het oranje logo, met een eigen adres (#92).
    Met de echte server: de pagina en de logo's zoals de browser ze krijgt."""

    def fetch(self, dev):
        env = {"FINAPP_BUILD_VERSION": "dev" if dev else version.VERSION}
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        store = app.Store(os.path.join(d.name, "finapp.db"))
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        with mock.patch.dict(os.environ, env):
            srv = app.Server(("127.0.0.1", port), app.make_handler(store, port))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)

        def get(path):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            self.addCleanup(c.close)
            c.request("GET", path, headers={"Host": "127.0.0.1:%d" % port})
            r = c.getresponse()
            self.assertEqual(r.status, 200, path)
            return r.read().decode("utf-8")
        return get

    def test_release_page_uses_the_green_logo(self):
        html = self.fetch(dev=False)("/")
        self.assertEqual(html.count('"/static/logo.svg"'), 2)  # icoon en kop
        self.assertNotIn("logo-dev.svg", html)

    def test_development_page_uses_the_orange_logo(self):
        html = self.fetch(dev=True)("/")
        self.assertEqual(html.count('"/static/logo-dev.svg"'), 2)
        self.assertNotIn('"/static/logo.svg"', html)

    def test_each_colour_has_its_own_address(self):
        # Ook in een ontwikkelversie is /static/logo.svg groen; anders kan
        # een tabblad de kleur van een eerdere versie houden.
        get = self.fetch(dev=True)
        self.assertIn("#2f6f5e", get("/static/logo.svg"))
        self.assertIn("#c25e14", get("/static/logo-dev.svg"))

if __name__ == "__main__":
    unittest.main()
