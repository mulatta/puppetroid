import asyncio
import base64
import contextlib
import hashlib
import io
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from fakecompanion import Adapter
from fakepicture import HEIGHT, JPEG, SMALL, TOP, WIDTH
from fakescreen import PACKAGE, TOAST
from test_audit import KEY, Clock, at
from test_capture import ON_PIN, Capturing

from puppetroid import audit as audit_module
from puppetroid import cli
from puppetroid.audit import Audit, Held, Ledger, OpRecord, Picture
from puppetroid.config import ConfigError, parse_config

MILK = {"text": "우유"}
AFTER = {"then": "read", "rest": 0}
NAME = hashlib.sha256(JPEG).hexdigest() + ".jpg"


class Seen(Capturing):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.sinks = self.recorded.to_real_sinks(self)
        ledger = self.recorded.audit.ledger
        assert ledger is not None
        self.ledger = ledger

    def held(self, id: int) -> Held:
        held = self.recorded.audit.content(id)
        assert isinstance(held, Held), held
        return held

    def journal(self) -> str:
        return "\n".join(self.recorded.lines)

    async def operator(self) -> Adapter:
        self.users.peer = os.getuid()
        operator = await Adapter.connect(self.socket)
        self.addAsyncCleanup(operator.close)
        await operator.call("lease.open")
        return operator

    async def show_picture(self, id: int) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        peer, self.users.peer = self.users.peer, os.getuid()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = await asyncio.to_thread(
                cli.main,
                ["audit", "show", str(id), "--picture", "--socket", str(self.socket)],
            )
        self.users.peer = peer
        return status, out.getvalue(), err.getvalue()

    def break_contents(self) -> None:
        [path] = self.ledger.directory.glob("content-*")
        self.ledger.contents.close()
        path.unlink()
        path.mkdir()


class Kept(Seen):
    async def test_the_picture_that_an_agent_got_is_kept(self):
        adapter = await self.named("test")
        taken = await adapter.call("screen.capture")
        held = self.held(self.last()["id"])
        self.assertEqual(held.picture, base64.b64decode(taken["picture"]))
        self.assertEqual(
            held.content["picture"],
            SMALL
            | {
                "sha256": hashlib.sha256(JPEG).hexdigest(),
                "bytes": len(JPEG),
                "top": TOP,
                "screen": [WIDTH, HEIGHT],
            },
        )
        self.assertNotIn(taken["picture"], self.journal())

    async def test_a_macro_and_the_command_line_leave_what_they_read(self):
        self.declare(grants={"see": {"app": PACKAGE}})
        macro = await self.named("test")
        await macro.call("lease.open", grant="see")
        await macro.call("screen.read")
        read = self.held(self.last()["id"]).content["read"]
        self.assertEqual(read["app"], PACKAGE)
        self.assertIn("우유", [node.get("text") for node in read["nodes"]])
        await macro.close()
        await self.owner.settle()
        operator = await self.operator()
        await operator.call("screen.read")
        self.assertEqual(self.held(self.last()["id"]).content["read"], read)
        self.assertEqual(self.last()["app"], PACKAGE)

    async def test_each_node_that_the_answer_held_is_kept_with_its_place(self):
        adapter = await self.named("test")
        answer = await adapter.call("screen.read", all=True)
        kept = self.held(self.last()["id"]).content["read"]["nodes"]
        self.assertEqual(
            [node["bounds"] for node in kept],
            [node["bounds"] for node in answer["nodes"]],
        )
        self.assertEqual(
            [node.get("parent") for node in kept],
            [node["parent"] for node in answer["nodes"]],
        )

    async def test_the_place_of_a_touch_is_in_the_content_alone(self):
        operator = await self.operator()
        for op, args in (
            ("input.tap", {"x": 7, "y": 9}),
            (
                "input.swipe",
                {"from": {"x": 1, "y": 2}, "to": {"x": 3, "y": 4}, "ms": 100},
            ),
        ):
            with self.subTest(op=op):
                self.phone.answers["swipe"] = True
                await operator.call(op, **args)
                places = {k: v for k, v in args.items() if k != "ms"}
                self.assertEqual(self.held(self.last()["id"]).content["args"], places)
                self.assertFalse(places.keys() & self.last()["args"].keys())


