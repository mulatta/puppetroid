import contextlib
import sqlite3
import tempfile
import unittest
from pathlib import Path

from puppetroid.adapter.call_service.numbers import Numbers, Standing, shown, written

NUMBER = "+821000000001"
LISTED, BLOCKED = Standing.LISTED, Standing.BLOCKED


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
            ("0" + "1" * 14, "+1", "+1" + "1" * 14),
            ("0" + "1" * 14, "+82", None),
            ("", "+82", None),
            ("-1", "+82", None),
            ("unknown", "+82", None),
            ("+821000000001;ext=1", "+82", None),
            ("\u0661\u0665\u0668\u0668", "+82", None),
            (None, "+82", None),
        ):
            with self.subTest(given=given, country=country):
                self.assertEqual(shown(given, country), number)


class Standings(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "state.db"

    def opened(self) -> Numbers:
        numbers = Numbers(self.path)
        self.addCleanup(numbers.close)
        return numbers

    def test_the_service_sees_what_the_command_changes(self):
        service, command = self.opened(), self.opened()
        self.assertIsNone(service.standing(NUMBER))
        command.allow(NUMBER)
        command.allow(NUMBER)
        self.assertEqual(service.standing(NUMBER), LISTED)
        self.assertIsNone(service.standing(NUMBER[:-1]))
        self.assertIsNone(service.standing(None))
        self.assertEqual(command.numbers(LISTED), [NUMBER])
        self.assertTrue(command.deny(NUMBER))
        self.assertFalse(command.deny(NUMBER))
        self.assertIsNone(service.standing(NUMBER))
        command.block(NUMBER)
        self.assertEqual(service.standing(NUMBER), BLOCKED)
        self.assertTrue(command.unblock(NUMBER))
        self.assertFalse(command.unblock(NUMBER))
        self.assertIsNone(service.standing(NUMBER))

    def test_a_number_has_one_standing(self):
        numbers = self.opened()
        for put, standing, other in (
            (numbers.allow, LISTED, BLOCKED),
            (numbers.block, BLOCKED, LISTED),
            (numbers.allow, LISTED, BLOCKED),
        ):
            put(NUMBER)
            self.assertEqual(numbers.standing(NUMBER), standing)
            self.assertEqual(numbers.numbers(standing), [NUMBER])
            self.assertEqual(numbers.numbers(other), [])

    def test_deny_and_unblock_change_no_other_standing(self):
        numbers = self.opened()
        numbers.block(NUMBER)
        self.assertFalse(numbers.deny(NUMBER))
        self.assertEqual(numbers.standing(NUMBER), BLOCKED)
        numbers.allow(NUMBER)
        self.assertFalse(numbers.unblock(NUMBER))
        self.assertEqual(numbers.standing(NUMBER), LISTED)

    def test_the_list_of_an_older_version_is_kept_and_read_once(self):
        with contextlib.closing(sqlite3.connect(self.path, autocommit=True)) as old:
            old.execute("CREATE TABLE allowed (number TEXT PRIMARY KEY)")
            old.executemany(
                "INSERT INTO allowed VALUES (?)", [(NUMBER,), ("15880000",)]
            )
        numbers = self.opened()
        self.assertEqual(numbers.numbers(LISTED), [NUMBER, "15880000"])
        numbers.deny(NUMBER)
        numbers.block("15880000")
        numbers = self.opened()
        self.assertEqual(numbers.numbers(LISTED), [])
        self.assertEqual(numbers.numbers(BLOCKED), ["15880000"])


if __name__ == "__main__":
    unittest.main()
