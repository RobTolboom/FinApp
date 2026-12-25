"""Tests voor de kortere laadtijd (#45): het bewaarde antwoord van
GET /api/data (DataCache), de momentopname onder Store.lock, de peildatum,
gzip en het vooruit rekenen bij het starten.

Het ontwerp staat in docs/plans/2026-12-24-laadtijd.md. Gelijktijdigheid
wordt gestuurd met threading.Event in plaats van wachttijden; elk wachten
heeft een bovengrens, zodat een vastloper de tests niet laat hangen. Alle
gegevens zijn verzonnen.

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import contextlib
import gzip
import http.client
import io
import json
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
from datetime import date
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app"))

import app  # noqa: E402

WAIT = 10          # seconden; bovengrens voor elk wachten
ACCOUNT = "NL00DEMO0000000001"


def start_server(store, auth=None):
    """Een server op een vrije poort: eerst binden op poort 0, dan de handler
    voor de toegewezen poort zetten (de handler moet de poort kennen voor de
    Host-controle). Zo kan geen ander proces de poort tussendoor nemen."""
    srv = app.Server(("127.0.0.1", 0), app.make_handler(store, 0))
    port = srv.server_address[1]
    srv.RequestHandlerClass = app.make_handler(store, port, auth=auth)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, port


def add_tx(db, uid, d, amount, counterparty="Supermarkt Voorbeeld"):
    c = sqlite3.connect(db)
    c.execute("INSERT INTO transactions (uid, source, account, date, amount, counterparty, counterparty_iban, "
              "description, tx_type, creditor_id, mandate_id, cardholder, foreign_amt, merchant_key, import_id) "
              "VALUES (?,?,?,?,?,?,'','boodschappen','overboeking','','','','',?,1)",
              (uid, "bank", ACCOUNT, d, amount, counterparty, counterparty.upper()))
    c.commit()
    c.close()


def label_names(raw):
    return sorted(x["name"] for x in json.loads(raw.decode("utf-8"))["labels"])


class FakeDate(date):
    """date met een instelbare dag van vandaag."""
    current = date(2026, 3, 15)

    @classmethod
    def today(cls):
        return cls.current


@contextlib.contextmanager
def blocked_calculation():
    """Laat de eerste berekening wachten ná het verzamelen van de invoer
    (in _categorize_all, buiten Store.lock), tot go gezet is."""
    started, go = threading.Event(), threading.Event()
    real = app.Store._categorize_all

    def blocking(*a, **k):
        if not started.is_set():
            started.set()
            if not go.wait(WAIT):
                raise RuntimeError("go niet gezet")
        return real(*a, **k)

    with mock.patch.object(app.Store, "_categorize_all", staticmethod(blocking)):
        yield started, go


def run_thread(fn):
    """Start fn in een thread; geeft (thread, uitkomst-lijst) terug."""
    out = []
    t = threading.Thread(target=lambda: out.append(fn()), daemon=True)
    t.start()
    return t, out


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.db = os.path.join(self.dir.name, "finapp.db")
        self.store = app.Store(self.db)
        add_tx(self.db, "t1", "2026-01-10", -2500)
        add_tx(self.db, "t2", "2026-02-10", -3100)
        self.cache = app.DataCache(self.store, {"network": {"lan": False, "login": False}})

    def join(self, t):
        t.join(WAIT)
        self.assertFalse(t.is_alive(), "thread bleef hangen")


# ------------------------------------------------------------------ DataCache

class CacheTest(Base):
    def test_bewaard_en_gelijk_aan_vers(self):
        raw1, gz1 = self.cache.get()
        raw2, gz2 = self.cache.get()
        self.assertEqual(self.cache.computed, 1)
        self.assertIs(raw1, raw2)
        d = self.store.data(today=date.today().isoformat())
        d["network"] = {"lan": False, "login": False}
        self.assertEqual(raw1, json.dumps(d, ensure_ascii=False).encode("utf-8"))
        self.assertEqual(gzip.decompress(gz1), raw1)
        self.assertIs(gz1, gz2)

    def test_invalidate(self):
        self.cache.get()
        self.store.label({"action": "add", "name": "Verbouwing"})
        self.cache.invalidate()
        raw, _ = self.cache.get()
        self.assertEqual(self.cache.computed, 2)
        self.assertEqual(label_names(raw), ["Verbouwing"])

    def test_wijziging_tijdens_rekenen(self):
        """Een wijziging tijdens het rekenen: die wacht niet op het rekenen, het
        oude antwoord wordt niet bewaard, en de volgende aanvraag ziet de
        wijziging."""
        with blocked_calculation() as (started, go):
            t, out = run_thread(self.cache.get)
            self.assertTrue(started.wait(WAIT))
            # de wijziging lukt terwijl de berekening nog loopt (go is niet gezet)
            w, _ = run_thread(lambda: self.store.label({"action": "add", "name": "Verbouwing"}))
            self.join(w)
            self.cache.invalidate()
            go.set()
            self.join(t)
        self.assertEqual(label_names(out[0][0]), [])          # de oude momentopname, in één geheel
        self.assertIsNone(self.cache._entry)
        raw, _ = self.cache.get()
        self.assertEqual(label_names(raw), ["Verbouwing"])
        self.assertEqual(self.cache.computed, 2)

    def test_twee_aanvragen_rekenen_een_keer(self):
        entered, second = [0], threading.Event()
        real_calc = self.cache._calc
        guard = threading.Lock()

        class Spy:
            def __enter__(s):
                with guard:
                    entered[0] += 1
                    if entered[0] >= 2:
                        second.set()
                return real_calc.__enter__()

            def __exit__(s, *a):
                return real_calc.__exit__(*a)

        self.cache._calc = Spy()
        with blocked_calculation() as (started, go):
            a, out_a = run_thread(self.cache.get)
            self.assertTrue(started.wait(WAIT))
            b, out_b = run_thread(self.cache.get)
            self.assertTrue(second.wait(WAIT))      # b vond niets bewaards en wacht op het rekenslot
            go.set()
            self.join(a)
            self.join(b)
        self.assertEqual(self.cache.computed, 1)
        self.assertEqual(out_a[0], out_b[0])

    def test_nieuwe_dag(self):
        with mock.patch.object(app, "date", FakeDate):
            FakeDate.current = date(2026, 3, 15)
            self.cache.get()
            self.cache.get()
            self.assertEqual(self.cache.computed, 1)
            FakeDate.current = date(2026, 3, 16)
            self.cache.get()
            self.assertEqual(self.cache.computed, 2)

    def test_dagwissel_tijdens_rekenen(self):
        with mock.patch.object(app, "date", FakeDate):
            FakeDate.current = date(2026, 3, 31)
            with blocked_calculation() as (started, go):
                t, _ = run_thread(self.cache.get)
                self.assertTrue(started.wait(WAIT))
                FakeDate.current = date(2026, 4, 1)
                go.set()
                self.join(t)
            self.assertIsNone(self.cache._entry)
            raw, _ = self.cache.get()
            self.assertEqual(self.cache.computed, 2)
            self.assertIsNotNone(self.cache._entry)

    def test_peildatum_gaat_mee(self):
        seen = []
        real = self.store.data
        with mock.patch.object(self.store, "data", side_effect=lambda today=None: seen.append(today) or real(today)):
            with mock.patch.object(app, "date", FakeDate):
                FakeDate.current = date(2026, 3, 15)
                self.cache.get()
        self.assertEqual(seen, ["2026-03-15"])

    def test_wijziging_buiten_de_app(self):
        self.cache.get()
        c = sqlite3.connect(self.db)
        c.execute("INSERT INTO labels (name, color) VALUES ('Buiten de app', '#888')")
        c.commit()
        c.close()
        raw, _ = self.cache.get()
        self.assertEqual(self.cache.computed, 2)
        self.assertEqual(label_names(raw), ["Buiten de app"])

    def test_wal(self):
        """Een database in WAL-modus: bewaren werkt, en een wijziging buiten de
        app via een open verbinding (met een -wal die blijft staan) telt."""
        c = sqlite3.connect(self.db)
        self.assertEqual(c.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
        self.addCleanup(c.close)
        self.cache.get()
        self.cache.get()
        self.assertEqual(self.cache.computed, 1)
        c.execute("INSERT INTO labels (name, color) VALUES ('Via wal', '#888')")
        c.commit()
        self.assertTrue(os.path.exists(self.db + "-wal"))
        raw, _ = self.cache.get()
        self.assertEqual(label_names(raw), ["Via wal"])

    def test_database_die_op_wal_eindigt(self):
        store = app.Store(os.path.join(self.dir.name, "kopie-wal"))
        cache = app.DataCache(store)
        self.assertIsNotNone(cache._key("2026-03-15"))
        real = os.stat

        def missing(p, *a, **k):
            if str(p) == str(store.path):
                raise FileNotFoundError(p)
            return real(p, *a, **k)

        with mock.patch.object(app.os, "stat", side_effect=missing):
            self.assertIsNone(cache._key("2026-03-15"))

    def test_zonder_database_geen_sleutel(self):
        real = os.stat

        def missing(p, *a, **k):
            if str(p) == self.db:
                raise FileNotFoundError(p)
            return real(p, *a, **k)

        with mock.patch.object(app.os, "stat", side_effect=missing):
            self.assertIsNone(self.cache._key("2026-03-15"))

    def test_wal_verschijnt_en_verdwijnt(self):
        before = self.cache._key("2026-03-15")
        open(self.db + "-wal", "wb").close()
        # een lege -wal telt als geen -wal (in WAL-modus maakt elke lezer hem aan)
        self.assertEqual(self.cache._key("2026-03-15"), before)
        with open(self.db + "-wal", "wb") as f:
            f.write(b"x" * 32)
        during = self.cache._key("2026-03-15")
        os.remove(self.db + "-wal")
        after = self.cache._key("2026-03-15")
        self.assertNotEqual(before, during)
        self.assertNotEqual(during, after)
        self.assertEqual(before, after)

    def test_stat_fout(self):
        real = os.stat

        def broken(p, *a, **k):
            if str(p) == self.db:
                raise PermissionError("geen toegang")
            return real(p, *a, **k)

        self.cache.get()
        with mock.patch.object(app.os, "stat", side_effect=broken):
            self.assertIsNone(self.cache._key("2026-03-15"))
            self.assertIsNone(self.cache._entry)       # het bewaarde antwoord vervalt
            self.cache.get()
            self.cache.get()
        self.assertEqual(self.cache.computed, 3)       # niets hergebruikt, ook niet tussen twee fouten
        # na het herstel komt het oude antwoord niet terug: er wordt opnieuw gerekend
        self.cache.get()
        self.assertEqual(self.cache.computed, 4)
        self.cache.get()
        self.assertEqual(self.cache.computed, 4)

    def test_vooruit_rekenen(self):
        self.cache.warm()
        self.cache.get()
        self.assertEqual(self.cache.computed, 1)

    def test_vooruit_rekenen_mislukt(self):
        gen = self.cache._gen                           # record() verhoogt _gen niet
        err = io.StringIO()
        with mock.patch.object(self.store, "data", side_effect=RuntimeError("kapot")), \
                contextlib.redirect_stderr(err):
            self.cache.warm()
        self.assertNotIn("kapot", err.getvalue())       # nooit de tekst van de fout (#65)
        [row] = self.store.errors.list()
        self.assertEqual((row["method"], row["route"], row["error_type"]),
                         ("", "achtergrond: opwarmen", "RuntimeError"))
        self.assertIn("FinApp: onverwachte fout %s bij achtergrond: opwarmen (" % row["code"], err.getvalue())
        self.assertEqual(self.cache._gen, gen)
        self.cache.get()                                # daarna gewoon bruikbaar
        self.assertEqual(self.cache.computed, 1)

    def test_wijziging_tijdens_vooruit_rekenen(self):
        with blocked_calculation() as (started, go):
            t = threading.Thread(target=self.cache.warm, daemon=True)
            t.start()
            self.assertTrue(started.wait(WAIT))
            self.store.label({"action": "add", "name": "Verbouwing"})
            self.cache.invalidate()
            go.set()
            self.join(t)
        raw, _ = self.cache.get()
        self.assertEqual(label_names(raw), ["Verbouwing"])


class SnapshotTest(Base):
    def test_invoer_onder_slot_rekenen_zonder(self):
        """Alle invoer (ook de instellingen, via dezelfde verbinding) wordt
        onder Store.lock gelezen; het rekenwerk gebeurt zonder slot. Zo kan een
        schrijfactie, die ook Store.lock neemt, niet tussen het lezen door."""
        seen = {}
        real_catalog, real_settings = self.store.catalog, self.store.settings
        real_cat = app.Store._categorize_all

        def catalog(c=None):
            seen["catalog"] = self.store.lock.locked()
            return real_catalog(c)

        def settings(c=None):
            seen["settings"] = (self.store.lock.locked(), c is not None)
            return real_settings(c)

        def categorize(*a, **k):
            seen["rekenen"] = self.store.lock.locked()
            return real_cat(*a, **k)

        with mock.patch.object(self.store, "catalog", side_effect=catalog), \
                mock.patch.object(self.store, "settings", side_effect=settings), \
                mock.patch.object(app.Store, "_categorize_all", staticmethod(categorize)):
            self.store.data()
        self.assertEqual(seen, {"catalog": True, "settings": (True, True), "rekenen": False})

    def test_schrijver_wacht_tot_de_invoer_verzameld_is(self):
        """Pauzeer data() midden in het verzamelen (bij het lezen van de
        labels): een schrijver komt er dan niet tussen, en het antwoord bevat
        de wijziging dus helemaal niet; de schrijver gaat daarna verder. Alle
        invoer komt uit één verbinding."""
        paused, go = threading.Event(), threading.Event()
        conns = []
        real_conn = self.store.conn

        class Conn:
            def __init__(s, c):
                s.c = c

            def __enter__(s):
                s.c.__enter__()
                return s

            def __exit__(s, *a):
                return s.c.__exit__(*a)

            def execute(s, sql, *a):
                if sql.startswith("SELECT * FROM labels") and not paused.is_set():
                    paused.set()
                    if not go.wait(WAIT):
                        raise RuntimeError("go niet gezet")
                return s.c.execute(sql, *a)

        def conn():
            c = Conn(real_conn())
            conns.append(threading.current_thread().name)
            return c

        class SpyLock:
            """Store.lock met een signaal zodra een tweede thread het slot probeert te nemen."""
            def __init__(s, inner):
                s.inner, s.attempts, s.guard, s.second = inner, 0, threading.Lock(), threading.Event()

            def __enter__(s):
                with s.guard:
                    s.attempts += 1
                    if s.attempts >= 2:
                        s.second.set()
                s.inner.acquire()

            def __exit__(s, *a):
                s.inner.release()

            def locked(s):
                return s.inner.locked()

        spy = SpyLock(self.store.lock)
        with mock.patch.object(self.store, "conn", side_effect=conn), \
                mock.patch.object(self.store, "lock", spy):
            reader, out = run_thread(self.store.data)
            self.assertTrue(paused.wait(WAIT))
            reader_name = reader.name
            done = threading.Event()
            writer = threading.Thread(target=lambda: (self.store.label({"action": "add", "name": "Verbouwing"}),
                                                      done.set()), daemon=True)
            writer.start()
            # de schrijver probeert het slot te nemen; zolang data() het heeft
            # (de lezer staat stil), kan de schrijver niet klaar zijn
            self.assertTrue(spy.second.wait(WAIT))
            self.assertTrue(spy.locked())
            self.assertFalse(done.is_set())
            go.set()
            self.join(reader)
            self.join(writer)
        self.assertTrue(done.is_set())
        self.assertEqual(out[0]["labels"], [])
        self.assertEqual([x["name"] for x in self.store.data()["labels"]], ["Verbouwing"])
        self.assertEqual(conns.count(reader_name), 1)     # één verbinding voor alle invoer

    def test_peildatum_in_hypotheek(self):
        c = sqlite3.connect(self.db)
        c.execute("INSERT INTO mortgage_parts (name, principal, rate, term_months, start, kind) "
                  "VALUES ('Deel 1', 20000000, 3.0, 360, '2025-01-01', 'annuitair')")
        c.commit()
        c.close()
        m = self.store.data(today="2026-03-15")["mortgage"]
        self.assertEqual(max(m["monthly_balance"]), "2026-03")
        m = self.store.data(today="2026-07-01")["mortgage"]
        self.assertEqual(max(m["monthly_balance"]), "2026-07")

    def test_peildatum_in_vermogen(self):
        c = sqlite3.connect(self.db)
        c.execute("INSERT INTO balances (account, date, kind, amount) VALUES (?, '2026-02-28', 'CLBD', 100000)",
                  (ACCOUNT,))
        c.commit()
        c.close()
        d = self.store.data(today="2026-03-15")
        self.assertEqual(sorted(d["networth"]["accounts"][0]["monthly"])[-1], "2026-03")
        d = self.store.data(today="2026-05-02")
        self.assertEqual(sorted(d["networth"]["accounts"][0]["monthly"])[-1], "2026-05")


# ------------------------------------------------------------------ gzip-kop

class AcceptsGzipTest(unittest.TestCase):
    def test_kop(self):
        yes = ["gzip", "GZIP", "gzip, deflate, br", "br;q=1.0, gzip;q=0.5", "*", "deflate, *;q=0.1",
               " gzip ; q=1 ", "gzip;q=0.001"]
        no = [None, "", "identity", "gzip;q=0", "gzip; q=0.0", "x-gzipper", "gzipx", "br", "*;q=0",
              "gzip;q=0, *", "gzip;q=nee", "deflate, gzip;q=0", "gzip;q=2", "gzip;q=inf", "gzip;q=nan",
              "gzip;q=-1"]
        for h in yes:
            self.assertTrue(app.accepts_gzip(h), h)
        for h in no:
            self.assertFalse(app.accepts_gzip(h), h)


# ------------------------------------------------------------------ via HTTP

class HttpBase(Base):
    auth = None

    def setUp(self):
        super().setUp()
        srv, self.port = start_server(self.store, self.auth)
        self.cache = srv.RequestHandlerClass.data_cache
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)

    def request(self, method, path, headers=None, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=WAIT)
        self.addCleanup(c.close)
        c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        h = {"Host": "127.0.0.1:%d" % self.port}
        if method == "POST":
            h.update({"X-FinApp": "1", "Content-Type": "application/json", "X-FinApp-Generation": self.store.gen_token})
        h.update(headers or {})
        raw = json.dumps(body).encode("utf-8") if body is not None else b""
        if method == "POST":
            h.setdefault("Content-Length", str(len(raw)))
        for k, v in h.items():
            if v is not None:
                c.putheader(k, v)
        c.endheaders()
        if raw:
            c.send(raw)
        r = c.getresponse()
        data = r.read()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, data


class HttpCacheTest(HttpBase):
    def test_get_get_post_get(self):
        st, _, raw1 = self.request("GET", "/api/data")
        self.assertEqual(st, 200)
        _, _, raw2 = self.request("GET", "/api/data")
        self.assertEqual(raw1, raw2)
        self.assertEqual(self.cache.computed, 1)
        self.assertEqual(json.loads(raw1)["network"], {"lan": False, "login": False})
        st, _, _ = self.request("POST", "/api/labels", body={"action": "add", "name": "Verbouwing"})
        self.assertEqual(st, 200)
        _, _, raw3 = self.request("GET", "/api/data")
        self.assertEqual(label_names(raw3), ["Verbouwing"])
        self.assertEqual(self.cache.computed, 2)

    def test_mislukte_post_maakt_ook_ongeldig(self):
        self.request("GET", "/api/data")
        st, _, _ = self.request("POST", "/api/labels", body={"action": "add", "name": ""})
        self.assertEqual(st, 400)
        self.request("GET", "/api/data")
        self.assertEqual(self.cache.computed, 2)
        # ook een verzoek dat niets schrijft, zoals Testen bij Regels
        st, _, _ = self.request("POST", "/api/rules", body={"action": "test", "rule": {
            "pattern": "supermarkt", "category": "Boodschappen"}})
        self.assertEqual(st, 200)
        self.request("GET", "/api/data")
        self.assertEqual(self.cache.computed, 3)

    def test_ongeldige_lengte_maakt_ook_ongeldig(self):
        self.request("GET", "/api/data")
        st, _, _ = self.request("POST", "/api/rules", headers={"Content-Length": "abc"})
        self.assertEqual(st, 400)
        self.request("GET", "/api/data")
        self.assertEqual(self.cache.computed, 2)

    def test_geweigerde_post_laat_staan(self):
        self.request("GET", "/api/data")
        st, _, _ = self.request("POST", "/api/labels", headers={"X-FinApp": None},
                                body={"action": "add", "name": "Verbouwing"})
        self.assertEqual(st, 403)
        st, _, _ = self.request("POST", "/api/labels", headers={"Host": "voorbeeld.invalid"},
                                body={"action": "add", "name": "Verbouwing"})
        self.assertEqual(st, 403)
        _, _, raw = self.request("GET", "/api/data")
        self.assertEqual(self.cache.computed, 1)
        self.assertEqual(label_names(raw), [])

    def test_twee_posts_tegelijk(self):
        """Beide POST's zijn binnen voordat een van beide het slot krijgt: de
        eerste wacht in label() tot de tweede ook is aangekomen."""
        names = ["Verbouwing", "Vakantie"]
        barrier = threading.Barrier(2, timeout=WAIT)
        real = self.store.label

        def label(body):
            barrier.wait()
            return real(body)

        with mock.patch.object(self.store, "label", side_effect=label):
            threads = [run_thread(lambda n=n: self.request("POST", "/api/labels",
                                                           body={"action": "add", "name": n}))
                       for n in names]
            for t, out in threads:
                self.join(t)
                self.assertEqual(out[0][0], 200)
        _, _, raw = self.request("GET", "/api/data")
        self.assertEqual(label_names(raw), sorted(names))

    def test_geweigerde_get_met_gevuld_antwoord(self):
        self.request("GET", "/api/data")
        st, _, body = self.request("GET", "/api/data", headers={"Host": "voorbeeld.invalid"})
        self.assertEqual(st, 403)
        self.assertNotIn(b"transactions", body)


class HttpAuthTest(HttpBase):
    auth = ("finapp", "geheim-voorbeeld")

    def basic(self, user, pw):
        import base64
        return {"Authorization": "Basic " + base64.b64encode(("%s:%s" % (user, pw)).encode()).decode()}

    def test_inlog_met_gevuld_antwoord(self):
        st, _, _ = self.request("GET", "/api/data", headers=self.basic(*self.auth))
        self.assertEqual(st, 200)
        for h in ({}, self.basic("finapp", "fout"), self.basic("iemand", "geheim-voorbeeld")):
            st, _, body = self.request("GET", "/api/data", headers=h)
            self.assertEqual(st, 401)
            self.assertNotIn(b"transactions", body)
        st, _, raw = self.request("GET", "/api/data", headers=self.basic(*self.auth))
        self.assertEqual(json.loads(raw)["network"], {"lan": False, "login": True})
        # een POST met een verkeerde inlog wordt geweigerd en laat het antwoord staan
        st, _, _ = self.request("POST", "/api/labels", headers=self.basic("finapp", "fout"),
                                body={"action": "add", "name": "Verbouwing"})
        self.assertEqual(st, 401)
        self.request("GET", "/api/data", headers=self.basic(*self.auth))
        self.assertEqual(self.cache.computed, 1)


class HttpGzipTest(HttpBase):
    def check_common(self, h):
        self.assertEqual(h["cache-control"], "no-store")
        self.assertEqual(h["x-content-type-options"], "nosniff")
        self.assertIn("default-src 'self'", h["content-security-policy"])

    def test_data_met_en_zonder(self):
        st, h_plain, plain = self.request("GET", "/api/data")
        self.assertNotIn("content-encoding", h_plain)
        self.assertEqual(h_plain["vary"], "Accept-Encoding")
        self.assertEqual(int(h_plain["content-length"]), len(plain))
        st, h_gz, gz = self.request("GET", "/api/data", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(h_gz["content-encoding"], "gzip")
        self.assertEqual(h_gz["vary"], "Accept-Encoding")
        self.assertEqual(int(h_gz["content-length"]), len(gz))
        self.assertEqual(gzip.decompress(gz), plain)
        self.check_common(h_gz)
        # om en om, en met q-waarden
        _, h, again = self.request("GET", "/api/data")
        self.assertEqual(again, plain)
        _, h, _ = self.request("GET", "/api/data", headers={"Accept-Encoding": "gzip;q=0"})
        self.assertNotIn("content-encoding", h)
        _, h, body = self.request("GET", "/api/data", headers={"Accept-Encoding": "br, deflate, gzip;q=0.8"})
        self.assertEqual(h["content-encoding"], "gzip")
        self.assertEqual(gzip.decompress(body), plain)
        self.assertEqual(self.cache.computed, 1)

    def test_twee_kopregels(self):
        """Een tweede Accept-Encoding-regel met gzip;q=0 telt mee."""
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=WAIT)
        self.addCleanup(c.close)
        c.putrequest("GET", "/api/data", skip_host=True, skip_accept_encoding=True)
        c.putheader("Host", "127.0.0.1:%d" % self.port)
        c.putheader("Accept-Encoding", "*")
        c.putheader("Accept-Encoding", "gzip;q=0")
        c.endheaders()
        r = c.getresponse()
        body = r.read()
        self.assertIsNone(r.getheader("Content-Encoding"))
        self.assertIn(b'"transactions"', body)

    def test_range_geeft_het_hele_antwoord(self):
        _, _, plain = self.request("GET", "/api/data")
        st, h, body = self.request("GET", "/api/data", headers={"Accept-Encoding": "gzip", "Range": "bytes=0-9"})
        self.assertEqual(st, 200)
        self.assertNotIn("content-range", h)
        self.assertEqual(gzip.decompress(body), plain)

    def test_statische_bestanden(self):
        for path, name in (("/static/app.js", "app.js"), ("/static/style.css", "style.css")):
            st, h, body = self.request("GET", path, headers={"Accept-Encoding": "gzip"})
            self.assertEqual(st, 200)
            self.assertEqual(h["content-encoding"], "gzip", path)
            self.assertEqual(h["vary"], "Accept-Encoding")
            self.assertEqual(int(h["content-length"]), len(body))
            with open(os.path.join(app.STATIC, name), "rb") as f:
                self.assertEqual(gzip.decompress(body), f.read())
            self.check_common(h)
            st, h, body = self.request("GET", path)
            self.assertNotIn("content-encoding", h)

    def test_index_na_page(self):
        """index.html wordt pas na page() gecomprimeerd, met en zonder
        ontwikkelversie."""
        with open(os.path.join(app.STATIC, "index.html"), "rb") as f:
            html = f.read()
        for dev in (False, True):
            with mock.patch.object(app, "build_info", return_value={"dev": dev, "commit": None}):
                srv, port = start_server(self.store)
            self.addCleanup(srv.server_close)
            self.addCleanup(srv.shutdown)
            self.port = port
            st, h, body = self.request("GET", "/", headers={"Accept-Encoding": "gzip"})
            self.assertEqual(h["content-encoding"], "gzip")
            self.assertEqual(gzip.decompress(body), app.page(html, dev))
        self.assertNotEqual(app.page(html, False), app.page(html, True))

    def test_klein_bestand_niet(self):
        # onder GZIP_MIN blijft een bestand ongecomprimeerd
        small = [n for n in os.listdir(app.STATIC)
                 if os.path.splitext(n)[1] in app.GZIP_TYPES
                 and os.path.getsize(os.path.join(app.STATIC, n)) < app.GZIP_MIN]
        self.assertTrue(small, "geen klein statisch bestand om mee te testen")
        _, h, _ = self.request("GET", "/static/" + small[0], headers={"Accept-Encoding": "gzip"})
        self.assertNotIn("content-encoding", h)

    def test_fout_en_post_ongecomprimeerd(self):
        st, h, body = self.request("GET", "/api/bestaat-niet", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(st, 404)
        self.assertNotIn("content-encoding", h)
        self.assertEqual(json.loads(body)["error"], "Niet gevonden")
        st, h, body = self.request("POST", "/api/labels", headers={"Accept-Encoding": "gzip"},
                                   body={"action": "add", "name": "Verbouwing"})
        self.assertEqual(st, 200)
        self.assertNotIn("content-encoding", h)
        self.assertTrue(json.loads(body)["ok"])


# ------------------------------------------------------------------ starten

class StartTest(unittest.TestCase):
    def test_bezette_poort_een_keer_vooruit_rekenen(self):
        """main() probeert bij een bezette poort de volgende; het vooruit
        rekenen start precies één keer, pas na een gelukte start, met de cache
        van de server die echt draait."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        calls, started = [], []

        servers = []

        class FakeServer:
            def __init__(self, addr, handler):
                calls.append(addr[1])
                if len(calls) == 1:
                    raise OSError("bezet")
                self.RequestHandlerClass = handler
                servers.append(self)

            def serve_forever(self):
                raise KeyboardInterrupt

        class FakeThread:
            def __init__(self, target=None, daemon=None, **k):
                self.target, self.daemon = target, daemon

            def start(self):
                started.append(self)

        argv = ["app.py", "--db", os.path.join(tmp.name, "finapp.db"), "--port", "18765", "--no-browser"]
        with mock.patch.object(sys, "argv", argv), mock.patch.object(app, "Server", FakeServer), \
                mock.patch.object(app.threading, "Thread", FakeThread), \
                mock.patch.dict(os.environ, {"FINAPP_PORT": "", "FINAPP_HOST": "", "FINAPP_PASSWORD": "",
                                             "FINAPP_DB": ""}), \
                contextlib.redirect_stdout(io.StringIO()):
            app.main()
        self.assertEqual(calls, [18765, 18766])
        self.assertEqual(len(started), 1)
        # de cache van de server die echt draait, in een daemonthread
        self.assertIs(started[0].target.__self__, servers[0].RequestHandlerClass.data_cache)
        self.assertEqual(started[0].target.__name__, "warm")
        self.assertTrue(started[0].daemon)


if __name__ == "__main__":
    unittest.main()