class Linked(Seen):
    async def test_a_tap_names_the_record_of_the_picture_it_was_made_on(self):
        adapter = await self.named("test")
        on_pin = await self.captured(adapter)
        pictured = self.last()["id"]
        await adapter.call("screen.read")
        await adapter.call("input.tap", **on_pin)
        tapped = self.last()
        self.assertEqual(tapped["saw"], pictured)
        self.assertNotIn("at", tapped["args"])
        self.assertEqual(self.held(tapped["id"]).content["args"], {"at": on_pin["at"]})

    async def test_a_write_names_the_last_screen_that_its_caller_got(self):
        operator = await self.operator()
        await operator.call("input.tap", x=1, y=1)
        self.assertNotIn("saw", self.last())
        await operator.call("screen.read")
        read = self.last()
        self.assertNotIn("saw", read)
        await operator.call("input.tap", selector=MILK, **AFTER)
        first = self.last()
        self.assertEqual(first["saw"], read["id"])
        await operator.call("input.key", key="back")
        self.assertEqual(self.last()["saw"], first["id"])

    async def test_a_screen_of_another_caller_is_not_named(self):
        adapter = await self.named("test")
        seen = (await adapter.call("screen.read"))["version"]
        other = await self.named("agent")
        await other.call("input.key", key="back", seen=seen)
        self.assertNotIn("saw", self.last())

    async def test_a_write_names_the_screen_that_its_caller_says_it_acts_on(self):
        adapter = await self.named("test")
        first = await adapter.call("screen.read")
        given = self.last()["id"]
        self.assertEqual(first["record"], given)
        await adapter.call("screen.read", within=MILK)
        seen = {"seen": first["version"]}
        other = await self.named("agent")
        foreign = (await other.call("screen.read"))["record"]
        for saw, kept in ((given, given), (None, None), (foreign, None)):
            with self.subTest(saw=saw):
                await adapter.call("input.key", key="back", saw=saw, **seen)
                self.assertEqual(self.last().get("saw"), kept)
                seen["seen"] += 1


class Withheld(Seen):
    async def test_a_screen_that_was_not_kept_is_not_given(self):
        self.declare(requires={"screen": True}, capture=[PACKAGE])
        self.phone.answers["getLastToast"] = TOAST
        adapter = await self.named("test")
        await adapter.call("screen.read")
        self.break_contents()
        self.phone.answers["deviceInfo"] = {
            "currentPackageName": PACKAGE,
            "displayWidth": 400,
            "displayHeight": 820,
            "displayRotation": 0,
            "screenOn": True,
        }
        gone = {"selector": {"text": "없음"}, "until": "absent", "timeout": 0}
        for op, args in (
            ("screen.read", {}),
            ("screen.capture", {}),
            ("screen.toast", {}),
            ("screen.info", {}),
            ("screen.wait", gone),
        ):
            with self.subTest(op=op):
                answer = await adapter.request(op, **args)
                self.assertFalse(answer["ok"])
                self.assertIn("audit unavailable", answer["error"])
                self.assertNotIn("result", answer)

    async def test_a_picture_that_was_not_kept_is_not_given(self):
        adapter = await self.named("test")
        await adapter.call("screen.capture")
        [day] = self.ledger.directory.glob("pictures-*")
        for path in day.iterdir():
            path.unlink()
        day.rmdir()
        day.touch()
        answer = await adapter.request("screen.capture")
        self.assertIn("audit unavailable", answer["error"])

    async def test_a_write_that_ran_says_so_and_leaves_its_screen_out(self):
        adapter = await self.named("test")
        seen = (await adapter.call("screen.read"))["version"]
        call = self.phone.call

        def called(method: str, params: list[Any], timeout: float) -> Any:
            if method == "click":
                self.break_contents()
            return call(method, params, timeout)

        self.phone.call = called
        result = await adapter.call("input.tap", selector=MILK, seen=seen, **AFTER)
        self.assertEqual(result, {"outcome": "done", "unread": "not_recorded"})

    async def test_a_screen_that_was_not_given_is_not_named(self):
        adapter = await self.named("test")
        first = await adapter.call("screen.read")
        given = self.last()["id"]
        self.break_contents()
        self.assertFalse((await adapter.request("screen.read"))["ok"])
        [path] = self.ledger.directory.glob("content-*")
        path.rmdir()
        await adapter.call("screen.done")
        await adapter.call("input.key", key="back", seen=first["version"])
        self.assertEqual(self.last()["saw"], given)

    async def test_a_wait_that_found_nothing_is_no_screen_that_its_caller_saw(self):
        operator = await self.operator()
        await operator.call("screen.read")
        seen = self.last()["id"]
        for until in ("present", "absent"):
            waited = await operator.call(
                "screen.wait", selector={"text": "없음"}, until=until, timeout=0
            )
            self.assertEqual(waited.get("nodes", []), [])
        await operator.call("input.tap", selector=MILK)
        self.assertEqual(self.last()["saw"], seen)

    async def test_an_empty_wait_gives_an_agent_no_record(self):
        adapter = await self.named("test")
        waited = await adapter.call(
            "screen.wait", selector={"text": "없음"}, until="present", timeout=0
        )
        self.assertNotIn("record", waited)


