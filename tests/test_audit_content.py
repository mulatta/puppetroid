import asyncio
import contextlib
import io
import json
import os
import stat
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from unittest import mock

from fakecompanion import Adapter
from fakescreen import PACKAGE, TOAST, element, hierarchy
from test_audit import KEY, Clock, at
from test_screen_apps_owner import (
    AFTER,
    LIST,
    NOTES,
    OTHER,
    OUTSIDE,
    ROW,
    SECRET,
    SETTINGS,
    SHOP,
    Listed,
    app,
)

from puppetroid import cli
from puppetroid import socket as socket_module
from puppetroid.audit import Audit, Gone, Held, Intact, Ledger, OpRecord
from puppetroid.config import ConfigError, parse_config

PASSWORD = "correct horse"
TYPED = "달걀 열 개"
BOX = {"class": "android.widget.EditText"}
LOGIN = hierarchy(
    element(
        "FrameLayout",
        element("TextView", text="로그인"),
        element(
            "EditText",
            text=PASSWORD,
            password="true",
            res_id=f"{PACKAGE}:id/pin",
            bounds="[0,400][320,440]",
        ),
    )
)


class Kept(Listed):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.sinks = self.recorded.to_real_sinks(self)
        ledger = self.recorded.audit.ledger
        assert ledger is not None
        self.ledger = ledger

    def last(self) -> dict[str, Any]:
        return self.recorded.records("op")[-1]

    def content(self) -> dict[str, Any]:
        held = self.recorded.audit.content(self.last()["id"])
        assert isinstance(held, Held), held
        return held.content

    def texts_of(self, content: dict[str, Any]) -> list[str]:
        return [node["text"] for node in content["read"]["nodes"] if "text" in node]

    def journal(self) -> str:
        return "\n".join(
            json.dumps(json.loads(line), ensure_ascii=False)
            for line in self.recorded.lines
        )


