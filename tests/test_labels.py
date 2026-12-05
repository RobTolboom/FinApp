"""Tests voor het beheren van labels. Alle gegevens zijn verzonnen.

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))

import app  # noqa: E402


class LabelTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.store = app.Store(os.path.join(self.dir.name, "finapp.db"))
        self.a = self.store.label({"action": "add", "name": "Verbouwing"})["id"]
        self.b = self.store.label({"action": "add", "name": "Zakelijk"})["id"]

    def names(self):
        with self.store.conn() as c:
            return {r["id"]: r["name"] for r in c.execute("SELECT id, name FROM labels")}

    def test_rename(self):
        self.store.label({"action": "rename", "id": self.a, "name": "  Keuken  "})
        self.assertEqual(self.names(), {self.a: "Keuken", self.b: "Zakelijk"})

    def test_rename_to_own_name_is_allowed(self):
        self.store.label({"action": "rename", "id": self.a, "name": "Verbouwing"})
        self.assertEqual(self.names()[self.a], "Verbouwing")

    def test_rename_to_existing_name_gives_clear_message(self):
        with self.assertRaises(ValueError) as ctx:
            self.store.label({"action": "rename", "id": self.a, "name": "Zakelijk"})
        self.assertEqual(str(ctx.exception), "Er bestaat al een label met deze naam")
        self.assertEqual(self.names(), {self.a: "Verbouwing", self.b: "Zakelijk"})

    def test_rename_to_empty_name_is_refused(self):
        for name in ("", "   ", None):
            with self.assertRaises(ValueError) as ctx:
                self.store.label({"action": "rename", "id": self.a, "name": name})
            self.assertEqual(str(ctx.exception), "Geef het label een naam")
        self.assertEqual(self.names()[self.a], "Verbouwing")

    def test_add_existing_name_gives_the_same_message(self):
        with self.assertRaises(ValueError) as ctx:
            self.store.label({"action": "add", "name": "Zakelijk"})
        self.assertEqual(str(ctx.exception), "Er bestaat al een label met deze naam")


class TxLabelTest(unittest.TestCase):
    """#37: labels alleen op transacties die echt bestaan."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.store = app.Store(os.path.join(self.dir.name, "finapp.db"))
        self.lid = self.store.label({"action": "add", "name": "Verbouwing"})["id"]
        with self.store.conn() as c:
            c.executemany("INSERT INTO transactions (uid, source, date, amount) VALUES (?,?,?,?)",
                          [("bank:a", "bank", "2026-03-01", -1000), ("bank:b", "bank", "2026-03-02", -2000)])

    def labelled(self):
        with self.store.conn() as c:
            return sorted(r["uid"] for r in c.execute("SELECT uid FROM tx_labels WHERE label_id=?", (self.lid,)))

    def test_bestaande_transacties_krijgen_het_label(self):
        r = self.store.tx_labels({"label_id": self.lid, "uids": ["bank:a", "bank:b"], "action": "add"})
        self.assertEqual(r["count"], 2)
        self.assertEqual(self.labelled(), ["bank:a", "bank:b"])

    def test_berekende_regel_krijgt_geen_label(self):
        r = self.store.tx_labels({"label_id": self.lid, "action": "add",
                                  "uids": ["bank:a", "bank:a#aflossing", "bestaat-niet"]})
        self.assertEqual(r["count"], 1)
        self.assertEqual(self.labelled(), ["bank:a"])

    def test_verwijderen(self):
        self.store.tx_labels({"label_id": self.lid, "uids": ["bank:a", "bank:b"], "action": "add"})
        self.store.tx_labels({"label_id": self.lid, "uids": ["bank:a"], "action": "remove"})
        self.assertEqual(self.labelled(), ["bank:b"])


if __name__ == "__main__":
    unittest.main()
