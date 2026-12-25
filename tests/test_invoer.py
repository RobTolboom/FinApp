"""Invoerfouten en onverwachte fouten bij POST (#65, deel 1).

Een InvoerFout of ImportFout is een 400 met een melding voor de gebruiker;
elke andere uitzondering een 500 met een foutcode, en op stderr alleen type en
plekken in de code (verder in test_foutenlog.py). Alle gegevens zijn verzonnen.
"""
import contextlib
import http.client
import io
import json
import os
import re
import socket
import sqlite3
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app"))

import app  # noqa: E402
import parsers  # noqa: E402

SECRET = "HERKENBAAR-7Q4X"     # mag nooit op stderr of in een antwoord staan

# stderr bij een onverwachte fout bestaat alleen uit zulke regels (optie B);
# een ResourceWarning van Python 3.13+ (#126) valt erbuiten
TRACE_LINE = (r'^(FinApp: onverwachte fout [A-Z2-9]{6} bij (GET|POST) '
              r'(/api/[a-z_]+|/|/static/…|\(onbekend pad\)) \(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ, versie [^()]+\)'
              r'|[A-Za-z]+'
              r'|  File "[a-z_]+\.py", line \d+, in [A-Za-z_<>]+|Daarvoor:|)$')
ERROR_RESPONSE = (r'^Er ging iets mis op de server \(foutcode ([A-Z2-9]{6})\)\. Kijk voor meer informatie '
                  r'onder Instellingen → Foutenlog\.$')


def own_lines(err):
    """stderr zonder de meldingen van een ResourceWarning (#126): de regel met
    de waarschuwing en de bronregel eronder."""
    out = []
    for line in err.split("\n"):
        if "ResourceWarning" in line or (line.startswith("  ") and not line.startswith('  File "')):
            continue
        out.append(line)
    return "\n".join(out)


PART = {"action": "add_part", "name": "Deel", "principal": "1000", "rate": "4", "start": "2024-01-01",
        "kind": "annuitair"}
MORTGAGE = ("mortgage_parts", "mortgage_rates", "mortgage_corrections")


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
        """POST met body (JSON) of raw (bytes). Met lengths (de kopregels
        Content-Length; [] is geen) wordt de body niet verstuurd."""
        if raw is None:
            raw = json.dumps(body).encode("utf-8")
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(c.close)
        c.putrequest("POST", path, skip_host=True, skip_accept_encoding=True)
        c.putheader("Host", "127.0.0.1:%d" % self.port)
        c.putheader("X-FinApp", "1")
        c.putheader("X-FinApp-Generation", self.store.gen_token)
        for k, v in (headers or {}).items():
            c.putheader(k, v)
        for n in ([str(len(raw))] if lengths is None else lengths):
            c.putheader("Content-Length", n)
        c.endheaders()
        if lengths is None:
            c.send(raw)
        r = c.getresponse()
        return r.status, json.loads(r.read().decode("utf-8"))

    def raw(self, request, path=b"/api/exclude", finapp=True, close=True):
        """Een POST over een eigen socket; leest tot de server de verbinding sluit."""
        s = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        self.addCleanup(s.close)
        s.sendall(b"POST " + path + b" HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n" % self.port
                  + (b"X-FinApp: 1\r\nX-FinApp-Generation: %s\r\n" % self.store.gen_token.encode()
                     if finapp else b"") + request)
        if close:
            s.shutdown(socket.SHUT_WR)
        data = b""
        while True:
            chunk = s.recv(65536)
            if not chunk:
                return data
            data += chunk

    def ok(self, path, body):
        st, res = self.send(path, body)
        self.assertEqual(st, 200, (path, body, res))
        return res

    def bad(self, path, body=None, raw=None):
        st, res = self.send(path, body, raw=raw)
        self.assertEqual(st, 400, (path, body, res))
        return res["error"]

    def table(self, *names):
        c = sqlite3.connect(self.db)
        try:
            return {n: c.execute("SELECT * FROM %s ORDER BY 1, 2" % n).fetchall() for n in names}
        finally:
            c.close()

    def stderr_of(self, fn):
        """Het resultaat van fn() en alles wat op stderr kwam, ongefilterd."""
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            res = fn()
        return res, err.getvalue()

    def assert_safe(self, err):
        """Het geheim nergens op stderr; de regels van FinApp alleen type en plekken."""
        self.assertNotIn(SECRET, err)
        for line in own_lines(err).rstrip("\n").split("\n"):
            self.assertRegex(line, TRACE_LINE)

    def assert_500(self, st, res):
        """Het noodantwoord; geeft de foutcode."""
        self.assertEqual((st, sorted(res)), (500, ["code", "error"]), res)
        m = re.match(ERROR_RESPONSE, res["error"])
        self.assertTrue(m and m.group(1) == res["code"], res)
        return res["code"]