class OfAnAgent(Kept):
    async def test_a_read_keeps_what_the_agent_got(self):
        for apps in ([PACKAGE, SHOP], "all"):
            with self.subTest(apps=apps):
                self.declare(apps)
                adapter = await self.adapter()
                await adapter.call("screen.read")
                self.assertEqual(self.last()["app"], PACKAGE)
                self.assertEqual(self.texts_of(self.content()), ["우유", "보내기"])
        self.assertNotIn("우유", self.journal())

    async def test_a_tap_keeps_the_text_of_the_node_and_the_screen_after_it(self):
        adapter = await self.adapter()
        seen = await self.seen(adapter)
        self.after("click", lambda: self.show(NOTES.replace("보내기", "됨"), PACKAGE))
        third = {"class": "android.widget.Button", "index": 0}
        await adapter.call("input.tap", selector=third, **AFTER, **seen)
        content = self.content()
        self.assertEqual(content["args"], {"selector": third})
        self.assertEqual(content["touched"]["text"], "우유")
        self.assertEqual(self.texts_of(content), ["우유", "됨"])

    async def test_a_typed_text_is_kept_but_not_in_the_journal(self):
        adapter = await self.adapter()
        seen = await self.seen(adapter)
        await adapter.call("input.text", selector=BOX, text=TYPED, **seen)
        self.assertEqual(self.content()["args"], {"selector": BOX, "text": TYPED})
        self.assertEqual(self.last()["args"]["text_len"], len(TYPED))
        self.assertNotIn(TYPED, self.journal())

    async def test_nothing_typed_into_a_password_field_is_kept(self):
        adapter = await self.adapter()
        self.show(LOGIN, PACKAGE)
        seen = await self.seen(adapter)
        self.assertEqual(self.texts_of(self.content()), ["로그인"])
        await adapter.call("input.text", selector=BOX, text=PASSWORD, **AFTER, **seen)
        self.assertIn("setText", self.written())
        content = self.content()
        self.assertEqual(content["args"], {"selector": BOX})
        self.assertTrue(content["password"])
        self.assertEqual(self.texts_of(content), ["로그인"])
        self.assertEqual(
            self.last()["args"],
            {"selector": BOX, "then": "read"}
            | {
                "rest": 0,
                **seen,
            },
        )
        whole = (self.sinks() + self.written_text().encode()).decode()
        self.assertNotIn(PASSWORD, whole)
        self.assertNotIn(self.recorded.audit.hash(PASSWORD), whole)

    async def test_no_selector_tells_the_length_of_a_password(self):
        adapter = await self.adapter()
        dots = "•" * 13
        self.show(LOGIN.replace(PASSWORD, dots), PACKAGE)
        full = {"text": dots, "within": {**BOX, "text": f"{dots}a", "desc": "핀"}}
        for op, args in (
            ("input.tap", {"selector": {**BOX, "text": dots}}),
            ("input.text", {"selector": {"text": dots}, "text": PASSWORD}),
            ("screen.wait", {"selector": full, "until": "present", "timeout": 0}),
            ("screen.scroll", {"container": LIST, "target": full}),
        ):
            with self.subTest(op=op):
                writes = op != "screen.wait"
                seen = await self.seen(adapter) if writes else {}
                await adapter.call(op, **args, **seen)
                self.content()
                self.assertNotIn("•", self.written_text_shown())
        self.assertIn("핀", self.written_text_shown())

    async def test_a_button_whose_text_has_a_bullet_is_kept(self):
        adapter = await self.adapter()
        for text in ("송금 • 1,000원", "• 닫기"):
            with self.subTest(text=text):
                self.show(app(PACKAGE, text), PACKAGE)
                seen = await self.seen(adapter)
                await adapter.call("input.tap", selector={"text": text}, **seen)
                content = self.content()
                self.assertEqual(content["args"]["selector"], {"text": text})
                self.assertEqual(content["touched"]["text"], text)

    def written_text_shown(self) -> str:
        return json.dumps(json.loads(self.written_text()), ensure_ascii=False)

    async def test_the_matches_of_an_ambiguous_selector_are_kept_beside_the_screen(
        self,
    ):
        adapter = await self.adapter()
        for limit in (None, 900):
            with self.subTest(limit=limit):
                self.show(app(PACKAGE, "우유", "우유"), PACKAGE)
                seen = await self.seen(adapter)
                self.after(
                    "waitForWindowUpdate",
                    lambda: self.show(app(PACKAGE, "새 화면"), PACKAGE),
                )
                most = limit or socket_module.MAX_RESPONSE
                with mock.patch.object(socket_module, "MAX_RESPONSE", most):
                    result = await adapter.call(
                        "input.tap", selector=ROW, then="read", rest=1, **seen
                    )
                self.assertEqual(result["reason"], "ambiguous")
                content = self.content()
                matches = [node["text"] for node in content["matches"]["nodes"]]
                self.assertEqual(matches, ["우유", "우유"])
                self.assertEqual("read" in content, "screen" in result)

    async def test_a_screen_behind_the_popup_of_another_app_is_not_kept(self):
        rule = {"when": {"text": "알림"}, "tap": {"text": "닫기"}}
        self.declare([PACKAGE, SHOP], popups={OTHER: {"notice": rule}})
        adapter = await self.adapter()
        seen = await self.seen(adapter)
        self.show(app(OTHER, "알림", "닫기"), OTHER)
        self.after("click", lambda: self.show(NOTES, PACKAGE))
        result = await adapter.call("input.tap", selector=ROW, **AFTER, **seen)
        self.assertEqual(result.keys(), {"outcome", "reason", "version"})
        self.assertEqual(self.content(), {"args": {"selector": ROW}})

    async def test_a_text_that_was_not_typed_is_not_kept(self):
        adapter = await self.adapter()
        self.show(LOGIN, PACKAGE)
        for args in ({"seen": 99}, {}):
            with self.subTest(args=args):
                await adapter.request("input.text", selector=BOX, text=PASSWORD, **args)
                self.assertEqual(self.content(), {"args": {"selector": BOX}})
                self.assertNotIn("text_len", self.last()["args"])

    async def test_a_refusal_for_the_app_in_front_names_it_and_shows_nothing(self):
        adapter = await self.adapter()
        seen = await self.seen(adapter)
        self.show(SETTINGS, OTHER)
        for op, args in (
            ("screen.read", {}),
            ("screen.info", {}),
            ("input.tap", {"selector": ROW} | seen),
        ):
            with self.subTest(op=op):
                result = await adapter.call(op, **args)
                self.assertLessEqual(OUTSIDE.items(), result.items())
                self.assertEqual(self.last()["app"], OTHER)
        self.assertNotIn(
            SECRET, json.dumps(json.loads(self.written_text()), ensure_ascii=False)
        )

    def written_text(self) -> str:
        self.sinks()
        lines = [
            line
            for path in self.ledger.directory.glob("content-*")
            for line in path.read_text().splitlines()
        ]
        return f"[{','.join(lines)}]"

    async def test_an_op_that_asks_nothing_names_the_app_it_found_in_front(self):
        for apps in ([PACKAGE, SHOP], "all"):
            self.declare(apps)
            adapter = await self.adapter()
            for op, args in (
                ("input.key", {"key": "home"}),
                ("app.start", {"package": SHOP}),
            ):
                with self.subTest(op=op, apps=apps):
                    seen = await self.seen(adapter)
                    self.show(SETTINGS, OTHER)
                    await adapter.call(op, **args, **seen)
                    self.assertEqual(self.last()["app"], OTHER)
                    self.show(NOTES, PACKAGE)

    async def test_the_app_is_the_one_before_the_act(self):
        adapter = await self.adapter()
        seen = await self.seen(adapter)
        self.after("click", lambda: self.show(SETTINGS, OTHER))
        result = await adapter.call("input.tap", selector=ROW, **AFTER, **seen)
        self.assertEqual(result["unread"], "outside_grant")
        self.assertEqual(self.last()["app"], PACKAGE)
        self.assertNotIn("read", self.content())

    async def test_a_url_and_a_toast_are_kept(self):
        self.declare("all")
        adapter = await self.adapter()
        seen = await self.seen(adapter)
        await adapter.call("app.start", url="https://example.org/a?b", **seen)
        self.assertEqual(self.content()["args"], {"url": "https://example.org/a?b"})
        await adapter.call("screen.toast")
        self.assertEqual(self.content(), {"toast": TOAST})
        self.assertEqual(self.last()["app"], PACKAGE)

    async def test_an_op_runs_when_the_question_for_the_app_fails(self):
        self.declare("all")
        adapter = await self.adapter()
        seen = await self.seen(adapter)
        self.phone.answers_error = {"deviceInfo"}
        result = await adapter.call("input.key", key="home", **seen)
        self.assertEqual(result, {"outcome": "done"})
        self.assertNotIn("app", self.last())

    async def test_a_screen_that_did_not_fit_the_answer_is_not_kept(self):
        adapter = await self.adapter()
        seen = await self.seen(adapter)
        with mock.patch.object(socket_module, "MAX_RESPONSE", 300):
            result = await adapter.call("input.tap", selector=ROW, **AFTER, **seen)
            self.assertEqual(result["unread"], "too_large")
            self.assertNotIn("read", self.content())
            await adapter.request("screen.read")
        self.assertNotIn("content", self.last())

    async def test_a_text_that_the_cli_typed_is_kept(self):
        self.users.peer = os.getuid()
        operator = await Adapter.connect(self.socket)
        self.addAsyncCleanup(operator.close)
        await operator.call("lease.open")
        await operator.call("input.text", selector=BOX, text=TYPED)
        self.assertEqual(self.content()["args"], {"selector": BOX, "text": TYPED})
        self.assertEqual(self.last()["app"], PACKAGE)
        self.assertIn("text_len", self.last()["args"])
        await operator.close()
        await self.owner.settle()


