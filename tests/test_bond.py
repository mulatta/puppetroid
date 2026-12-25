import json
import unittest

from fakephone import FakePhone

from puppetroid.config import parse_config
from puppetroid.model import Desired, Finding, Reason
from puppetroid.reconcile import CommandFailed, plan, reconcile
from puppetroid.tell import Ends

HOST = "02:00:00:00:00:A1"
PHONE = "02:00:00:00:00:B2"
OTHER = "02:00:00:00:00:C3"
ENDS = Ends(HOST, PHONE)
ON = ("settings", "get", "global", "bluetooth_on")
ADDRESS = ("settings", "get", "secure", "bluetooth_address")
DUMP = ("dumpsys", "bluetooth_manager")
ENABLE = ("cmd", "bluetooth_manager", "enable")
UNKNOWN = Finding("audioLink.access", Reason.COMMAND_FAILED)
OFF = f"Metadata:\n    {HOST} {{profile connection policy(PBAP=0|MAP=0)}}\n"


def devices(*addresses: str) -> str:
    rows = "".join(f"    {address} [ DUAL ] \u200ename\n" for address in addresses)
    return f"  Bonded devices:\n{rows}\n  Scan Mode Changes:\n"


class Radio(FakePhone):
    def __init__(self):
        super().__init__()
        self.answers: dict[tuple[str, ...], str] = {
            ON: "1\n",
            ADDRESS: PHONE,
            DUMP: devices(HOST) + OFF,
        }
        self.fail: tuple[str, ...] = ()

    def shell(self, *args: str) -> str:
        if args == self.fail:
            raise CommandFailed(f"failed {PHONE} 123456")
        if args in self.answers:
            self.reads.append(args)
            return self.answers[args]
        if args == ENABLE:
            self.writes.append(args)
            self.answers[ON] = "1"
            return ""
        return super().shell(*args)


