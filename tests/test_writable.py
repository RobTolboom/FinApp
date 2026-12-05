"""Tests voor de schrijfproef bij het starten (#43). Zonder schrijfrechten op
de map van de database stopt FinApp direct met een duidelijke melding, in
plaats van pas bij de eerste wijziging een fout te geven.

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import os
import shlex
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))

import app  # noqa: E402

IN_CONTAINER = app._in_container   # de echte functie, vóór de mock in setUp
IS_ROOT = hasattr(os, "geteuid") and os.geteuid() == 0
HAS_UID = hasattr(os, "getuid")
DENIED = PermissionError(13, "Permission denied")


class WritableTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(self.cleanup)
        patcher = mock.patch.object(app, "_in_container", return_value=False)
        self.in_container = patcher.start()
        self.addCleanup(patcher.stop)

    def cleanup(self):
        for p in [self.dir] + list(self.dir.rglob("*")):
            try:
                os.chmod(p, 0o700 if p.is_dir() else 0o600)
            except OSError:
                pass
        shutil.rmtree(self.dir)

    def store_error(self, path):
        with self.assertRaises(app.DatabaseFout) as ctx:
            app.Store(path)
        return str(ctx.exception)

    def test_writable_folder_is_fine(self):
        store = app.Store(self.dir / "data" / "finapp.db")
        self.assertTrue(store.path.exists())

    @unittest.skipUnless(HAS_UID, "alleen op systemen met UID's")
    def test_failed_write_gives_a_clear_message(self):
        # Met mock: werkt ook als root, zoals in CI.
        with mock.patch.object(app.tempfile, "TemporaryFile", side_effect=DENIED):
            msg = self.store_error(self.dir / "finapp.db")
        self.assertIn("niet schrijfbaar", msg)
        self.assertIn("%d:%d" % (os.getuid(), os.getgid()), msg)
        self.assertIn("sudo chown -R %d:%d %s" % (os.getuid(), os.getgid(), shlex.quote(str(self.dir))), msg)
        self.assertIn("alles erin", msg)

    @unittest.skipUnless(HAS_UID, "alleen op systemen met UID's")
    def test_path_with_a_space_is_quoted(self):
        # Zoals ~/Library/Application Support/FinApp op een Mac.
        folder = self.dir / "Application Support"
        with mock.patch.object(app.tempfile, "TemporaryFile", side_effect=DENIED):
            msg = self.store_error(folder / "finapp.db")
        self.assertIn(shlex.quote(str(folder)), msg)
        self.assertIn("'", msg)

    @unittest.skipUnless(HAS_UID, "alleen op systemen met UID's")
    def test_database_file_not_writable(self):
        # Zoals na de overstap van een container die als root draaide: de map
        # mag, maar de database is nog van root. Met mock, ook als root.
        app.Store(self.dir / "finapp.db")
        db = str(self.dir / "finapp.db")
        real = os.access
        with mock.patch.object(app.os, "access", side_effect=lambda p, m: False if str(p) == db else real(p, m)):
            msg = self.store_error(self.dir / "finapp.db")
        self.assertIn("finapp.db is niet schrijfbaar", msg)

    @unittest.skipUnless(HAS_UID, "alleen op systemen met UID's")
    def test_in_a_container_no_command_with_a_literal_path(self):
        # In een container is /data een pad binnen de container; een chown op
        # /data op de host kan een heel andere map raken.
        self.in_container.return_value = True
        with mock.patch.object(app.tempfile, "TemporaryFile", side_effect=DENIED):
            msg = self.store_error(self.dir / "finapp.db")
        self.assertNotIn("chown", msg)
        self.assertIn("gekoppeld", msg)
        self.assertIn("alles erin", msg)
        self.assertIn("%d:%d" % (os.getuid(), os.getgid()), msg)

    def test_container_detection(self):
        exists = {"/.dockerenv": False, "/run/.containerenv": True}
        with mock.patch.object(app.os.path, "exists", side_effect=lambda p: exists.get(p, False)):
            self.assertTrue(IN_CONTAINER())     # Podman
            exists["/run/.containerenv"] = False
            self.assertFalse(IN_CONTAINER())
            exists["/.dockerenv"] = True
            self.assertTrue(IN_CONTAINER())     # Docker

    @unittest.skipIf(IS_ROOT or not HAS_UID, "root mag overal schrijven")
    def test_read_only_folder(self):
        os.chmod(self.dir, 0o500)
        self.assertIn("niet schrijfbaar", self.store_error(self.dir / "finapp.db"))

    @unittest.skipIf(IS_ROOT or not HAS_UID, "root mag overal schrijven")
    def test_read_only_database(self):
        app.Store(self.dir / "finapp.db")
        os.chmod(self.dir / "finapp.db", 0o400)
        self.assertIn("finapp.db is niet schrijfbaar", self.store_error(self.dir / "finapp.db"))

    @unittest.skipIf(IS_ROOT or not HAS_UID, "root mag overal schrijven")
    def test_folder_that_cannot_be_created(self):
        # De melding noemt de bestaande map die niet schrijfbaar is, en raadt
        # aan de nieuwe map aan te maken in plaats van een chown op iets dat
        # niet bestaat.
        os.chmod(self.dir, 0o500)
        msg = self.store_error(self.dir / "nieuw" / "dieper" / "finapp.db")
        self.assertIn("kan niet worden aangemaakt", msg)
        self.assertIn("%s is niet schrijfbaar" % self.dir, msg)
        self.assertIn("sudo mkdir -p", msg)


if __name__ == "__main__":
    unittest.main()
