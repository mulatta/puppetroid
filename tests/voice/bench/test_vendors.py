import asyncio
import json
import unittest
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Any

from aiohttp import ClientSession, ClientWebSocketResponse, WSMsgType
from naming import Run, named, runs
from record import (
    Asked,
    Believed,
    Closed,
    Reached,
    Record,
    Sounded,
    Thought,
    Told,
    Wrote,
)
from script import After, Into, Pause, Piece, Reader, Script, Speech, Turn
from vendors import Vendors

RATE = 16000
SCRIPT = Script(
    (
        Turn(
            After(0),
            (
                Speech(20, "a table", started_ms=0, final_ms=20, partials=((10, "a"),)),
                Pause(20),
                Speech(20, "for two", started_ms=0, final_ms=0),
            ),
            (Piece(10, "At what "), Piece(20, "time?")),
        ),
        Turn(Into(40), (Speech(20, "never mind", 0, 0),), (Piece(0, "Fine."),)),
    ),
    After(0),
    Reader(first_ms=30, character_ms=10, pieces=(640,), speed=4),
)


class VendorsTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.record = Record(RATE)
        self.vendors = Vendors(SCRIPT, self.record)
        self.urls = await self.enterAsyncContext(self.vendors.open())
        self.session = await self.enterAsyncContext(ClientSession())

    @asynccontextmanager
    async def at(
        self, name: str, query: str = ""
    ) -> AsyncGenerator[ClientWebSocketResponse]:
        async with self.session.ws_connect(self.urls[name] + query) as ws:
            yield ws

    async def next(self, ws: ClientWebSocketResponse) -> Any:
        message = await ws.receive(timeout=2)
        if message.type is WSMsgType.TEXT:
            return json.loads(message.data)
        return message.data

    async def sound(self, ws: ClientWebSocketResponse) -> bytes:
        got = b""
        while isinstance(told := await self.next(ws), bytes):
            got += told
        self.assertEqual(told, {"type": "done"})
        return got

    def events[E](self, kind: type[E]) -> list[E]:
        return [event for event in self.record.events if isinstance(event, kind)]

    async def test_an_answer_begins_at_an_even_name_wherever_the_last_was_cut(
        self,
    ) -> None:
        self.vendors.script = replace(
            SCRIPT, reader=replace(SCRIPT.reader, pieces=(641,))
        )
        firsts = []
        async with self.at("agent") as agent, self.at("tts", f"?rate={RATE}") as tts:
            for text in ("a table for two", "never mind"):
                await agent.send_json({"type": "turn", "id": 1, "text": text})
                await self.next(agent)
                await tts.send_json({"type": "say", "text": text})
                self.assertEqual(len(await self.next(tts)), 2 * 641)
                firsts.append(self.events(Sounded)[-1].first)
                await tts.send_json({"type": "stop"})
                while await self.next(tts) != {"type": "stopped"}:
                    pass
        self.assertEqual(firsts[0], 0)
        self.assertGreater(firsts[1], 640)
        self.assertEqual(firsts[1] % 2, 0)

    async def test_the_stt_writes_at_the_times_of_the_script(self) -> None:
        async with self.at("stt", f"?rate={RATE}") as ws:
            await ws.send_bytes(bytes(640))
            await ws.send_bytes(named(0, 320))
            self.assertEqual(
                [await self.next(ws) for _ in range(3)],
                [
                    {"type": "started"},
                    {"type": "partial", "text": "a"},
                    {"type": "final", "text": "a table"},
                ],
            )
            await ws.send_bytes(named(320, 320))
            self.assertEqual(await self.next(ws), {"type": "started"})
            self.assertEqual(await self.next(ws), {"type": "final", "text": "for two"})
        reached = self.events(Reached)[1]
        final = next(wrote for wrote in self.events(Wrote) if wrote.kind == "final")
        self.assertGreaterEqual(final.at - reached.at, 19_000_000)
        self.assertEqual(self.events(Closed)[0].vendor, "stt")

    async def test_the_stt_reads_the_same_in_messages_of_any_size(self) -> None:
        for size in (1, 15, 625):
            with self.subTest(size=size):
                vendors = Vendors(SCRIPT, Record(RATE))
                heard = bytes(640) + named(0, 320) + bytes(640) + named(320, 320)
                async with vendors.open() as urls:
                    where = f"{urls['stt']}?rate={RATE}"
                    async with self.session.ws_connect(where) as ws:
                        for at in range(0, len(heard), size):
                            await ws.send_bytes(heard[at : at + size])
                        told = [await self.next(ws) for _ in range(5)]
                finals = [one["text"] for one in told if one["type"] == "final"]
                self.assertEqual(sorted(finals), ["a table", "for two"])

    async def test_the_caller_may_speak_once_the_stt_is_open(self) -> None:
        self.assertFalse(self.vendors.listening)
        async with self.at("stt", f"?rate={RATE}"), asyncio.timeout(2):
            while not self.vendors.listening:
                await asyncio.sleep(0.001)

    async def test_a_transport_alone_is_given_its_answers_and_interruptions(
        self,
    ) -> None:
        async with self.at("alone", f"?rate={RATE}") as ws:
            await ws.send_bytes(named(0, 320))
            self.assertEqual(await self.next(ws), {"type": "interrupt"})
            await ws.send_bytes(named(320, 320))
            self.assertEqual(await self.next(ws), {"type": "interrupt"})
            self.assertEqual(runs(await self.sound(ws)), ([Run(0, 0, 130 * 16)], 0))
            await ws.send_bytes(named(640, 320))
            self.assertEqual(await self.next(ws), {"type": "interrupt"})
            await self.sound(ws)
        self.assertEqual([ask.turn for ask in self.events(Asked)], [0, 1])
        self.assertEqual(
            [told.text for told in self.events(Told)], ["At what time?", "Fine."]
        )

    async def test_nothing_of_an_old_sound_follows_an_interruption(self) -> None:
        async with self.at("alone", f"?rate={RATE}") as ws:
            await ws.send_bytes(named(0, 640))
            while not isinstance(await self.next(ws), bytes):
                pass
            await ws.send_bytes(named(640, 320))
            while isinstance(told := await self.next(ws), bytes):
                pass
            self.assertEqual(told, {"type": "interrupt"})
            made = self.events(Sounded)[-1]
            (run,), _ = runs(await self.sound(ws))
        self.assertGreaterEqual(run.first, made.first + made.count)

    async def test_a_second_connection_of_the_stt_goes_on_with_the_script(self) -> None:
        async with self.at("stt", f"?rate={RATE}") as ws:
            await ws.send_bytes(named(0, 320))
            for _ in range(3):
                await self.next(ws)
        async with self.at("stt", f"?rate={RATE}") as ws:
            await ws.send_bytes(named(320, 320))
            await self.next(ws)
            self.assertEqual((await self.next(ws))["text"], "for two")

    async def test_a_vendor_refuses_another_rate_than_that_of_the_call(self) -> None:
        for name in ("stt", "tts", "alone"):
            with self.subTest(name=name):
                async with self.session.get(self.urls[name] + "?rate=24000") as reply:
                    self.assertEqual(reply.status, 400)

    async def test_the_agent_answers_the_turn_whose_words_it_reads(self) -> None:
        async with self.at("agent") as ws:
            await ws.send_json({"type": "turn", "id": 1, "text": "a table for two"})
            self.assertEqual(
                [await self.next(ws) for _ in range(3)],
                [
                    {"type": "text", "id": 1, "text": "At what "},
                    {"type": "text", "id": 1, "text": "time?"},
                    {"type": "done", "id": 1},
                ],
            )
            await ws.send_json({"type": "turn", "id": 2, "text": "two. Never mind!"})
            self.assertEqual((await self.next(ws))["text"], "Fine.")
        self.assertEqual([ask.turn for ask in self.events(Asked)], [0, 1])
        thought = self.events(Thought)[0].at - self.events(Asked)[0].at
        self.assertGreaterEqual(thought, 9_000_000)

    async def test_the_agent_stops(self) -> None:
        async with self.at("agent") as ws:
            await ws.send_json({"type": "turn", "id": 1, "text": "a table"})
            await self.next(ws)
            await ws.send_json({"type": "stop"})
            await ws.send_json({"type": "turn", "id": 2, "text": "never mind"})
            self.assertEqual((await self.next(ws))["id"], 2)

    async def test_the_tts_names_every_sample_across_its_sounds(self) -> None:
        async with self.at("tts", f"?rate={RATE}") as ws:
            await ws.send_json({"type": "say", "text": "At what "})
            await ws.send_json({"type": "say", "text": "time?"})
            first, second = await self.sound(ws), await self.sound(ws)
        self.assertEqual(runs(first), ([Run(0, 0, 80 * 16)], 0))
        self.assertEqual(runs(second), ([Run(0, 80 * 16, 50 * 16)], 0))
        self.assertEqual(
            [told.text for told in self.events(Told)], ["At what ", "time?"]
        )
        wait = self.events(Sounded)[0].at - self.events(Told)[0].at
        self.assertGreaterEqual(wait, 29_000_000)
        self.assertEqual({sound.answer for sound in self.events(Sounded)}, {-1})

    async def test_nothing_of_an_old_sound_follows_stopped(self) -> None:
        async with self.at("tts", f"?rate={RATE}") as ws:
            await ws.send_json({"type": "say", "text": "a long sentence" * 9})
            self.assertIsInstance(await self.next(ws), bytes)
            await ws.send_json({"type": "stop"})
            while isinstance(told := await self.next(ws), bytes):
                pass
            self.assertEqual(told, {"type": "stopped"})
            made = self.events(Sounded)[-1]
            await ws.send_json({"type": "say", "text": "Fine."})
            (run,), _ = runs(await self.sound(ws))
        self.assertEqual(run.first, made.first + made.count)

    async def test_a_reply_is_made_once_all_its_words_are_read(self) -> None:
        async with self.at("agent") as agent, self.at("tts", f"?rate={RATE}") as tts:
            self.assertIsNone(self.vendors.reply)
            await agent.send_json({"type": "turn", "id": 1, "text": "a table"})
            for _ in range(3):
                await self.next(agent)
            await tts.send_json({"type": "say", "text": "At what "})
            await self.sound(tts)
            reply = self.vendors.reply
            assert reply is not None
            self.assertEqual((reply.first, reply.end, reply.made), (0, 1280, False))
            await tts.send_json({"type": "say", "text": "time?"})
            await self.sound(tts)
            self.assertEqual((reply.end, reply.made), (2080, True))

    async def test_the_heard_position_that_a_build_tells(self) -> None:
        async with self.at("notes") as ws:
            await ws.send_json({"type": "heard", "samples": 640})
            async with asyncio.timeout(2):
                while not self.events(Believed):
                    await asyncio.sleep(0.001)
        self.assertEqual(self.events(Believed)[0].samples, 640)


if __name__ == "__main__":
    unittest.main()
