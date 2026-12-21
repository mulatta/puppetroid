import asyncio
import os
import subprocess
import sys
import unittest

from test_adapter_sms import WAIT, Library

from puppetroid.adapter import Refused
from puppetroid.adapter.calls import (
    Active,
    Ended,
    Executed,
    Failed,
    Ringing,
    Unknown,
    answer,
    end,
    events,
)

NUMBER = "+15550100123"


class Events(Library):
    async def test_it_subscribes_and_types_each_event(self):
        owner, connection = await self.connected(lambda request: {})
        following = events(connection)
        first = asyncio.ensure_future(anext(following))
        await asyncio.sleep(0.1)
        self.assertEqual(owner.requests, [{"op": "call.subscribe"}])
        owner.event(event="ringing", call="c7", number=NUMBER)
        owner.event(event="row", table="sms", id=8)
        owner.event(event="ringing", call="c8", number=None)
        owner.event(event="active", call="c7")
        owner.event(event="ended", call="c7", why="remote")
        got = [await asyncio.wait_for(first, WAIT)]
        got += [await asyncio.wait_for(anext(following), WAIT) for _ in range(3)]
        self.assertEqual(
            got,
            [
                Ringing("c7", NUMBER),
                Ringing("c8", None),
                Active("c7"),
                Ended("c7", "remote"),
            ],
        )

    async def test_an_end_of_an_unknown_kind_is_refused(self):
        owner, connection = await self.connected(lambda request: {})
        following = events(connection)
        first = asyncio.ensure_future(anext(following))
        await asyncio.sleep(0.1)
        owner.event(event="ended", call="c7", why="bored")
        with self.assertRaises(ValueError):
            await asyncio.wait_for(first, WAIT)

    async def test_a_refused_subscription_raises(self):
        _, connection = await self.connected(
            lambda request: {"error": "adapter 'texts' requires no calls"}
        )
        with self.assertRaises(Refused):
            await asyncio.wait_for(anext(events(connection)), WAIT)


class Ops(Library):
    async def test_each_outcome_is_typed(self):
        for result, outcome in (
            ({"outcome": "executed"}, Executed()),
            ({"outcome": "unknown"}, Unknown()),
            ({"outcome": "failed", "reason": "busy"}, Failed("busy")),
            ({"outcome": "failed", "reason": "unknown_call"}, Failed("unknown_call")),
            ({"outcome": "failed", "reason": "not_ringing"}, Failed("not_ringing")),
            ({"outcome": "failed", "reason": "not_connected"}, Failed("not_connected")),
            (
                {"outcome": "failed", "reason": "rejected", "detail": "not ringing"},
                Failed("rejected", "not ringing"),
            ),
        ):
            for op, run in (("call.answer", answer), ("call.end", end)):
                with self.subTest(op=op, result=result):
                    owner, connection = await self.connected(
                        lambda request, result=result: result
                    )
                    self.assertEqual(await run(connection, "c7"), outcome)
                    self.assertEqual(owner.requests, [{"op": op, "call": "c7"}])

    async def test_an_unknown_reason_is_refused(self):
        _, connection = await self.connected(
            lambda request: {"outcome": "failed", "reason": "asleep"}
        )
        with self.assertRaises(ValueError):
            await answer(connection, "c7")


class Layers(unittest.TestCase):
    def test_it_imports_nothing_of_a_chat(self):
        environment = os.environ | {"PYTHONPATH": os.pathsep.join(sys.path)}
        loaded = subprocess.run(
            [
                sys.executable,
                "-c",
                "import sys, puppetroid.adapter.calls; print(*sys.modules)",
            ],
            env=environment,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()
        self.assertIn("puppetroid.adapter.calls", loaded)
        self.assertEqual(
            [name for name in loaded if name.startswith("puppetroid.adapter.chat")],
            [],
        )


if __name__ == "__main__":
    unittest.main()
