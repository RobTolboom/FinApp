"""Tests voor wat de app zegt over hoe ze bereikbaar is (#87): de regels bij
het starten en 'network' in /api/data voor de tekst onder Opslag.

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import base64
import http.client
import json
import os
import socket
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))

import app  # noqa: E402


class AddressLinesTest(unittest.TestCase):
    def test_local(self):
        self.assertEqual(app.address_lines(False, 8765, False),
                         ["FinApp draait op http://127.0.0.1:8765/"])

    def test_home_network_outside_container(self):
        self.assertEqual(app.address_lines(True, 8765, False),
                         ["FinApp draait op http://<ip-van-dit-apparaat>:8765/"])

    def test_container_does_not_promise_a_host_port(self):
        lines = app.address_lines(True, 8765, True)
        text = " ".join(lines)
        self.assertIn("in de container op poort 8765", text)
        self.assertIn("ports:", text)
        self.assertNotIn("draait op http://<ip-van-dit-apparaat>:8765/", text)

    def test_local_in_container_keeps_the_plain_line(self):
        # zonder thuisnetwerkmodus is 127.0.0.1 het enige adres
        self.assertEqual(app.address_lines(False, 8765, True),
                         ["FinApp draait op http://127.0.0.1:8765/"])


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class ApiNetworkTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.store = app.Store(os.path.join(self.dir.name, "finapp.db"))

    def network(self, lan, auth):
        port = _free_port()
        srv = app.Server(("127.0.0.1", port), app.make_handler(self.store, port, lan, (), auth))
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        headers = {"Host": "127.0.0.1:%d" % port}
        if auth:
            token = base64.b64encode(("%s:%s" % auth).encode()).decode()
            headers["Authorization"] = "Basic " + token
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        self.addCleanup(c.close)
        c.request("GET", "/api/data", headers=headers)
        r = c.getresponse()
        self.assertEqual(r.status, 200)
        return json.loads(r.read().decode("utf-8"))["network"]

    def test_local(self):
        self.assertEqual(self.network(False, None), {"lan": False, "login": False})

    def test_home_network_with_password(self):
        self.assertEqual(self.network(True, ("finapp", "geheim")), {"lan": True, "login": True})

    def test_home_network_without_password(self):
        self.assertEqual(self.network(True, None), {"lan": True, "login": False})


if __name__ == "__main__":
    unittest.main()