class FieldTest(unittest.TestCase):
    def test_field(self):
        f = app._field
        self.assertEqual(f({"id": " 12 "}, "id", int), 12)
        self.assertEqual(f({"id": app.SQLITE_INT_MAX}, "id", int), app.SQLITE_INT_MAX)
        for bad in (True, 1.5, "1e3", "", [1], app.SQLITE_INT_MAX + 1, app.SQLITE_INT_MIN - 1):
            with self.assertRaises(app.InvoerFout, msg=repr(bad)):
                f({"id": bad}, "id", int)
        self.assertEqual(f({"uids": ["a"]}, "uids", list), ["a"])
        for kind, bad in ((list, ["a", 1]), (str, True), (bool, 1), ((str, int), True)):
            with self.assertRaises(app.InvoerFout, msg=repr(bad)):
                f({"x": bad}, "x", kind)
        self.assertIs(f({"x": False}, "x", bool), False)
        self.assertIsNone(f({"x": None}, "x", str, required=False))
        with self.assertRaises(app.InvoerFout) as cm:
            f({}, "uid", str)
        self.assertEqual(str(cm.exception), "Ongeldig verzoek: veld uid ontbreekt of is ongeldig")

    def test_amounts(self):
        for raw in ("1" * 16, "9" * 5000, "0" * 20 + "1" * 16):
            with self.assertRaises(app.InvoerFout):
                app._cents(raw)
        self.assertEqual(app._cents("0" * 5000 + "12,50"), 1250)
        self.assertEqual(parsers._xml_amount("0" * 5000 + "12"), 1200)
        with self.assertRaises(ValueError):
            parsers._xml_amount("1" * 16)
        self.assertEqual(parsers._amount("0" * 5000 + "12"), 1200)
        self.assertEqual(parsers._amount("9.999.999.999.999,99"), parsers.CENTS_MAX - 1)
        for raw in ("1" * 5000, "10.000.000.000.000,00"):
            with self.assertRaises(parsers.ImportFout):
                parsers._amount(raw)