class LookedUp(Seen):
    async def test_a_tap_is_drawn_on_the_picture_that_it_was_made_on(self):
        adapter = await self.named("test")
        on_pin = await self.captured(adapter)
        pictured = self.last()["id"]
        await adapter.call("input.tap", **on_pin)
        tapped = self.last()["id"]
        status, drawn, err = await self.show_picture(tapped)
        self.assertEqual((status, err), (cli.NO_DIFF, ""))
        self.assertIn(base64.b64encode(JPEG).decode(), drawn)
        self.assertIn(f'cx="{ON_PIN["x"]}" cy="{ON_PIN["y"]}"', drawn)
        _, plain, _ = await self.show_picture(pictured)
        self.assertIn(base64.b64encode(JPEG).decode(), plain)
        self.assertNotIn("<circle", plain)

    async def test_it_says_when_there_is_no_picture(self):
        adapter = await self.named("test")
        on_pin = await self.captured(adapter)
        pictured = self.last()["id"]
        await adapter.call("input.tap", **on_pin)
        tapped = self.last()["id"]
        await adapter.call("screen.read")
        status, out, err = await self.show_picture(self.last()["id"])
        self.assertEqual((status, out), (cli.ERROR, ""))
        self.assertIn("no picture", err)
        [path] = self.ledger.directory.glob("pictures-*/*")
        path.write_bytes(b"another")
        for id in (pictured, tapped):
            _, _, err = await self.show_picture(id)
            self.assertIn("the picture was changed", err)
        path.unlink()
        _, _, err = await self.show_picture(tapped)
        self.assertIn("the picture is no longer kept", err)

    async def test_a_key_shows_the_picture_that_it_acted_on(self):
        adapter = await self.named("test")
        seen = (await adapter.call("screen.capture"))["version"]
        await adapter.call("input.key", key="back", seen=seen)
        status, drawn, err = await self.show_picture(self.last()["id"])
        self.assertEqual((status, err), (cli.NO_DIFF, ""))
        self.assertIn(base64.b64encode(JPEG).decode(), drawn)

    async def test_a_refused_place_that_is_no_number_is_not_drawn(self):
        adapter = await self.named("test")
        on_pin = await self.captured(adapter)
        for place in ({"x": '"/><script>', "y": 1}, {"x": 1}, {"y": True, "x": 1}):
            with self.subTest(place=place):
                at = {"capture": on_pin["at"]["capture"]} | place
                answer = await adapter.request("input.tap", **on_pin | {"at": at})
                self.assertFalse(answer["ok"])
                status, drawn, err = await self.show_picture(self.last()["id"])
                self.assertEqual((status, err), (cli.NO_DIFF, ""))
                self.assertNotIn("script", drawn)
                self.assertNotIn("<circle", drawn)

    async def test_a_picture_says_when_the_place_of_the_touch_is_gone(self):
        adapter = await self.named("test")
        on_pin = await self.captured(adapter)
        await adapter.call("input.tap", **on_pin)
        tapped = self.last()["id"]
        [path] = self.ledger.directory.glob("content-*")
        named = f'{{"id":{tapped},'.encode()
        lines = path.read_bytes().splitlines(keepends=True)
        path.write_bytes(b"".join(x for x in lines if not x.startswith(named)))
        status, drawn, err = await self.show_picture(tapped)
        self.assertEqual(status, cli.NO_DIFF)
        self.assertIn("the place of this touch is not drawn", err)
        self.assertIn("the content is missing", err)
        self.assertIn("the place of this touch is not drawn", drawn)
        self.assertNotIn("<circle", drawn)

    async def test_a_touch_above_the_picture_is_in_view(self):
        self.declare(requires={"screen": True}, capture=[PACKAGE])
        adapter = await self.named("test")
        await adapter.call("screen.capture")
        await adapter.call("lease.open")
        await adapter.call("input.tap", x=10, y=1, **AFTER)
        status, drawn, err = await self.show_picture(self.last()["id"])
        self.assertEqual((status, err), (cli.NO_DIFF, ""))
        _, top, _, height = map(
            int, drawn.split('viewBox="', 1)[1].split('"', 1)[0].split()
        )
        y = int(drawn.split('cy="', 1)[1].split('"', 1)[0])
        self.assertLess(y, 0)
        self.assertLessEqual(top, y - 16)
        self.assertGreater(top + height, 0)


