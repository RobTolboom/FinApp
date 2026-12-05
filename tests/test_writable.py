"""Tests voor de schrijfproef bij het starten (#43). Zonder schrijfrechten op
de map van de database stopt FinApp direct met een duidelijke melding, in
plaats van pas bij de eerste wijziging een fout te geven.

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))

import app  # noqa: E402

IS_ROOT = hasattr(os, "geteuid") and os.geteuid() == 0


class WritableTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(self.cleanup)

    def cleanup(self):
        for p in [self.dir] + list(self.dir.rglob("*")):
            try:
                os.chmod(p, 0o700 if p.is_dir() else 0o600)
            except OSError:
                pass
        shutil.rmtree(self.dir)

    def test_writable_folder_is_fine(self):
        store = app.Store(self.dir / "data" / "finapp.db")
        self.assertTrue(store.path.exists())

    def test_failed_write_gives_a_clear_message(self):
        # Met mock: werkt ook als root, zoals in CI.
        with mock.patch.object(app, "_in_container", return_value=False), \
                mock.patch.object(app.tempfile, "TemporaryFile", side_effect=PermissionError(13, "Permission denied")):
            with self.assertRaises(app.DatabaseFout) as ctx:
                app.Store(self.dir / "finapp.db")
        msg = str(ctx.exception)
        self.assertIn("niet schrijfbaar", msg)
        if hasattr(os, "getuid"):
            self.assertIn("%d:%d" % (os.getuid(), os.getgid()), msg)
            self.assertIn("chown", msg)

    @unittest.skipUnless(hasattr(os, "getuid"), "alleen op systemen met UID's")
    def test_in_a_container_no_command_with_a_literal_path(self):
        # In een container is /data een pad binnen de container; een chown op
        # /data op de host kan een heel andere map raken.
        with mock.patch.object(app, "_in_container", return_value=True), \
                mock.patch.object(app.tempfile, "TemporaryFile", side_effect=PermissionError(13, "Permission denied")):
            with self.assertRaises(app.DatabaseFout) as ctx:
                app.Store(self.dir / "finapp.db")
        msg = str(ctx.exception)
        self.assertNotIn("chown", msg)
        self.assertIn("gekoppeld", msg)
        self.assertIn("%d:%d" % (os.getuid(), os.getgid()), msg)

    @unittest.skipIf(IS_ROOT or not hasattr(os, "geteuid"), "root mag overal schrijven")
    def test_read_only_folder(self):
        os.chmod(self.dir, 0o500)
        with self.assertRaises(app.DatabaseFout) as ctx:
            app.Store(self.dir / "finapp.db")
        self.assertIn("niet schrijfbaar", str(ctx.exception))

    @unittest.skipIf(IS_ROOT or not hasattr(os, "geteuid"), "root mag overal schrijven")
    def test_read_only_database(self):
        # Zoals na de overstap naar een gebruiker die niet root is: de map mag,
        # maar de database is nog van een ander.
        app.Store(self.dir / "finapp.db")
        os.chmod(self.dir / "finapp.db", 0o400)
        with self.assertRaises(app.DatabaseFout) as ctx:
            app.Store(self.dir / "finapp.db")
        self.assertIn("finapp.db", str(ctx.exception))

    @unittest.skipIf(IS_ROOT or not hasattr(os, "geteuid"), "root mag overal schrijven")
    def test_folder_that_cannot_be_created(self):
        os.chmod(self.dir, 0o500)
        with self.assertRaises(app.DatabaseFout):
            app.Store(self.dir / "nieuw" / "finapp.db")


if __name__ == "__main__":
    unittest.main()
