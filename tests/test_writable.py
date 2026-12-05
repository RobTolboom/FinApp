"""Tests voor de schrijfproef bij het starten (#43). Zonder schrijfrechten op
de map van de database stopt FinApp direct met een duidelijke melding, in
plaats van pas bij de eerste wijziging een fout te geven.

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import errno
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


def denied():
    return PermissionError(errno.EACCES, "Permission denied")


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

    def store_error(self, path, error=None):
        """Melding van Store(path); met error mislukt de proef in de map zo."""
        with mock.patch.object(app.tempfile, "TemporaryFile", side_effect=error) if error else _nothing():
            with self.assertRaises(app.DatabaseFout) as ctx:
                app.Store(path)
        return str(ctx.exception)

    def test_writable_folder_is_fine(self):
        store = app.Store(self.dir / "data" / "finapp.db")
        self.assertTrue(store.path.exists())

    @unittest.skipUnless(HAS_UID, "alleen op systemen met UID's")
    def test_no_rights_gives_a_clear_message_without_recursive_chown(self):
        # Met mock: werkt ook als root, zoals in CI.
        msg = self.store_error(self.dir / "finapp.db", denied())
        self.assertIn("niet schrijfbaar voor gebruiker %d:%d" % (os.getuid(), os.getgid()), msg)
        # nog geen database: alleen de map, zonder * (zsh breekt anders af)
        self.assertTrue(msg.endswith("sudo chown %d:%d %s" % (os.getuid(), os.getgid(), shlex.quote(str(self.dir)))), msg)
        self.assertNotIn("-R", msg)
        self.assertNotIn("*", msg)

    @unittest.skipUnless(HAS_UID, "alleen op systemen met UID's")
    def test_chown_advice_names_existing_database_files(self):
        db = self.dir / "finapp.db"
        app.Store(db)
        (self.dir / "finapp.db-wal").write_bytes(b"")
        msg = self.store_error(db, denied())
        expected = "sudo chown %d:%d %s %s %s" % (os.getuid(), os.getgid(), shlex.quote(str(self.dir)),
                                                  shlex.quote(str(db)), shlex.quote(str(db) + "-wal"))
        self.assertTrue(msg.endswith(expected), msg)
        self.assertNotIn("-shm", msg)

    @unittest.skipUnless(HAS_UID, "alleen op systemen met UID's")
    def test_path_with_a_space_is_quoted(self):
        # Zoals ~/Library/Application Support/FinApp op een Mac.
        folder = self.dir / "Application Support"
        msg = self.store_error(folder / "finapp.db", denied())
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
    def test_in_a_container_no_command(self):
        # In een container is /data een pad binnen de container; een chown op
        # /data op de host kan een heel andere map raken.
        self.in_container.return_value = True
        msg = self.store_error(self.dir / "finapp.db", denied())
        self.assertNotIn("chown", msg)
        self.assertNotIn("sudo", msg)
        self.assertIn("gekoppeld", msg)
        self.assertIn("de database daarin", msg)
        self.assertIn("koppel er dan een", msg)
        self.assertIn("%d:%d" % (os.getuid(), os.getgid()), msg)

    @unittest.skipUnless(HAS_UID, "alleen op systemen met UID's")
    def test_in_a_container_missing_folder_no_command(self):
        self.in_container.return_value = True
        with mock.patch.object(Path, "mkdir", side_effect=denied()):
            msg = self.store_error(self.dir / "nieuw" / "finapp.db")
        self.assertIn("kan niet worden aangemaakt", msg)
        self.assertNotIn("sudo", msg)
        self.assertNotIn("mkdir", msg)

    def test_read_only_mount(self):
        msg = self.store_error(self.dir / "finapp.db", OSError(errno.EROFS, "Read-only file system"))
        self.assertIn("alleen-lezen is gekoppeld", msg)
        self.assertNotIn("chown", msg)

    def test_other_errors_get_no_advice_about_rights(self):
        msg = self.store_error(self.dir / "finapp.db", OSError(errno.ENOSPC, "No space left on device"))
        self.assertIn("No space left on device", msg)
        self.assertNotIn("chown", msg)
        self.assertNotIn("schrijfrechten", msg)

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
        os.chmod(self.dir, 0o500)
        msg = self.store_error(self.dir / "nieuw" / "dieper" / "finapp.db")
        self.assertIn("kan niet worden aangemaakt", msg)
        self.assertIn("%s is niet toegankelijk" % self.dir, msg)
        self.assertIn("sudo mkdir -p", msg)
        self.assertNotIn("-R", msg)

    @unittest.skipIf(IS_ROOT or not HAS_UID, "root mag overal schrijven")
    def test_locked_parent_gives_a_message_not_a_crash(self):
        # Path.exists gaf hier zelf een PermissionError (Python 3.9-3.13).
        locked = self.dir / "dicht"
        locked.mkdir()
        os.chmod(locked, 0o000)
        msg = self.store_error(locked / "sub" / "finapp.db")
        self.assertIn("kan niet worden aangemaakt", msg)


class _nothing:
    def __enter__(self):
        return None

    def __exit__(self, *exc):
        return False


if __name__ == "__main__":
    unittest.main()