class Files(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory())) / "a"
        self.clock = Clock(at(2026, 12, 1))
        self.logged: list[str] = []
        ledger = Ledger(self.directory, log=self.logged.append)
        self.addCleanup(ledger.close)
        self.lines: list[str] = []
        self.audit = Audit(
            KEY,
            [lambda line, _: self.lines.append(line)],
            clock=self.clock,
            ledger=ledger,
            log=print,
        )

    def write(self, jpeg: bytes) -> int:
        record = OpRecord("adapter:a", "phone", "screen.capture", {}, None, "ok", 1)
        id = self.audit.record(record, None, Picture(jpeg))
        self.assertIsNone(self.audit.settled(id).result(5))
        return id

    def files(self) -> list[Path]:
        return sorted(self.directory.glob("pictures-*/*"))

    def picture(self, id: int) -> bytes | None:
        held = self.audit.content(id)
        assert isinstance(held, Held), held
        return held.picture

    def test_the_same_picture_of_a_day_is_kept_once_and_read_by_the_owner_alone(self):
        first, second = self.write(JPEG), self.write(JPEG)
        [path] = self.files()
        self.assertEqual((path.parent.name, path.name), ("pictures-2026-12-01", NAME))
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)
        self.assertEqual(self.picture(first), JPEG)
        self.assertEqual(self.picture(second), JPEG)

    def test_a_picture_whose_file_was_damaged_is_written_again(self):
        self.write(JPEG)
        [path] = self.files()
        path.write_bytes(JPEG[:5])
        self.assertEqual(self.picture(self.write(JPEG)), JPEG)

    def test_a_directory_that_cannot_be_read_stops_nothing(self):
        (self.directory / "pictures-2026-12-01").mkdir()
        (self.directory / "pictures-2026-12-01" / NAME).write_bytes(JPEG)
        with mock.patch.object(Path, "stat", side_effect=OSError("unreadable")):
            self.audit.expire()
        with mock.patch.object(Path, "iterdir", side_effect=OSError("unreadable")):
            self.audit.expire()
        self.assertEqual(len([x for x in self.logged if "unreadable" in x]), 2)

    def test_what_a_stop_left_of_a_picture_counts_and_goes_first(self):
        part = self.directory / "pictures-2026-11-30" / "x.part"
        part.parent.mkdir()
        part.write_bytes(b"b" * 10)
        kept = self.write(b"a" * 10)
        self.audit.keep(30, 4096, 10**9)
        self.audit.expire()
        self.assertFalse(part.exists())
        self.assertEqual(self.picture(kept), b"a" * 10)

    def test_pictures_go_with_the_content_of_their_day(self):
        self.audit.keep(2, 10**9, 10**9)
        self.write(JPEG)
        self.clock.now = at(2026, 12, 3)
        self.audit.expire()
        self.assertEqual(len(self.files()), 1)
        self.clock.now = at(2026, 12, 4)
        self.audit.expire()
        self.assertEqual(list(self.directory.glob("pictures-*")), [])

    def test_over_the_limit_the_oldest_go_and_a_record_says_so(self):
        self.audit.keep(30, 2 * 4096, 10**9)
        old = self.write(b"a" * 10)
        self.clock.now = at(2026, 12, 2)
        kept = [self.write(letter * 10) for letter in (b"b", b"c")]
        self.audit.expire()
        self.assertIsNone(self.picture(old))
        self.assertEqual([self.picture(id) for id in kept], [b"b" * 10, b"c" * 10])
        record = json.loads(self.lines[-1])
        self.assertEqual(
            {k: record[k] for k in ("kind", "event", "count", "bytes")},
            {"kind": "pictures", "event": "deleted", "count": 1, "bytes": 10},
        )
        before = len(self.lines)
        self.audit.expire()
        self.assertEqual(len(self.lines), before)

    def test_a_picture_that_cannot_be_deleted_stops_nothing_and_is_logged_once(self):
        self.write(JPEG)
        self.audit.keep(30, 1, 10**9)
        with mock.patch.object(Path, "unlink", side_effect=OSError("held")):
            self.audit.expire()
            self.audit.expire()
        self.assertEqual(len([line for line in self.logged if "held" in line]), 1)
        self.audit.expire()
        self.assertEqual(self.files(), [])

    def test_a_picture_that_the_disk_took_in_part_leaves_no_file(self):
        with mock.patch.object(audit_module.os, "fsync", side_effect=OSError("full")):
            record = OpRecord("adapter:a", "phone", "screen.capture", {}, None, "ok", 1)
            id = self.audit.record(record, None, Picture(JPEG))
            self.assertIsNotNone(self.audit.settled(id).result(5))
        self.assertEqual(self.files(), [])


class Setting(unittest.TestCase):
    def test_the_bytes_of_the_pictures_are_a_setting(self):
        config = {"version": 1, "devices": {}}
        self.assertEqual(parse_config(config).picture_bytes, 2_000_000_000)
        kept = config | {"audit": {"pictureBytes": 10_000_000}}
        self.assertEqual(parse_config(kept).picture_bytes, 10_000_000)
        for given in (0, 9_999_999, True, "10000000"):
            with self.subTest(given=given), self.assertRaises(ConfigError):
                parse_config(config | {"audit": {"pictureBytes": given}})


if __name__ == "__main__":
    unittest.main()
