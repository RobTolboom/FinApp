"""Het foutenlog (#65, deel 2): onverwachte fouten met een foutcode in de
tabel error_log en op stderr, zonder ingevoerde gegevens. Alle gegevens zijn
verzonnen. Elke wachttijd heeft een bovengrens."""
import base64
import contextlib
import io
import json
import os
import socket
import sqlite3
import sys
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app"))
sys.path.insert(0, HERE)

import app  # noqa: E402
from test_invoer import SECRET, HttpBase  # noqa: E402

WAIT = 10                      # bovengrens voor elke join, wait en verbinding


def boom(exc):
    def f(*a, **kw):
        raise exc
    return f


class Base(HttpBase):
    def serve(self, auth=None):
        """Een tweede server op dezelfde database, bijvoorbeeld met inlog; geeft de poort."""
        srv = app.Server(("127.0.0.1", 0), app.make_handler(self.store, 0))
        port = srv.server_address[1]
        srv.RequestHandlerClass = app.make_handler(self.store, port, auth=auth)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return srv, port

    def req(self, method, path, headers=None, body=b"", port=None, finapp=True):
        """Een verzoek over een eigen socket. Geeft (status, kopteksten, body),
        of (None, {}, b"") als de server zonder antwoord sloot."""
        port = port or self.port
        s = socket.create_connection(("127.0.0.1", port), timeout=WAIT)
        self.addCleanup(s.close)
        head = "%s %s HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nConnection: close\r\n" % (method, path, port)
        if finapp:
            head += "X-FinApp: 1\r\nX-FinApp-Generation: %s\r\n" % self.store.gen_token
        for k, v in (headers or {}).items():
            head += "%s: %s\r\n" % (k, v)
        if method == "POST":
            head += "Content-Length: %d\r\n" % len(body)
        s.sendall(head.encode("utf-8") + b"\r\n" + body)
        data = b""
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            data += chunk
        if not data:
            return None, {}, b""
        top, _, rest = data.partition(b"\r\n\r\n")
        lines = top.decode("latin-1").split("\r\n")
        hdrs = dict(line.split(": ", 1) for line in lines[1:])
        return int(lines[0].split()[1]), hdrs, rest

    def json_req(self, *a, **kw):
        st, _, body = self.req(*a, **kw)
        return st, json.loads(body.decode("utf-8"))

    def rows(self):
        c = sqlite3.connect(self.db)
        c.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in c.execute("SELECT * FROM error_log ORDER BY id")]
        finally:
            c.close()

    def quiet(self, fn):
        return self.stderr_of(fn)[0]

    def record(self, code="ABC234", exc=None):
        return self.quiet(lambda: self.store.errors.record("POST", "/api/exclude", exc or RuntimeError(), code))


