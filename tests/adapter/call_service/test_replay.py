import asyncio
import json
import tempfile
import unittest
from collections.abc import Awaitable, Callable
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest import mock

from belief import Breach
from breakages import Breakage
from itf import Step, Unread, steps
from plays import Replay
from replay_breakages import noticed

from puppetroid.adapter.call_service import desk
from puppetroid.adapter.call_service.api import Api
from puppetroid.adapter.call_service.call import View, view

BEGAN: dict[str, Any] = {
    "phase": "Ringing",
    "taken": False,
    "allowed": True,
    "running": True,
    "owner": True,
    "seen": "on",
    "request": "none",
    "holder": "nobody",
    "timed": False,
    "late": False,
    "moved": False,
    "vacant": False,
    "ending": "no",
    "seat": "nobody",
    "next": "nobody",
    "audio": "nobody",
    "unsure": False,
    "asked": "nothing",
    "dial": "NotDialed",
    "dialer": "nobody",
    "order": "NotGiven",
}
SENT = BEGAN | {"holder": "first", "request": "sent"}
TAKEN = SENT | {"request": "taken", "taken": True}
HELD = TAKEN | {"request": "none", "timed": True, "vacant": True}
ANSWERED = [
    Step("Began", "nobody", BEGAN),
    Step("Answer", "first", SENT),
    Step("PhoneDecides", "nobody", TAKEN),
    Step("ResultArrives", "nobody", HELD),
]


class Reading(unittest.TestCase):
    def test_a_state_says_what_was_done_by_whom_and_what_holds_after(self):
        state = {
            "#meta": {"index": 1},
            "model::call_service::s": {"holder": "first", "drops": {"#bigint": "2"}},
            "did": {"tag": "Answer", "value": {"#tup": []}},
            "by": "first",
        }
        self.assertEqual(
            steps({"states": [state]}, "s"),
            [Step("Answer", "first", {"holder": "first", "drops": 2})],
        )

    def test_a_state_that_does_not_say_what_was_done_is_refused(self):
        with self.assertRaises(Unread):
            steps({"states": [{"model::s": {}, "by": "first"}]}, "s")

    def test_a_value_that_the_reader_does_not_know_is_refused(self):
        state = {"model::s": {"waiting": {"#set": []}}, "did": "Answer", "by": "first"}
        with self.assertRaises(Unread):
            steps({"states": [state]}, "s")


def slower(handler: Callable[..., Awaitable[Any]], seconds: float) -> Any:
    async def slow(self: Api, request: Any) -> Any:
        await asyncio.sleep(seconds)
        return await handler(self, request)

    return slow


class Noticing(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        states = [{"did": it.did, "by": it.by, "s": it.state} for it in ANSWERED]
        (self.folder / "answered.itf.json").write_text(json.dumps({"states": states}))

    def notices(self, file: str, old: str, new: str) -> str | None:
        return noticed(Breakage("", file, old, new, ""), [self.folder])

    def test_a_service_that_breaks_a_rule_is_noticed(self):
        self.assertIsNone(
            self.notices(
                "call.py", 'else "you" if mine else "another"', 'else "another"'
            )
        )

    def test_a_service_that_is_whole_is_not_noticed_beside_too_few_traces(self):
        same = "if isinstance(request, GiveUp):"
        self.assertEqual(
            self.notices("desk.py", same, same), "every trace plays to its end"
        )

    def test_a_service_that_only_crashes_is_not_noticed(self):
        told = self.notices("call.py", "request.run != now.run", "request.nothing")
        self.assertIn("ContentTypeError: 500", told or "noticed")


class Following(Replay):
    async def test_an_answered_call_is_replayed_whole(self):
        self.assertIsNone(await self.follows(ANSWERED))

    async def test_an_action_that_the_driver_does_not_know_fails(self):
        unknown = [*ANSWERED, Step("Dances", "nobody", HELD)]
        with self.assertRaisesRegex(Breach, "does not know the action Dances"):
            await self.follows(unknown)

    async def test_a_holder_that_the_service_does_not_show_fails(self):
        def hides(call: Any, client: str) -> View:
            return replace(view(call, client), held_by=None)

        self.enterContext(mock.patch.object(desk, "view", hides))
        with self.assertRaisesRegex(Breach, "held_by is None, not 'you'"):
            await self.follows(ANSWERED)

    async def test_a_wait_that_is_shorter_than_the_contract_says_fails(self):
        self.enterContext(mock.patch.object(desk, "REOPEN_S", 3))
        waited = Step("NobodyCame", "nobody", HELD | {"ending": "asking"})
        with self.assertRaisesRegex(Breach, "asks too early"):
            await self.follows([*ANSWERED, waited])

    async def test_the_wait_of_the_contract_is_replayed_whole(self):
        waited = Step("NobodyCame", "nobody", HELD | {"ending": "asking"})
        self.assertIsNone(await self.follows([*ANSWERED, waited]))

    async def test_a_reply_that_takes_a_moment_is_waited_for(self):
        self.enterContext(mock.patch.object(Api, "list", slower(Api.list, 0.005)))
        self.assertIsNone(await self.follows(ANSWERED))

    async def test_a_reply_that_never_comes_is_named(self):
        self.enterContext(mock.patch.object(Api, "list", slower(Api.list, 3600)))
        with self.assertRaisesRegex(Breach, "the list of first does not come"):
            await self.follows(ANSWERED)


del Replay

if __name__ == "__main__":
    unittest.main()
