import unittest
from typing import Any
from unittest import mock

from itf import Step, Unread, steps
from replay import Replay

from puppetroid.adapter.call_service import desk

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
    "moved": False,
    "vacant": False,
    "ending": "no",
    "orphan": False,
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


class Following(Replay):
    async def test_an_answered_call_is_replayed_whole(self):
        self.assertIsNone(await self.follows(ANSWERED))

    async def test_an_action_that_the_driver_does_not_know_fails(self):
        unknown = [*ANSWERED, Step("Dances", "nobody", HELD)]
        with self.assertRaisesRegex(AssertionError, "does not know the action Dances"):
            await self.follows(unknown)

    async def test_a_holder_that_the_service_does_not_show_fails(self):
        wrong = [
            *ANSWERED[:3],
            Step("ResultArrives", "nobody", HELD | {"holder": "second"}),
        ]
        with self.assertRaisesRegex(AssertionError, "what first is shown"):
            await self.follows(wrong)

    async def test_a_wait_that_is_shorter_than_the_contract_says_fails(self):
        self.enterContext(mock.patch.object(desk, "REOPEN_S", 3))
        waited = Step("NobodyCame", "nobody", HELD | {"ending": "asking"})
        with self.assertRaisesRegex(AssertionError, "asks too early"):
            await self.follows([*ANSWERED, waited])

    async def test_the_wait_of_the_contract_is_replayed_whole(self):
        waited = Step("NobodyCame", "nobody", HELD | {"ending": "asking"})
        self.assertIsNone(await self.follows([*ANSWERED, waited]))


del Replay

if __name__ == "__main__":
    unittest.main()