class ValidRequestsTest(HttpBase):
    """Geldige verzoeken hebben hetzelfde effect als vóór #65."""

    def test_transactions_and_settings(self):
        self.ok("/api/categorize", {"uid": "t1", "category": "Winkelen", "scope": "merchant"})
        self.ok("/api/categorize", {"uid": "t1", "category": "Boodschappen"})
        self.assertEqual(self.table("merchant_rules", "tx_overrides"),
                         {"merchant_rules": [("VOORBEELD BV", "Winkelen")], "tx_overrides": [("t1", "Boodschappen")]})
        self.ok("/api/recurring", {"key": "k1", "state": "no"})
        self.assertEqual(self.table("recurring_overrides")["recurring_overrides"], [("k1", "no")])
        self.ok("/api/recurring", {"key": "k1"})
        self.assertEqual(self.table("recurring_overrides")["recurring_overrides"], [])
        self.ok("/api/settings", {"own_ibans": ["NL00 DEMO 0000 0000 01", ""], "own_names": ["Voorbeeld"]})
        self.assertEqual(self.store.settings()["own_ibans"], ["NL00DEMO0000000001"])
        self.ok("/api/account", {"source": "bank", "account": "REK-1", "closed": True})
        self.assertEqual(self.store.settings()["closed_accounts"], [["bank", "REK-1"]])
        self.ok("/api/exclude", {"uid": "t1", "exclude": True})
        self.assertEqual(self.table("tx_flags")["tx_flags"], [("t1", 1)])
        self.ok("/api/exclude", {"uid": "t1"})
        self.assertEqual(self.table("tx_flags")["tx_flags"], [])

    def test_vacations_labels_assets(self):
        self.ok("/api/vacations", {"name": "", "start": "2026-07-01", "end": "2026-07-10"})
        vid, name = self.table("vacations")["vacations"][0][:2]
        self.assertEqual(name, "Vakantie")
        self.ok("/api/vacations", {"action": "delete", "id": str(vid)})
        self.assertEqual(self.table("vacations")["vacations"], [])
        self.ok("/api/home", {"action": "set_learn", "learn": False})
        self.assertIs(self.store.settings()["home_learn"], False)
        lid = self.ok("/api/labels", {"action": "add", "name": "Voorbeeld"})["id"]
        self.assertEqual(self.ok("/api/tx_labels", {"label_id": str(lid), "uids": ["t1"], "action": "add"})["count"], 1)
        aid = self.ok("/api/assets", {"action": "add", "name": "Spaarpot", "side": "bezit", "value": "",
                                      "date": "2026-01-01"})["id"]
        self.ok("/api/assets", {"action": "value", "id": aid, "value": "1.250,50", "date": "2026-02-01"})
        self.assertEqual(self.table("valuations")["valuations"], [(aid, "2026-02-01", 125050)])
        self.assertEqual(self.ok("/api/delete_import", {"id": 999}), {"deleted": 0})

    def test_mortgage(self):
        self.ok("/api/mortgage", {"action": "add_part", "name": "", "principal": "250.000", "rate": " 3,5 % ",
                                  "start": "2023-06-01", "kind": "annuitair"})
        part = self.table("mortgage_parts")["mortgage_parts"][0]
        self.assertEqual(part[1:], ("Leningdeel", 25000000, 3.5, 360, "2023-06-01", "annuitair"))
        pid = part[0]
        self.ok("/api/mortgage", {"action": "update_part", "id": pid, "name": "Deel 1", "principal": "250000",
                                  "rate": 4, "years": "29,5", "start": "2023-06-01", "kind": "lineair"})
        self.assertEqual(self.table("mortgage_parts")["mortgage_parts"][0][3:5], (4.0, 354))
        self.ok("/api/mortgage", {"action": "add_rate", "id": pid, "date": "2028-06-01", "rate": "4,1%"})
        self.ok("/api/mortgage", {"action": "add_corr", "id": pid, "date": "2024-12-31", "balance": "240.000"})
        self.assertEqual(self.table("mortgage_rates", "mortgage_corrections"),
                         {"mortgage_rates": [(pid, "2028-06-01", 4.1)],
                          "mortgage_corrections": [(pid, "2024-12-31", 24000000)]})
        self.ok("/api/mortgage", {"action": "settings", "split": True, "match": "WOONFONDS"})
        st = self.store.settings()
        self.assertEqual((st["mortgage_split"], st["mortgage_match"]), (True, "WOONFONDS"))
        self.ok("/api/mortgage", {"action": "settings"})
        self.assertIs(self.store.settings()["mortgage_split"], False)

    def test_mortgage_edges(self):
        """De randen van de grenzen (#65, deel 1B) worden opgeslagen; de rente op 4 decimalen."""
        for change in ({"years": "1"}, {"years": "50"}, {"years": ""}, {"rate": "0"}, {"rate": "20"},
                       {"rate": "3,123456"}, {"start": "1900-01-01"}, {"start": "2200-12-31"}):
            self.ok("/api/mortgage", dict(PART, **change))
        parts = self.table("mortgage_parts")["mortgage_parts"]
        self.assertEqual([p[3:6] for p in parts], [
            (4.0, 12, "2024-01-01"), (4.0, 600, "2024-01-01"), (4.0, 360, "2024-01-01"), (0.0, 360, "2024-01-01"),
            (20.0, 360, "2024-01-01"), (3.1235, 360, "2024-01-01"), (4.0, 360, "1900-01-01"),
            (4.0, 360, "2200-12-31")])
        pid = parts[0][0]
        self.ok("/api/mortgage", {"action": "add_rate", "id": pid, "date": "2200-12-31", "rate": "1e-14"})
        self.ok("/api/mortgage", {"action": "add_corr", "id": pid, "date": "2200-12-31", "balance": "0"})
        self.assertEqual(self.table("mortgage_rates", "mortgage_corrections"),
                         {"mortgage_rates": [(pid, "2200-12-31", 0.0)],
                          "mortgage_corrections": [(pid, "2200-12-31", 0)]})
        self.assertEqual(len(self.store.data()["mortgage"]["parts"]), 8)

    def test_historic_part_stays_editable(self):
        """Ongewijzigde velden van een ouder deel worden niet opnieuw gecontroleerd; een gewijzigd veld wel."""
        c = sqlite3.connect(self.db)
        for row in (("Oud", 5000000, 25.0, 6, "1890-01-01"), ("Klein", 5000000, 1e-14, 612, "2020-01-01")):
            c.execute("INSERT INTO mortgage_parts (name, principal, rate, term_months, start, kind)"
                      " VALUES (?,?,?,?,?, 'annuitair')", row)
        c.commit()
        c.close()
        self.assertEqual(len(self.store.data()["mortgage"]["parts"]), 2)     # 1e-14 laadt gewoon
        old, tiny = self.table("mortgage_parts")["mortgage_parts"]
        # zoals het formulier ze terugstuurt: term_months / 12, de rente als tekst
        body = dict(PART, action="update_part", id=old[0], name="Oud deel", principal="50.000", rate="25",
                    years=str(6 / 12), start="1890-01-01")
        self.ok("/api/mortgage", body)
        self.ok("/api/mortgage", dict(body, id=tiny[0], rate=repr(1e-14), years=str(612 / 12), start="2020-01-01"))
        after = self.table("mortgage_parts")["mortgage_parts"]
        self.assertEqual([p[1:6] for p in after], [("Oud deel", 5000000, 25.0, 6, "1890-01-01"),
                                                   ("Oud deel", 5000000, 1e-14, 612, "2020-01-01")])
        for change in ({"years": "0,75"}, {"years": "60"}, {"rate": "26"}, {"start": "1890-02-01"}):
            with self.subTest(change=change):
                self.bad("/api/mortgage", dict(body, **change))
        self.assertEqual(self.table("mortgage_parts")["mortgage_parts"], after)


