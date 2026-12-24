"""Invoerfouten en onverwachte fouten bij POST (#65, deel 1).

Een InvoerFout of ImportFout is een 400 met een melding voor de gebruiker;
elke andere uitzondering een 500 met een algemene melding, en op stderr alleen
de plekken in de code, zonder tekst van de uitzondering. Alle gegevens zijn
verzonnen.
"""
import contextlib
import http.client
import io
import json
import os
import socket
import sqlite3
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app"))

import app  # noqa: E402
import mortgage  # noqa: E402
import parsers  # noqa: E402

SECRET = "HERKENBAAR-7Q4X"     # mag nooit op stderr of in een antwoord staan


class HttpBase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.db = os.path.join(self.dir.name, "finapp.db")
        self.store = app.Store(self.db)
        c = sqlite3.connect(self.db)
        c.execute("INSERT INTO transactions (uid, source, account, date, amount, counterparty, description,"
                  " merchant_key) VALUES ('t1', 'bank', 'REK-1', '2026-03-02', -1250, 'Voorbeeld BV',"
                  " 'Factuur 12', 'VOORBEELD BV')")
        c.commit()
        c.close()
        # poort 0: het systeem kiest een vrije poort; de handler krijgt daarna
        # de echte poort, voor de controle van de Host-kop
        srv = app.Server(("127.0.0.1", 0), app.make_handler(self.store, 0))
        self.port = srv.server_address[1]
        srv.RequestHandlerClass = app.make_handler(self.store, self.port)
        self.srv = srv
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)

    def send(self, path, body=None, raw=None, lengths=None, headers=None):
        """POST met body (JSON) of raw (bytes). lengths: de kopregels
        Content-Length (standaard de echte lengte); [] stuurt er geen."""
        if raw is None:
            raw = json.dumps(body).encode("utf-8")
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(c.close)
        c.putrequest("POST", path, skip_host=True, skip_accept_encoding=True)
        c.putheader("Host", "127.0.0.1:%d" % self.port)
        c.putheader("X-FinApp", "1")
        for k, v in (headers or {}).items():
            c.putheader(k, v)
        for n in ([str(len(raw))] if lengths is None else lengths):
            c.putheader("Content-Length", n)
        c.endheaders()
        if lengths is None:
            c.send(raw)
        r = c.getresponse()
        return r.status, json.loads(r.read().decode("utf-8"))

    def ok(self, path, body):
        st, res = self.send(path, body)
        self.assertEqual(st, 200, (path, body, res))
        return res

    def bad(self, path, body=None, raw=None, status=400):
        st, res = self.send(path, body, raw=raw)
        self.assertEqual(st, status, (path, body, res))
        self.assertNotIn("Interne fout", res["error"])
        return res["error"]

    def table(self, *names):
        c = sqlite3.connect(self.db)
        try:
            return {n: c.execute("SELECT * FROM %s ORDER BY 1, 2" % n).fetchall() for n in names}
        finally:
            c.close()


class FieldTest(unittest.TestCase):
    def test_types(self):
        f = app._field
        self.assertEqual(f({"id": 12}, "id", int), 12)
        self.assertEqual(f({"id": " 12 "}, "id", int), 12)
        self.assertEqual(f({"id": app.SQLITE_INT_MAX}, "id", int), app.SQLITE_INT_MAX)
        for bad in (True, 1.5, "1e3", "", [1], {"a": 1}, app.SQLITE_INT_MAX + 1, app.SQLITE_INT_MIN - 1):
            with self.assertRaises(app.InvoerFout, msg=repr(bad)):
                f({"id": bad}, "id", int)
        self.assertEqual(f({"uids": ["a", "b"]}, "uids", list), ["a", "b"])
        with self.assertRaises(app.InvoerFout):
            f({"uids": ["a", 1]}, "uids", list)
        with self.assertRaises(app.InvoerFout):
            f({"x": True}, "x", str)
        with self.assertRaises(app.InvoerFout):
            f({"x": 1}, "x", bool)
        self.assertIs(f({"x": False}, "x", bool), False)
        self.assertEqual(f({"x": 5}, "x", (str, int)), 5)
        with self.assertRaises(app.InvoerFout):
            f({"x": True}, "x", (str, int))
        self.assertIsNone(f({}, "x", str, required=False))
        self.assertIsNone(f({"x": None}, "x", str, required=False))
        with self.assertRaises(app.InvoerFout) as cm:
            f({}, "uid", str)
        self.assertEqual(str(cm.exception), "Ongeldig verzoek: veld uid ontbreekt of is ongeldig")

    def test_invoerfout_is_a_valueerror(self):
        # bestaande 'except ValueError' in de code blijven zo werken
        self.assertTrue(issubclass(app.InvoerFout, ValueError))

    def test_cents_long_digits(self):
        for raw in ("1" * 16, "1" * 5000, "0" * 20 + "1" * 16):
            with self.assertRaises(app.InvoerFout):
                app._cents(raw)
        self.assertEqual(app._cents("0" * 20 + "12,50"), 1250)

    def test_number_and_date(self):
        for raw in ("1e400", "-1e400", "nan", "inf", "abc", ""):
            with self.assertRaises(app.InvoerFout, msg=raw):
                app._number(raw, "De rente")
        self.assertEqual(app._number("3,5%", "De rente"), 3.5)
        for raw in (123, None, "x", "2026-13-01", "1899-12-31", "2201-01-01"):
            with self.assertRaises(app.InvoerFout, msg=repr(raw)):
                app._date(raw)
        self.assertEqual(app._date("1900-01-01"), "1900-01-01")
        self.assertEqual(app._date("2200-12-31"), "2200-12-31")


