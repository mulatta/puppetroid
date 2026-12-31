import unittest

from puppetroid.config import Config, ConfigError, parse_config


def parse(device: dict, requires: dict | None = None) -> Config:
    return parse_config(
        {
            "version": 1,
            "devices": {"p": device},
            "adapters": {"a": {"device": "p", "user": "a", "requires": requires or {}}},
        }
    )


class IdleScreen(unittest.TestCase):
    def test_home_or_nothing(self):
        self.assertEqual(parse({"idleScreen": "home"}).devices["p"].idle_screen, "home")
        self.assertIsNone(parse({"idleScreen": None}).devices["p"].idle_screen)
        self.assertIsNone(parse({}).devices["p"].idle_screen)

    def test_another_screen_is_an_error(self):
        with self.assertRaises(ConfigError):
            parse({"idleScreen": "recents"})

    def test_an_adapter_may_require_it(self):
        config = parse({"idleScreen": "home"}, {"idleScreen": "home"})
        self.assertEqual(config.adapters["a"].requires.idle_screen, "home")


class Screen(unittest.TestCase):
    def test_an_adapter_may_require_it_and_it_is_off_by_default(self):
        config = parse({"screen": True}, {"screen": True})
        self.assertTrue(config.adapters["a"].requires.screen)
        self.assertTrue(config.devices["p"].screen)
        config = parse({})
        self.assertFalse(config.adapters["a"].requires.screen)
        self.assertFalse(config.devices["p"].screen)

    def test_needs_nothing_on_the_phone(self):
        config = parse({"screen": True}, {"screen": True})
        self.assertEqual(config.devices["p"].apps, {})
        self.assertEqual(config.adapters["a"].requires.apps, {})

    def test_rejects_a_value_that_is_not_a_boolean(self):
        with self.assertRaises(ConfigError):
            parse({}, {"screen": "yes"})


class LeaseTimeout(unittest.TestCase):
    def test_seconds_with_a_default(self):
        self.assertEqual(parse({"leaseTimeout": 5}).lease_timeouts, {"p": 5})
        self.assertEqual(parse({}).lease_timeouts, {"p": 60})

    def test_only_a_positive_integer(self):
        for value in (0, -1, 86401, 1.5, "60", True, None):
            with self.subTest(value=value), self.assertRaises(ConfigError):
                parse({"leaseTimeout": value})

    def test_an_adapter_cannot_require_it(self):
        with self.assertRaises(ConfigError):
            parse({"leaseTimeout": 5}, {"leaseTimeout": 5})


class CliLeaseTimeout(unittest.TestCase):
    def test_seconds_with_a_default_of_ten_minutes(self):
        self.assertEqual(parse({"cliLeaseTimeout": 900}).cli_lease_timeouts, {"p": 900})
        self.assertEqual(parse({}).cli_lease_timeouts, {"p": 600})

    def test_never_below_the_lease_timeout(self):
        config = parse({"leaseTimeout": 900, "cliLeaseTimeout": 300})
        self.assertEqual(config.cli_lease_timeouts, {"p": 900})

    def test_only_a_positive_integer(self):
        for value in (0, 86401, 1.5, "600", None):
            with self.subTest(value=value), self.assertRaises(ConfigError):
                parse({"cliLeaseTimeout": value})

    def test_an_adapter_cannot_require_it(self):
        with self.assertRaises(ConfigError):
            parse({}, {"cliLeaseTimeout": 900})


class ServerIdle(unittest.TestCase):
    def test_seconds_with_a_default_of_none(self):
        self.assertEqual(parse({"serverIdle": 10}).server_idle, {"p": 10})
        self.assertEqual(parse({"serverIdle": 0}).server_idle, {"p": 0})
        self.assertEqual(parse({}).server_idle, {"p": 0})

    def test_only_an_integer_up_to_a_day(self):
        for value in (-1, 86401, 1.5, "10", True, None):
            with self.subTest(value=value), self.assertRaises(ConfigError):
                parse({"serverIdle": value})

    def test_an_adapter_cannot_require_it(self):
        with self.assertRaises(ConfigError):
            parse({}, {"serverIdle": 10})


class Hold(unittest.TestCase):
    def test_half_a_minute_after_its_last_op_and_five_minutes_at_most(self):
        config = parse({})
        self.assertEqual(config.hold_idle, {"p": 30})
        self.assertEqual(config.hold_timeouts, {"p": 300})
        config = parse({"holdIdle": 0, "holdTimeout": 60})
        self.assertEqual(config.hold_idle, {"p": 0})
        self.assertEqual(config.hold_timeouts, {"p": 60})

    def test_only_an_integer_up_to_a_day(self):
        for name, least in (("holdIdle", 0), ("holdTimeout", 1)):
            for value in (least - 1, 86401, 1.5, "10", True, None):
                with (
                    self.subTest(name=name, value=value),
                    self.assertRaises(ConfigError),
                ):
                    parse({name: value})

    def test_an_adapter_cannot_require_them(self):
        for name in ("holdIdle", "holdTimeout"):
            with self.subTest(name=name), self.assertRaises(ConfigError):
                parse({}, {name: 10})


if __name__ == "__main__":
    unittest.main()