class InvalidRequestsTest(HttpBase):
    """Ontbrekende velden, verkeerde typen of onleesbare waarden: 400."""

    CASES = [
        ("/api/categorize", {}), ("/api/categorize", {"uid": "t1", "scope": 1}),
        ("/api/recurring", {"key": "k", "state": 3}),
        ("/api/settings", {"own_ibans": "NL00"}), ("/api/settings", {"own_names": [1]}),
        ("/api/account", {"source": "bank", "account": "REK-1", "closed": "ja"}),
        ("/api/exclude", {"uid": ["t1"]}), ("/api/exclude", {"uid": "t1", "exclude": 1}),
        ("/api/vacations", {"action": "delete", "id": [1]}), ("/api/vacations", {"start": ["2026-07-01"]}),
        ("/api/home", {"action": "add", "name": ["Teststad"]}), ("/api/home", {"action": "set_learn", "learn": "nee"}),
        ("/api/labels", {"action": "rename", "name": "x"}), ("/api/labels", {"action": "delete", "id": 2 ** 70}),
        ("/api/tx_labels", {"label_id": 1, "uids": "t1", "action": "add"}),
        ("/api/assets", {"action": "value", "id": 1, "value": "5", "date": "gisteren"}),
        ("/api/assets", {"action": "add", "name": "x", "side": "bezit", "value": "9" * 5000}),
        ("/api/mortgage", {"action": "delete_part", "id": "een"}), ("/api/mortgage", {"action": "del_rate", "id": 1}),
        ("/api/mortgage", {"action": "settings", "match": 5}), ("/api/mortgage", {"action": "settings", "split": "false"}),
        ("/api/mortgage", {"action": "settings", "match": "x" * (app.MORTGAGE_MATCH_MAX + 1)}),
        ("/api/mortgage", {"action": "add_rate", "id": 1, "date": "morgen", "rate": "4"}),
        ("/api/delete_import", {"id": True}),
        ("/api/mortgage", {"action": "delete_part", "id": "\u001c1"}),     # int() weigert stuurtekens
    ]

    def test_cases(self):
        for path, body in self.CASES:
            with self.subTest(path=path, body=body):
                self.bad(path, body)

    def test_mortgage_numbers(self):
        """Wat geen getal is, wordt geen ander getal: een %-teken mag alleen aan het eind van de rente."""
        for change in ({"rate": "1%5"}, {"rate": "3%%"}, {"rate": "abc"}, {"rate": "nan"}, {"rate": "1e400"},
                       {"years": "3%0"}, {"years": "25%"}, {"years": "1e308"}, {"years": "inf"}, {"start": "morgen"}):
            with self.subTest(change=change):
                self.bad("/api/mortgage", dict(PART, **change))
        self.assertEqual(self.table("mortgage_parts")["mortgage_parts"], [])

    def test_mortgage_limits(self):
        """Buiten de grenzen (#65, deel 1B): 400, en de tabellen veranderen niet."""
        self.ok("/api/mortgage", PART)
        pid = self.table("mortgage_parts")["mortgage_parts"][0][0]
        before = self.table(*MORTGAGE)
        cases = [dict(PART, **{k: v}) for k, vs in (
            ("years", ("0", 0, "0,75", "30,04", "51", "-1")), ("rate", ("-0,00001", "20,00001", "-1")),
            ("principal", ("0", "-5")), ("start", ("1899-12-31", "2201-01-01"))) for v in vs]
        cases += [dict(PART, action="update_part", id=pid, years="51")]
        cases += [{"action": "add_rate", "id": pid, "date": d, "rate": r}
                  for d, r in (("2025-01-01", "20,00001"), ("2201-01-01", "4"))]
        cases += [{"action": "add_corr", "id": pid, "date": d, "balance": b}
                  for d, b in (("2025-01-01", "-1"), ("2201-01-01", "1000"), ("2023-12-31", "1000"))]
        for body in cases:
            with self.subTest(body=body):
                self.bad("/api/mortgage", body)
        self.assertEqual(self.table(*MORTGAGE), before)

    def test_missing_part(self):
        """Een leningdeel dat niet (meer) bestaat, geeft een 400 in plaats van 'gelukt'."""
        self.ok("/api/mortgage", PART)
        gone = self.table("mortgage_parts")["mortgage_parts"][0][0]
        self.ok("/api/mortgage", {"action": "delete_part", "id": gone})
        for pid in (gone, 999):
            for body in (dict(PART, action="update_part", id=pid), {"action": "delete_part", "id": pid},
                         {"action": "add_rate", "id": pid, "date": "2025-06-01", "rate": "3"},
                         {"action": "add_corr", "id": pid, "date": "2025-06-30", "balance": "5000"}):
                with self.subTest(pid=pid, action=body["action"]):
                    self.assertEqual(self.bad("/api/mortgage", body),
                                     "Dit leningdeel bestaat niet meer; ververs de pagina")
        self.assertEqual(self.table(*MORTGAGE), {n: [] for n in MORTGAGE})

    def test_body_must_be_an_object(self):
        for path in app.POST_ROUTES[1:]:            # zonder /api/import
            for raw in (b"[1, 2]", b'"tekst"'):
                with self.subTest(path=path, raw=raw):
                    self.assertEqual(self.bad(path, raw=raw), "Ongeldig verzoek: verwacht een JSON-object")

    def test_surrogates_are_refused(self):
        """Een losse surrogaat zou opgeslagen /api/data blijvend laten mislukken."""
        self.ok("/api/settings", {"own_names": ["Voorbeeld"]})
        before = self.store.settings()
        for path, body in (("/api/settings", {"own_names": ["\ud800"]}),
                           ("/api/settings", {"own_ibans": [], "\udfff": 1}),
                           ("/api/rules", {"action": "add", "rule": {"pattern": "x\ud800y", "category": "Winkelen"}})):
            with self.subTest(path=path):
                self.assertEqual(self.bad(path, body), "Ongeldig verzoek: de tekst bevat ongeldige tekens")
        self.assertEqual(self.store.settings(), before)
        self.assertEqual(self.table("own_rules")["own_rules"], [])
        self.ok("/api/labels", {"action": "add", "name": "Feest \U0001F389"})     # een geldig paar mag
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(c.close)
        c.request("GET", "/api/data", headers={"Host": "127.0.0.1:%d" % self.port})
        r = c.getresponse()
        self.assertEqual(r.status, 200)
        self.assertEqual(json.loads(r.read().decode("utf-8"))["settings"]["own_names"], ["Voorbeeld"])

    def test_unknown_routes(self):
        self.assertEqual(self.send("/api/bestaat-niet", raw=b"", lengths=[])[0], 404)
        # een route in POST_ROUTES zonder afhandeling valt niet terug op delete_import
        old = app.POST_ROUTES
        self.addCleanup(setattr, app, "POST_ROUTES", old)
        app.POST_ROUTES = old + ("/api/nieuw",)
        self.assertEqual(self.send("/api/nieuw", {"id": 1}), (404, {"error": "Niet gevonden"}))


