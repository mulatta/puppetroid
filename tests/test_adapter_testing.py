import asyncio
import io
import re
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from fakecompanion import Adapter
from fakescreen import PACKAGE, TOAST, element, hierarchy
from test_grants import (
    ALLOWED,
    APP_SHOWN,
    BUTTON,
    FIELD,
    LIST,
    MALFORMED,
    OTHER,
    REFUSED,
    SEND,
    SETTINGS,
    WIDGET,
    Front,
    Granted,
)

from puppetroid.adapter import Connection, Refused, connect, testing
from puppetroid.adapter.access import Adapter as Rights
from puppetroid.adapter.access import Channel
from puppetroid.adapter.rights import ConfigError, read_rights
from puppetroid.adapter.screen import Failed
from puppetroid.adapter.testing import FakeOwner, Screen, View
from puppetroid.config import parse_config

WAIT = 5
MAIN = '\n\nif __name__ == "__main__":\n'
DOCUMENT = Path(__file__).parents[1] / "docs" / "guide" / "write-an-adapter.md"
APP = "com.example.notes"
SENDING = f"""
app = "{PACKAGE}"

[macro.send]
tap = ["send"]
text = ["field"]

[macro.watch]
"""
SHARING = f"""
app = "{APP}"
claims = ["notifications"]

[macro.share]
"""
NOTES = f"""
app = "{APP}"

[macro.add]
tap = ["save"]
text = ["note"]

[macro.read]
"""
EMPTY = Screen(APP, View("note", clickable=True), View("save", "Save"))
GONE = {"selector": {"text": "비밀 설정"}, "timeout": 0}
UNLIKE = {"screen.info": ("width", "height", "rotation"), "input.text": ("screen",)}
NOT_COMPARED = {"files.put", "files.fetched", "share.send"}
SAVED = Screen(APP, View("list", children=(View(text="milk"),)))


def view(node: ET.Element) -> View:
    left, top, right, bottom = map(int, re.findall(r"-?\d+", node.attrib["bounds"]))
    return View(
        node.attrib["resource-id"],
        node.attrib["text"],
        desc=node.attrib["content-desc"],
        class_name=node.attrib["class"],
        package=node.attrib["package"],
        bounds=(left, top, right, bottom),
        clickable=node.attrib["clickable"] == "true",
        long_clickable=node.attrib["long-clickable"] == "true",
        enabled=node.attrib["enabled"] == "true",
        children=tuple(view(child) for child in node),
    )


def screen(dump: str, front: str) -> Screen:
    return Screen(front, *(view(node) for node in ET.fromstring(dump)))


class Beside(Granted):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        rights = root / "puppetroid.toml"
        rights.write_text(SENDING)
        self.fake = await self.enterAsyncContext(FakeOwner("macros", rights))
        self.fake.toast = TOAST
        self.users.connect_as("macros")
        self.dump, self.front = APP_SHOWN, PACKAGE

    async def both(self, name: str | None = "macros") -> list[Adapter]:
        adapters = [
            await Adapter.connect(path, name) for path in (self.socket, self.fake.path)
        ]
        for adapter in adapters:
            self.addAsyncCleanup(adapter.close)
        return adapters

    async def same(self, adapters: list[Adapter], op: str, **args: Any) -> Any:
        self.show(self.dump, self.front)
        self.fake.show(screen(self.dump, self.front))
        real, fake = [
            await asyncio.wait_for(adapter.request(op, **args), WAIT)
            for adapter in adapters
        ]
        for response in (real, fake):
            result = response.get("result", {})
            for hidden in UNLIKE.get(op, ()):
                result.pop(hidden, None)
            for shown in (result, result.get("screen", {})):
                shown.pop("version", None)
        self.assertEqual(fake, real)
        return real


