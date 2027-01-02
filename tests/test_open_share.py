import json
import unittest
from pathlib import Path
from unittest import mock

from credentials import credentials
from fakeadb import FakeAdb
from fakephone import FakePhone

from puppetroid import adb
from puppetroid.adapter.nodes import Failed, Failure
from puppetroid.phone import Done, Offered, Outcome, open_share
from puppetroid.reconcile import CommandFailed

CONTRACT = json.loads(
    (
        Path(__file__).resolve().parents[1] / "contract/internal/companion.json"
    ).read_text()
)["share"]
MSG = "com.example.messenger"
CHAT = "friend-7"
SHORTCUTS = f"""\
ShortcutInfo {{id=friend 9, flags=0x2081 [DynStrLiv]
  packageName={MSG}
  shortLabel=friend-8, resId=0[null]}}
ShortcutInfo {{id={CHAT}, flags=0x6081 [DynStrLiv]
  packageName={MSG}}}
Success
"""


class SharePhone(FakePhone):
    def __init__(self) -> None:
        super().__init__()
        self.handler = f"priority=0 isDefault=true\n{MSG}/.Shared\n"
        self.broken: str | None = None
        self.shortcuts = SHORTCUTS

    def shell(self, *args: str) -> str:
        self.reads.append(args)
        match args[:3]:
            case ("cmd", "package", "resolve-activity"):
                return self.handler
            case ("cmd", "shortcut", "get-shortcuts"):
                return self.shortcuts if args[-1] == MSG else "Success\n"
        raise AssertionError(args)

    def shell_stdin(self, *args: str) -> str:
        self.stdin_writes.append(args)
        if self.broken is not None:
            raise CommandFailed(self.broken)
        return "Starting: Intent { cmp=puppetroid.companion/.Share (has extras) }\n"


class OpenShare(unittest.TestCase):
    def setUp(self):
        credentials(self, {"serial-phone": "TESTSERIAL01"})
        self.phone = SharePhone()
        self.enterContext(mock.patch.object(adb, "run", FakeAdb(self.phone)))

    def opened(self, *mimes: str, shortcut: str = CHAT) -> Outcome:
        files = [Offered(f"s{n}", f"사진 {n}", m) for n, m in enumerate(mimes)]
        return open_share("phone", "h1", MSG, shortcut, files)

    def test_the_screen_of_the_companion_gets_what_the_contract_lists(self):
        self.assertEqual(self.opened("image/png"), Done())
        [started] = self.phone.stdin_writes
        component = CONTRACT["component"]
        self.assertEqual(
            started[:-5], ("am", "start", "--user", "0", "-n", component, "--es")
        )
        extras = dict(zip(started[7::3], started[8::3], strict=True))
        self.assertEqual(set(extras), set(CONTRACT["extras"]))
        share = json.loads(extras["share"])
        self.assertEqual(set(share), set(CONTRACT["extras"]["share"]))
        self.assertEqual(
            share,
            {
                "component": f"{MSG}/.Shared",
                "shortcut": CHAT,
                "mime": "image/png",
                "files": [{"stream": "s0", "name": "사진 0", "mime": "image/png"}],
            },
        )

    def test_several_files_share_under_the_type_that_covers_them(self):
        for mimes, action, covering in (
            (["image/png"], "SEND", "image/png"),
            (["image/png", "image/png"], "SEND_MULTIPLE", "image/png"),
            (["image/png", "image/jpeg"], "SEND_MULTIPLE", "image/*"),
            (["image/png", "video/mp4"], "SEND_MULTIPLE", "*/*"),
        ):
            with self.subTest(mimes):
                self.phone.reads.clear()
                self.opened(*mimes)
                [resolve, _] = self.phone.reads
                given = dict(zip(resolve[6::2], resolve[7::2], strict=True))
                self.assertEqual(
                    given,
                    {
                        "-a": f"android.intent.action.{action}",
                        "-t": covering,
                        "-p": MSG,
                    },
                )

    def test_a_package_without_one_screen_that_takes_the_files_starts_nothing(self):
        for handler in (
            "No activity found\n",
            "match=0x0\nandroid/com.android.internal.app.ResolverActivity\n",
        ):
            with self.subTest(handler):
                self.phone.handler = handler
                self.assertEqual(self.opened("image/png"), Failed(Failure.NO_HANDLER))
        self.assertEqual(self.phone.stdin_writes, [])

    def test_a_shortcut_that_the_app_does_not_have_starts_nothing(self):
        for shortcut in ("friend-8", "friend", "friend-70"):
            with self.subTest(shortcut):
                self.assertEqual(
                    self.opened("image/png", shortcut=shortcut),
                    Failed(Failure.UNKNOWN_SHORTCUT),
                )
        self.assertEqual(self.phone.stdin_writes, [])
        self.assertEqual(self.opened("image/png", shortcut="friend 9"), Done())

    def test_a_phone_that_hides_the_ids_shares_while_the_app_has_a_shortcut(self):
        self.phone.shortcuts = f"""\
ShortcutInfo {{id=***, flags=0x6089 [DynIc-fStrLiv]
  packageName={MSG}
  shortLabel=***, resId=0[null]}}
Success
"""
        self.assertEqual(self.opened("image/png"), Done())
        self.phone.shortcuts = "Success\n"
        self.assertEqual(self.opened("image/png"), Failed(Failure.UNKNOWN_SHORTCUT))

    def test_a_start_that_the_shell_refuses_failed_with_its_text(self):
        self.phone.broken = "Permission Denial"
        self.assertEqual(
            self.opened("image/png"),
            Failed(Failure.ERROR, detail="Permission Denial"),
        )


if __name__ == "__main__":
    unittest.main()