class UnexpectedErrorTest(HttpBase):
    """Een interne fout is een 500; op stderr alleen type en plekken. De
    privacy van antwoord, stderr en foutenlog staat in test_foutenlog.py."""

    def test_safe_trace(self):
        def chained(*a):
            try:
                raise ValueError("binnen " + SECRET)
            except ValueError as e:
                raise KeyError("buiten " + SECRET) from e
        self.store.set_exclude = chained
        (st, _), err = self.stderr_of(lambda: self.send("/api/exclude", {"uid": "t1"}))
        self.assertEqual(st, 500)
        self.assert_safe(err)
        self.assertLess(err.index("ValueError\n"), err.index("Daarvoor:"))
        self.assertLess(err.index("Daarvoor:"), err.index("KeyError\n"))
        # SyntaxError met bronregel en pad, __notes__, cycli en een lange keten
        try:
            compile("x = '%s' +\n" % SECRET, os.path.join(HERE, SECRET + ".py"), "exec")
        except SyntaxError as e:
            self.assertTrue(app._safe_trace(e).startswith("SyntaxError\n"))
            self.assert_safe(app._safe_trace(e))
        try:
            {}[SECRET]
        except KeyError as e:
            e.__notes__ = ["notitie " + SECRET]
            self.assert_safe(app._safe_trace(e))
        a, b = ValueError("a"), KeyError("b")
        a.__context__, b.__context__ = b, a
        self.assertEqual(app._safe_trace(a).count("Daarvoor:"), 1)
        chain = [RuntimeError(str(i)) for i in range(10)]
        for x, y in zip(chain, chain[1:]):
            x.__cause__ = y
        self.assertEqual(app._safe_trace(chain[0]).count("Daarvoor:"), app.TRACE_MAX_CHAIN - 1)

    def test_parser_bug_is_500(self):
        def broken(name, data):
            raise IndexError(SECRET)
        old = parsers.detect_and_parse
        self.addCleanup(setattr, parsers, "detect_and_parse", old)
        parsers.detect_and_parse = broken
        (st, res), err = self.stderr_of(lambda: self.send("/api/import", raw=b"<x/>",
                                                          headers={"X-Filename": SECRET + ".xml"}))
        self.assert_500(st, res)
        self.assertIn("IndexError\n", err)
        self.assert_safe(err)


