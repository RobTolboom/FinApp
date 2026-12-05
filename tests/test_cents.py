"""Tests voor _cents: bedragen uit invoervelden (saldo, waarde, hoofdsom,
correctie) naar centen, zonder float (#64). Alle waarden zijn verzonnen.

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))

import app  # noqa: E402


class Cents(unittest.TestCase):
    def test_nederlandse_notatie(self):
        for tekst, centen in [("12,34", 1234), ("1.234,56", 123456), ("450.000", 45000000),
                              ("450.000,00", 45000000), ("0,5", 50), ("-12,34", -1234),
                              ("€ 1.234,56", 123456), ("1 234,56", 123456), ("1 234,56", 123456)]:
            self.assertEqual(app._cents(tekst), centen, tekst)

    def test_punt_als_decimaalteken(self):
        for tekst, centen in [("12.5", 1250), ("12.34", 1234), ("1234.56", 123456), ("0.01", 1)]:
            self.assertEqual(app._cents(tekst), centen, tekst)

    def test_hele_getallen(self):
        for v, centen in [("250000", 25000000), ("0", 0), (250000, 25000000), ("+12", 1200), ("12,", 1200)]:
            self.assertEqual(app._cents(v), centen, repr(v))

    def test_nullen_na_de_tweede_decimaal(self):
        self.assertEqual(app._cents("0,280"), 28)
        self.assertEqual(app._cents("12,3400"), 1234)

    def test_meer_dan_twee_decimalen_geweigerd(self):
        # Vóór #64: 0,285 werd 28 cent en 1,005 werd 100 cent, zonder melding.
        for tekst in ("0,285", "1,005", "12,341", "-0,001"):
            with self.assertRaises(ValueError, msg=tekst) as ctx:
                app._cents(tekst)
            self.assertIn("twee cijfers achter de komma", str(ctx.exception))

    def test_geen_getal(self):
        for tekst in ("", "abc", ",", "-", "1,2,3", "12a", "1e3", "inf", "nan"):
            with self.assertRaises(ValueError, msg=repr(tekst)):
                app._cents(tekst)


if __name__ == "__main__":
    unittest.main()