class SafeTraceTest(unittest.TestCase):
    def test_no_free_text_and_only_file_names(self):
        try:
            try:
                raise ValueError("binnen " + SECRET)
            except ValueError as e:
                raise KeyError("buiten " + SECRET) from e
        except KeyError as e:
            out = app._safe_trace(e)
        self.assertNotIn(SECRET, out)
        self.assertNotIn(HERE, out)
        self.assertNotIn("/", out)
        self.assertIn("ValueError", out)
        self.assertIn("KeyError", out)
        self.assertIn("Daarvoor:", out)
        self.assertIn('File "test_invoer.py", line', out)
        # de onderliggende uitzondering staat erboven
        self.assertLess(out.index("ValueError"), out.index("KeyError"))

    def test_cycle_and_depth(self):
        a, b = ValueError("a"), KeyError("b")
        a.__context__, b.__context__ = b, a
        out = app._safe_trace(a)
        self.assertEqual(out.count("Daarvoor:"), 1)
        chain = [RuntimeError(str(i)) for i in range(10)]
        for x, y in zip(chain, chain[1:]):
            x.__cause__ = y
        self.assertEqual(app._safe_trace(chain[0]).count("Daarvoor:"), app.TRACE_MAX_CHAIN - 1)


class ValidRequestsTest(HttpBase):
    """Geldige verzoeken werken zoals voor #65, ook met lege en weggelaten
    optionele velden (regressie)."""

    def test_transactions_and_settings(self):
        self.ok("/api/categorize", {"uid": "t1", "category": "Winkelen"})
        self.ok("/api/categorize", {"uid": "t1", "category": "Winkelen", "scope": "merchant"})
        self.ok("/api/categorize", {"uid": "t1", "category": None})
        self.ok("/api/categorize", {"uid": "t1", "category": ""})
        self.ok("/api/categorize", {"uid": "t1"})
        self.ok("/api/recurring", {"key": "k1", "state": "no"})
        self.ok("/api/recurring", {"key": "k1"})
        self.ok("/api/settings", {"own_ibans": ["NL00 DEMO 0000 0000 01", ""], "own_names": ["Voorbeeld"]})
        self.assertEqual(self.store.settings()["own_ibans"], ["NL00DEMO0000000001"])
        self.ok("/api/settings", {})
        self.ok("/api/account", {"source": "bank", "account": "REK-1", "closed": True})
        self.ok("/api/account", {"source": "bank", "account": "REK-1"})
        self.ok("/api/exclude", {"uid": "t1", "exclude": True})
        self.assertEqual(self.table("tx_flags")["tx_flags"], [("t1", 1)])
        self.ok("/api/exclude", {"uid": "t1"})
        self.assertEqual(self.table("tx_flags")["tx_flags"], [])

    def test_vacations_home_labels(self):
        self.ok("/api/vacations", {"action": "add", "name": "", "start": "2026-07-01", "end": "2026-07-10"})
        self.ok("/api/vacations", {"start": "2026-08-01", "end": "2026-08-03"})
        vids = [r[0] for r in self.table("vacations")["vacations"]]
        self.assertEqual(len(vids), 2)
        self.ok("/api/vacations", {"action": "delete", "id": vids[0]})
        self.ok("/api/vacations", {"action": "delete", "id": str(vids[1])})
        self.assertEqual(self.table("vacations")["vacations"], [])
        self.ok("/api/home", {"action": "add", "name": "Teststad"})
        self.ok("/api/home", {"action": "set_learn", "learn": False})
        self.ok("/api/home", {"action": "set_learn"})
        lid = self.ok("/api/labels", {"action": "add", "name": "Voorbeeld"})["id"]
        self.ok("/api/labels", {"action": "rename", "id": lid, "name": "Ander"})
        self.assertEqual(self.ok("/api/tx_labels", {"label_id": lid, "uids": ["t1"], "action": "add"})["count"], 1)
        self.assertEqual(self.ok("/api/tx_labels", {"label_id": str(lid), "action": "remove"})["count"], 0)
        self.ok("/api/labels", {"action": "delete", "id": lid})

    def test_assets(self):
        aid = self.ok("/api/assets", {"action": "add", "name": "Spaarpot", "side": "bezit",
                                      "value": "1.000,00", "date": "2026-01-01"})["id"]
        self.ok("/api/assets", {"action": "add", "name": "Zonder waarde", "side": "schuld", "value": ""})
        self.ok("/api/assets", {"action": "add", "name": "Zonder datum", "side": "bezit", "value": "5"})
        self.ok("/api/assets", {"action": "value", "id": aid, "value": "1.250,50", "date": "2026-02-01"})
        self.ok("/api/assets", {"action": "value", "id": aid, "value": 7})
        self.ok("/api/assets", {"action": "delvalue", "id": aid, "date": "2026-02-01"})
        self.ok("/api/assets", {"action": "delete", "id": aid})

    def test_mortgage(self):
        self.ok("/api/mortgage", {"action": "add_part", "name": "", "principal": "250.000", "rate": "3,5",
                                  "start": "2023-06-01", "kind": "annuitair"})
        part = self.table("mortgage_parts")["mortgage_parts"][0]
        self.assertEqual(part[1:], ("Leningdeel", 25000000, 3.5, 360, "2023-06-01", "annuitair"))
        pid = part[0]
        self.ok("/api/mortgage", {"action": "update_part", "id": pid, "name": "Deel 1", "principal": "250000",
                                  "rate": 4, "years": "29,5", "start": "2023-06-01", "kind": "lineair"})
        self.assertEqual(self.table("mortgage_parts")["mortgage_parts"][0][4], 354)
        self.ok("/api/mortgage", {"action": "add_rate", "id": pid, "date": "2028-06-01", "rate": "4,1%"})
        self.ok("/api/mortgage", {"action": "del_rate", "id": pid, "date": "2028-06-01"})
        self.ok("/api/mortgage", {"action": "add_corr", "id": pid, "date": "2024-12-31", "balance": "240.000"})
        self.ok("/api/mortgage", {"action": "add_corr", "id": pid, "date": "2025-12-31", "balance": "0"})
        self.ok("/api/mortgage", {"action": "del_corr", "id": pid, "date": "2024-12-31"})
        self.ok("/api/mortgage", {"action": "settings", "split": True, "match": "WOONFONDS"})
        self.ok("/api/mortgage", {"action": "settings", "split": False})
        self.ok("/api/mortgage", {"action": "delete_part", "id": pid})

    def test_rules_and_imports(self):
        self.ok("/api/rules", {"action": "add", "rule": {"pattern": "voorbeeld", "category": "Winkelen"}})
        self.assertEqual(self.ok("/api/delete_import", {"id": 999}), {"deleted": 0})