class Parity(Beside):
    async def test_a_macro_gets_the_answers_of_the_owner(self):
        adapters = await self.both()
        await self.same(adapters, "lease.open", grant="send")
        said = {
            op: [await self.compare(adapters, op, args) for args in rows]
            for op, rows in (*ALLOWED.items(), *REFUSED.items())
            if op not in NOT_COMPARED
        }
        self.assertEqual(set(said), {*ALLOWED, *REFUSED} - NOT_COMPARED)

    async def compare(self, adapters: list[Adapter], op: str, args: Any) -> Any:
        with self.subTest(op=op, args=args):
            return await self.same(adapters, op, **args)

    async def test_a_malformed_request_gets_the_error_of_the_owner(self):
        adapters = await self.both()
        await self.same(adapters, "lease.open", grant="send")
        present = {"selector": {"res_id": SEND}, "until": "present"}
        swipe = {"selector": {"res_id": LIST}}
        scroll = {"container": {"res_id": LIST}, "target": {"text": "우유"}}
        tap = {"selector": {"res_id": SEND}}
        for op, args in (
            *((op, args) for op, args, _ in MALFORMED),
            ("lease.open", {"grant": "send"}),
            ("screen.read", {"all": "yes"}),
            ("screen.wait", present | {"until": "gone", "timeout": 1}),
            ("screen.wait", present | {"timeout": 61}),
            ("screen.wait", present | {"timeout": "5"}),
            ("screen.wait", present),
            ("screen.wait", {"until": "present", "timeout": 1}),
            ("screen.wait", present | {"until": "idle", "timeout": 1}),
            ("input.text", {"selector": {"res_id": FIELD}, "text": 5}),
            ("input.text", {"selector": {"res_id": FIELD}}),
            ("input.swipe", swipe),
            ("input.swipe", swipe | {"direction": "out"}),
            ("screen.scroll", scroll | {"direction": "out"}),
            ("input.tap", tap | {"then": "look"}),
            ("input.tap", tap | {"rest": 1}),
            ("input.tap", tap | {"then": "read", "rest": 61}),
        ):
            said = await self.compare(adapters, op, args)
            self.assertFalse(said["ok"], said)

    async def test_an_op_outside_the_rights_gets_the_error_of_the_owner(self):
        before = await self.both(None)
        for op, args in (
            ("device.wait_ready", {}),
            ("lease.open", {"grant": "send"}),
            ("hello", {"adapter": "nobody", "protocol": 2}),
            ("hello", {"adapter": "macros", "protocol": 3}),
            ("hello", {"adapter": "macros"}),
            ("hello", {"adapter": 5, "protocol": 2}),
        ):
            said = await self.compare(before, op, args)
            self.assertFalse(said["ok"], said)
        await self.same(before, "hello", adapter="macros", protocol=2)
        for op, args in (
            ("hello", {"adapter": "macros", "protocol": 2}),
            ("screen.gone", {}),
            ("device.plan", {}),
            ("notifications.subscribe", {}),
            ("notifications.reply", {"session": "s1", "key": "k"}),
            ("sms.send", {"address": "x", "text": "y"}),
            ("call.answer", {"call": "c7"}),
        ):
            said = await self.compare(before, op, args)
            self.assertFalse(said["ok"], said)

    async def test_a_lease_opens_and_ends_as_the_owners_does(self):
        adapters = await self.both()
        for op, args in (
            ("screen.read", {}),
            ("lease.close", {}),
            ("lease.open", {}),
            ("lease.open", {"grant": "fetch"}),
            ("lease.open", {"grant": "send", "timeout": 61}),
            ("lease.open", {"grant": "send", "timeout": 0}),
            ("lease.open", {"grant": "send", "wait": -1}),
        ):
            said = await self.compare(adapters, op, args)
            self.assertFalse(said["ok"], said)
        opened = await self.same(adapters, "lease.open", grant="send", timeout=7)
        self.assertEqual(opened["result"], {"timeout": 7, "app": PACKAGE})
        others = await self.both()
        refused = await self.same(others, "lease.open", grant="watch", wait=0)
        self.assertIn("not free within 0 s", refused["error"])
        self.assertTrue((await self.same(adapters, "lease.close"))["ok"])
        for op in ("lease.close", "screen.read"):
            said = await self.same(adapters, op)
            self.assertEqual(said["error"], "the lease was closed")

    async def test_a_lease_is_refused_while_another_party_uses_the_screen(self):
        self.users.connect_as("test")
        holder = await self.leased()
        self.users.connect_as("macros")
        adapters = await self.both()
        args = {"grant": "send", "unless_in_use": True}
        async with self.fake.using():
            refused = await self.same(adapters, "lease.open", **args)
            self.assertEqual(refused["reason"], "screen_in_use")
            after = await self.same(adapters, "screen.read")
            self.assertNotIn("reason", after)
            waits = await self.same(adapters, "lease.open", grant="send", wait=0)
            self.assertNotIn("reason", waits)
        await holder.call("lease.close")
        self.assertTrue((await self.same(adapters, "lease.open", **args))["ok"])

    async def test_an_adapter_with_macros_may_say_that_it_is_done(self):
        said = await self.same(await self.both(), "screen.done")
        self.assertEqual(said["result"], {})

    async def test_another_app_in_front_or_beside_is_out_of_reach_the_same_way(self):
        adapters = await self.both()
        await self.same(adapters, "lease.open", grant="send")
        for self.dump in (SETTINGS, WIDGET):
            self.front = OTHER
            for op, args in (
                *Front.ACTS,
                ("input.key", {"key": "home"}),
                ("input.tap", {"selector": {"res_id": SEND}}),
                (
                    "input.tap",
                    {"selector": {"res_id": SEND, "within": {"text": "위젯"}}},
                ),
                ("input.text", {"selector": {"res_id": FIELD}, "text": "달걀"}),
                ("screen.read", {}),
                ("screen.read", {"all": True}),
                ("screen.wait", GONE | {"until": "absent"}),
                ("screen.wait", GONE | {"until": "present"}),
            ):
                await self.compare(adapters, op, args)

    async def test_a_node_that_is_twice_there_or_off_is_not_tapped(self):
        adapters = await self.both()
        await self.same(adapters, "lease.open", grant="send")
        for self.dump, reason in (
            (hierarchy(element("FrameLayout", BUTTON, BUTTON)), "ambiguous"),
            (
                hierarchy(BUTTON.replace('enabled="true"', 'enabled="false"')),
                "disabled",
            ),
            (hierarchy(element("FrameLayout")), "no_match"),
        ):
            said = await self.compare(
                adapters, "input.tap", {"selector": {"res_id": SEND}}
            )
            self.assertEqual(said["result"]["reason"], reason)