class LengthTest(HttpBase):
    """Eén lengtecontrole voor alle POST-routes; bij een weigering gaat de verbinding dicht."""

    def test_bad_lengths(self):
        for path in ("/api/exclude", "/api/import", "/api/rules"):
            for lengths in (["-1"], ["abc"], ["1e3"], ["+5"], [""], ["\x0b2"], ["9" * 5000], [], ["2", "2"]):
                with self.subTest(path=path, lengths=lengths[:1]):
                    st, res = self.send(path, raw=b"", lengths=lengths)
                    self.assertEqual((st, res["error"]), (400, "Ongeldige lengte van het verzoek"))

    def test_limits(self):
        for path, limit, msg in (("/api/exclude", app.POST_MAX_BODY, "Verzoek te groot"),
                                 ("/api/import", app.POST_MAX_BODY, "Bestand te groot"),
                                 ("/api/rules", app.RULES_MAX_BODY, "Verzoek te groot")):
            with self.subTest(path=path):
                st, res = self.send(path, raw=b"", lengths=[str(limit + 1)])
                self.assertEqual((st, res["error"]), (413, msg))
        # precies de grens wordt gelezen: met te weinig bytes een 400, geen 413
        data = self.raw(b"Content-Length: %d\r\n\r\n{}" % app.POST_MAX_BODY)
        self.assertIn(b" 400 ", data.split(b"\r\n")[0])
        self.assertIn(b"Het verzoek is niet volledig ontvangen", data)
        # spatie en tab rond het getal mogen
        self.assertIn(b"veld uid ontbreekt", self.raw(b"Content-Length:  2\t\r\n\r\n{}"))

    def test_zero_length_is_an_empty_body(self):
        self.assertEqual(self.bad("/api/exclude", raw=b""), "Ongeldig verzoek: veld uid ontbreekt of is ongeldig")
        self.assertIn("Bestandstype niet herkend", self.bad("/api/import", raw=b""))

    def test_refused_request_closes_the_connection(self):
        # met HTTP/1.1 blijft een verbinding anders open, en zou de ongelezen
        # body als volgend verzoek worden gelezen
        self.srv.RequestHandlerClass.protocol_version = "HTTP/1.1"
        smuggled = (b"POST /api/exclude HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nX-FinApp: 1\r\n"
                    b"X-FinApp-Generation: %s\r\nContent-Length: 30\r\n\r\n{\"uid\": \"t1\", \"exclude\": true}"
                    % (self.port, self.store.gen_token.encode()))
        n = b"Content-Length: %d\r\n\r\n" % len(smuggled)
        cases = [(b"/api/exclude", True, b"Content-Length: abc\r\n\r\n", 400),
                 (b"/api/exclude", True, b"Transfer-Encoding: chunked\r\n\r\n", 400),
                 (b"/api/exclude", True, b"Transfer-Encoding: chunked\r\n" + n, 400),
                 (b"/api/exclude", True, b"Content-Length: %d\r\n\r\n" % (app.POST_MAX_BODY + 1), 413),
                 (b"/api/bestaat-niet", True, n, 404), (b"/api/exclude", False, n, 403)]
        for path, finapp, head, status in cases:
            with self.subTest(path=path, head=head[:30]):
                data = self.raw(head + smuggled, path=path, finapp=finapp, close=False)
                self.assertEqual(data.count(b"HTTP/1.1 "), 1)
                self.assertTrue(data.startswith(b"HTTP/1.1 %d " % status), data[:40])
        self.assertEqual(self.table("tx_flags")["tx_flags"], [])

    def test_connection_lost_while_reading(self):
        def lost(handler, path):
            raise ConnectionResetError("weg")
        self.srv.RequestHandlerClass._read_body = lost
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises((http.client.RemoteDisconnected, ConnectionError)):
            self.send("/api/exclude", {"uid": "t1"})
        self.assertEqual(err.getvalue(), "")