class InvalidRequestsTest(HttpBase):
    """Ontbrekende velden, verkeerde typen, een array als body: 400."""

    CASES = [
        ("/api/categorize", {}), ("/api/categorize", {"uid": 5}), ("/api/categorize", {"uid": "t1", "scope": 1}),
        ("/api/recurring", {}), ("/api/recurring", {"key": "k", "state": 3}),
        ("/api/settings", {"own_ibans": "NL00"}), ("/api/settings", {"own_names": [1]}),
        ("/api/account", {}), ("/api/account", {"source": "bank", "account": 5}),
        ("/api/account", {"source": "bank", "account": "REK-1", "closed": "ja"}),
        ("/api/exclude", {}), ("/api/exclude", {"uid": ["t1"]}), ("/api/exclude", {"uid": "t1", "exclude": 1}),
        ("/api/vacations", {"action": "delete"}), ("/api/vacations", {"action": "delete", "id": [1]}),
        ("/api/vacations", {"start": 20260701, "end": "2026-07-10"}),
        ("/api/vacations", {"name": 5, "start": "2026-07-01", "end": "2026-07-10"}),
        ("/api/home", {"action": "add", "name": ["Teststad"]}), ("/api/home", {"action": "set_learn", "learn": "nee"}),
        ("/api/labels", {"action": "add", "name": 5}), ("/api/labels", {"action": "rename", "name": "x"}),
        ("/api/labels", {"action": "delete", "id": 2 ** 70}),
        ("/api/tx_labels", {"label_id": [1], "uids": [], "action": "add"}),
        ("/api/tx_labels", {"label_id": 1, "uids": "t1", "action": "add"}),
        ("/api/assets", {"action": "delete"}), ("/api/assets", {"action": "value", "id": 1}),
        ("/api/assets", {"action": "value", "id": 1, "value": "5", "date": 20260101}),
        ("/api/assets", {"action": "value", "id": 1, "value": "5", "date": "gisteren"}),
        ("/api/assets", {"action": "add", "name": "x", "side": "bezit", "value": ["5"]}),
        ("/api/mortgage", {"action": "delete_part", "id": "een"}), ("/api/mortgage", {"action": "del_rate", "id": 1}),
        ("/api/mortgage", {"action": "settings", "match": 5}),
        ("/api/delete_import", {}), ("/api/delete_import", {"id": "x"}), ("/api/delete_import", {"id": True}),
    ]

    def test_cases(self):
        for path, body in self.CASES:
            with self.subTest(path=path, body=body):
                self.bad(path, body)

    def test_array_or_scalar_body(self):
        for path in app.POST_ROUTES:
            if path == "/api/import":
                continue
            for raw in (b"[1, 2]", b"5", b'"tekst"', b"null"):
                with self.subTest(path=path, raw=raw):
                    msg = self.bad(path, raw=raw)
                    if raw != b"null":
                        self.assertEqual(msg, "Ongeldig verzoek: verwacht een JSON-object")

    def test_conversions(self):
        self.bad("/api/assets", {"action": "add", "name": "x", "side": "bezit", "value": "9" * 5000})
        self.bad("/api/settings", {"own_ibans": [1]})
        self.bad("/api/mortgage", {"action": "settings", "match": "x" * (app.MORTGAGE_MATCH_MAX + 1)})
        self.bad("/api/labels", {"action": "delete", "id": app.SQLITE_INT_MAX + 1})
        self.bad("/api/vacations", {"start": ["2026-07-01"], "end": "2026-07-10"})

    def test_unknown_route(self):
        self.assertEqual(self.send("/api/bestaat-niet", {})[0], 404)
        self.assertEqual(self.send("/api/bestaat-niet", raw=b"", lengths=[])[0], 404)