class Notes(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.rights = Path(self.enterContext(tempfile.TemporaryDirectory())) / "r.toml"
        self.rights.write_text(NOTES)

    async def phone(self, **given: Any) -> Connection:
        self.owner = await self.enterAsyncContext(
            FakeOwner("notes", str(self.rights), **given)
        )
        phone = await asyncio.wait_for(connect("notes", self.owner.path), WAIT)
        self.addAsyncCleanup(phone.close)
        return phone

    async def test_a_macro_drives_the_screens_of_the_test(self):
        phone = await self.phone(
            after={("app.start", APP): EMPTY, ("input.tap", "save"): SAVED}
        )
        async with phone.screen("add") as d:
            await d.app_start(APP)
            await d(resourceId="note").set_text("milk")
            self.assertEqual(await d(resourceId="note").get_text(), "milk")
            await d(resourceId="save").click()
            self.assertTrue(await d(resourceId="list").child(text="milk").exists)
            self.assertTrue(await d(resourceId="list").scroll.to(text="milk"))
            await d.press("back")
            await d.press("home")
            self.assertEqual(await d.nodes(), [])
        self.assertEqual(
            self.owner.done,
            [
                ("app.start", APP),
                ("input.text", "note", "milk"),
                ("input.tap", "save"),
                ("screen.scroll", "list", "vertical"),
                ("input.key", "back"),
                ("input.key", "home"),
            ],
        )

    async def test_a_tap_that_the_file_lacks_fails_with_the_owners_words(self):
        phone = await self.phone(shown=EMPTY)
        with self.assertRaises(Refused) as refused:
            async with phone.screen("read") as d:
                await d(resourceId="save").click()
        self.assertEqual(
            str(refused.exception), "adapter 'notes' has no grant for input.tap"
        )
        self.assertEqual(self.owner.done, [])

    async def test_an_app_that_is_not_in_front_fails_the_macro(self):
        phone = await self.phone()
        async with phone.screen("add") as d:
            with self.assertRaises(Failed) as failed:
                await d.press("back")
            self.assertEqual(failed.exception.reason, "outside_grant")

    async def test_a_macro_waits_for_a_screen_that_comes_later(self):
        phone = await self.phone(shown=EMPTY)
        asyncio.get_running_loop().call_later(0.05, self.owner.show, SAVED)
        async with phone.screen("read") as d:
            self.assertTrue(await d(resourceId="list").wait(timeout=WAIT))
            self.assertFalse(await d(resourceId="note").wait(timeout=0))
            self.assertFalse(await d(resourceId="list").scroll.to(text="bread"))

    async def test_a_macro_that_does_not_wait_for_a_late_screen_fails(self):
        phone = await self.phone(after={("app.start", APP): EMPTY}, delay=0.05)
        async with phone.screen("add") as d:
            await d.app_start(APP)
            with self.assertRaises(Failed) as failed:
                await d(resourceId="save").click()
            self.assertEqual(failed.exception.reason, "no_match")
            self.assertTrue(await d(resourceId="save").wait(timeout=WAIT))
            await d(resourceId="save").click()

    async def test_two_macros_take_turns_and_an_error_gives_the_turn_back(self):
        phone = await self.phone(shown=EMPTY)
        order: list[str] = []

        async def macro(name: str) -> None:
            async with phone.screen("read"):
                order.append(name)
                await asyncio.sleep(0.02)
                order.append(name)
                raise ZeroDivisionError

        ended = await asyncio.wait_for(
            asyncio.gather(macro("a"), macro("b"), return_exceptions=True), WAIT
        )
        self.assertEqual([type(error) for error in ended], [ZeroDivisionError] * 2)
        self.assertEqual(order, ["a", "a", "b", "b"])

    async def test_a_lease_ends_at_its_timeout(self):
        phone = await self.phone(shown=EMPTY)
        with self.assertRaisesRegex(Refused, "the lease timed out"):
            async with phone.screen("read", timeout=1) as d:
                await asyncio.sleep(1.1)
                await d.nodes()
        async with phone.screen("read", wait=0):
            pass

    async def test_a_lease_that_waits_is_refused_when_the_screen_comes_into_use(self):
        phone = await self.phone(shown=EMPTY)
        async with phone.screen("read"):
            waits = asyncio.create_task(self.opens(phone))
            await self.asked("lease.open", 2)
            uses = asyncio.create_task(self.uses())
            await asyncio.sleep(0.05)
            self.assertFalse(waits.done())
        with self.assertRaises(Refused) as refused:
            await asyncio.wait_for(waits, WAIT)
        self.assertEqual(refused.exception.reason, "screen_in_use")
        await uses
        await self.opens(phone)

    async def opens(self, phone: Connection) -> None:
        async with phone.screen("read", unless_in_use=True):
            pass

    async def uses(self) -> None:
        async with self.owner.using():
            await asyncio.sleep(0.05)

    async def asked(self, op: str, times: int) -> None:
        async with asyncio.timeout(WAIT):
            while self.owner.ops.count(op) < times:
                await asyncio.sleep(0.01)


class Share(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        rights = Path(self.enterContext(tempfile.TemporaryDirectory())) / "r.toml"
        rights.write_text(SHARING)
        self.owner = await self.enterAsyncContext(
            FakeOwner("notes", rights, after={("share.send", APP): SAVED})
        )
        self.phone = await asyncio.wait_for(connect("notes", self.owner.path), WAIT)
        self.addAsyncCleanup(self.phone.close)

    async def test_an_app_gets_the_bytes_of_a_share_and_shows_its_screen(self):
        data = bytes(range(256)) * 1000
        async with self.phone.put_file("a.png", "image/png", io.BytesIO(data)) as file:
            self.assertEqual([*self.owner.files.values()], [data])
            async with self.phone.screen("share") as d:
                shared = await d.share("friend-7", [file], ref="invented:1")
                self.assertTrue(await d(resourceId="list").exists)
        self.assertEqual(shared, {"outcome": "executed"})
        self.assertEqual(
            self.owner.shares,
            [
                {
                    "package": APP,
                    "shortcut": "friend-7",
                    "ref": "invented:1",
                    "files": [{"name": "a.png", "mime": "image/png", "data": data}],
                }
            ],
        )
        async with asyncio.timeout(WAIT):
            while self.owner.files:
                await asyncio.sleep(0.01)

    async def test_a_share_that_failed_reaches_no_app(self):
        self.owner.share_answers = [{"outcome": "failed", "reason": "locked"}]
        async with (
            self.phone.put_file("a.png", "image/png", io.BytesIO(b"a")) as file,
            self.phone.screen("share") as d,
        ):
            self.assertEqual(
                await d.share("friend-7", [file]),
                {"outcome": "failed", "reason": "locked"},
            )
            self.assertFalse(await d(resourceId="list").exists)

    async def test_a_shared_file_is_fetched_once_the_app_fetches(self):
        self.owner.app_fetches.clear()
        async with (
            self.phone.put_file("a.png", "image/png", io.BytesIO(b"a")) as file,
            self.phone.screen("share") as d,
        ):
            self.owner.app_fetches.set()
            self.assertFalse(await self.phone.fetched(file, 0))
            self.owner.app_fetches.clear()
            await d.share("friend-7", [file])
            self.assertFalse(await self.phone.fetched(file, 0))
            waiting = asyncio.create_task(self.phone.fetched(file, 5))
            await asyncio.sleep(0.02)
            self.owner.app_fetches.set()
            self.assertTrue(await waiting)

    async def test_a_file_that_the_phone_lacks_is_refused_with_the_owners_reason(self):
        async with self.phone.screen("share") as d:
            gone = {"file": "gone", "name": "a.png", "mime": "image/png"}
            with self.assertRaises(Refused) as refused:
                await d.share("friend-7", [gone])
            self.assertEqual(refused.exception.reason, "unknown_file")
            await self.phone.call("files.put", file="half", data="aGkh", last=False)
            with self.assertRaises(Refused) as refused:
                await d.share("friend-7", [gone | {"file": "half"}])
            self.assertEqual(refused.exception.reason, "incomplete")
        for file, reason in (("gone", "unknown_file"), ("half", "incomplete")):
            with self.subTest(file=file), self.assertRaises(Refused) as refused:
                await self.phone.fetched(gone | {"file": file}, 0)
            self.assertEqual(refused.exception.reason, reason)


class File(unittest.TestCase):
    def read(self, text: str) -> Rights:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "puppetroid.toml")
            path.write_text(text)
            return read_rights("notes", path)

    def test_it_gives_the_rights_that_the_config_of_the_owner_gives(self):
        rights = self.read(NOTES)
        ids = {"tap": ["save"], "text": ["note"]}
        config = parse_config(
            {
                "version": 1,
                "devices": {"phone": {}},
                "adapters": {
                    "notes": {
                        "device": "phone",
                        "user": "notes",
                        "grants": {"add": {"app": APP} | ids, "read": {"app": APP}},
                    }
                },
            }
        )
        self.assertEqual(rights.screen, config.adapters["notes"].screen)

    def test_a_claim_opens_its_channel(self):
        self.assertEqual(
            self.read(f'app = "{APP}"\nclaims = ["notifications", "sms"]\n'),
            Rights(
                "notes",
                frozenset({Channel.NOTIFICATIONS, Channel.SMS}),
                frozenset({f"notifications/{APP}", "sms"}),
            ),
        )

    def test_a_file_that_the_module_refuses_is_refused(self):
        for text, where in (
            ("tap = []", "unsupported fields ['tap']"),
            (
                f'app = "{APP}"\n[macro.add]\ntaps = []',
                "macro.add: unsupported fields ['taps']",
            ),
            ("[macro.add]\ntap = []", "has to set app for macro.add"),
            ('claims = ["notifications"]', "has to set app for claims.notifications"),
            ('claims = ["screen"]', "claims[0]"),
            ('claims = "sms"', "claims"),
            ('app = "com..example"', "app"),
            (f'app = "{APP}"\n[macro.add]\ntap = ["{APP}:id/a"]', "macro.add.tap[0]"),
            ("app =", "puppetroid.toml"),
        ):
            with self.subTest(text=text), self.assertRaises(ConfigError) as refused:
                self.read(text)
            self.assertIn(where, str(refused.exception))


class Document(unittest.TestCase):
    def test_its_files_pass_and_show_the_refusal_that_it_names(self):
        text = DOCUMENT.read_text()
        files = dict(
            re.findall(r"Write `([\w.]+)`:\n\n```\w+\n(.*?)```", text, re.DOTALL)
        )
        self.assertEqual(set(files), {"puppetroid.toml", "notes.py", "test_notes.py"})
        [refusal] = re.findall(r"```text\n(.*?)\n```", text, re.DOTALL)
        [(granted, refused)] = re.findall(
            r"Change `(tap = .*?)` in `puppetroid.toml` to `(.*?)`", text
        )
        [more] = re.findall(
            r"`\[macro.look\]`.*?:\n\n```python\n(.*?)```", text, re.DOTALL
        )
        files["puppetroid.toml"] += "\n[macro.look]\n"
        files["test_notes.py"] = files["test_notes.py"].replace(MAIN, more + MAIN)
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name, content in files.items():
            (root / name).write_text(content)
        said = self.run_in(root)[1]
        self.assertRegex(said, r"Ran 3 tests in .*\n\nOK\n\Z")
        (root / "puppetroid.toml").write_text(
            files["puppetroid.toml"].replace(granted, refused)
        )
        status, said = self.run_in(root)
        self.assertEqual(status, 1)
        self.assertIn(refusal, said)

    def run_in(self, root: Path) -> tuple[int, str]:
        source = str(Path(testing.__file__).parents[2])
        ran = subprocess.run(
            [sys.executable, "-m", "unittest"],
            cwd=root,
            env={"PYTHONPATH": source, "PYTHONDONTWRITEBYTECODE": "1"},
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        return ran.returncode, ran.stderr


if __name__ == "__main__":
    unittest.main()
