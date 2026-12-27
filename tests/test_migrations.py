"""Tests voor de schemaversie, de omzettingen en de back-up vooraf. Alle gegevens zijn verzonnen.

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import contextlib
import glob
import io
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))

import app  # noqa: E402

# transacties zoals de tabel was voordat de kolom 'country' bestond
OLD_TRANSACTIONS = """
CREATE TABLE transactions (
    uid TEXT PRIMARY KEY, source TEXT, account TEXT, date TEXT, amount INTEGER,
    counterparty TEXT, counterparty_iban TEXT, description TEXT, tx_type TEXT,
    creditor_id TEXT, mandate_id TEXT, cardholder TEXT, foreign_amt TEXT,
    merchant_key TEXT, import_id INTEGER
);
"""
# kaartbetaling met de plaats in het naamveld; de echte naam staat vooraan in de omschrijving
CARD_ROW = ("u1", "bank", "NL00DEMO0000000001", "2026-03-05", -1250, "VOORBEELDSTAD", "",
            "Winkel Voorbeeld 12  VOORBEELDSTAD  BEA Nr 1AB234 05.03.26 12.00", "", "", "", "", "",
            "VOORBEELDSTAD", 1)
PLAIN_ROW = ("u2", "bank", "NL00DEMO0000000001", "2026-03-06", -990, "Verzekeraar Voorbeeld", "",
             "Premie maart", "", "", "", "", "", "INC|VERZEKERAAR VOORBEELD", 1)

# SCHEMA zoals op versie 3: zonder de kolom labels.archived_at (#174), en
# daarvan afgeleid versie 2: ook zonder transactions.reversal (#153)
ARCHIVED_COLUMN = ", archived_at TEXT);"
assert app.SCHEMA.count(ARCHIVED_COLUMN) == 1
SCHEMA_V3 = app.SCHEMA.replace(ARCHIVED_COLUMN, ");")
REVERSAL_COLUMN = ",\n    reversal INTEGER NOT NULL DEFAULT 0"
assert SCHEMA_V3.count(REVERSAL_COLUMN) == 1
SCHEMA_V2 = SCHEMA_V3.replace(REVERSAL_COLUMN, "")


def structure(path):
    """Tabellen en indexen met per tabel de kolommen (naam, type), los van de schrijfwijze van de SQL."""
    c = sqlite3.connect(path)
    try:
        names = sorted((r[0], r[1]) for r in c.execute(
            "SELECT type, name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"))
        cols = {n: sorted((r[1], r[2]) for r in c.execute("PRAGMA table_info(%s)" % n))
                for t, n in names if t == "table"}
        return names, cols
    finally:
        c.close()


def version(path):
    c = sqlite3.connect(path)
    try:
        return c.execute("PRAGMA user_version").fetchone()[0]
    finally:
        c.close()


def rows(path, sql="SELECT uid, counterparty, merchant_key FROM transactions ORDER BY uid"):
    c = sqlite3.connect(path)
    try:
        return c.execute(sql).fetchall()
    finally:
        c.close()


class MigrationTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.db = os.path.join(self.dir.name, "finapp.db")

    def backups(self):
        return sorted(glob.glob(os.path.join(self.dir.name, "finapp.backup-*.db")))

    def old_db(self, with_country=False):
        """Een database van voor de schemaversie (versie 0) met twee transacties."""
        c = sqlite3.connect(self.db)
        c.executescript(OLD_TRANSACTIONS)
        if with_country:
            c.execute("ALTER TABLE transactions ADD COLUMN country TEXT DEFAULT ''")
        marks = ",".join("?" * 15)
        cols = "uid, source, account, date, amount, counterparty, counterparty_iban, description, tx_type, " \
               "creditor_id, mandate_id, cardholder, foreign_amt, merchant_key, import_id"
        for row in (CARD_ROW, PLAIN_ROW):
            c.execute("INSERT INTO transactions (%s) VALUES (%s)" % (cols, marks), row)
        c.commit()
        c.close()

    # ------------------------------------------------------------ nieuwe database
    def test_new_database_gets_latest_version_without_backup(self):
        store = app.Store(self.db)
        self.assertEqual(version(self.db), len(app.MIGRATIONS))
        self.assertEqual(self.backups(), [])
        self.assertIsNone(store.migrated_from)
        self.assertIsNone(store.backup_path)

    def test_new_database_has_country_column(self):
        app.Store(self.db)
        self.assertIn(("country", "TEXT"), structure(self.db)[1]["transactions"])

    # ------------------------------------------------------------ bestaande database
    def test_old_database_is_migrated_with_backup(self):
        self.old_db()
        store = app.Store(self.db)
        self.assertEqual(version(self.db), len(app.MIGRATIONS))
        self.assertEqual(store.migrated_from, 0)
        self.assertEqual(self.backups(), [str(store.backup_path)])
        self.assertIn(("country", "TEXT"), structure(self.db)[1]["transactions"])
        # de plaatsnaam is vervangen door de winkelnaam, de andere transactie is ongemoeid
        self.assertEqual(rows(self.db), [("u1", "Winkel Voorbeeld 12", "WINKEL VOORBEELD"),
                                         ("u2", "Verzekeraar Voorbeeld", "INC|VERZEKERAAR VOORBEELD")])

    def test_backup_holds_old_content_and_version(self):
        self.old_db()
        store = app.Store(self.db)
        backup = str(store.backup_path)
        self.assertRegex(os.path.basename(backup), r"^finapp\.backup-v0-\d{8}-\d{6}\.db$")
        self.assertEqual(version(backup), 0)
        self.assertNotIn(("country", "TEXT"), structure(backup)[1]["transactions"])
        self.assertEqual(rows(backup)[0], ("u1", "VOORBEELDSTAD", "VOORBEELDSTAD"))

    def test_backup_has_same_permissions_as_database(self):
        self.old_db()
        os.chmod(self.db, 0o600)
        store = app.Store(self.db)
        self.assertEqual(os.stat(str(store.backup_path)).st_mode & 0o777, 0o600)

    def test_old_database_that_already_has_country(self):
        self.old_db(with_country=True)
        app.Store(self.db)
        self.assertEqual(version(self.db), len(app.MIGRATIONS))
        self.assertEqual(len(self.backups()), 1)

    def test_second_start_does_nothing(self):
        self.old_db()
        app.Store(self.db)
        before = (self.backups(), rows(self.db), version(self.db))
        store = app.Store(self.db)
        self.assertEqual((self.backups(), rows(self.db), version(self.db)), before)
        self.assertIsNone(store.migrated_from)

    def test_current_database_without_own_rules_gets_the_table(self):
        # een database van de huidige versie van voor #50: zonder de tabel own_rules
        app.Store(self.db)
        c = sqlite3.connect(self.db)
        c.execute("DROP TABLE own_rules")
        c.execute("INSERT INTO tx_overrides VALUES ('u1', 'Winkelen')")
        c.commit()
        c.close()
        before = version(self.db)
        store = app.Store(self.db)
        self.assertIn("own_rules", structure(self.db)[1])
        self.assertEqual(version(self.db), before)
        self.assertEqual(self.backups(), [])
        self.assertIsNone(store.migrated_from)
        self.assertEqual(rows(self.db, "SELECT * FROM tx_overrides"), [("u1", "Winkelen")])
        store.rules_action({"action": "add", "rule": {"pattern": "voorbeeld", "category": "Winkelen"}})
        app.Store(self.db)
        self.assertEqual(rows(self.db, "SELECT pattern FROM own_rules"), [("voorbeeld",)])

    def test_error_log_in_every_database(self):
        """De tabel error_log (#65) komt via SCHEMA, zonder omzetting, back-up of nieuwe versie."""
        app.Store(self.db)                                  # nieuw
        self.assertIn("error_log", structure(self.db)[1])
        c = sqlite3.connect(self.db)
        c.execute("DROP TABLE error_log")                   # huidig, van voor #65
        c.commit()
        c.close()
        latest = version(self.db)
        with contextlib.redirect_stderr(io.StringIO()):
            app.Store(self.db).errors.record("GET", "/api/data", RuntimeError("x"), "ABC234")
        self.assertEqual((version(self.db), self.backups()), (latest, []))
        app.Store(self.db)                                  # bestaande fouten blijven staan
        self.assertEqual(rows(self.db, "SELECT code FROM error_log"), [("ABC234",)])
        os.remove(self.db)
        self.old_db()                                       # omgezet
        app.Store(self.db)
        self.assertIn("error_log", structure(self.db)[1])

    def test_new_and_migrated_database_have_the_same_structure(self):
        self.old_db()
        app.Store(self.db)
        fresh = os.path.join(self.dir.name, "nieuw.db")
        app.Store(fresh)
        self.assertEqual(structure(self.db), structure(fresh))

    def test_one_backup_for_several_migrations(self):
        self.old_db()

        def second(c):
            c.execute("UPDATE transactions SET description='omgezet' WHERE uid='u2'")

        with mock.patch.object(app, "MIGRATIONS", app.MIGRATIONS + [second]):
            store = app.Store(self.db)
        self.assertEqual(version(self.db), len(app.MIGRATIONS) + 1)
        self.assertEqual(len(self.backups()), 1)
        self.assertEqual(store.migrated_from, 0)
        self.assertEqual(rows(self.db, "SELECT description FROM transactions WHERE uid='u2'"), [("omgezet",)])

    # ------------------------------------------------------------ fouten
    def test_failing_migration_changes_nothing(self):
        self.old_db()
        app.Store(self.db)                      # naar de huidige versie
        current = version(self.db)
        before = rows(self.db)

        def broken(c):
            c.execute("UPDATE transactions SET counterparty='kapot'")
            c.execute("ALTER TABLE transactions ADD COLUMN tijdelijk TEXT")
            raise RuntimeError("halverwege mis")

        with mock.patch.object(app, "MIGRATIONS", app.MIGRATIONS + [broken]):
            with self.assertRaises(app.DatabaseFout) as ctx:
                app.Store(self.db)
        self.assertIn("halverwege mis", str(ctx.exception))
        self.assertEqual(version(self.db), current)
        self.assertEqual(rows(self.db), before)
        self.assertNotIn(("tijdelijk", "TEXT"), structure(self.db)[1]["transactions"])
        # de back-up van voor de mislukte omzetting staat er en wordt genoemd
        backup = [b for b in self.backups() if "-v%d-" % current in b]
        self.assertEqual(len(backup), 1)
        self.assertIn(backup[0], str(ctx.exception))

    def test_earlier_migrations_stay_when_a_later_one_fails(self):
        self.old_db()

        def broken(c):
            raise RuntimeError("mis")

        with mock.patch.object(app, "MIGRATIONS", app.MIGRATIONS + [broken]):
            with self.assertRaises(app.DatabaseFout):
                app.Store(self.db)
        self.assertEqual(version(self.db), len(app.MIGRATIONS))
        self.assertEqual(rows(self.db)[0], ("u1", "Winkel Voorbeeld 12", "WINKEL VOORBEELD"))

    def test_newer_database_is_refused_and_untouched(self):
        app.Store(self.db)
        c = sqlite3.connect(self.db)
        c.execute("PRAGMA user_version = %d" % (len(app.MIGRATIONS) + 1))
        c.execute("CREATE TABLE van_later (x TEXT)")
        c.commit()
        c.close()
        before = (structure(self.db), os.path.getsize(self.db))
        with self.assertRaises(app.DatabaseFout) as ctx:
            app.Store(self.db)
        self.assertIn("werk de code bij", str(ctx.exception))
        self.assertEqual((structure(self.db), os.path.getsize(self.db)), before)
        self.assertEqual(version(self.db), len(app.MIGRATIONS) + 1)
        self.assertEqual(self.backups(), [])

    def test_no_migration_when_backup_fails(self):
        self.old_db()
        before = (structure(self.db), rows(self.db))
        real = sqlite3.connect

        def connect(path, *a, **kw):
            if ".backup-" in str(path):
                raise sqlite3.OperationalError("unable to open database file")
            return real(path, *a, **kw)

        with mock.patch.object(app.sqlite3, "connect", side_effect=connect):
            with self.assertRaises(app.DatabaseFout) as ctx:
                app.Store(self.db)
        self.assertIn("geen back-up", str(ctx.exception))
        self.assertEqual(version(self.db), 0)
        self.assertEqual((structure(self.db), rows(self.db)), before)
        self.assertEqual(self.backups(), [])


# ---------------------------------------------------------------- omzetting 2 (#95)

class CategoryMigrationTest(unittest.TestCase):
    """Omzetting 2: vaste categorieën in hoofdgroepen. Alle namen en keuzes zijn verzonnen."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.db = os.path.join(self.dir.name, "finapp.db")

    def v1_db(self, own=(), tx=(), merchant=()):
        """Een database van versie 1 zoals de app hem achterliet: de 38 oude
        standaardrijen (plus een oude 'Kinderen & school'), eigen categorieën
        en keuzes."""
        c = sqlite3.connect(self.db)
        c.executescript(SCHEMA_V2)
        for i, name in enumerate(app._V1_DEFAULTS):
            kind = "income" if name in ("Salaris", "Schenkingen & giften", "Terugbetalingen (Tikkie e.d.)",
                                        "Overige inkomsten") else \
                "transfer" if name in ("Interne overboeking", "Creditcard aflossing", "Vermogen & beleggen",
                                       "Aflossing hypotheek") else "expense"
            c.execute("INSERT INTO categories VALUES (?,?,?,?)", (name, kind, "#999999", i))
        for i, (name, kind) in enumerate(own):
            c.execute("INSERT INTO categories VALUES (?,?,?,?)", (name, kind, "#6c8ebf", 100 + i))
        c.executemany("INSERT INTO tx_overrides VALUES (?,?)", tx)
        c.executemany("INSERT INTO merchant_rules VALUES (?,?)", merchant)
        c.execute("PRAGMA user_version = 1")
        c.commit()
        c.close()

    def table(self, name):
        cols = "name, kind" if name == "categories" else "*"
        return dict(rows(self.db, "SELECT %s FROM %s" % (cols, name)))

    def test_choices_get_the_new_names(self):
        self.v1_db(tx=[("u1", "Wonen"), ("u2", "Boodschappen"), ("u3", "Creditcard ICS (ongespecificeerd)"),
                       ("u4", "Creditcard Amex (ongespecificeerd)"), ("u5", "Kinderen & school"),
                       ("u6", "Reizen & vakantie")],
                   merchant=[("K1", "Horeca & uit eten"), ("K2", "Vermogen & beleggen"), ("K3", "Salaris")])
        store = app.Store(self.db)
        self.assertEqual(version(self.db), len(app.MIGRATIONS))
        self.assertEqual(store.migrated_from, 1)
        self.assertEqual(len(glob.glob(os.path.join(self.dir.name, "finapp.backup-*.db"))), 1)
        self.assertEqual(self.table("tx_overrides"), {
            "u1": "Huur & hypotheek", "u2": "Boodschappen", "u3": "Creditcard (ongespecificeerd)",
            "u4": "Creditcard (ongespecificeerd)", "u5": "Cadeaus & attenties", "u6": "Uitgaven op vakantie"})
        self.assertEqual(self.table("merchant_rules"), {
            "K1": "Uit eten & drinken", "K2": "Sparen & beleggen", "K3": "Salaris"})
        self.assertEqual(rows(self.db, "SELECT COUNT(*) FROM categories"), [(0,)])
        self.assertEqual(store.settings()["renamed_categories"], [])

    def test_own_categories_and_collisions(self):
        self.v1_db(own=[("Oppas", "expense"), ("Creditcard ICS", "expense"), ("Parkeren", "expense"),
                        ("Rente & dividend", "transfer"), ("Water", "transfer"), ("Water (eigen)", "expense")],
                   tx=[("u1", "Oppas"), ("u2", "Creditcard ICS"), ("u3", "Parkeren"), ("u4", "Rente & dividend"),
                       ("u5", "Water"), ("u6", "Water (eigen)")],
                   merchant=[("K1", "Rente & dividend"), ("K2", "Water")])
        store = app.Store(self.db)
        self.assertEqual(self.table("categories"), {
            "Oppas": "expense", "Creditcard ICS": "expense", "Rente & dividend (eigen)": "transfer",
            "Water (eigen 2)": "transfer", "Water (eigen)": "expense"})
        self.assertEqual(self.table("tx_overrides"), {
            "u1": "Oppas", "u2": "Creditcard ICS", "u3": "Parkeren", "u4": "Rente & dividend (eigen)",
            "u5": "Water (eigen 2)", "u6": "Water (eigen)"})
        self.assertEqual(self.table("merchant_rules"), {"K1": "Rente & dividend (eigen)", "K2": "Water (eigen 2)"})
        self.assertEqual(store.settings()["renamed_categories"],
                         [["Rente & dividend", "Rente & dividend (eigen)"], ["Water", "Water (eigen 2)"]])
        kinds = {c["name"]: c["kind"] for c in store.catalog()}
        self.assertEqual(kinds["Rente & dividend (eigen)"], "transfer")
        self.assertEqual(kinds["Rente & dividend"], "income")
        self.assertEqual(kinds["Parkeren"], "expense")

    def test_free_name_taken_only_by_a_reference(self):
        self.v1_db(own=[("Water", "transfer")], tx=[("u1", "Water"), ("u2", "Water (eigen)")])
        app.Store(self.db)
        self.assertEqual(self.table("categories"), {"Water (eigen 2)": "transfer"})
        self.assertEqual(self.table("tx_overrides"), {"u1": "Water (eigen 2)", "u2": "Water (eigen)"})

    def test_choice_without_category_stays(self):
        add = [("t1", "-500", "Reizen"), ("t2", "-500", "Bestaat niet")]
        self.v1_db(tx=[("t1", "Reizen"), ("t2", "Bestaat niet")])
        c = sqlite3.connect(self.db)
        for uid, amount, _ in add:
            c.execute("INSERT INTO transactions (uid, source, date, amount, counterparty, description, tx_type, "
                      "merchant_key) VALUES (?,'bank','2026-03-01',?,'Zaak Voorbeeld','omschrijving','overboeking',"
                      "'ZAAK VOORBEELD')", (uid, int(amount)))
        c.commit()
        c.close()
        store = app.Store(self.db)
        self.assertEqual(self.table("tx_overrides"), {"t1": "Reizen", "t2": "Bestaat niet"})
        txs = {t["uid"]: t for t in store.data()["transactions"]}
        self.assertEqual((txs["t1"]["category"], txs["t1"]["reason"]), ("Reizen", "handmatig"))
        self.assertEqual((txs["t2"]["category"], txs["t2"]["reason"]), ("Overig", "onbekende categorie"))

    def test_second_start_changes_nothing(self):
        self.v1_db(own=[("Water", "transfer")], tx=[("u1", "Water")])
        app.Store(self.db)
        before = (self.table("categories"), self.table("tx_overrides"))
        store = app.Store(self.db)
        self.assertIsNone(store.migrated_from)
        self.assertEqual((self.table("categories"), self.table("tx_overrides")), before)
        self.assertEqual(len(glob.glob(os.path.join(self.dir.name, "finapp.backup-*.db"))), 1)

    def test_from_version_0_in_one_go(self):
        c = sqlite3.connect(self.db)
        c.executescript(OLD_TRANSACTIONS)
        c.execute("CREATE TABLE categories (name TEXT PRIMARY KEY, kind TEXT, color TEXT, sort INTEGER)")
        c.execute("INSERT INTO categories VALUES ('Wonen','expense','#999999',0)")
        c.execute("CREATE TABLE tx_overrides (uid TEXT PRIMARY KEY, category TEXT)")
        c.execute("INSERT INTO tx_overrides VALUES ('u1','Wonen')")
        c.commit()
        c.close()
        store = app.Store(self.db)
        self.assertEqual(store.migrated_from, 0)
        self.assertEqual(version(self.db), len(app.MIGRATIONS))
        self.assertEqual(len(glob.glob(os.path.join(self.dir.name, "finapp.backup-*.db"))), 1)
        self.assertEqual(self.table("tx_overrides"), {"u1": "Huur & hypotheek"})
        self.assertEqual(self.table("categories"), {})

    def test_new_database_has_full_catalog(self):
        store = app.Store(self.db)
        self.assertEqual(rows(self.db, "SELECT COUNT(*) FROM categories"), [(0,)])
        self.assertEqual(len(store.catalog()), 54)



# ---------------------------------------------------------------- omzetting 3 (#153)

class ReversalMigrationTest(unittest.TestCase):
    """Omzetting 3: de kolom reversal voor terugboekingen. Alle gegevens zijn verzonnen."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.db = os.path.join(self.dir.name, "finapp.db")

    def backups(self):
        return sorted(glob.glob(os.path.join(self.dir.name, "finapp.backup-*.db")))

    def v2_db(self, with_reversal=False):
        """Een database van versie 2 met twee transacties en een handmatige keuze."""
        c = sqlite3.connect(self.db)
        c.executescript(SCHEMA_V3 if with_reversal else SCHEMA_V2)
        cols = "uid, source, account, date, amount, counterparty, counterparty_iban, description, tx_type, " \
               "creditor_id, mandate_id, cardholder, foreign_amt, merchant_key, import_id"
        for row in (CARD_ROW, PLAIN_ROW):
            c.execute("INSERT INTO transactions (%s) VALUES (%s)" % (cols, ",".join("?" * 15)), row)
        c.execute("INSERT INTO tx_overrides VALUES ('u2', 'Verzekeringen')")
        c.execute("PRAGMA user_version = 2")
        c.commit()
        c.close()

    def test_version_2_gets_the_column_with_backup(self):
        self.v2_db()
        before = rows(self.db, "SELECT * FROM transactions ORDER BY uid")
        store = app.Store(self.db)
        self.assertEqual((version(self.db), store.migrated_from), (len(app.MIGRATIONS), 2))
        self.assertEqual(self.backups(), [str(store.backup_path)])
        self.assertRegex(os.path.basename(str(store.backup_path)), r"^finapp\.backup-v2-")
        self.assertNotIn("reversal", [n for n, _ in structure(str(store.backup_path))[1]["transactions"]])
        # elke bestaande transactie krijgt 0; de andere kolommen blijven gelijk
        self.assertEqual(rows(self.db, "SELECT * FROM transactions ORDER BY uid"),
                         [r + (0,) for r in before])
        self.assertEqual(rows(self.db, "SELECT * FROM tx_overrides"), [("u2", "Verzekeringen")])
        cats = {t["uid"]: t["category"] for t in store.data()["transactions"]}
        self.assertEqual(cats["u2"], "Verzekeringen")

    def test_column_is_not_null_with_default_0(self):
        self.v2_db()
        app.Store(self.db)
        fresh = os.path.join(self.dir.name, "nieuw.db")
        app.Store(fresh)
        for path in (self.db, fresh):
            info = {r[1]: r for r in rows(path, "PRAGMA table_info(transactions)")}
            self.assertEqual(info["reversal"][2:5], ("INTEGER", 1, "0"), path)
        self.assertEqual(structure(self.db), structure(fresh))

    def test_version_2_that_already_has_the_column(self):
        self.v2_db(with_reversal=True)
        app.Store(self.db)
        self.assertEqual(version(self.db), len(app.MIGRATIONS))
        self.assertEqual(rows(self.db, "SELECT uid, reversal FROM transactions ORDER BY uid"),
                         [("u1", 0), ("u2", 0)])

    def test_second_start_does_nothing(self):
        self.v2_db()
        app.Store(self.db)
        before = (self.backups(), rows(self.db, "SELECT * FROM transactions ORDER BY uid"))
        store = app.Store(self.db)
        self.assertIsNone(store.migrated_from)
        self.assertEqual((self.backups(), rows(self.db, "SELECT * FROM transactions ORDER BY uid")), before)


# ---------------------------------------------------------------- omzetting 4 (#174)

class LabelArchiveMigrationTest(unittest.TestCase):
    """Omzetting 4: de kolom archived_at in labels, om een project af te
    ronden. Alle gegevens zijn verzonnen."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.db = os.path.join(self.dir.name, "finapp.db")

    def backups(self):
        return sorted(glob.glob(os.path.join(self.dir.name, "finapp.backup-*.db")))

    def v3_db(self, with_column=False):
        """Een database van versie 3 met twee labels, drie transacties en hun koppelingen."""
        c = sqlite3.connect(self.db)
        c.executescript(SCHEMA_V3)
        if with_column:
            c.execute("ALTER TABLE labels ADD COLUMN archived_at TEXT")
        cols = "uid, source, account, date, amount, counterparty, counterparty_iban, description, tx_type, " \
               "creditor_id, mandate_id, cardholder, foreign_amt, merchant_key, import_id"
        third = ("u3",) + CARD_ROW[1:3] + ("2026-04-01", -4200) + CARD_ROW[5:]
        for row in (CARD_ROW, PLAIN_ROW, third):
            c.execute("INSERT INTO transactions (%s) VALUES (%s)" % (cols, ",".join("?" * 15)), row)
        c.execute("INSERT INTO labels (id, name, color) VALUES (3, 'Verbouwing', '#3a6fb3'), (7, 'Fietsreis', '#b36f3a')")
        c.executemany("INSERT INTO tx_labels VALUES (?,?)", [("u1", 3), ("u3", 3), ("u2", 7), ("u3", 7)])
        if with_column:
            c.execute("UPDATE labels SET archived_at='2026-05-03' WHERE id=7")
        c.execute("PRAGMA user_version = 3")
        c.commit()
        c.close()

    def totals(self, store):
        """Per label de som van de gekoppelde transacties, zoals de app ze krijgt."""
        out = {}
        for t in store.data()["transactions"]:
            for lid in t["labels"]:
                out[lid] = out.get(lid, 0) + t["amount"]
        return out

    def test_required_tables_per_version(self):
        self.assertEqual(len(app.REQUIRED_TABLES), len(app.MIGRATIONS) + 1)

    def test_version_3_gets_the_column_with_backup(self):
        self.v3_db()
        self.assertNotIn("archived_at", [n for n, _ in structure(self.db)[1]["labels"]])
        before_labels = rows(self.db, "SELECT id, name, color FROM labels ORDER BY id")
        before_links = rows(self.db, "SELECT uid, label_id FROM tx_labels ORDER BY uid, label_id")
        store = app.Store(self.db)
        self.assertEqual((version(self.db), store.migrated_from), (len(app.MIGRATIONS), 3))
        self.assertEqual(self.backups(), [str(store.backup_path)])
        self.assertRegex(os.path.basename(str(store.backup_path)), r"^finapp\.backup-v3-")
        self.assertEqual(version(str(store.backup_path)), 3)
        self.assertNotIn("archived_at", [n for n, _ in structure(str(store.backup_path))[1]["labels"]])
        # alle labels open; ids, namen, kleuren en koppelingen gelijk
        self.assertEqual(rows(self.db, "SELECT id, name, color, archived_at FROM labels ORDER BY id"),
                         [r + (None,) for r in before_labels])
        self.assertEqual(rows(self.db, "SELECT uid, label_id FROM tx_labels ORDER BY uid, label_id"), before_links)
        self.assertEqual(self.totals(store), {3: -1250 - 4200, 7: -990 - 4200})
        self.assertEqual([l["archived_at"] for l in store.data()["labels"]], [None, None])
        fresh = os.path.join(self.dir.name, "nieuw.db")
        app.Store(fresh)
        self.assertEqual(structure(self.db), structure(fresh))

    def test_second_start_does_nothing(self):
        self.v3_db()
        app.Store(self.db)
        before = (self.backups(), rows(self.db, "SELECT * FROM labels ORDER BY id"))
        store = app.Store(self.db)
        self.assertIsNone(store.migrated_from)
        self.assertEqual((self.backups(), rows(self.db, "SELECT * FROM labels ORDER BY id")), before)

    def test_version_3_that_already_has_the_column(self):
        self.v3_db(with_column=True)
        app.Store(self.db)
        self.assertEqual(version(self.db), len(app.MIGRATIONS))
        self.assertEqual(rows(self.db, "SELECT id, archived_at FROM labels ORDER BY id"),
                         [(3, None), (7, "2026-05-03")])


if __name__ == "__main__":
    unittest.main()
