import json
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path

from fakephone import FakePhone

from puppetroid.config import ConfigError, parse_config
from puppetroid.model import (
    AddWifi,
    Desired,
    Finding,
    Observed,
    Reason,
    RemoveWifi,
    WifiNetwork,
    diff,
)
from puppetroid.parse import parse_suggestions
from puppetroid.reconcile import CommandFailed, reconcile

SSID = "home net"
PSK = "secret passphrase"
HOME = WifiNetwork("wpa2", SSID, PSK)
ENV = {"PUPPETROID_WIFI_HOME_SSID": SSID, "PUPPETROID_WIFI_HOME_PSK": PSK}


class RefusingPhone(FakePhone):
    def shell_stdin(self, *args: str) -> str:
        if args[2] == "add-suggestion":
            self.stdin_writes.append(args)
            raise CommandFailed("refused")
        return super().shell_stdin(*args)


class ParseSuggestions(unittest.TestCase):
    def test_reads_ssids_with_spaces(self):
        text = (
            "SSID                         Security type(s)\n"
            "home net                         wpa2-psk/wpa3-sae^\n"
            "Other                            open/owe^\n"
        )
        self.assertEqual(parse_suggestions(text), {"home net", "Other"})

    def test_none(self):
        self.assertEqual(parse_suggestions("No suggestions on this device\n"), set())


class ParseConfig(unittest.TestCase):
    def _wifi(self, wifi: dict, env: dict[str, str]) -> dict:
        config = {"version": 1, "devices": {"p": {"wifi": wifi}}}
        return dict(parse_config(config, env).devices["p"].wifi)

    def test_reads_the_network_from_the_environment(self):
        self.assertEqual(
            self._wifi({"home": {"security": "wpa2"}}, ENV), {"home": HOME}
        )

    def test_an_unset_variable_leaves_the_value_out(self):
        self.assertEqual(
            self._wifi({"home": {"security": "wpa2"}}, {}),
            {"home": WifiNetwork("wpa2", None, None)},
        )

    def test_reads_the_network_from_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "wifi-home-ssid").write_text(SSID)
            Path(directory, "wifi-home-psk").write_text(PSK + "\n")
            self.assertEqual(
                self._wifi(
                    {"home": {"security": "wpa2"}},
                    {"CREDENTIALS_DIRECTORY": directory},
                ),
                {"home": HOME},
            )

    def test_the_environment_comes_before_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "wifi-home-ssid").write_text("other net")
            Path(directory, "wifi-home-psk").write_text("other passphrase")
            self.assertEqual(
                self._wifi(
                    {"home": {"security": "wpa2"}},
                    ENV | {"CREDENTIALS_DIRECTORY": directory},
                ),
                {"home": HOME},
            )

    def test_a_missing_credential_leaves_the_value_out(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "wifi-home-ssid").write_text(SSID)
            self.assertEqual(
                self._wifi(
                    {"home": {"security": "wpa2"}},
                    {"CREDENTIALS_DIRECTORY": directory},
                ),
                {"home": WifiNetwork("wpa2", SSID, None)},
            )

    def test_rejects_a_bad_label_or_security(self):
        with self.assertRaises(ConfigError):
            self._wifi({"Home": {"security": "wpa2"}}, ENV)
        with self.assertRaises(ConfigError):
            self._wifi({"home": {"security": "wep"}}, ENV)

    def test_the_passphrase_never_shows(self):
        self.assertNotIn(PSK, repr(HOME))


class Diff(unittest.TestCase):
    def test_adds_a_missing_network(self):
        self.assertEqual(
            diff(Desired(wifi={"home": HOME}), Observed(wifi=frozenset())),
            ([AddWifi("home", HOME)], []),
        )

    def test_nothing_when_suggested(self):
        self.assertEqual(
            diff(Desired(wifi={"home": HOME}), Observed(wifi=frozenset({SSID}))),
            ([], []),
        )

    def test_removes_an_unlisted_suggestion(self):
        observed = Observed(wifi=frozenset({SSID, "stray"}))
        self.assertEqual(
            diff(Desired(wifi={"home": HOME}), observed), ([RemoveWifi("stray")], [])
        )

    def test_a_missing_secret_is_a_finding_and_removes_nothing(self):
        desired = Desired(
            wifi={
                "home": WifiNetwork("wpa2", SSID, None),
                "cafe": WifiNetwork("open", None, None),
            }
        )
        actions, findings = diff(desired, Observed(wifi=frozenset({"stray"})))
        self.assertEqual(actions, [])
        self.assertEqual(
            findings,
            [
                Finding("wifi.home", Reason.NO_SECRET),
                Finding("wifi.cafe", Reason.NO_SECRET),
            ],
        )

    def test_an_open_network_needs_no_passphrase(self):
        cafe = WifiNetwork("open", "cafe", None)
        self.assertEqual(
            diff(Desired(wifi={"cafe": cafe}), Observed(wifi=frozenset())),
            ([AddWifi("cafe", cafe)], []),
        )


class Reconcile(unittest.TestCase):
    def test_adds_through_stdin_and_converges(self):
        phone = FakePhone(suggestions={"stray"})
        desired = Desired(wifi={"home": HOME})
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(phone.suggestions, {SSID: ("wpa2", PSK)})
        self.assertTrue(all(PSK not in " ".join(w) for w in phone.writes))
        self.assertEqual(
            phone.stdin_writes,
            [
                ("cmd", "wifi", "add-suggestion", SSID, "wpa2", PSK),
                ("cmd", "wifi", "remove-suggestion", "stray"),
            ],
        )
        phone.stdin_writes.clear()
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(phone.stdin_writes, [])

    def test_a_failed_add_keeps_the_old_suggestion(self):
        phone = RefusingPhone(suggestions={"stray"})
        findings = reconcile(phone, Desired(wifi={"home": HOME}))
        self.assertEqual(phone.suggestions.keys(), {"stray"})
        self.assertEqual(
            phone.stdin_writes, [("cmd", "wifi", "add-suggestion", SSID, "wpa2", PSK)]
        )
        self.assertEqual(
            [(f.path, f.reason) for f in findings],
            [("wifi.home", Reason.COMMAND_FAILED), ("wifi", Reason.DIFFERS)],
        )

    def test_findings_never_carry_the_passphrase(self):
        phone = FakePhone(stuck={SSID})
        findings = reconcile(phone, Desired(wifi={"home": HOME}))
        self.assertEqual([f.reason for f in findings], ["DIFFERS"])
        self.assertNotIn(PSK, json.dumps([asdict(f) for f in findings]))

    def test_an_undeclared_wifi_is_not_read(self):
        phone = FakePhone(suggestions={"stray"})
        self.assertEqual(reconcile(phone, Desired()), [])
        self.assertNotIn(("cmd", "wifi", "list-suggestions"), phone.reads)


if __name__ == "__main__":
    unittest.main()