class Bond(unittest.TestCase):
    def setUp(self):
        self.phone = Radio()
        self.desired = Desired(radio_name="Desk")

    def findings(self, ends: Ends | None = ENDS) -> list[Finding]:
        return reconcile(self.phone, self.desired, ends)

    def test_only_a_declared_link_needs_bluetooth(self):
        config = parse_config(
            {
                "version": 1,
                "devices": {
                    "a": {"calls": True, "audioLink": "helper", "radioName": "Desk"},
                    "b": {"calls": True},
                },
            }
        )
        self.assertEqual(config.devices["a"].radio_name, "Desk")
        self.assertIsNone(config.devices["b"].radio_name)
        self.assertEqual(reconcile(self.phone, Desired()), [])
        self.assertTrue(self.phone.answers.keys().isdisjoint(self.phone.reads))

    def test_a_connected_device_counts_as_bonded(self):
        self.phone.answers[DUMP] = (
            f"Bonded devices:\n    (Connected) {HOST} [ DUAL ] Desk\n\n{OFF}"
        )
        self.assertEqual(self.findings(), [])
        self.phone.answers[DUMP] = (
            f"Bonded devices:\n    {HOST} [ DUAL ] Desk\n"
            f"    (Connected) {OTHER} [ DUAL ] Audio\n\n{OFF}"
        )
        self.assertEqual(
            self.findings(),
            [Finding("audioLink.others", Reason.OTHER_BOND, "1", "0")],
        )

    def test_a_run_turns_bluetooth_on_and_the_next_one_reads_the_bonds(self):
        self.phone.answers[ON] = "0"
        self.assertEqual(
            plan(self.phone, self.desired, ENDS)["actions"],
            [
                {
                    "action": "enable_bluetooth",
                    "path": "audioLink.bluetooth",
                    "current": "off",
                    "desired": "on",
                }
            ],
        )
        self.assertEqual(self.phone.writes, [])
        self.assertEqual(self.findings(), [])
        self.assertNotIn(DUMP, self.phone.reads)
        self.assertEqual(self.findings(), [])
        self.assertIn(DUMP, self.phone.reads)
        self.assertEqual(self.phone.writes, [ENABLE])

    def test_a_failed_read_or_write_discloses_no_command_output(self):
        for command in (ON, ADDRESS, DUMP, ENABLE):
            with self.subTest(command=command):
                self.phone.answers[ON] = "0" if command == ENABLE else "1"
                self.phone.fail = command
                (finding,) = self.findings()
                self.assertEqual(finding.reason, Reason.COMMAND_FAILED)
                for secret in (PHONE, "123456"):
                    self.assertNotIn(secret, str(finding))

    def test_no_helper_means_no_controller_to_check(self):
        self.assertEqual(
            [f.reason for f in self.findings(None)],
            [Reason.COMMAND_FAILED, Reason.NO_LINK],
        )
        self.assertEqual(self.phone.writes, [])

    def test_a_missing_or_one_sided_bond_is_reported_once(self):
        for host, phone in ((None, None), (HOST, None), (HOST, OTHER), (None, PHONE)):
            with self.subTest(host=host, phone=phone):
                self.phone.answers[DUMP] = devices(host) + OFF if host else devices()
                self.assertEqual(
                    self.findings(Ends(HOST, phone)),
                    [Finding("audioLink.bond", Reason.DIFFERS, "missing", "present")],
                )
        self.assertEqual(self.phone.writes, [])

    def test_an_unreadable_bond_is_not_a_missing_bond(self):
        for key, values in (
            (ON, ["null", ""]),
            (ADDRESS, ["", "null", "02:00:00:00:00:00", PHONE + "x"]),
            (DUMP, ["", "No bonds", devices(HOST, "bad"), devices("bad " + HOST)]),
        ):
            for value in values:
                with self.subTest(key=key, value=value):
                    self.phone = Radio()
                    self.phone.answers[key] = value
                    (finding,) = self.findings()
                    self.assertEqual(finding.reason, Reason.COMMAND_FAILED)
                    self.assertEqual(self.phone.writes, [])

    def test_a_blank_line_can_end_the_dump(self):
        self.phone.answers[DUMP] = f"Bonded devices:\n  {HOST} Audio\n\n"
        self.assertEqual(self.findings(), [UNKNOWN])

    def test_an_incomplete_list_does_not_prove_a_bond_is_missing(self):
        for dump in (
            "Bonded devices:\n",
            f"Bonded devices:\n  {OTHER} Audio\n",
            f"Bonded devices:\n  {OTHER} Audio\n\n  {HOST} Desk\n\n",
            devices("XX:XX:XX:XX:00:A1"),
        ):
            with self.subTest(dump=dump):
                self.phone.answers[DUMP] = dump
                self.assertEqual(
                    self.findings(), [Finding("audioLink.bond", Reason.COMMAND_FAILED)]
                )

    def test_other_bonds_are_counted_and_kept(self):
        self.phone.answers[DUMP] = (
            devices(HOST.lower(), OTHER, "02:00:00:00:00:D4") + OFF
        )
        self.phone.answers[ADDRESS] = PHONE.lower()
        self.assertEqual(
            self.findings(), [Finding("audioLink.others", Reason.OTHER_BOND, "2", "0")]
        )
        self.assertEqual(self.phone.writes, [])

    def test_only_the_hosts_contact_and_message_access_is_reported(self):
        for address, policy, expected in (
            (HOST, "PBAP=100|MAP=-1", [Reason.ACCESS]),
            ("XX:XX:XX:XX:00:A1", "MAP=100", [Reason.ACCESS]),
            (HOST, "PBAP=0|MAP=0|MAP_CLIENT=100|PBAP_CLIENT=100", []),
            ("XX:XX:XX:XX:00:A1", "PBAP=0|MAP=0", []),
            (OTHER, "PBAP=100|MAP=100", [Reason.COMMAND_FAILED]),
            (HOST, "PBAP=-1|MAP=0", []),
            (HOST, "PBAP=0|MAP=-1", []),
            ("XX:XX:XX:XX:00:A1", "PBAP=-1|MAP=-1", []),
            (HOST, "PBAP=1|MAP=-1", [Reason.COMMAND_FAILED]),
            (HOST, "PBAP=-1|MAP=unknown", [Reason.COMMAND_FAILED]),
            (HOST, "PBAP=-1|MAP=-1|MAP=-1", [Reason.COMMAND_FAILED]),
            (HOST, "MAP=0", [Reason.COMMAND_FAILED]),
            (HOST, "PBAP=0", [Reason.COMMAND_FAILED]),
            (HOST, "PBAP=0|PBAP=-1|MAP=0", [Reason.COMMAND_FAILED]),
            (HOST, "PBAP=0|MAP=100|MAP=0", [Reason.ACCESS]),
        ):
            with self.subTest(address=address, policy=policy):
                self.phone.answers[DUMP] = devices(HOST) + (
                    f"Metadata:\n    {address} last_active_time=0 "
                    f"{{profile connection policy({policy})}}\n"
                )
                findings = plan(self.phone, self.desired, ENDS)["findings"]
                self.assertEqual([f["reason"] for f in findings], expected)
                self.assertNotIn(address, json.dumps(findings))

    def test_duplicate_policy_rows_require_a_finding(self):
        allowed = Finding("audioLink.access", Reason.ACCESS, "allowed", "off")
        for address in (HOST, "XX:XX:XX:XX:00:A1"):
            for policy, expected in (
                ("MAP=-1", UNKNOWN),
                ("MAP=-1|PBAP=-1", UNKNOWN),
                ("MAP=100", allowed),
            ):
                row = f"  {address} {{profile connection policy({policy})}}\n"
                off = f"  {HOST} {{profile connection policy(PBAP=0|MAP=0)}}\n"
                for rows in (off + row, row + off):
                    with self.subTest(rows=rows):
                        self.phone.answers[DUMP] = devices(HOST) + "Metadata:\n" + rows
                        self.assertEqual(self.findings(), [expected])

    def test_ambiguous_policy_preserves_only_a_grant(self):
        other = Finding("audioLink.others", Reason.OTHER_BOND, "1", "0")
        allowed = Finding("audioLink.access", Reason.ACCESS, "allowed", "off")
        dump = devices(HOST, "02:00:00:01:00:A1") + "Metadata:\n"
        masked = "  XX:XX:XX:XX:00:A1 {profile connection policy(MAP=100)}\n"
        for policy, expected in (
            ("PBAP=0|MAP=0", UNKNOWN),
            ("PBAP=-1|MAP=-1", UNKNOWN),
            ("PBAP=100", allowed),
        ):
            full = f"  {HOST} {{profile connection policy({policy})}}\n"
            for rows in (full + masked, masked + full):
                with self.subTest(rows=rows):
                    self.phone.answers[DUMP] = dump + rows
                    self.assertCountEqual(self.findings(), [other, expected])

    def test_unreadable_access_is_not_off(self):
        for metadata in (
            "",
            f"Metadata:\n  {HOST} {{policy(PBAP=0|MAP=0)}}",
            f"Metadata:\n  {HOST} {{profile connection policy(PBAP=0|MAP=0",
        ):
            with self.subTest(metadata=metadata):
                self.phone.answers[DUMP] = devices(HOST) + metadata
                self.assertEqual(self.findings(), [UNKNOWN])

    def test_a_device_name_is_not_a_profile_policy(self):
        self.phone.answers[DUMP] = devices(
            HOST + " {profile connection policy(MAP=100)}"
        )
        self.assertEqual(self.findings(), [UNKNOWN])

    def test_a_masked_address_that_fits_two_bonds_identifies_neither(self):
        for policy in ("PBAP=100", "PBAP=0|MAP=0"):
            with self.subTest(policy=policy):
                self.phone.answers[DUMP] = devices(HOST, "02:00:00:01:00:A1") + (
                    "Metadata:\n    XX:XX:XX:XX:00:A1 last_active_time=0 "
                    f"{{profile connection policy({policy})}}\n"
                )
                self.assertCountEqual(
                    self.findings(),
                    [Finding("audioLink.others", Reason.OTHER_BOND, "1", "0"), UNKNOWN],
                )


if __name__ == "__main__":
    unittest.main()