class LookedUp(Kept):
    async def show_content(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        peer, self.users.peer = self.users.peer, os.getuid()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = await asyncio.to_thread(
                cli.main, ["audit", "show", *argv, "--socket", str(self.socket)]
            )
        self.users.peer = peer
        return status, out.getvalue(), err.getvalue()

    async def test_an_operator_reads_the_content_by_the_id_and_leaves_a_record(self):
        adapter = await self.adapter()
        await adapter.call("screen.read")
        read = self.last()
        status, out, err = await self.show_content(str(read["id"]))
        self.assertEqual((status, err), (cli.NO_DIFF, ""))
        shown = json.loads(out)
        self.assertEqual(shown["record"], read)
        self.assertEqual(self.texts_of(shown["content"]), ["우유", "보내기"])
        self.assertIn("우유", out)
        looked = self.last()
        self.assertEqual(
            (looked["op"], looked["args"], looked["result"]),
            ("audit.content", {"record": read["id"]}, "found"),
        )
        self.assertNotIn("우유", self.journal())

    async def test_an_adapter_gets_no_content(self):
        adapter = await self.adapter()
        await adapter.call("screen.read")
        await self.error(adapter, "audit.content", record=self.last()["id"])

    async def test_it_says_why_there_is_none(self):
        adapter = await self.adapter()
        hello = self.last()["id"]
        await adapter.call("screen.read")
        read = self.last()["id"]
        self.sinks()
        [path] = self.ledger.directory.glob("content-*")
        line = path.read_text()
        for id, held, why in (
            (999, line, "no record has this id"),
            (hello, line, "the record has no content"),
            (read, line.replace(PACKAGE, SHOP), "the content was changed"),
            (read, "", "the content is missing"),
        ):
            with self.subTest(why=why):
                path.write_text(held)
                status, out, err = await self.show_content(str(id))
                self.assertEqual((status, out), (cli.ERROR, ""))
                self.assertIn(why, err)
        path.unlink()
        _, _, err = await self.show_content(str(read))
        self.assertIn("the content is no longer kept", err)


class Files(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory())) / "a"
        self.logged: list[str] = []
        self.clock = Clock(at(2026, 12, 1))

    def open(self) -> Audit:
        ledger = Ledger(self.directory, log=self.logged.append)
        self.addCleanup(ledger.close)
        return Audit(
            KEY, last=ledger.last(), clock=self.clock, ledger=ledger, log=print
        )

    def write(self, audit: Audit, text: str = "우유") -> int:
        record = OpRecord("adapter:a", "phone", "screen.read", {}, None, "ok", 1)
        id = audit.record(record, {"toast": text})
        audit.settled(id).result(5)
        return id

    def names(self) -> list[str]:
        return sorted(path.name for path in self.directory.glob("content-*"))

    def test_only_the_owner_reads_the_file(self):
        self.write(self.open())
        [name] = self.names()
        mode = stat.S_IMODE((self.directory / name).stat().st_mode)
        self.assertEqual(mode, 0o600)

    def test_a_day_goes_when_it_is_older_than_the_days_to_keep(self):
        audit = self.open()
        audit.keep(2, 10**9, 10**9)
        first = self.write(audit)
        self.clock.now = at(2026, 12, 3)
        audit.expire()
        self.assertEqual(self.names(), ["content-2026-12-01.jsonl"])
        self.clock.now = at(2026, 12, 4)
        audit.expire()
        self.assertEqual(self.names(), [])
        self.assertIsInstance(audit.content(first), Gone)
        self.assertIsInstance(audit.verify(), Intact)

    def test_a_file_that_cannot_be_deleted_is_logged_once_and_stops_nothing(self):
        audit = self.open()
        old = self.directory / "content-2020-01-01.jsonl"
        old.mkdir()
        others = [f"content-2020-01-{day:02}.jsonl" for day in range(2, 12)]
        for name in others:
            (self.directory / name).touch()
        for _ in range(2):
            audit.expire()
        [line] = self.logged
        self.assertIn(old.name, line)
        self.assertEqual(self.names(), [old.name])
        old.rmdir()
        audit.expire()
        self.assertEqual(len(self.logged), 1)

    def test_a_restarted_owner_checks_and_shows_before_its_first_record(self):
        first = self.write(self.open())
        audit = self.open()
        with ThreadPoolExecutor(1) as pool:
            self.assertIsInstance(pool.submit(audit.verify).result(5), Intact)
            self.assertIsInstance(pool.submit(audit.content, first).result(5), Held)

    def test_the_same_content_twice_has_two_hashes(self):
        audit = self.open()
        hashes = [audit.content(self.write(audit)) for _ in range(2)]
        self.assertEqual(
            len({h.record["content"] for h in hashes if isinstance(h, Held)}), 2
        )

    def test_a_line_that_a_power_loss_cut_spoils_no_line_after_it(self):
        first = self.write(self.open())
        [name] = self.names()
        path = self.directory / name
        path.write_bytes(path.read_bytes()[:-5])
        audit = self.open()
        second = self.write(audit)
        cut = audit.content(first)
        self.assertTrue(isinstance(cut, Gone) and "changed" in cut.why, cut)
        self.assertIsInstance(audit.content(second), Held)

    def test_content_that_cannot_be_written_makes_the_audit_unavailable(self):
        audit = self.open()
        (self.directory / "content-2026-12-01.jsonl").mkdir()
        self.write(audit)
        self.assertIsNotNone(audit.unavailable())
        plain = OpRecord("adapter:a", "phone", "hello", {}, None, "ok", 1)
        audit.settled(audit.record(plain)).result(5)
        self.assertIsNotNone(audit.unavailable())
        (self.directory / "content-2026-12-01.jsonl").rmdir()
        audit.settled(audit.record(plain)).result(5)
        self.assertIsNone(audit.unavailable())


class Setting(unittest.TestCase):
    def test_the_days_are_a_setting(self):
        config = {"version": 1, "devices": {}}
        self.assertEqual(parse_config(config).content_days, 30)
        kept = config | {"audit": {"contentDays": 7}}
        self.assertEqual(parse_config(kept).content_days, 7)
        for days in (0, -1, True, "7", 3651):
            with self.subTest(days=days), self.assertRaises(ConfigError):
                parse_config(config | {"audit": {"contentDays": days}})


if __name__ == "__main__":
    unittest.main()