class MortgageLimitsTest(HttpBase):
    """Extreme waarden geven 400 zonder dat de database verandert (#65)."""

    TABLES = ("mortgage_parts", "mortgage_rates", "mortgage_corrections")

    def setUp(self):
        super().setUp()
        self.ok("/api/mortgage", {"action": "add_part", "name": "Deel 1", "principal": "100000", "rate": "4",
                                  "years": "30", "start": "2024-01-01", "kind": "annuitair"})
        self.pid = self.table("mortgage_parts")["mortgage_parts"][0][0]

    def part(self, **kw):
        body = {"action": "add_part", "name": "Deel", "principal": "100000", "rate": "4", "years": "30",
                "start": "2024-01-01", "kind": "annuitair"}
        body.update(kw)
        return body

    def test_extremes_change_nothing(self):
        before = self.table(*self.TABLES)
        cases = [self.part(years=y) for y in ("0", "51", "1e300", "-1", "1e400", "nan", "30,04")]
        cases += [self.part(rate=r) for r in ("-1", "20,01", "1e300", "nan")]
        cases += [self.part(principal=p) for p in ("0", "-5", "9" * 16)]
        cases += [self.part(start=d) for d in ("1899-12-31", "2201-01-01", "", "morgen")]
        cases += [dict(self.part(years="51"), action="update_part", id=self.pid)]
        cases += [{"action": "add_rate", "id": self.pid, "date": "2025-01-01", "rate": r}
                  for r in ("-0,5", "21", "1e300", "inf")]
        cases += [{"action": "add_rate", "id": self.pid, "date": d, "rate": "4"} for d in ("1899-12-31", "2201-01-01")]
        cases += [{"action": "add_corr", "id": self.pid, "date": "2025-01-01", "balance": b} for b in ("-1", "9" * 16)]
        cases += [{"action": "add_corr", "id": self.pid, "date": d, "balance": "1000"}
                  for d in ("2201-01-01", "2023-12-31")]
        for body in cases:
            with self.subTest(body=body):
                self.bad("/api/mortgage", body)
        self.assertEqual(self.table(*self.TABLES), before)

    def test_edges_are_allowed(self):
        for kw in ({"years": "1"}, {"years": "50"}, {"years": "29,5"}, {"rate": "0"}, {"rate": "20"},
                   {"start": "1900-01-01"}, {"start": "2200-12-31"}):
            with self.subTest(kw=kw):
                self.ok("/api/mortgage", self.part(**kw))
        self.ok("/api/mortgage", {"action": "add_rate", "id": self.pid, "date": "2200-12-31", "rate": "20"})
        self.ok("/api/mortgage", {"action": "add_corr", "id": self.pid, "date": "2200-12-31", "balance": "0"})
        # het laden met die randwaarden loopt niet vast
        self.assertIn("parts", self.store.data()["mortgage"])


class UnexpectedErrorTest(HttpBase):
    """Een interne ValueError of KeyError is een 500, zonder tekst van de
    uitzondering in het antwoord of op stderr."""

    def boom(self, exc):
        def f(*a, **kw):
            raise exc
        return f

    def post_capturing(self, path, body):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            st, res = self.send(path, body)
        return st, res, err.getvalue()

    def test_internal_errors_are_500(self):
        for exc in (ValueError("intern " + SECRET), KeyError(SECRET), TypeError(SECRET), IndexError(SECRET)):
            with self.subTest(exc=type(exc).__name__):
                self.store.set_exclude = self.boom(exc)
                st, res, err = self.post_capturing("/api/exclude", {"uid": "t1", "exclude": True})
                self.assertEqual(st, 500)
                self.assertEqual(res, {"error": app.UNEXPECTED_ERROR})
                self.assertIn("FinApp: onverwachte fout bij POST /api/exclude", err)
                self.assertIn(type(exc).__name__, err)
                self.assertIn('File "app.py", line', err)
                self.assertNotIn(SECRET, err)
                self.assertNotIn(SECRET, json.dumps(res))

    def test_chain_on_stderr_without_text(self):
        def f(*a, **kw):
            try:
                raise ValueError(SECRET)
            except ValueError:
                raise KeyError(SECRET)
        self.store.set_exclude = f
        st, res, err = self.post_capturing("/api/exclude", {"uid": "t1"})
        self.assertEqual(st, 500)
        self.assertIn("Daarvoor:", err)
        self.assertNotIn(SECRET, err)

    def test_request_contents_not_on_stderr(self):
        self.store.set_exclude = self.boom(RuntimeError("x"))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            st, _ = self.send("/api/exclude?iban=" + SECRET, {"uid": SECRET},
                              headers={"Cookie": "sessie=" + SECRET, "X-Filename": SECRET})
        self.assertEqual(st, 500)
        self.assertNotIn(SECRET, err.getvalue())
        self.assertIn("POST /api/exclude\n", err.getvalue())

    def test_app_keeps_working(self):
        original = self.store.set_exclude
        self.store.set_exclude = self.boom(RuntimeError("x"))
        self.assertEqual(self.post_capturing("/api/exclude", {"uid": "t1"})[0], 500)
        self.store.set_exclude = original
        self.ok("/api/exclude", {"uid": "t1", "exclude": True})


