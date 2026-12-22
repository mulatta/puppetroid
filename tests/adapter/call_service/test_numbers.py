import tempfile
import unittest
from pathlib import Path

from puppetroid.adapter.call_service.numbers import Allowed, shown, written


class Forms(unittest.TestCase):
    def test_the_forms_that_the_operator_writes(self):
        for given, number in (
            ("+82 10-0000-0001", "+821000000001"),
            ("+82 (10) 0000.0001", "+821000000001"),
            ("1588-0000", "15880000"),
            ("+39 06 0000 0001", "+390600000001"),
        ):
            with self.subTest(given=given):
                self.assertEqual(written(given), number)
        for given in ("010-0000-0001", "0082100000", "me", "+0123456789", "12", ""):
            with self.subTest(given=given), self.assertRaises(ValueError):
                written(given)

    def test_a_country_code_with_the_national_prefix_after_it(self):
        for given in ("+82 010 0000 0001", "+82 (0)10-0000-0001", "+44 020 0000 0001"):
            with (
                self.subTest(given=given),
                self.assertRaisesRegex(ValueError, "leave out the 0"),
            ):
                written(given)

    def test_the_forms_that_the_phone_shows(self):
        for given, country, number in (
            ("+821000000001", None, "+821000000001"),
            ("010-0000-0001", "+82", "+821000000001"),
            ("010-0000-0001", None, None),
            ("00821000000001", "+82", None),
            ("15880000", "+82", "15880000"),
            ("821000000001", "+82", "821000000001"),
            ("", "+82", None),
            ("-1", "+82", None),
            ("unknown", "+82", None),
            ("+821000000001;ext=1", "+82", None),
            ("\u0661\u0665\u0668\u0668", "+82", None),
            (None, "+82", None),
        ):
            with self.subTest(given=given, country=country):
                self.assertEqual(shown(given, country), number)


class List(unittest.TestCase):
    def test_the_service_sees_what_the_command_changes(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "state.db"
        service, command = Allowed(path), Allowed(path)
        self.addCleanup(service.close)
        self.addCleanup(command.close)
        self.assertNotIn("+821000000001", service)
        command.allow("+821000000001")
        command.allow("+821000000001")
        self.assertIn("+821000000001", service)
        self.assertNotIn("+82100000000", service)
        self.assertEqual(command.numbers(), ["+821000000001"])
        self.assertTrue(command.deny("+821000000001"))
        self.assertFalse(command.deny("+821000000001"))
        self.assertNotIn("+821000000001", service)


if __name__ == "__main__":
    unittest.main()