class RecordTest(Base):
    def test_error_per_route(self):
        """Een fout bij POST, GET /api/data en een statisch bestand: 500 met code,
        dezelfde code in de tabel en op stderr."""
        cases = (("POST", "/api/exclude", "/api/exclude", (self.store, "set_exclude")),
                 ("GET", "/api/data", "/api/data", (self.store, "data")),
                 ("GET", "/static/app.js", "/static/…", (app.Path, "read_bytes")))
        for method, path, route, (obj, name) in cases:
            with self.subTest(path=path), mock.patch.object(obj, name, boom(RuntimeError(SECRET))):
                (st, res), err = self.stderr_of(lambda: self.json_req(method, path, body=b'{"uid": "t1"}'))
                code = self.assert_500(st, res)
                row = self.rows()[-1]
                self.assertEqual((row["code"], row["method"], row["route"], row["error_type"], row["message"]),
                                 (code, method, route, "RuntimeError", ""))
                self.assertRegex(row["at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
                self.assertEqual(row["version"], "%s · %s" % (app.app_version.VERSION, app._code_hash()[:12]))
                self.assertIn("FinApp: onverwachte fout %s bij %s %s (%s, versie %s)\nRuntimeError\n"
                              % (code, method, route, row["at"], row["version"]), err)
        self.ok("/api/exclude", {"uid": "t1", "exclude": True})        # daarna werkt alles weer

    def test_route_label(self):
        for path, label in (("/api/exclude", "/api/exclude"), ("/api/errors", "/api/errors"),
                            ("/api/backup", "/api/backup"), ("/", "/"), ("/index.html", "/"),
                            ("/static/" + SECRET + ".js", "/static/…"), ("/api/exclude/" + SECRET, "(onbekend pad)"),
                            ("/" + SECRET, "(onbekend pad)"), ("", "(onbekend pad)")):
            with self.subTest(path=path):
                self.assertEqual(app._route_label(path), label)

    def test_known_messages(self):
        for exc, msg in ((sqlite3.OperationalError("database is locked"), "De database was bezet"),
                         (sqlite3.OperationalError("database or disk is full"), "De schijf of de database is vol"),
                         (sqlite3.DatabaseError("database disk image is malformed"), "De database is beschadigd"),
                         (sqlite3.OperationalError("no such table: " + SECRET), ""),
                         (OSError(28, "No space left on device", "/data/" + SECRET), "ENOSPC"),
                         (OSError(SECRET), ""), (ValueError(SECRET), "")):
            with self.subTest(exc=repr(exc)):
                self.assertEqual(app._known_message(exc), msg)

    def test_privacy(self):
        """Een herkenbare waarde in body, wachtwoord, Cookie, X-Filename, querystring,
        pad en in de tekst van de fout en van een onderliggende fout staat niet in
        tabel, stderr of antwoord; stderr bestaat alleen uit type en plekken."""
        _, port = self.serve(auth=("gebruiker", "pw-" + SECRET))
        login = {"Authorization": "Basic " + base64.b64encode(("gebruiker:pw-" + SECRET).encode()).decode(),
                 "Cookie": "sessie=" + SECRET, "X-Filename": SECRET}

        def chained(*a, **kw):
            try:
                raise ValueError("binnen " + SECRET)
            except ValueError as e:
                raise KeyError("buiten " + SECRET) from e

        def run():
            with mock.patch.object(self.store, "set_exclude", chained):
                a = self.req("POST", "/api/exclude?iban=" + SECRET, login, json.dumps({"uid": SECRET}).encode(),
                             port=port)
            # bij een onbekend pad kan alleen het voorbereiden gooien
            with mock.patch.object(self.srv.RequestHandlerClass, "_prepare", boom(RuntimeError(SECRET))):
                b = self.req("GET", "/" + SECRET + "?q=" + SECRET, {"Cookie": "sessie=" + SECRET})
            return [a, b]
        out, err = self.stderr_of(run)
        self.assertEqual([st for st, _, _ in out], [500, 500])
        self.assertEqual([(r["route"], r["error_type"]) for r in self.rows()],
                         [("/api/exclude", "KeyError"), ("(onbekend pad)", "RuntimeError")])
        self.assertNotIn(SECRET, json.dumps(self.rows()) + repr(out))
        self.assert_safe(err)
        self.assertLess(err.index("ValueError\n"), err.index("Daarvoor:\nKeyError\n"))



class EmergencyTest(Base):
    """Het noodantwoord, en wat er gebeurt als versturen of loggen misgaat."""

    def test_preparing_fails(self):
        cases = (("geen JSON", "POST", "/api/exclude", {}, [(self.store, "set_exclude", lambda *a: object())]),
                 ("gzip", "GET", "/static/app.js", {"Accept-Encoding": "gzip"}, [(app, "_gzip", boom(OSError()))]),
                 ("record gooit", "POST", "/api/exclude", {}, [(self.store, "set_exclude", boom(RuntimeError())),
                                                                (self.store.errors, "record", boom(RuntimeError()))]))
        for name, method, path, headers, patches in cases:
            with self.subTest(name), contextlib.ExitStack() as stack:
                for obj, attr, repl in patches:
                    stack.enter_context(mock.patch.object(obj, attr, repl))
                st, hdrs, body = self.quiet(lambda: self.req(method, path, headers, b'{"uid": "t1"}'))
                self.assert_500(st, json.loads(body.decode("utf-8")))
                self.assertNotIn("Content-Encoding", hdrs)
                self.assertIn("frame-ancestors 'none'", hdrs["Content-Security-Policy"])
        self.assertEqual(len(self.rows()), 2)          # zonder het geval waarin record gooit

    def test_preparing_a_refusal_fails(self):
        srv, port = self.serve(auth=("gebruiker", "geheim"))
        for name, handler, p, finapp in (("403", self.srv.RequestHandlerClass, self.port, False),
                                         ("401", srv.RequestHandlerClass, port, True)):
            with self.subTest(name), mock.patch.object(handler, "_prepare", boom(RuntimeError(SECRET))):
                (st, res), err = self.stderr_of(lambda: self.json_req("POST", "/api/exclude?q=" + SECRET,
                                                                     body=b'{"uid": "t1"}', port=p, finapp=finapp))
                code = self.assert_500(st, res)
                self.assert_safe(err)
                self.assertIn("FinApp: onverwachte fout %s bij POST (onbekend pad) (" % code, err)
        self.assertEqual([r["route"] for r in self.rows()], ["(onbekend pad)"] * 2)

    def test_no_second_response(self):
        """Een fout tijdens het versturen wordt vastgelegd, zonder (tweede) antwoord;
        een verbroken verbinding bij lezen of versturen, ook bij 401 en 403, niet."""
        srv, port = self.serve(auth=("gebruiker", "geheim"))
        h, h_auth = self.srv.RequestHandlerClass, srv.RequestHandlerClass
        cases = (("schrijven", h, "_security_headers", RuntimeError(), self.port, True, 1),
                 ("lezen", h, "_read_body", ConnectionResetError(), self.port, True, 0),
                 ("versturen", h, "_security_headers", BrokenPipeError(), self.port, True, 0),
                 ("403", h, "_security_headers", BrokenPipeError(), self.port, False, 0),
                 ("401", h_auth, "_security_headers", BrokenPipeError(), port, True, 0))
        for name, obj, attr, exc, p, finapp, logged in cases:
            before = len(self.rows())
            with self.subTest(name), mock.patch.object(obj, attr, boom(exc)):
                st, _, _ = self.quiet(lambda: self.req("POST", "/api/exclude", None, b'{"uid": "t1"}',
                                                       port=p, finapp=finapp))
                self.assertIsNone(st)
                self.assertEqual(len(self.rows()) - before, logged)


class LogTest(Base):
    """De grens van 200, Wissen, en de route /api/errors."""

    def test_cap(self):
        for n, expected in ((199, 199), (200, 200), (201, 200), (205, 200)):
            with self.subTest(n=n):
                self.store.errors.clear(self.store.gen_token)
                for i in range(n):
                    self.record("C%05d" % i)
                codes = [r["code"] for r in self.rows()]
                self.assertEqual(codes, ["C%05d" % i for i in range(n - expected, n)])

    def test_cap_with_threads(self):
        barrier = threading.Barrier(8, timeout=WAIT)
        failed = []

        def work():
            try:
                barrier.wait()
                for _ in range(30):
                    self.store.errors.record("POST", "/api/exclude", RuntimeError())
            except BaseException as e:
                failed.append(e)
        threads = [threading.Thread(target=work) for _ in range(8)]
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            for t in threads:
                t.start()
            for t in threads:
                t.join(WAIT)
        self.assertFalse(any(t.is_alive() for t in threads))
        self.assertEqual(failed, [])
        self.assertNotIn("niet in het foutenlog bewaard", err.getvalue())
        self.assertEqual(err.getvalue().count("FinApp: onverwachte fout "), 240)
        self.assertEqual(len(self.rows()), 200)

    def test_list_and_clear(self):
        for code in ("AAAAAA", "BBBBBB"):
            self.record(code)
        st, res = self.json_req("GET", "/api/errors")
        self.assertEqual((st, res["max"], [e["code"] for e in res["errors"]]), (200, 200, ["BBBBBB", "AAAAAA"]))
        self.assertEqual(sorted(res["errors"][0]), ["at", "code", "error_type", "id", "message", "method",
                                                    "route", "traceback", "version"])
        clear = json.dumps({"action": "clear"}).encode()
        self.assertEqual(self.json_req("POST", "/api/errors", body=clear, finapp=False)[0], 403)
        self.assertEqual(self.json_req("POST", "/api/errors", body=b'{"action": "wis"}')[0], 400)
        self.assertEqual(len(self.rows()), 2)
        self.assertEqual(self.json_req("POST", "/api/errors", body=clear), (200, {"ok": True}))
        self.assertEqual(self.json_req("GET", "/api/errors"),
                         (200, {"errors": [], "max": 200, "generation": self.store.gen_token}))

    def test_token_hoort_bij_de_lijst(self):
        """#17: wisselt de generatie na het lezen, dan geeft het antwoord het token van tijdens het lezen."""
        before, run = self.store.gen_token, self.store.errors._run

        def then_switch(fn):
            res = run(fn)
            self.store.new_generation()
            return res
        with mock.patch.object(self.store.errors, "_run", then_switch):
            st, res = self.json_req("GET", "/api/errors")
        self.assertEqual((st, res["generation"]), (200, before))
        self.assertNotEqual(self.store.gen_token, before)

    def test_vanished_database(self):
        """Het log maakt een verdwenen database nooit als leeg bestand opnieuw aan."""
        os.unlink(self.db)
        _, err = self.stderr_of(lambda: self.store.errors.record("GET", "/api/data", RuntimeError(), "WEG234"))
        self.assertIn("FinApp: fout WEG234 niet in het foutenlog bewaard (OperationalError)", err)
        for method, body in (("GET", b""), ("POST", b'{"action": "clear"}')):
            with self.subTest(method):
                self.assert_500(*self.quiet(lambda: self.json_req(method, "/api/errors", body=body)))
        self.assertEqual(os.listdir(self.dir.name), [])

    def test_errors_in_the_log_route_only_on_stderr(self):
        with mock.patch.object(self.store.errors, "listing", boom(RuntimeError())):
            (st, res), err = self.stderr_of(lambda: self.json_req("GET", "/api/errors"))
        code = self.assert_500(st, res)
        self.assertIn("FinApp: onverwachte fout %s bij GET /api/errors (" % code, err)
        self.assertEqual(self.rows(), [])



class LockTest(Base):
    """Het log wacht nooit op Store.lock, en op SQLite en _db_lock begrensd."""

    def test_locks(self):
        for mode in ("delete", "wal"):
            with self.subTest(mode=mode):
                c = sqlite3.connect(self.db, isolation_level=None)
                self.addCleanup(c.close)
                c.execute("PRAGMA journal_mode=%s" % mode)
                self.store.errors.clear(self.store.gen_token)
                # Store.lock vast bij een andere thread: de fout komt toch in de tabel
                self.assertTrue(self.store.lock.acquire(timeout=WAIT))
                try:
                    with mock.patch.object(self.store, "set_exclude", boom(RuntimeError())):
                        st, res = self.quiet(lambda: self.send("/api/exclude", {"uid": "t1"}))
                finally:
                    self.store.lock.release()
                self.assertEqual([r["code"] for r in self.rows()], [self.assert_500(st, res)])
                # de database vergrendeld: alleen stderr, binnen de wachttijd plus marge
                c.execute("BEGIN EXCLUSIVE")
                try:
                    t0 = time.monotonic()
                    _, err = self.stderr_of(lambda: self.store.errors.record("GET", "/api/data", RuntimeError(),
                                                                             "LCK234"))
                    self.assertLess(time.monotonic() - t0, app.ErrorLog.SQLITE_TIMEOUT + 1.5)
                finally:
                    c.execute("ROLLBACK")
                self.assertIn("FinApp: fout LCK234 niet in het foutenlog bewaard (OperationalError)", err)
                self.record("NA2345")                      # na het vrijgeven weer bewaard
                self.assertEqual([r["code"] for r in self.rows()][1:], ["NA2345"])

    def test_log_lock_busy(self):
        self.assertTrue(self.store.errors._db_lock.acquire(timeout=WAIT))
        try:
            with mock.patch.object(app.ErrorLog, "LOCK_TIMEOUT", 0.05):
                _, err = self.stderr_of(lambda: self.store.errors.record("GET", "/", RuntimeError(), "BZY234"))
                (st, res), _ = self.stderr_of(lambda: self.json_req("GET", "/api/errors"))
                self.assertFalse(self.store.errors.wait_idle(0.05))
        finally:
            self.store.errors._db_lock.release()
        self.assertIn("FinApp: fout BZY234 niet in het foutenlog bewaard (FoutenlogBezet)", err)
        self.assert_500(st, res)
        self.assertEqual(self.rows(), [])


class RestoreTest(Base):
    """Het koppelvlak voor het terugzetten van een back-up (#17)."""

    def test_restoring(self):
        entered, go, waiting = threading.Event(), threading.Event(), threading.Event()
        log = self.store.errors
        connect, acquire = log._connect, log._db_lock.acquire

        def slow_connect():
            entered.set()
            go.wait(WAIT)
            return connect()

        class Lock:
            """_db_lock dat meldt wanneer wait_idle erop gaat wachten."""
            def acquire(self, timeout=-1):
                waiting.set()
                return acquire(timeout=timeout)
            release = log._db_lock.release
        self.addCleanup(self.store.restoring.clear)
        err = io.StringIO()
        with mock.patch.object(log, "_connect", slow_connect), contextlib.redirect_stderr(err):
            t1 = threading.Thread(target=log.record, args=("POST", "/api/exclude", RuntimeError(), "EERST2"))
            idle = []
            t2 = threading.Thread(target=lambda: idle.append(log.wait_idle(WAIT)))
            for t in (t1, t2):
                self.addCleanup(lambda t=t: t.ident and t.join(WAIT))   # alleen een gestarte thread
            self.addCleanup(go.set)                        # loopt vóór de joins
            t1.start()
            self.assertTrue(entered.wait(WAIT))
            self.store.restoring.set()
            with mock.patch.object(log, "_db_lock", Lock()):
                t2.start()
                self.assertTrue(waiting.wait(WAIT))        # thread 2 zit in wait_idle
                self.assertEqual(idle, [])                 # en wacht op de lopende logactie
                go.set()
                t1.join(WAIT)
                t2.join(WAIT)
        self.assertEqual(idle, [True])
        self.assertEqual([r["code"] for r in self.rows()], ["EERST2"])
        _, out = self.stderr_of(lambda: self.store.errors.record("POST", "/api/exclude", RuntimeError(), "TWEE23"))
        self.assertIn("FinApp: fout TWEE23 niet in het foutenlog bewaard (er wordt een back-up teruggezet)", out)
        self.assertEqual(len(self.rows()), 1)
        busy = (503, {"error": "Er wordt een back-up teruggezet; probeer het zo opnieuw"})
        self.assertEqual(self.json_req("GET", "/api/errors"), busy)
        self.assertEqual(self.json_req("POST", "/api/errors", body=b'{"action": "clear"}'), busy)
        _, port = self.serve(auth=("gebruiker", "geheim"))
        self.assertEqual(self.json_req("GET", "/api/errors", port=port)[0], 401)   # eerst de inlog
        self.assertEqual(len(self.rows()), 1)


if __name__ == "__main__":
    unittest.main()