class LengthTest(HttpBase):
    """Eén lengtecontrole voor alle POST-routes, met de gevallen uit
    tests/test_own_rules.py (test_size_limit, test_missing_or_double_length)."""

    def test_bad_lengths(self):
        for path in ("/api/exclude", "/api/import", "/api/rules"):
            for lengths in (["-1"], ["abc"], ["1e3"], ["+5"], [""], ["9" * 5000], [], ["2", "2"]):
                with self.subTest(path=path, lengths=lengths[:1]):
                    st, res = self.send(path, raw=b"", lengths=lengths)
                    self.assertEqual(st, 400)
                    self.assertEqual(res["error"], "Ongeldige lengte van het verzoek")

    def test_limits(self):
        old = app.POST_MAX_BODY
        app.POST_MAX_BODY = 2000
        self.addCleanup(setattr, app, "POST_MAX_BODY", old)
        body = json.dumps({"uid": "t1", "exclude": True})
        exact = (body[:-1] + " " * (2000 - len(body)) + "}").encode("utf-8")
        self.assertEqual(len(exact), 2000)
        self.assertEqual(self.send("/api/exclude", raw=exact)[0], 200)
        st, res = self.send("/api/exclude", raw=exact + b" ")
        self.assertEqual((st, res["error"]), (413, "Verzoek te groot"))
        self.assertNotEqual(self.send("/api/import", raw=b"x" * 2000)[0], 413)
        st, res = self.send("/api/import", raw=b"x" * 2001)
        self.assertEqual((st, res["error"]), (413, "Bestand te groot"))
        # /api/rules houdt zijn eigen, kleinere grens
        st, res = self.send("/api/rules", raw=b" " * (app.RULES_MAX_BODY + 1))
        self.assertEqual(st, 413)

    def test_rules_long_length_is_413(self):
        # 9 tot 12 cijfers was bij /api/rules een 400 en is nu een 413
        self.assertEqual(self.send("/api/rules", raw=b"", lengths=["123456789"])[0], 413)

    def test_zero_length_is_an_empty_body(self):
        self.assertEqual(self.bad("/api/exclude", raw=b""), "Ongeldig verzoek: veld uid ontbreekt of is ongeldig")
        self.assertIn("Bestandstype niet herkend", self.bad("/api/import", raw=b""))

    def test_short_body_is_400(self):
        s = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        self.addCleanup(s.close)
        s.sendall(b"POST /api/exclude HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nX-FinApp: 1\r\n"
                  b"Content-Length: 40\r\n\r\n{\"uid\": \"t1\"}" % self.port)
        s.shutdown(socket.SHUT_WR)
        data = b""
        while True:
            chunk = s.recv(4096)
            if not chunk:
                break
            data += chunk
        head, _, body = data.partition(b"\r\n\r\n")
        self.assertIn(b" 400 ", head.split(b"\r\n")[0])
        self.assertEqual(json.loads(body)["error"], "Het verzoek is niet volledig ontvangen")
        self.assertEqual(self.table("tx_flags")["tx_flags"], [])


class ImportTest(HttpBase):
    def test_expected_import_errors_are_400(self):
        self.assertIn("XML kon niet worden gelezen", self.bad("/api/import", raw=b"<?xml version='1.0'?><x"))
        head = b"Datum,Omschrijving,Bedrag\n"
        msg = self.bad("/api/import", raw=head + b"01/02/2026,Winkel Voorbeeld,%s\n" % (b"9" * 20))
        self.assertIn("te groot", msg)
        msg = self.bad("/api/import", raw=head + b"01/02/2026,\"" + b"x" * 200000 + b"\",5\n")
        self.assertIn("CSV-bestand kon niet worden gelezen", msg)
        self.assertEqual(self.table("imports")["imports"], [])

    def test_parser_bug_is_500(self):
        old = parsers.detect_and_parse
        self.addCleanup(setattr, parsers, "detect_and_parse", old)

        def broken(name, data):
            raise IndexError(SECRET)
        parsers.detect_and_parse = broken
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            st, res = self.send("/api/import", raw=b"<?xml version='1.0'?><x/>",
                                headers={"X-Filename": SECRET + ".xml"})
        self.assertEqual((st, res), (500, {"error": app.UNEXPECTED_ERROR}))
        self.assertIn("IndexError", err.getvalue())
        self.assertNotIn(SECRET, err.getvalue())


class ParserLimitsTest(unittest.TestCase):
    def test_xml_amount_long_digits(self):
        for raw in ("1" * 16, "1" * 5000):
            with self.assertRaises(ValueError):
                parsers._xml_amount(raw)

    def test_amex_amount_limit(self):
        with self.assertRaises(parsers.ImportFout):
            parsers._amount("1" * 5000)
        with self.assertRaises(parsers.ImportFout):
            parsers._amount("10.000.000.000.000,00")
        self.assertEqual(parsers._amount("9.999.999.999.999,99"), parsers.CENTS_MAX - 1)


