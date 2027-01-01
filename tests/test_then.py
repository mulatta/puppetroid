import time
import unittest
from typing import Any
from unittest import mock

from fakescreen import DUMP, FIELD, PACKAGE, TITLE, element, hierarchy, row
from test_seen import ROW, SEEN, TAP, Seen

from puppetroid import socket as socket_module

QUIET = "waitForWindowUpdate"
WRITES = ("click", "setText", "pressKeyCode", "swipe", "scrollTo", "am start")
AFTER = hierarchy(
    element(
        "FrameLayout",
        TITLE,
        row("첫째 줄", "우유", 56),
        row("둘째 줄", "두부", 104),
        row("셋째 줄", "달걀", 152),
        FIELD,
        bounds="[0,0][320,480]",
    )
)
SCROLL = (
    "screen.scroll",
    {"container": {"class": "android.widget.FrameLayout"}, "target": ROW},
)


class Answers(dict[str, Any]):
    def __init__(self, calls: list[tuple[str, list[Any]]], answers: dict[str, Any]):
        super().__init__(answers)
        self.calls = calls

    def get(self, key: object, default: Any = None, /) -> Any:
        written = any(call[0] in WRITES for call in self.calls)
        if key == DUMP and written:
            return AFTER
        return super().get(key, default)


FRONT = "deviceInfo"


class Then(Seen):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.phone.answers = Answers(
            self.phone.calls, self.phone.answers | {QUIET: False, "scrollTo": True}
        )

    def methods(self) -> list[str]:
        return [method for method, _ in self.phone.calls]


class Owner(Then):
    async def test_a_write_answers_the_screen_after_it_with_the_version_of_a_read(self):
        agent = await self.agent()
        seen = await self.version(agent)
        tapped = await agent.call("input.tap", **TAP, seen=seen, then="read")
        self.assertEqual(tapped["outcome"], "done")
        screen = tapped["screen"]
        read = await agent.call("screen.read", all=True)
        del read["record"]
        self.assertEqual(screen, read | {"rested": True})
        self.assertEqual(screen["package"], PACKAGE)
        self.assertEqual(screen["version"], seen + 1)
        self.assertIn("달걀", [node["text"] for node in screen["nodes"]])
        clicked = self.methods().index("click")
        self.assertIn(QUIET, self.methods()[clicked:])

    async def test_the_version_of_the_screen_is_a_seen_that_the_next_write_passes(self):
        agent = await self.agent()
        seen = await self.version(agent)
        first = await agent.call("input.key", key="back", seen=seen, then="read")
        second = await agent.call(
            "input.key", key="back", seen=first["screen"]["version"], then="read"
        )
        self.assertEqual(second["outcome"], "done")
        self.assertEqual(second["screen"]["version"], seen + 2)

    async def test_each_write_takes_then_outside_and_inside_a_lease(self):
        agent = await self.agent()
        for op, args in (*SEEN, SCROLL):
            with self.subTest(op=op, leased=False):
                seen = await self.version(agent)
                result = await agent.call(op, **args, seen=seen, then="read")
                self.assertEqual(result["outcome"], "done")
                self.assertEqual(result["screen"]["version"], seen + 1)
        holder = await self.leased()
        for op, args in (*SEEN, SCROLL):
            with self.subTest(op=op, leased=True):
                result = await holder.call(op, **args, then="read")
                self.assertEqual(
                    result["screen"]["version"], await self.version(holder)
                )

    async def test_without_then_a_write_answers_as_before_and_reads_nothing(self):
        agent = await self.agent()
        seen = await self.version(agent)
        self.phone.calls.clear()
        self.assertEqual(
            await agent.call("input.key", key="back", seen=seen), {"outcome": "done"}
        )
        self.assertEqual(self.methods(), [FRONT, "pressKeyCode"])

    async def test_a_screen_that_does_not_come_to_rest_is_read_at_the_end_of_rest(self):
        self.phone.answers[QUIET] = True
        agent = await self.agent()
        seen = await self.version(agent)
        started = time.monotonic()
        tapped = await agent.call("input.tap", **TAP, seen=seen, then="read", rest=1)
        self.assertLess(time.monotonic() - started, 3)
        self.assertFalse(tapped["screen"]["rested"])
        self.assertTrue(tapped["screen"]["nodes"])

    async def test_a_rest_of_none_reads_at_once(self):
        agent = await self.agent()
        seen = await self.version(agent)
        self.phone.calls.clear()
        tapped = await agent.call(
            "input.key", key="back", seen=seen, then="read", rest=0
        )
        self.assertFalse(tapped["screen"]["rested"])
        self.assertEqual(self.methods(), [FRONT, "pressKeyCode", DUMP])

    async def test_a_write_that_failed_answers_the_screen_too(self):
        agent = await self.agent()
        seen = await self.version(agent)
        missed = await agent.call(
            "input.tap", selector={"text": "없는 줄"}, seen=seen, then="read"
        )
        self.assertEqual((missed["outcome"], missed["reason"]), ("failed", "no_match"))
        self.assertEqual(missed["screen"]["version"], seen + 1)
        many = await agent.call(
            "input.tap",
            selector={"text": "지우기"},
            seen=missed["screen"]["version"],
            then="read",
        )
        self.assertEqual(many["reason"], "ambiguous")
        self.assertEqual(len(many["nodes"]), 2)
        self.assertTrue(many["screen"]["nodes"])

    async def test_an_unknown_or_stale_write_answers_no_screen(self):
        agent = await self.agent()
        seen = await self.version(agent)
        self.phone.fails.add("pressKeyCode")
        unknown = await agent.call("input.key", key="back", seen=seen, then="read")
        self.assertEqual(unknown, {"outcome": "unknown"})
        stale = await agent.call("input.key", key="back", seen=seen, then="read")
        self.assertEqual(stale["reason"], "stale")
        self.assertNotIn("screen", stale)

    async def test_a_read_that_fails_after_the_write_keeps_its_outcome(self):
        holder = await self.leased()
        await holder.call("input.key", key="back")
        self.phone.fails.add(QUIET)
        tapped = await holder.call("input.tap", x=1, y=2, then="read")
        self.assertEqual(tapped, {"outcome": "done"})
        self.phone.fails.discard(QUIET)
        self.phone.log.clear()
        await holder.call("input.key", key="back")
        self.assertIn("start", self.phone.log)

    async def test_a_screen_too_large_for_the_answer_keeps_the_outcome(self):
        agent = await self.agent()
        seen = await self.version(agent)
        self.phone.calls.clear()
        with mock.patch.object(socket_module, "MAX_RESPONSE", 1000):
            tapped = await agent.call("input.key", key="back", seen=seen, then="read")
        self.assertEqual(tapped, {"outcome": "done", "unread": "too_large"})
        self.assertEqual(self.methods().count("pressKeyCode"), 1)
        self.assertEqual(await self.version(agent), seen + 1)

    async def test_then_and_rest_are_checked_before_the_write(self):
        agent = await self.agent()
        seen = await self.version(agent)
        for args in (
            {"then": "capture"},
            {"rest": 1},
            {"then": "read", "rest": -1},
            {"then": "read", "rest": 100000},
        ):
            with self.subTest(args=args):
                await self.error(agent, "input.key", key="back", seen=seen, **args)
        self.assertNotIn("pressKeyCode", self.methods())
        self.assertEqual(await self.version(agent), seen)


if __name__ == "__main__":
    unittest.main()
