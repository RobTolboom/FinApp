"""Tests voor de back-up (#17), deel 1: downloaden. copy_db met deadline en
uitkomst, de tijdelijke bestanden en het opruimen bij het starten, en
GET /api/backup met de controles van toegang en X-FinApp.

Het ontwerp staat in docs/plans/2026-12-24-backup-downloaden-en-terugzetten.md.
Elk wachten heeft een bovengrens, zodat een vastloper de tests niet laat
hangen. Alle gegevens zijn verzonnen.

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import base64
import errno
import http.client
import json
import os
import socket
import sqlite3
import struct
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app"))

import app  # noqa: E402

WAIT = 10          # seconden; bovengrens voor elk wachten
ACCOUNT = "NL00DEMO0000000001"
FIXED_NOW = datetime(2026, 12, 24, 14, 5, 33)


def setUpModule():
    # welke SQLite deze tests heeft gedraaid, staat zo in de uitvoer
    print("\ntest_backup: SQLite %s, Python %s" % (sqlite3.sqlite_version, sys.version.split()[0]),
          file=sys.stderr)


def add_tx(db, uid, d, amount, counterparty="Supermarkt Voorbeeld", description="boodschappen"):
    c = sqlite3.connect(db)
    c.execute("INSERT INTO transactions (uid, source, account, date, amount, counterparty, counterparty_iban, "
              "description, tx_type, creditor_id, mandate_id, cardholder, foreign_amt, merchant_key, import_id) "
              "VALUES (?,?,?,?,?,?,'',?,'overboeking','','','','',?,1)",
              (uid, "bank", ACCOUNT, d, amount, counterparty, description, counterparty.upper()))
    c.commit()
    c.close()


def dump(db):
    """Alle tabellen met hun rijen en de user_version: de logische inhoud."""
    c = sqlite3.connect("file:%s?mode=ro" % db, uri=True)
    try:
        names = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        return {"user_version": c.execute("PRAGMA user_version").fetchone()[0],
                "tables": {n: sorted(map(tuple, c.execute('SELECT * FROM "%s"' % n))) for n in names}}
    finally:
        c.close()


def start_server(store, auth=None, lan=False):
    """Een server op een vrije poort, zoals in test_laadtijd.py."""
    srv = app.Server(("127.0.0.1", 0), app.make_handler(store, 0))
    port = srv.server_address[1]
    srv.RequestHandlerClass = app.make_handler(store, port, lan=lan, auth=auth)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, port


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.db = os.path.join(self.dir.name, "finapp.db")
        self.store = app.Store(self.db)
        self.store.now = lambda: FIXED_NOW
        add_tx(self.db, "t1", "2026-01-10", -2500)
        add_tx(self.db, "t2", "2026-02-10", -3100)
        c = sqlite3.connect(self.db)
        c.execute("INSERT INTO settings VALUES ('own_ibans', ?)", (json.dumps([ACCOUNT]),))
        c.commit()
        c.close()

    def server(self, **kw):
        srv, port = start_server(self.store, **kw)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return srv, port

    def get(self, port, path="/api/backup", headers=None, host=None):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=WAIT)
        try:
            conn.putrequest("GET", path, skip_host=True)
            conn.putheader("Host", host or "127.0.0.1:%d" % port)
            for k, v in (headers if headers is not None else [("X-FinApp", "1")]):
                conn.putheader(k, v)
            conn.endheaders()
            r = conn.getresponse()
            return r.status, dict(r.getheaders()), r.read()
        finally:
            conn.close()

    def leftovers(self):
        return sorted(n for n in os.listdir(self.dir.name) if ".tmp-" in n)

    def wait_no_leftovers(self):
        end = time.monotonic() + WAIT
        while self.leftovers() and time.monotonic() < end:
            time.sleep(0.02)
        self.assertEqual(self.leftovers(), [])

    def saved(self, body):
        path = os.path.join(self.dir.name, "download.db")
        with open(path, "wb") as f:
            f.write(body)
        return path


# ------------------------------------------------------------------ copy_db

class CopyDb(Base):
    def target(self, name="kopie.db"):
        """Een leeg doelbestand: copy_db maakt zelf nooit een bestand aan."""
        path = os.path.join(self.dir.name, name)
        if not os.path.exists(path):
            open(path, "w").close()
        return path

    def test_maakt_geen_bestanden_aan(self):
        missing = os.path.join(self.dir.name, "weg.db")
        for src, dst in ((missing, self.target()), (self.db, os.path.join(self.dir.name, "nieuw.db"))):
            with self.subTest(src=src, dst=dst):
                with self.assertRaises(app.CopyFout) as cm:
                    app.copy_db(src, dst, time.monotonic() + WAIT)
                self.assertEqual(cm.exception.outcome, app.COPY_NOT)
        self.assertFalse(os.path.exists(missing))
        self.assertFalse(os.path.exists(os.path.join(self.dir.name, "nieuw.db")))

    def test_gekopieerd(self):
        dst = self.target()
        self.assertEqual(app.copy_db(self.db, dst, time.monotonic() + WAIT), app.COPY_DONE)
        self.assertEqual(dump(dst), dump(self.db))

    def test_deadline_precies_bij_de_laatste_stap(self):
        # alles in één stap: de enige callback heeft status SQLITE_DONE. De klok
        # staat dan al voorbij de deadline, maar na SQLITE_DONE wordt nooit
        # meer afgebroken: de kopie is al vastgelegd.
        dst = self.target()
        calls = []
        late = lambda: calls.append(1) or 10 ** 9   # noqa: E731
        self.assertEqual(app.copy_db(self.db, dst, 0, clock=late, step=-1), app.COPY_DONE)
        self.assertEqual(dump(dst), dump(self.db))
        self.assertEqual(calls, [], "bij SQLITE_DONE wordt de klok niet eens gelezen")

    def test_deadline_voorbij_vóór_de_laatste_stap(self):
        old = self.target("oud.db")
        c = sqlite3.connect(old)
        c.execute("CREATE TABLE t (x)")
        c.execute("INSERT INTO t VALUES ('blijft')")
        c.commit()
        c.close()
        before = dump(old)
        with self.assertRaises(app.CopyFout) as cm:
            app.copy_db(self.db, old, 0, clock=lambda: 10 ** 9, step=1)
        self.assertEqual(cm.exception.outcome, app.COPY_NOT)
        self.assertIsInstance(cm.exception.cause, TimeoutError)
        self.assertEqual(dump(old), before)

    def test_geblokkeerde_bron(self):
        hold = sqlite3.connect(self.db, isolation_level=None)
        hold.execute("BEGIN EXCLUSIVE")
        try:
            start = time.monotonic()
            with self.assertRaises(app.CopyFout) as cm:
                app.copy_db(self.db, self.target(), time.monotonic() + 0.3, busy_timeout=0.05)
            self.assertEqual(cm.exception.outcome, app.COPY_NOT)
            self.assertLess(time.monotonic() - start, WAIT)
        finally:
            hold.execute("ROLLBACK")
            hold.close()

    def test_geblokkeerd_doel(self):
        dst = self.target()
        c = sqlite3.connect(dst)
        c.execute("CREATE TABLE t (x)")
        c.commit()
        c.close()
        before = dump(dst)
        hold = sqlite3.connect(dst, isolation_level=None)
        hold.execute("BEGIN IMMEDIATE")
        try:
            with self.assertRaises(app.CopyFout) as cm:
                app.copy_db(self.db, dst, time.monotonic() + 0.3, busy_timeout=0.05)
            self.assertEqual(cm.exception.outcome, app.COPY_NOT)
        finally:
            hold.execute("ROLLBACK")
            hold.close()
        self.assertEqual(dump(dst), before)

    def test_lezer_of_schrijver_op_de_bron_houdt_niets_tegen(self):
        # een open leestransactie, of een schrijver die nog niet vastlegt
        # (BEGIN IMMEDIATE), blokkeert het lezen van de bron niet
        for begin in ("BEGIN", "BEGIN IMMEDIATE"):
            with self.subTest(begin=begin):
                hold = sqlite3.connect(self.db, isolation_level=None)
                hold.execute(begin)
                hold.execute("SELECT count(*) FROM transactions").fetchone()
                try:
                    self.assertEqual(app.copy_db(self.db, self.target(begin + ".db"), time.monotonic() + WAIT),
                                     app.COPY_DONE)
                finally:
                    hold.execute("ROLLBACK")
                    hold.close()

    def test_foutcode_van_een_stap_is_onzeker(self):
        # Een doel in WAL-modus met een andere paginagrootte: de stap geeft een
        # foutcode (geen OK, BUSY, LOCKED of DONE). Dan is niet vast te stellen
        # of er iets is vastgelegd.
        c = sqlite3.connect(self.db)
        src_page = c.execute("PRAGMA page_size").fetchone()[0]
        c.close()
        page = 4096 if src_page == 8192 else 8192       # altijd anders dan de bron
        dst = self.target()
        c = sqlite3.connect(dst)
        c.execute("PRAGMA page_size=%d" % page)
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("CREATE TABLE t (x)")
        c.commit()
        self.assertEqual(c.execute("PRAGMA page_size").fetchone()[0], page)
        c.close()
        with self.assertRaises(app.CopyFout) as cm:
            app.copy_db(self.db, dst, time.monotonic() + WAIT)
        self.assertEqual(cm.exception.outcome, app.COPY_UNCERTAIN)

    def test_fout_vóór_de_eerste_stap(self):
        with self.assertRaises(app.CopyFout) as cm:
            app.copy_db(self.db, os.path.join(self.dir.name, "bestaat-niet", "x.db"), time.monotonic() + WAIT)
        self.assertEqual(cm.exception.outcome, app.COPY_NOT)

    def test_verbindingen_gaan_dicht(self):
        made = []
        real = sqlite3.connect

        def connect(*a, **k):
            c = real(*a, **k)
            made.append(c)
            return c

        with mock.patch.object(app.sqlite3, "connect", connect):
            app.copy_db(self.db, self.target(), time.monotonic() + WAIT)
        self.assertEqual(len(made), 2)
        for c in made:
            with self.assertRaises(sqlite3.ProgrammingError):
                c.execute("SELECT 1")


# ------------------------------------------------------------------ tijdelijke bestanden

class TijdelijkeBestanden(Base):
    def test_naam_en_rechten(self):
        p = app.tmp_file(self.db, "download")
        self.addCleanup(app.remove_tmp, p)
        self.assertRegex(p.name, r"^finapp\.db\.tmp-download-[a-z0-9_]{8}$")
        self.assertTrue(app.tmp_pattern(app.Path(self.db)).fullmatch(p.name))
        self.assertEqual(os.stat(str(p)).st_mode & 0o777, 0o600)

    def test_remove_tmp_met_bijbestanden(self):
        p = app.tmp_file(self.db, "download")
        for x in ("-wal", "-shm", "-journal"):
            open(str(p) + x, "w").close()
        app.remove_tmp(p)
        app.remove_tmp(p)          # een tweede keer is geen fout
        self.assertEqual(self.leftovers(), [])

    def test_opruimen_bij_het_starten(self):
        d = self.dir.name
        weg = ["finapp.db.tmp-download-abcd_123", "finapp.db.tmp-download-abcd_123-wal",
               "finapp.db.tmp-download-zz99zz99-journal"]
        blijft = ["finapp.backup-v1-20261224-140512.db",           # migratieback-up
                  "finapp.backup-v2-20261224-140512-voor-terugzetten.db",
                  "finapp.db.tmp-download-abc1234",                # 7 tekens
                  "finapp.db.tmp-download-ABCD1234",               # hoofdletters
                  "finapp.db.tmp-download-abcd12345",              # 9 tekens
                  "finapp.db.tmp-upload-abcd1234",                 # (nog) geen download
                  "finapp.tmp-download-abcd1234",                  # alleen de stam
                  "finapp.sqlite.tmp-download-abcd1234",           # andere database, zelfde stam
                  "finapp.sqlite",
                  "ander.db.tmp-download-abcd1234",                # andere database
                  "finapp.db.tmp-download-abcd1234.db"]
        for n in weg + blijft:
            open(os.path.join(d, n), "w").close()
        os.mkdir(os.path.join(d, "finapp.db.tmp-download-dir12345"))   # een map blijft ook
        self.assertEqual(app.cleanup_tmp(self.db), sorted(weg))
        left = set(os.listdir(d))
        self.assertTrue(set(blijft) <= left, set(blijft) - left)
        self.assertFalse(set(weg) & left)
        self.assertIn("finapp.db.tmp-download-dir12345", left)
        self.assertIn("finapp.db", left)
        # en vanuit de andere database in dezelfde map: alleen haar eigen bestand
        self.assertEqual(app.cleanup_tmp(os.path.join(d, "finapp.sqlite")), ["finapp.sqlite.tmp-download-abcd1234"])
        self.assertIn("finapp.tmp-download-abcd1234", os.listdir(d))

    def test_fout_bij_opruimen_verdringt_niets(self):
        p = app.tmp_file(self.db, "download")
        self.addCleanup(lambda: os.path.exists(str(p)) and os.unlink(str(p)))
        real = os.unlink
        calls = []

        def unlink(path, *a, **k):
            calls.append(path)
            if path == str(p):
                raise PermissionError(13, "Permission denied", path)
            return real(path, *a, **k)

        open(str(p) + "-wal", "w").close()
        with mock.patch.object(app.os, "unlink", unlink), mock.patch("sys.stderr"):
            app.remove_tmp(p)                    # gooit niet
        self.assertEqual(calls, [str(p)] + [str(p) + x for x in ("-wal", "-shm", "-journal")])
        self.assertFalse(os.path.exists(str(p) + "-wal"), "de andere bestanden gaan toch weg")

    def test_descriptor_sluiten_mislukt(self):
        with mock.patch.object(app.os, "close", side_effect=OSError(errno.EIO, "I/O error")):
            with self.assertRaises(OSError):
                app.tmp_file(self.db, "download")
        self.assertEqual(self.leftovers(), [])

    def test_main_ruimt_op_vóór_het_eerste_verzoek(self):
        leftover = os.path.join(self.dir.name, "finapp.db.tmp-download-k3j9x2ab")
        open(leftover, "w").close()

        class Stop(Exception):
            pass

        with mock.patch.object(sys, "argv", ["app.py", "--db", self.db, "--no-browser", "--port", "0"]), \
                mock.patch.object(app, "Server", side_effect=Stop), \
                mock.patch("builtins.print"):
            with self.assertRaises((Stop, SystemExit)):
                app.main()
        self.assertFalse(os.path.exists(leftover))


# ------------------------------------------------------------------ GET /api/backup

class Download(Base):
    def test_geldige_logische_kopie(self):
        _, port = self.server()
        status, headers, body = self.get(port)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "application/octet-stream")
        self.assertEqual(headers["Content-Disposition"], 'attachment; filename="finapp-backup-2026-12-24-1405.db"')
        self.assertEqual(int(headers["Content-Length"]), len(body))
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertIn("default-src 'self'", headers["Content-Security-Policy"])
        self.assertTrue(body.startswith(b"SQLite format 3\x00"))
        path = self.saved(body)
        self.assertEqual(dump(path), dump(self.db))
        c = sqlite3.connect(path)
        try:
            self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(c.execute("PRAGMA journal_mode").fetchone()[0], "delete")
            self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0], len(app.MIGRATIONS))
        finally:
            c.close()
        self.wait_no_leftovers()

    def test_vanuit_wal_modus(self):
        c = sqlite3.connect(self.db)
        c.execute("PRAGMA journal_mode=WAL")
        c.close()
        hold = sqlite3.connect(self.db)      # houdt de -wal open, zodat t3 daarin blijft
        self.addCleanup(hold.close)
        self.assertEqual(hold.execute("SELECT count(*) FROM transactions").fetchone()[0], 2)
        add_tx(self.db, "t3", "2026-03-10", -900)
        self.assertTrue(os.path.getsize(self.db + "-wal") > 0)
        _, port = self.server()
        status, _, body = self.get(port)
        self.assertEqual(status, 200)
        path = self.saved(body)
        got = dump(path)
        self.assertIn("t3", [r[0] for r in got["tables"]["transactions"]])
        self.assertEqual(got, dump(self.db))
        c = sqlite3.connect(path)
        self.assertEqual(c.execute("PRAGMA journal_mode").fetchone()[0], "delete")
        c.close()

    def test_maakt_het_bewaarde_antwoord_niet_ongeldig(self):
        srv, port = self.server()
        cache = srv.RequestHandlerClass.data_cache
        self.assertEqual(self.get(port, "/api/data", headers=[])[0], 200)
        computed = cache.computed
        self.assertEqual(self.get(port)[0], 200)
        self.assertEqual(self.get(port, "/api/data", headers=[])[0], 200)
        self.assertEqual(cache.computed, computed)

    def test_x_finapp_precies_een_keer(self):
        _, port = self.server()
        for headers in ([], [("X-FinApp", "0")], [("X-FinApp", "1"), ("X-FinApp", "1")], [("X-FinApp", "")]):
            with self.subTest(headers=headers):
                status, _, body = self.get(port, headers=headers)
                self.assertEqual(status, 403)
                self.assertEqual(json.loads(body)["error"], "Ontbrekende header")
        self.assertEqual(self.leftovers(), [])

    def test_bezette_database(self):
        _, port = self.server()
        hold = sqlite3.connect(self.db, isolation_level=None)
        hold.execute("BEGIN EXCLUSIVE")
        try:
            with mock.patch.object(app, "COPY_DEADLINE", 0.3):
                status, _, body = self.get(port)
        finally:
            hold.execute("ROLLBACK")
            hold.close()
        self.assertEqual(status, 500)
        self.assertEqual(json.loads(body)["error"], app.BUSY_MESSAGE)
        self.assertEqual(self.leftovers(), [])

    def test_slot_bezet(self):
        # een andere wijziging houdt Store.lock vast: de download wacht hooguit
        # tot de deadline, maakt geen tijdelijk bestand en meldt "bezet"
        _, port = self.server()
        held, release = threading.Event(), threading.Event()

        def holder():
            with self.store.lock:
                held.set()
                release.wait(WAIT)

        t = threading.Thread(target=holder, daemon=True)
        t.start()
        self.assertTrue(held.wait(WAIT))
        made = []
        real = app.tmp_file
        try:
            with mock.patch.object(app, "COPY_DEADLINE", 0.3), \
                    mock.patch.object(app, "tmp_file", lambda *a: made.append(a) or real(*a)):
                start = time.monotonic()
                status, _, body = self.get(port)
                waited = time.monotonic() - start
        finally:
            release.set()
            t.join(WAIT)
        self.assertEqual(status, 500)
        self.assertEqual(json.loads(body)["error"], app.BUSY_MESSAGE)
        self.assertGreaterEqual(waited, 0.25)
        self.assertLess(waited, WAIT)
        self.assertEqual(made, [], "geen tijdelijk bestand zonder slot")
        self.assertEqual(self.leftovers(), [])
        self.assertEqual(self.get(port)[0], 200)      # daarna gaat het gewoon

    def test_verdwenen_database(self):
        # copy_db opent de bron met mode=ro: een ontbrekende database wordt
        # nooit als lege database aangemaakt (en dus nooit als back-up verstuurd)
        _, port = self.server()
        os.unlink(self.db)
        status, _, body = self.get(port)
        self.assertEqual(status, 500)
        self.assertTrue(json.loads(body)["error"].startswith("De back-up kon niet worden gemaakt ("))
        self.assertFalse(os.path.exists(self.db))
        self.assertEqual(sorted(os.listdir(self.dir.name)), [])

    def test_schijf_vol(self):
        _, port = self.server()

        def full(*a, **k):
            raise OSError(errno.ENOSPC, "No space left on device")

        with mock.patch.object(app, "copy_db", full):
            status, _, body = self.get(port)
        self.assertEqual(status, 500)
        self.assertIn("No space left on device", json.loads(body)["error"])
        self.assertEqual(self.leftovers(), [])
        with mock.patch.object(app.tempfile, "mkstemp", full):
            status, _, body = self.get(port)
        self.assertEqual(status, 500)
        self.assertEqual(self.leftovers(), [])

    def test_beschadigde_kopie(self):
        _, port = self.server()
        real = app.copy_db

        def corrupt(src, dst, *a, **k):
            out = real(src, dst, *a, **k)
            c = sqlite3.connect(str(dst))
            page = c.execute("PRAGMA page_size").fetchone()[0]
            c.close()
            with open(str(dst), "r+b") as f:       # vaste plek: de kop van de tweede pagina
                f.seek(page)
                f.write(b"\xff" * 8)
            return out

        with mock.patch.object(app, "copy_db", corrupt):
            status, _, body = self.get(port)
        self.assertEqual(status, 500, body)
        self.assertEqual(self.leftovers(), [])

    def test_afgebroken_download_laat_niets_achter(self):
        # genoeg gegevens dat het versturen niet in één keer in de socket past
        c = sqlite3.connect(self.db)
        c.executemany("INSERT INTO settings VALUES (?, ?)",
                      [("vulling%d" % i, json.dumps("x" * 4000)) for i in range(1500)])
        c.commit()
        c.close()
        _, port = self.server()
        # het versturen wacht tot de browser (deze socket) weg is
        closed, aborted = threading.Event(), []
        real = app.shutil.copyfileobj

        def copy(src, dst, *a):
            closed.wait(WAIT)
            try:
                real(src, dst, *a)
            except (BrokenPipeError, ConnectionResetError) as e:
                aborted.append(e)
                raise

        with mock.patch.object(app.shutil, "copyfileobj", copy):
            s = socket.create_connection(("127.0.0.1", port), timeout=WAIT)
            try:
                s.sendall(("GET /api/backup HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nX-FinApp: 1\r\n\r\n"
                           % port).encode())
                first = b""
                while b"\r\n" not in first:
                    chunk = s.recv(1)
                    self.assertTrue(chunk, "verbinding dicht vóór de statusregel")
                    first += chunk
                self.assertTrue(first.startswith(b"HTTP/1.0 200"), first)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))  # sluiten met RST
            finally:
                s.close()
                closed.set()
            self.wait_no_leftovers()
        self.assertEqual(len(aborted), 1)

    def test_wachtwoord_ingesteld(self):
        _, port = self.server(auth=("finapp", "geheim-wachtwoord"))
        ok = "Basic " + base64.b64encode(b"finapp:geheim-wachtwoord").decode()
        bad = "Basic " + base64.b64encode(b"finapp:fout").decode()
        self.assertEqual(self.get(port)[0], 401)
        self.assertEqual(self.get(port, headers=[("X-FinApp", "1"), ("Authorization", bad)])[0], 401)
        status, _, body = self.get(port, headers=[("X-FinApp", "1"), ("Authorization", ok)])
        self.assertEqual(status, 200)
        self.assertEqual(dump(self.saved(body)), dump(self.db))
        self.wait_no_leftovers()

    def test_zonder_wachtwoord_op_deze_computer(self):
        _, port = self.server()
        self.assertEqual(self.get(port)[0], 200)
        self.assertEqual(self.get(port, host="voorbeeld.nl")[0], 403)

    def test_thuisnetwerk_zonder_wachtwoord(self):
        # FINAPP_NO_PASSWORD=1: geen auth; 127.0.0.1 telt als privé-adres
        _, port = self.server(lan=True)
        self.assertEqual(self.get(port, host="192.168.1.20:%d" % port)[0], 200)
        self.assertEqual(self.get(port, host="voorbeeld.nl")[0], 403)


if __name__ == "__main__":
    unittest.main()
