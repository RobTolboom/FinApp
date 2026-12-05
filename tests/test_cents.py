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
    def test_dutch_notation(self):
        for text, cents in [("12,34", 1234), ("1.234,56", 123456), ("450.000", 45000000),
                            ("450.000,00", 45000000), ("0,5", 50), ("-12,34", -1234),
                            ("€ 1.234,56", 123456), ("1 234,56", 123456), ("1 234,56", 123456),
                            ("1 234,56", 123456), ("12.341", 1234100), ("1.005", 100500)]:
            self.assertEqual(app._cents(text), cents, text)

    def test_dot_as_decimal_separator(self):
        for text, cents in [("12.5", 1250), ("12.34", 1234), ("1234.56", 123456), ("0.01", 1)]:
            self.assertEqual(app._cents(text), cents, text)

    def test_whole_numbers(self):
        for v, cents in [("250000", 25000000), ("0", 0), (250000, 25000000), ("+12", 1200), ("12,", 1200)]:
            self.assertEqual(app._cents(v), cents, repr(v))

    def test_sign_does_not_change_the_reading(self):
        # Vóór de review werd '+450.000' als 450 euro gelezen.
        self.assertEqual(app._cents("+450.000"), 45000000)
        self.assertEqual(app._cents("-450.000"), -45000000)
        self.assertEqual(app._cents("-1.234,56"), -123456)

    def test_no_zeros_after_the_second_decimal(self):
        # 250,000 en 1,200 kunnen Engelse notatie zijn (tweehonderdvijftig-
        # duizend, twaalfhonderd); werden stil 250 en 1,20 euro.
        for text in ("0,280", "12,3400", "0.280", "250,000", "1,200", "12,500"):
            with self.assertRaises(ValueError, msg=text) as ctx:
                app._cents(text)
            self.assertIn("twee cijfers achter de komma", str(ctx.exception))

    def test_more_than_two_decimals_refused(self):
        # Vóór #64: 0,285 werd 28 cent en 1,005 werd 100 cent, zonder melding.
        # '0.285' is geen duizendtal (begint met 0) en wordt dus ook geweigerd.
        for text in ("0,285", "1,005", "12,341", "-0,001", "0.285", "0.001"):
            with self.assertRaises(ValueError, msg=text) as ctx:
                app._cents(text)
            self.assertIn("twee cijfers achter de komma", str(ctx.exception))

    def test_ambiguous_notation_refused(self):
        # Engelse notatie: '1,200.00' werd stil 1,20 euro.
        for text in ("1,200.00", "1,234.5", "12.5,00", "1.23,45", "1 23,45", "12 ,5"):
            with self.assertRaises(ValueError, msg=text):
                app._cents(text)

    def test_not_a_number(self):
        for text in ("", "abc", ",", "-", "+", "--5", "1,2,3", "12a", "1e3", "inf", "nan"):
            with self.assertRaises(ValueError, msg=repr(text)):
                app._cents(text)

    def test_space_only_between_groups_of_three(self):
        # Na de tweede review werd '12 5' stil 12,50 euro (spatie als punt).
        for text in ("12 5", "10 00", "1.234 567", "1 234.56", "1 234,5 6", "0 285"):
            with self.assertRaises(ValueError, msg=text) as ctx:
                app._cents(text)
            self.assertIn("niet eenduidig", str(ctx.exception))

    def test_dot_with_three_digits_is_dutch_thousands(self):
        # Bewuste keuze: de Nederlandse lezing, zoals op main.
        self.assertEqual(app._cents("2.500"), 250000)
        self.assertEqual(app._cents("1.285"), 128500)

    def test_float_input_refused(self):
        # str(12.345) is '12.345', wat als duizendtal zou worden gelezen.
        for v in (12.345, 0.5, 250000.0, True):
            with self.assertRaises(ValueError, msg=repr(v)):
                app._cents(v)

    def test_too_large(self):
        # 20 cijfers liep vroeger over in SQLite en gaf een interne fout.
        with self.assertRaises(ValueError) as ctx:
            app._cents("99999999999999999999")
        self.assertIn("te groot", str(ctx.exception))
        self.assertEqual(app._cents("9.999.999.999.999,99"), 999999999999999)


if __name__ == "__main__":
    unittest.main()