class ReviewTest(HttpBase):
    """Punten uit de review van deel 1 (#65)."""

    def part(self, **kw):
        body = {"action": "add_part", "name": "Deel", "principal": "100000", "rate": "4", "years": "30",
                "start": "2024-01-01", "kind": "annuitair"}
        body.update(kw)
        return body

    def parts(self):
        return self.table("mortgage_parts")["mortgage_parts"]

    def test_tiny_rate_is_rounded_and_loading_works(self):
        self.ok("/api/mortgage", self.part(rate="1e-14"))
        pid, rate = self.parts()[0][0], self.parts()[0][3]
        self.assertEqual(rate, 0.0)
        self.ok("/api/mortgage", {"action": "add_rate", "id": pid, "date": "2025-01-01", "rate": "1e-14"})
        self.ok("/api/mortgage", {"action": "add_rate", "id": pid, "date": "2026-01-01", "rate": "3,123456"})
        rates = self.table("mortgage_rates")["mortgage_rates"]
        self.assertEqual([r[2] for r in rates], [0.0, 3.1235])
        for kind in ("lineair", "aflossingsvrij"):
            self.ok("/api/mortgage", self.part(rate="0,00000001", kind=kind))
        d = self.store.data()           # geen ZeroDivisionError meer
        self.assertEqual(len(d["mortgage"]["parts"]), 3)

    def test_rate_zero_schedule(self):
        self.ok("/api/mortgage", self.part(rate="0", principal="1200", years="1"))
        d = self.store.data(today="2025-06-30")
        part = d["mortgage"]["parts"][0]
        self.assertEqual(part["balance_now"], 0)

    def test_extreme_years(self):
        for years in ("1e308", "-1e308", "1e309", 1e308, 0, "0", "0,0"):
            with self.subTest(years=years):
                self.bad("/api/mortgage", self.part(years=years))
        self.assertEqual(self.parts(), [])

    def test_numeric_zero_is_not_the_default(self):
        self.bad("/api/mortgage", self.part(years=0))
        self.ok("/api/mortgage", self.part(years=""))
        self.ok("/api/mortgage", self.part(years=None))
        pid = self.parts()[0][0]
        self.assertEqual([p[4] for p in self.parts()], [360, 360])
        self.bad("/api/mortgage", dict(self.part(years=0), action="update_part", id=pid))
        self.assertEqual(self.parts()[0][4], 360)

    def test_historic_part_stays_editable(self):
        c = sqlite3.connect(self.db)
        c.execute("INSERT INTO mortgage_parts (name, principal, rate, term_months, start, kind) VALUES "
                  "('Oud', 5000000, 25.0, 6, '1890-01-01', 'annuitair')")
        c.execute("INSERT INTO mortgage_parts (name, principal, rate, term_months, start, kind) VALUES "
                  "('Lang', 5000000, 4.0, 612, '2020-01-01', 'lineair')")
        c.commit()
        c.close()
        old, lang = self.parts()
        # zoals het formulier ze terugstuurt: term_months / 12 en de rente als tekst
        body = {"action": "update_part", "id": old[0], "name": "Oud deel", "principal": "50.000",
                "rate": "25", "years": str(6 / 12), "start": "1890-01-01", "kind": "annuitair"}
        self.ok("/api/mortgage", body)
        self.assertEqual(self.parts()[0][1:], ("Oud deel", 5000000, 25.0, 6, "1890-01-01", "annuitair"))
        self.ok("/api/mortgage", {"action": "update_part", "id": lang[0], "name": "Lang deel", "principal": "50000",
                                  "rate": "4", "years": str(612 / 12), "start": "2020-01-01", "kind": "lineair"})
        self.assertEqual(self.parts()[1][4], 612)
        # een gewijzigd veld moet wel binnen de grenzen vallen
        before = self.parts()
        for change in ({"years": "0,75"}, {"years": "60"}, {"rate": "26"}, {"start": "1890-02-01"}):
            with self.subTest(change=change):
                self.bad("/api/mortgage", dict(body, **change))
        self.assertEqual(self.parts(), before)
        # binnen de grenzen gewijzigd mag
        self.ok("/api/mortgage", dict(body, years="1", rate="5", start="2024-01-01"))
        self.assertEqual(self.parts()[0][3:6], (5.0, 12, "2024-01-01"))

    def test_mortgage_match_is_literal(self):
        """Sinds #104 is het hypotheekpatroon letterlijk: wat eerder een regexfout gaf, wordt nu
        gewoon bewaard; te lang of geen tekst is een 400."""
        for pat in ("a{4294967296}", "(" * 300, "[", "a{" + "9" * 400 + "}"):
            with self.subTest(pat=pat[:15]):
                self.ok("/api/mortgage", {"action": "settings", "match": pat})
                self.assertEqual(self.store.settings()["mortgage_match"], pat)
        too_long = "a{" + "9" * 5000 + "}"
        self.assertIn("hooguit", self.bad("/api/mortgage", {"action": "settings", "match": too_long}))
        self.assertIn("veld match", self.bad("/api/mortgage", {"action": "settings", "match": 5}))

    def test_xml_unknown_encoding_and_amex_superscript(self):
        msg = self.bad("/api/import", raw=b'<?xml version="1.0" encoding="bogus"?><Document/>')
        self.assertIn("tekencodering", msg)
        head = "Datum,Omschrijving,Bedrag\n"
        for amount in ("1²", "12,3²", "¹²"):
            with self.subTest(amount=amount):
                raw = (head + '01/02/2026,Winkel Voorbeeld,"%s"\n' % amount).encode("utf-8")
                self.assertIn("niet eenduidig", self.bad("/api/import", raw=raw))
        self.assertEqual(parsers.camt_balances(b'<?xml version="1.0" encoding="bogus"?><a/>'), [])

    def test_missing_part_is_refused(self):
        """Hercontrole: een leningdeel dat niet (meer) bestaat, geeft een 400 in plaats van 'gelukt'."""
        self.ok("/api/mortgage", self.part(name="Blijft"))
        self.ok("/api/mortgage", self.part(name="Weg"))
        keep, gone = [p[0] for p in self.parts()]
        self.ok("/api/mortgage", {"action": "add_rate", "id": gone, "date": "2025-01-01", "rate": "3"})
        self.ok("/api/mortgage", {"action": "delete_part", "id": gone})    # intussen verwijderd
        names = ("mortgage_parts", "mortgage_rates", "mortgage_corrections")
        before = self.table(*names)
        self.assertEqual([p[0] for p in before["mortgage_parts"]], [keep])
        for pid in (gone, 999):
            for body in (dict(self.part(name="Nieuw"), action="update_part", id=pid),
                         {"action": "delete_part", "id": pid},
                         {"action": "add_rate", "id": pid, "date": "2025-06-01", "rate": "3"},
                         {"action": "add_corr", "id": pid, "date": "2025-06-30", "balance": "5000"}):
                with self.subTest(pid=pid, action=body["action"]):
                    self.assertEqual(self.bad("/api/mortgage", body), app.PART_GONE)
        self.assertEqual(self.table(*names), before)
        # het bestaande deel blijft gewoon te wijzigen
        self.ok("/api/mortgage", {"action": "add_rate", "id": keep, "date": "2025-06-01", "rate": "3"})
        self.ok("/api/mortgage", dict(self.part(name="Gewijzigd"), action="update_part", id=keep))
        self.assertEqual(self.parts()[0][1], "Gewijzigd")

    def test_stored_tiny_rate_counts_as_zero(self):
        """Hercontrole: een rente als 1e-14 die al in de database staat (buiten de
        invoercontrole om) geeft 1 + i == 1; het schema moet dan gelijk zijn aan rente 0."""
        c = sqlite3.connect(self.db)
        for name, kind, rate in (("Klein", "annuitair", 1e-14), ("Nul", "annuitair", 0.0),
                                 ("Klein lin", "lineair", 1e-14), ("Nul lin", "lineair", 0.0)):
            pid = c.execute("INSERT INTO mortgage_parts (name, principal, rate, term_months, start, kind) "
                            "VALUES (?, 12000000, ?, 360, '2024-01-01', ?)", (name, rate, kind)).lastrowid
            c.execute("INSERT INTO mortgage_rates (part_id, date, rate) VALUES (?, '2025-01-01', ?)", (pid, rate))
        c.commit()

        def same_as_zero():
            d = self.store.data(today="2026-06-30")["mortgage"]["parts"]
            skip = ("id", "name", "rate", "rates", "rate_now")
            strip = [{k: v for k, v in p.items() if k not in skip} for p in d]
            self.assertEqual(strip[0], strip[1])
            self.assertEqual(strip[2], strip[3])
            rows = {r["name"]: dict(r) for r in d}
            for tiny, zero in (("Klein", "Nul"), ("Klein lin", "Nul lin")):
                sched = mortgage.schedule(rows[tiny], [{"date": "2025-01-01", "rate": 1e-14}])
                self.assertEqual(sched, mortgage.schedule(rows[zero], [{"date": "2025-01-01", "rate": 0.0}]))
            return d

        same_as_zero()
        # een lineair deel dat annuitair wordt
        c.execute("UPDATE mortgage_parts SET kind='annuitair' WHERE kind='lineair'")
        c.commit()
        c.close()
        d = same_as_zero()
        self.assertEqual(d[0]["payment_now"], 12000000 // 360)

    def test_xml_multibyte_encoding(self):
        """Hercontrole: shift_jis geeft in ElementTree een ValueError, geen ParseError."""
        raw = b'<?xml version="1.0" encoding="shift_jis"?><Document/>'
        before = self.table("transactions", "imports")
        self.assertIn("tekencodering", self.bad("/api/import", raw=raw))
        with self.assertRaises(parsers.ImportFout):
            parsers.parse_camt053(raw)
        self.assertEqual(parsers.camt_balances(raw), [])
        self.assertEqual(self.table("transactions", "imports"), before)

    def test_leading_zeros(self):
        self.assertEqual(app._cents("0" * 5000 + "12"), 1200)
        self.assertEqual(parsers._xml_amount("0" * 5000 + "12"), 1200)
        self.assertEqual(parsers._amount("0" * 5000 + "12"), 1200)
        self.ok("/api/assets", {"action": "add", "name": "Nullen", "side": "bezit", "value": "0" * 5000 + "12"})
        self.assertEqual(self.table("valuations")["valuations"][0][2], 1200)

    def test_post_max_body(self):
        self.assertEqual(app.POST_MAX_BODY, 50 * 1024 * 1024)
        st, res = self.send("/api/exclude", raw=b"", lengths=[str(app.POST_MAX_BODY + 1)])
        self.assertEqual((st, res["error"]), (413, "Verzoek te groot"))
        st, res = self.send("/api/import", raw=b"", lengths=[str(app.POST_MAX_BODY + 1)])
        self.assertEqual((st, res["error"]), (413, "Bestand te groot"))
        # precies de grens wordt gelezen: met te weinig bytes is het een 400, geen 413
        st, res = self.raw_post(b"Content-Length: %d\r\n" % app.POST_MAX_BODY, b"{}")
        self.assertEqual(st, 400)
        self.assertEqual(res["error"], "Het verzoek is niet volledig ontvangen")

    def raw_post(self, extra_headers, body, path=b"/api/exclude"):
        """Een POST over een eigen socket; daarna wordt de schrijfkant gesloten."""
        s = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        self.addCleanup(s.close)
        s.sendall(b"POST " + path + b" HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nX-FinApp: 1\r\n" % self.port
                  + extra_headers + b"\r\n" + body)
        s.shutdown(socket.SHUT_WR)
        data = b""
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            data += chunk
        head, _, rest = data.partition(b"\r\n\r\n")
        return int(head.split(b" ")[1]), json.loads(rest)

    def test_transfer_encoding_is_refused(self):
        for extra in (b"Transfer-Encoding: chunked\r\n",
                      b"Transfer-Encoding: chunked\r\nContent-Length: 2\r\n"):
            with self.subTest(extra=extra):
                st, res = self.raw_post(extra, b"2\r\n{}\r\n0\r\n\r\n")
                self.assertEqual(st, 400)
                self.assertIn("Transfer-Encoding", res["error"])
        self.assertEqual(self.table("tx_flags")["tx_flags"], [])

    def test_refused_request_closes_the_connection(self):
        # met HTTP/1.1 blijft een verbinding anders open, en zou de ongelezen
        # body als volgend verzoek worden gelezen
        self.srv.RequestHandlerClass.protocol_version = "HTTP/1.1"
        smuggled = b"POST /api/exclude HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nX-FinApp: 1\r\n" \
                   b"Content-Length: 30\r\n\r\n{\"uid\": \"t1\", \"exclude\": true}" % self.port
        cases = [b"Content-Length: abc\r\n", b"Transfer-Encoding: chunked\r\n",
                 b"Content-Length: %d\r\n" % (app.POST_MAX_BODY + 1)]
        for extra in cases:
            with self.subTest(extra=extra):
                s = socket.create_connection(("127.0.0.1", self.port), timeout=10)
                self.addCleanup(s.close)
                s.sendall(b"POST /api/exclude HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nX-FinApp: 1\r\n" % self.port
                          + extra + b"\r\n" + smuggled)
                data = b""
                while True:
                    chunk = s.recv(65536)
                    if not chunk:
                        break       # de server sloot de verbinding
                    data += chunk
                self.assertEqual(data.count(b"HTTP/1.1 "), 1)
        for path, headers in ((b"/api/bestaat-niet", b""), (b"/api/exclude", b"")):
            s = socket.create_connection(("127.0.0.1", self.port), timeout=10)
            self.addCleanup(s.close)
            first = b"POST " + path + b" HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n" % self.port
            if path == b"/api/bestaat-niet":
                first += b"X-FinApp: 1\r\n"
            s.sendall(first + b"Content-Length: %d\r\n\r\n" % len(smuggled) + smuggled)
            data = b""
            while True:
                chunk = s.recv(65536)
                if not chunk:
                    break
                data += chunk
            self.assertEqual(data.count(b"HTTP/1.1 "), 1, path)
        self.assertEqual(self.table("tx_flags")["tx_flags"], [])

    def test_connection_lost_while_reading(self):
        H = self.srv.RequestHandlerClass

        def lost(self, path):
            raise ConnectionResetError("weg")
        H._read_body = lost
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            with self.assertRaises((http.client.RemoteDisconnected, ConnectionError)):
                self.send("/api/exclude", {"uid": "t1"})
        self.assertNotIn("onverwachte fout", err.getvalue())
        self.assertEqual(err.getvalue(), "")


class SafeTraceReviewTest(unittest.TestCase):
    def test_syntax_error_key_error_and_notes(self):
        path = os.path.join(HERE, "geheim", SECRET + ".py")
        try:
            compile("x = '%s' +\n" % SECRET, path, "exec")
        except SyntaxError as e:
            out = app._safe_trace(e)
        self.assertTrue(out.startswith("SyntaxError"))
        self.assertNotIn(SECRET, out)
        self.assertNotIn(HERE, out)
        try:
            {}[SECRET]
        except KeyError as e:
            e.__notes__ = ["notitie " + SECRET]
            out = app._safe_trace(e)
        self.assertTrue(out.startswith("KeyError"))
        self.assertNotIn(SECRET, out)
        self.assertNotIn("notitie", out)


if __name__ == "__main__":
    unittest.main()
