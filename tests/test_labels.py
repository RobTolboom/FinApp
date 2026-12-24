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
    """#37: labels alleen op transacties die echt bestaan, en count is het
    aantal rijen dat echt verandert."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.store = app.Store(os.path.join(self.dir.name, "finapp.db"))
        self.lid = self.store.label({"action": "add", "name": "Verbouwing"})["id"]
        self.add_transactions(["bank:a", "bank:b"])

    def add_transactions(self, uids):
        with self.store.conn() as c:
            c.executemany("INSERT INTO transactions (uid, source, date, amount) VALUES (?,?,?,?)",
                          [(u, "bank", "2026-03-01", -1000) for u in uids])

    def call(self, action, uids):
        return self.store.tx_labels({"label_id": self.lid, "uids": uids, "action": action})["count"]

    def labelled(self):
        with self.store.conn() as c:
            return sorted(r["uid"] for r in c.execute("SELECT uid FROM tx_labels WHERE label_id=?", (self.lid,)))

    def test_existing_transactions_get_the_label(self):
        self.assertEqual(self.call("add", ["bank:a", "bank:b"]), 2)
        self.assertEqual(self.labelled(), ["bank:a", "bank:b"])

    def test_computed_row_gets_no_label(self):
        self.assertEqual(self.call("add", ["bank:a", "bank:a#aflossing", "does-not-exist"]), 1)
        self.assertEqual(self.labelled(), ["bank:a"])

    def test_count_leaves_out_already_labelled_and_duplicates(self):
        self.call("add", ["bank:a"])
        self.assertEqual(self.call("add", ["bank:a", "bank:b", "bank:b"]), 1)
        self.assertEqual(self.labelled(), ["bank:a", "bank:b"])

    def test_remove(self):
        self.call("add", ["bank:a", "bank:b"])
        self.assertEqual(self.call("remove", ["bank:a"]), 1)
        self.assertEqual(self.labelled(), ["bank:b"])

    def test_remove_counts_only_removed_rows(self):
        self.call("add", ["bank:a"])
        self.assertEqual(self.call("remove", ["bank:a", "bank:b", "does-not-exist"]), 1)
        self.assertEqual(self.labelled(), [])

    def test_more_than_one_batch(self):
        uids = ["bank:x%04d" % i for i in range(1234)]
        self.add_transactions(uids)
        self.assertEqual(self.call("add", uids + ["bank:x#aflossing"]), 1234)
        self.assertEqual(len(self.labelled()), 1234)
        self.assertEqual(self.call("remove", uids), 1234)
        self.assertEqual(self.labelled(), [])

    def test_empty_selection(self):
        self.assertEqual(self.call("add", []), 0)
        self.assertEqual(self.call("remove", []), 0)

    def test_deleted_label_gets_no_rows(self):
        self.store.label({"action": "delete", "id": self.lid})
        with self.assertRaises(ValueError) as ctx:
            self.call("add", ["bank:a"])
        self.assertIn("bestaat niet meer", str(ctx.exception))
        self.assertEqual(self.labelled(), [])

    def test_delete_import_removes_its_labels(self):
        # #79: twee imports; alleen de labels van de verwijderde verdwijnen,
        # en een nieuwe import met dezelfde uid's krijgt ze niet terug
        with self.store.conn() as c:
            a = c.execute("INSERT INTO imports (filename, source) VALUES ('a.xml', 'bank')").lastrowid
            b = c.execute("INSERT INTO imports (filename, source) VALUES ('b.xml', 'bank')").lastrowid
            c.execute("UPDATE transactions SET import_id=? WHERE uid='bank:a'", (a,))
            c.execute("UPDATE transactions SET import_id=? WHERE uid='bank:b'", (b,))
        self.call("add", ["bank:a", "bank:b"])
        self.assertEqual(self.store.delete_import(a), {"deleted": 1})
        self.assertEqual(self.labelled(), ["bank:b"])
        self.add_transactions(["bank:a"])
        self.assertEqual(self.labelled(), ["bank:b"])

    def test_unknown_action_refused(self):
        for action in ("Remove", "delete", None, ""):
            with self.assertRaises(ValueError, msg=repr(action)) as ctx:
                self.call(action, ["bank:a"])
            self.assertEqual(str(ctx.exception), "Onbekende actie")
        self.assertEqual(self.labelled(), [])

    def test_invalid_label_id_refused(self):
        for lid in (None, [1], "abc", {}):
            with self.assertRaises(ValueError, msg=repr(lid)) as ctx:
                self.store.tx_labels({"label_id": lid, "uids": ["bank:a"], "action": "add"})
            self.assertEqual(str(ctx.exception), "Ongeldig label")

    def test_invalid_uids_refused(self):
        for uids in ([["bank:a"]], [1], [{"uid": "bank:a"}], "bank:a"):
            with self.assertRaises(ValueError, msg=repr(uids)):
                self.call("add", uids)
        self.assertEqual(self.labelled(), [])


class SplitMortgageLabelTest(unittest.TestCase):
    """#81: wat de projecttotalen in app.js (labelAmount) van een gelabelde,
    gesplitste hypotheektermijn verwachten. Het origineel houdt zijn labels
    en krijgt orig_amount (de hele termijn) en split_repayment (de
    aflossing); de berekende aflossingsregel heeft geen labels en geen
    split_repayment, zodat de termijn in een project nooit dubbel telt."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.store = app.Store(os.path.join(self.dir.name, "finapp.db"))
        self.lid = self.store.label({"action": "add", "name": "Verbouwing"})["id"]
        with self.store.conn() as c:
            c.execute("INSERT INTO mortgage_parts (name, principal, rate, term_months, start, kind) "
                      "VALUES ('Deel 1', 20000000, 3.0, 360, '2026-01-01', 'annuitair')")
            c.execute("INSERT INTO transactions (uid, source, account, date, amount, counterparty, description, "
                      "tx_type, merchant_key) VALUES (?,?,?,?,?,?,?,?,?)",
                      ("h1", "bank", "NL00DEMO0000000001", "2026-02-01", -84321, "Hypotheekbank Voorbeeld",
                       "HYPOTHEEK TERMIJN", "overboeking", "HYPOTHEEKBANK VOORBEELD"))
        self.store.tx_labels({"label_id": self.lid, "uids": ["h1"], "action": "add"})

    def test_labelled_split_term(self):
        txs = {t["uid"]: t for t in self.store.data()["transactions"]}
        t, rep = txs["h1"], txs["h1#aflossing"]
        self.assertEqual(t["labels"], [self.lid])
        self.assertEqual(t["kind"], "expense")
        self.assertGreater(t["split_repayment"], 0)
        self.assertEqual(t["orig_amount"], -84321)
        self.assertEqual(t["orig_amount"], t["amount"] - t["split_repayment"])
        self.assertEqual(t["orig_amount"], t["amount"] + rep["amount"])
        self.assertTrue(rep["synthetic"])
        self.assertEqual(rep["kind"], "transfer")
        self.assertEqual(rep["labels"], [])
        self.assertIsNone(rep["split_repayment"])


if __name__ == "__main__":
    unittest.main()
