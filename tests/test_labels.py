"""Tests voor het beheren van labels, ook afronden en weer openen (#174).
Alle gegevens zijn verzonnen.

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import os
import sys
import tempfile
import unittest
from datetime import date
from unittest import mock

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
        self.assertEqual(str(ctx.exception), "Er bestaat al een project met deze naam")
        self.assertEqual(self.names(), {self.a: "Verbouwing", self.b: "Zakelijk"})

    def test_rename_to_empty_name_is_refused(self):
        for name in ("", "   ", None):
            with self.assertRaises(ValueError) as ctx:
                self.store.label({"action": "rename", "id": self.a, "name": name})
            self.assertEqual(str(ctx.exception), "Geef het project een naam")
        self.assertEqual(self.names()[self.a], "Verbouwing")

    def test_add_existing_name_gives_the_same_message(self):
        with self.assertRaises(ValueError) as ctx:
            self.store.label({"action": "add", "name": "Zakelijk"})
        self.assertEqual(str(ctx.exception), "Er bestaat al een project met deze naam")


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
            self.assertEqual(str(ctx.exception), "Ongeldig project")

    def test_invalid_uids_refused(self):
        for uids in ([["bank:a"]], [1], [{"uid": "bank:a"}], "bank:a"):
            with self.assertRaises(ValueError, msg=repr(uids)):
                self.call("add", uids)
        self.assertEqual(self.labelled(), [])


class ArchiveTest(unittest.TestCase):
    """#174: een label afronden en weer openen. Toekennen en afhalen kan pas
    weer na openen; de koppelingen en het totaal blijven staan."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.store = app.Store(os.path.join(self.dir.name, "finapp.db"))
        self.lid = self.store.label({"action": "add", "name": "Verbouwing"})["id"]
        self.other = self.store.label({"action": "add", "name": "Zakelijk"})["id"]
        with self.store.conn() as c:
            c.executemany("INSERT INTO transactions (uid, source, date, amount, counterparty, description, merchant_key) "
                          "VALUES (?,?,?,?,'Bouwmarkt Voorbeeld','','BOUWMARKT VOORBEELD')",
                          [("bank:a", "bank", "2026-03-01", -1000), ("bank:b", "bank", "2026-03-02", -2500)])
        self.store.tx_labels({"label_id": self.lid, "uids": ["bank:a"], "action": "add"})

    def on(self, day):
        """date.today() in app.py op een vaste dag."""
        fake = mock.patch.object(app, "date", wraps=date)
        m = fake.start()
        self.addCleanup(fake.stop)
        m.today.return_value = date.fromisoformat(day)

    def archived(self):
        with self.store.conn() as c:
            return {r["id"]: r["archived_at"] for r in c.execute("SELECT id, archived_at FROM labels")}

    def links(self):
        with self.store.conn() as c:
            return sorted((r["uid"], r["label_id"]) for r in c.execute("SELECT uid, label_id FROM tx_labels"))

    def act(self, action, lid=None):
        return self.store.label({"action": action, "id": self.lid if lid is None else lid})

    def test_new_label_is_open(self):
        self.assertEqual(self.archived(), {self.lid: None, self.other: None})
        self.assertIsNone([l for l in self.store.data()["labels"] if l["id"] == self.lid][0]["archived_at"])

    def test_archive_twice_keeps_the_first_date(self):
        self.on("2027-05-03")
        self.assertEqual(self.act("archive"), {"ok": True})
        self.on("2027-06-10")
        self.act("archive")
        self.assertEqual(self.archived(), {self.lid: "2027-05-03", self.other: None})
        data = {l["id"]: l for l in self.store.data()["labels"]}
        self.assertEqual(data[self.lid]["archived_at"], "2027-05-03")
        self.assertEqual(self.links(), [("bank:a", self.lid)])

    def test_reopen_twice(self):
        self.act("archive")
        self.act("reopen")
        self.act("reopen")
        self.assertEqual(self.archived(), {self.lid: None, self.other: None})
        self.assertEqual(self.links(), [("bank:a", self.lid)])

    def test_unknown_id(self):
        for action in ("archive", "reopen"):
            with self.assertRaises(app.InvoerFout, msg=action) as ctx:
                self.act(action, 999)
            self.assertEqual(str(ctx.exception), "Dit project bestaat niet meer; laad de pagina opnieuw")

    def test_deleted_between_two_actions(self):
        self.act("archive")
        self.act("delete")
        with self.assertRaises(app.InvoerFout):
            self.act("reopen")
        self.assertEqual(self.archived(), {self.other: None})
        self.assertEqual(self.links(), [])

    def test_rename_and_delete_still_work_when_archived(self):
        self.on("2027-05-03")
        self.act("archive")
        self.store.label({"action": "rename", "id": self.lid, "name": "Keuken"})
        with self.store.conn() as c:
            self.assertEqual(tuple(c.execute("SELECT name, archived_at FROM labels WHERE id=?", (self.lid,)).fetchone()),
                             ("Keuken", "2027-05-03"))
        self.assertEqual(self.links(), [("bank:a", self.lid)])
        self.act("delete")
        self.assertEqual(self.archived(), {self.other: None})
        self.assertEqual(self.links(), [])

    def test_assign_and_remove_refused_when_archived(self):
        # meer dan 500 uids, met bestaande transacties in de eerste en in een
        # latere groep van 500: niets mag veranderen, ook niet gedeeltelijk
        with self.store.conn() as c:
            c.execute("INSERT INTO transactions (uid, source, date, amount, counterparty, description, merchant_key) "
                      "VALUES ('bank:c', 'bank', '2026-03-03', -700, 'Bouwmarkt Voorbeeld', '', 'BOUWMARKT VOORBEELD')")
        self.store.tx_labels({"label_id": self.lid, "uids": ["bank:c"], "action": "add"})
        self.act("archive")
        fake = ["bank:x%04d" % i for i in range(1234)]
        many = ["bank:a", "bank:b"] + fake[:700] + ["bank:c"] + fake[700:]
        for action in ("add", "remove"):
            for uids in (["bank:b"], ["bank:a"], many):
                with self.assertRaises(app.InvoerFout, msg=(action, len(uids))) as ctx:
                    self.store.tx_labels({"label_id": self.lid, "uids": uids, "action": action})
                self.assertEqual(str(ctx.exception), "Dit project is afgerond. Open het eerst weer op Projecten.")
                self.assertEqual(self.links(), [("bank:a", self.lid), ("bank:c", self.lid)])
        # een ander, open label blijft gewoon werken
        self.assertEqual(self.store.tx_labels({"label_id": self.other, "uids": ["bank:b"], "action": "add"})["count"], 1)

    def test_after_reopen_assign_works_again(self):
        self.act("archive")
        self.act("reopen")
        self.assertEqual(self.store.tx_labels({"label_id": self.lid, "uids": ["bank:b"], "action": "add"})["count"], 1)
        self.assertEqual(self.store.tx_labels({"label_id": self.lid, "uids": ["bank:a"], "action": "remove"})["count"], 1)
        self.assertEqual(self.links(), [("bank:b", self.lid)])

    def test_remove_from_deleted_label_still_allowed(self):
        self.act("delete")
        self.assertEqual(self.store.tx_labels({"label_id": self.lid, "uids": ["bank:a"], "action": "remove"})["count"], 0)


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