class ImportTest(HttpBase):
    def test_expected_import_errors_are_400(self):
        head = "Datum,Omschrijving,Bedrag\n"
        cases = [(b"<?xml version='1.0'?><x", "XML kon niet worden gelezen"),
                 (b'<?xml version="1.0" encoding="bogus"?><Document/>', "tekencodering"),
                 (b'<?xml version="1.0" encoding="shift_jis"?><Document/>', "tekencodering"),
                 ((head + "01/02/2026,Winkel Voorbeeld,%s\n" % ("9" * 20)).encode(), "te groot"),
                 ((head + '01/02/2026,"%s",5\n' % ("x" * 200000)).encode(), "CSV-bestand kon niet worden gelezen")]
        cases += [((head + '01/02/2026,Winkel Voorbeeld,"%s"\n' % a).encode("utf-8"), "niet eenduidig")
                  for a in ("1²", "12,3²", "¹²")]
        for raw, msg in cases:
            with self.subTest(raw=raw[:50]):
                self.assertIn(msg, self.bad("/api/import", raw=raw))
        self.assertEqual(self.table("imports")["imports"], [])
        self.assertEqual(len(self.table("transactions")["transactions"]), 1)
        for enc in (b"bogus", b"shift_jis"):
            self.assertEqual(parsers.camt_balances(b'<?xml version="1.0" encoding="%s"?><a/>' % enc), [])


if __name__ == "__main__":
    unittest.main()
