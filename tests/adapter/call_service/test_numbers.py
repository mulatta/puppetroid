import tempfile
import unittest
from pathlib import Path

from puppetroid.adapter.call_service.numbers import (
    Numbers,
    Standing,
    prefixed,
    shown,
    start,
    written,
)
from puppetroid.adapter.call_service.store import Store
from puppetroid.adapter.numbers import Home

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

    def test_a_number_is_written_as_the_country_of_the_service_reads_it(self):
        for given, home, number in (
            ("010-0000-0001", Home.of("+82"), "+821000000001"),
            ("1 202 555 0123", Home("+1", "1"), "+12025550123"),
            ("1588-0000", Home("+1", "1"), "+15880000"),
            ("1588-0000", Home.of("+82"), "15880000"),
            ("+82 010 0000 0001", Home("+82", ""), "+8201000000001"),
        ):
            with self.subTest(given=given, home=home):
                self.assertEqual(written(given, home), number)
        for given, home in (
            ("+82 010 0000 0001", Home.of("+82")),
            ("010-0000-0001", Home("+82", "")),
            ("0202 555 0123", Home("+1", "1")),
        ):
            with self.subTest(given=given, home=home), self.assertRaises(ValueError):
                written(given, home)

    def test_a_country_code_with_the_national_prefix_after_it(self):
        for given in ("+82 010 0000 0001", "+82 (0)10-0000-0001", "+44 020 0000 0001"):
            with (
                self.subTest(given=given),
                self.assertRaisesRegex(ValueError, "leave out the 0"),
            ):
                written(given)

    def test_the_forms_that_the_phone_shows(self):
        for given, home, number in (
            ("+821000000001", None, "+821000000001"),
            ("010-0000-0001", Home.of("+82"), "+821000000001"),
            ("010-0000-0001", None, None),
            ("00821000000001", Home.of("+82"), None),
            ("15880000", Home.of("+82"), "15880000"),
            ("821000000001", Home.of("+82"), "821000000001"),
            ("0" + "1" * 14, Home("+1", "0"), "+1" + "1" * 14),
            ("0" + "1" * 14, Home.of("+82"), None),
            ("", Home.of("+82"), None),
            ("-1", Home.of("+82"), None),
            ("unknown", Home.of("+82"), None),
            ("+821000000001;ext=1", Home.of("+82"), None),
            ("\u0661\u0665\u0668\u0668", Home.of("+82"), None),
            (None, Home.of("+82"), None),
        ):
            with self.subTest(given=given, home=home):
                self.assertEqual(shown(given, home), number)

    def test_the_prefix_of_a_country_is_what_the_table_says_unless_the_host_does(self):
        for country, prefix, home in (
            ("+82", None, Home("+82", "0")),
            ("+39", None, Home("+39", "")),
            ("+1", None, Home("+1", "")),
            ("+1", "1", Home("+1", "1")),
            ("+1", "0", Home("+1", "0")),
            ("+82", "", Home("+82", "")),
        ):
            with self.subTest(country=country, prefix=prefix):
                self.assertEqual(Home.of(country, prefix), home)

    def test_a_country_without_a_prefix_gives_its_code_to_no_number(self):
        for home in (Home.of("+39"), Home("+82", "")):
            for given, number in (
                ("06 0000 0001", None),
                ("010-0000-0001", None),
                ("600 000 0001", "6000000001"),
                ("+39 06 0000 0001", "+390600000001"),
            ):
                with self.subTest(home=home, given=given):
                    self.assertEqual(shown(given, home), number)

    def test_a_prefix_that_is_no_0(self):
        for given, home, number in (
            ("1 555 010 0123", Home("+1", "1"), "+15550100123"),
            ("555 010 0123", Home("+1", "1"), "5550100123"),
            ("0555 010 0123", Home("+1", "1"), None),
            ("112", Home("+1", "1"), "112"),
            ("8 (812) 000-00-01", Home("+7", "8"), "+78120000001"),
            ("+7 812 000 00 01", Home("+7", "8"), "+78120000001"),
            ("06 20 000 0001", Home("+36", "06"), "+36200000001"),
            ("06 06 000 0001", Home("+36", "06"), None),
            ("1" * 16, Home("+1", "1"), None),
        ):
            with self.subTest(given=given, home=home):
                self.assertEqual(shown(given, home), number)

    def test_the_prefix_after_the_country_code_where_the_table_knows_none_there(self):
        for plain, home, refused in (
            ("+820100000001", None, True),
            ("+820100000001", Home.of("+82"), True),
            ("+820100000001", Home("+82", "0"), True),
            ("+820100000001", Home("+82", ""), False),
            ("+440200000001", Home("+82", ""), True),
            ("+390600000001", Home.of("+39"), False),
            ("+105550100123", Home("+1", "0"), False),
            ("+78120000001", Home("+7", "8"), False),
            ("+821000000001", Home.of("+82"), False),
        ):
            with self.subTest(plain=plain, home=home):
                self.assertEqual(prefixed(plain, home), refused)

    def test_the_start_of_the_numbers_that_are_never_dialed(self):
        for value, home in (
            ("+8260", None),
            ("+8260", Home.of("+82")),
            ("+82060", Home("+82", "")),
            ("+390", Home.of("+39")),
            ("+78", Home("+7", "8")),
        ):
            with self.subTest(value=value, home=home):
                self.assertEqual(start(value, home), value)
        for value, home in (
            ("+82060", None),
            ("+82060", Home.of("+82")),
            ("+820", Home("+82", "0")),
            ("+44020", Home("+82", "")),
        ):
            with (
                self.subTest(value=value, home=home),
                self.assertRaisesRegex(ValueError, "leave out the 0"),
            ):
                start(value, home)


class Standings(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "state.db"

    def opened(self) -> Numbers:
        store = Store(self.path)
        self.addCleanup(store.close)
        return Numbers(store)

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

    def test_a_command_reads_a_number_as_the_service_that_ran_last(self):
        service, command = self.opened(), self.opened()
        self.assertEqual(command.read(NUMBER), NUMBER)
        for given in ("1588-0000", "1 202 555 0123"):
            with self.assertRaisesRegex(ValueError, "start the service"):
                command.read(given)
        for home, given, number in (
            (Home("+1", "1"), "1 202 555 0123", "+12025550123"),
            (Home("+82", ""), "+82 010 0000 0001", "+8201000000001"),
            (None, "1588-0000", "15880000"),
        ):
            with self.subTest(home=home):
                service.keep_home(home)
                self.assertEqual(command.read(given), number)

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

    def test_a_number_goes_off_as_the_list_shows_it(self):
        numbers = self.opened()
        numbers.block("15880000")
        numbers.block("+15880000")
        numbers.keep_home(Home("+1", "1"))
        for given in ("15880000", "1588-0000"):
            with self.subTest(given=given):
                self.assertEqual(numbers.read(given, BLOCKED), "15880000")
        self.assertEqual(numbers.read("+1 588 0000", BLOCKED), "+15880000")
        self.assertEqual(numbers.read("15880000", LISTED), "+15880000")

    def test_deny_and_unblock_change_no_other_standing(self):
        numbers = self.opened()
        numbers.block(NUMBER)
        self.assertFalse(numbers.deny(NUMBER))
        self.assertEqual(numbers.standing(NUMBER), BLOCKED)
        numbers.allow(NUMBER)
        self.assertFalse(numbers.unblock(NUMBER))
        self.assertEqual(numbers.standing(NUMBER), LISTED)


if __name__ == "__main__":
    unittest.main()
