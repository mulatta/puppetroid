import json
import unittest
from collections.abc import Iterator
from dataclasses import fields
from typing import Any, TypeAliasType, get_args
from unittest import mock

from aiohttp import ClientSession, ClientTimeout, UnixConnector
from bench import NUMBER
from voice_contract import CONTRACT, ERRORS, EVENTS, LIMITS, ROUTES, SHAPES, VALUES
from voice_scene import BRIEF, KEYS, SECRET, VoiceScene, changed

from puppetroid.call_client import facts
from puppetroid_voice import agent, conversation, desk, feed
from puppetroid_voice.aside import aside
from puppetroid_voice.brief import End, Waits, parse
from puppetroid_voice.feed import Feed
from puppetroid_voice.vendors import known

HELLO = {"version": 1, "keys": KEYS, "incoming": BRIEF}


def words(kind: Any) -> Iterator[str]:
    match kind:
        case str():
            yield kind
        case TypeAliasType():
            yield from words(kind.__value__)
        case _:
            for one in get_args(kind):
                yield from words(one)


class File(unittest.TestCase):
    def test_the_routes_are_the_ones_that_the_program_serves(self):
        served = agent.Api(desk.Desk.__new__(desk.Desk)).app().router.routes()
        self.assertCountEqual(
            ROUTES,
            [
                (route.method, route.resource.canonical)
                for route in served
                if route.resource is not None
            ],
        )

    def test_the_values_are_the_ones_that_the_program_has(self):
        for name, kind in (
            ("direction", conversation.Direction),
            ("state", conversation.State),
            ("caller", facts.Caller),
            ("who", conversation.Who),
            ("then", conversation.Then),
            ("answer_state", conversation.AnswerState),
            ("why", conversation.Why),
        ):
            with self.subTest(name=name):
                self.assertCountEqual(VALUES[name], words(kind))
        self.assertEqual(len(VALUES), 7)

    def test_the_errors_the_version_and_the_limits_are_those_of_the_program(self):
        self.assertCountEqual(words(desk.Error), ERRORS)
        self.assertEqual(agent.STATUS, ERRORS)
        self.assertEqual(agent.VERSION, CONTRACT["version"])
        self.assertEqual(
            LIMITS,
            {
                "body_bytes": agent.MAX_BODY,
                "client_key_characters": agent.MAX_KEY,
                "number_characters": agent.MAX_NUMBER,
                "kept_events": feed.KEPT,
                "kept_calls": desk.KEPT_CALLS,
                "keep_alive_seconds": agent.KEEPALIVE_S,
            },
        )

    def test_the_times_of_a_brief_have_the_defaults_of_the_program(self):
        for name, kind in (("patience", Waits), ("end", End)):
            told = {field: told["default"] for field, told in SHAPES[name].items()}
            self.assertEqual(told, {one.name: one.default for one in fields(kind)})

    def test_the_example_of_each_event_is_one(self):
        examples = ROUTES["GET", "/v1/events"]["response"]["examples"]
        self.assertEqual(examples.keys(), EVENTS.keys())
        for name, example in examples.items():
            self.assertEqual(example.keys(), SHAPES[EVENTS[name]].keys())


class Feeds(unittest.IsolatedAsyncioTestCase):
    async def test_a_place_gives_what_came_after_it(self):
        told = Feed()
        for at in range(3):
            self.assertEqual(told.tell("turn", {"text": str(at)}), at + 1)
        self.assertEqual(told.after(3), b"")
        self.assertEqual(
            told.after(2), b'event: turn\nid: 3\ndata: {"text": "2", "seq": 3}\n\n'
        )
        self.assertEqual(told.after(0).count(b"event: "), 3)

    async def test_a_place_that_is_too_old_or_yet_to_come_is_not_known(self):
        told = Feed(kept=2)
        for _ in range(5):
            told.tell("turn", {})
        known = [seq for seq in range(8) if told.knows(seq)]
        self.assertEqual(known, [3, 4, 5])
        self.assertEqual(told.after(3).count(b"event: "), 2)


class Refuses(VoiceScene):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        await self.serves()
        self.small = self.small_agent()

    async def refused(self, name: str, method: str, path: str, body: Any) -> Any:
        _, no = await self.small.ask(method, path, body)
        self.assertEqual(no["error"], name)
        self.assertNotIn(SECRET, json.dumps(no))
        return no

    async def test_a_missing_value_is_refused_by_its_name(self):
        for path in (
            "version",
            "keys",
            "incoming",
            "incoming.model",
            "incoming.model.kind",
            "incoming.model.language",
            "incoming.model.stt.vendor",
            "incoming.model.tts.voice.name",
            "incoming.announcement",
            "incoming.first",
            "incoming.goodbye",
        ):
            with self.subTest(path=path):
                body = changed(HELLO, path)
                no = await self.refused("invalid_request", "PUT", "/v1/agent", body)
                self.assertEqual(no["field"], path)
                self.assertIn(path, no["message"])

    async def test_the_brief_of_a_dial_is_refused_by_the_name_of_its_value(self):
        await self.small.connects()
        whole = {"client_key": "k1", "number": NUMBER, "brief": BRIEF}
        for path in ("client_key", "number", "brief", "brief.goodbye"):
            with self.subTest(path=path):
                body = changed(whole, path)
                no = await self.refused("invalid_request", "POST", "/v1/dials", body)
                self.assertEqual(no["field"], path)
        for name, most in (("client_key", 200), ("number", 40)):
            body = whole | {name: "1" * (most + 1)}
            no = await self.refused("invalid_request", "POST", "/v1/dials", body)
            self.assertEqual(no["field"], name)
        self.assertEqual(self.asked_for, [])

    async def test_a_vendor_without_a_key_or_without_an_adapter_is_refused(self):
        body = changed(HELLO, "keys.reader")
        no = await self.refused("invalid_request", "PUT", "/v1/agent", body)
        self.assertEqual(no["field"], "incoming.model.tts.vendor")
        body = changed(HELLO, "incoming.model.stt.vendor", "other")
        body["keys"] = KEYS | {"other": SECRET}
        no = await self.refused("invalid_request", "PUT", "/v1/agent", body)
        self.assertEqual(no["field"], "incoming.model.stt.vendor")
        self.assertIn("writer", no["message"])

    async def test_a_realtime_model_is_refused_for_now(self):
        model = {
            "kind": "realtime",
            "vendor": "writer",
            "name": "a-model",
            "instructions": "Confirm.",
            "voice": {"kind": "preset", "name": "a-voice"},
            "tools": [],
        }
        body = changed(HELLO, "incoming.model", model)
        no = await self.refused("invalid_request", "PUT", "/v1/agent", body)
        self.assertEqual(no["field"], "incoming.model.kind")

    async def test_another_version_is_refused_with_what_to_do(self):
        body = HELLO | {"version": 2}
        no = await self.refused("wrong_version", "PUT", "/v1/agent", body)
        self.assertIn("version 1", no["message"])
        self.assertIn("install both", no["message"])

    async def test_what_is_no_request_of_the_api_is_refused_in_its_shape(self):
        for method, path, name in (
            ("GET", "/v1/nothing", "not_found"),
            ("GET", "/v1/dials", "method_not_allowed"),
            ("POST", "/v1/calls/c1/say", "not_found"),
            ("POST", "/v1/calls/c1/end", "not_found"),
            ("PUT", "/v1/agent", "invalid_request"),
        ):
            with self.subTest(path=path):
                await self.refused(name, method, path, None)
        body = HELLO | {"later": "x" * 70000}
        await self.refused("too_large", "PUT", "/v1/agent", body)

    async def test_text_that_no_unicode_can_write_is_refused(self):
        body = HELLO | {"later": "\ud800"}
        no = await self.refused("invalid_request", "PUT", "/v1/agent", body)
        self.assertEqual(no["field"], "body")

    async def test_a_dial_needs_an_agent_that_listens(self):
        await self.small.ask("PUT", "/v1/agent", self.small.hello)
        body = {"client_key": "k1", "number": NUMBER, "brief": BRIEF}
        await self.refused("no_agent", "POST", "/v1/dials", body)

    async def test_a_second_agent_is_refused_and_the_first_goes_on(self):
        await self.small.connects()
        second = self.small_agent()
        status, no = await second.ask("PUT", "/v1/agent", second.hello)
        self.assertEqual((status, no["error"]), (409, "taken"))
        path = f"/v1/events?run={self.small.run}&after=0"
        status, no = await second.ask("GET", path)
        self.assertEqual((status, no["error"]), (409, "taken"))
        self.assertTrue(self.small.listens)
        await self.small.leaves()
        await second.connects()

    async def test_a_failure_of_the_program_tells_no_value(self):
        def fails(*_: object) -> None:
            raise ValueError(SECRET)

        with mock.patch.object(self.voice_desk, "welcomes", fails):
            await self.refused("failed", "PUT", "/v1/agent", HELLO)
        self.assertTrue(aside.settle(5))
        self.assertTrue(
            any("ValueError" in str(one.msg % one.args) for one in self.kept_records)
        )


class Places(VoiceScene):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        await self.connected()
        for text in ("one", "two", "three"):
            self.voice_desk.feed.tell("guess", {"call": "c1", "text": text})
        await self.small.until("guess", lambda told: told["text"] == "three")
        await self.small.leaves()

    async def streams(self, query: str, headers: Any = None) -> tuple[int, bytes]:
        async with (
            ClientSession(
                connector=UnixConnector(str(self.socket_path)),
                timeout=ClientTimeout(total=None),
            ) as session,
            session.get(f"http://voice/v1/events?{query}", headers=headers) as got,
        ):
            read = await got.content.readuntil(b"\n\n")
            if got.status == 200 and self.voice_desk.feed.last:
                read += await got.content.readuntil(b"\n\n")
            return got.status, read

    async def test_a_stream_begins_after_its_place(self):
        run = self.small.run
        for after, first in ((0, "one"), (1, "two"), (2, "three")):
            _, read = await self.streams(f"run={run}&after={after}")
            self.assertIn(f"id: {after + 1}\n".encode(), read)
            self.assertIn(first.encode(), read)

    async def test_the_place_in_the_header_wins(self):
        run, header = self.small.run, {"Last-Event-ID": "2"}
        _, read = await self.streams(f"run={run}&after=0", header)
        self.assertIn(b"id: 3\n", read)
        _, read = await self.streams(f"run={run}", header)
        self.assertIn(b"id: 3\n", read)

    async def test_a_place_that_the_program_does_not_know_is_refused(self):
        run = self.small.run
        for query, name in (
            ("run=other&after=0", "lost_place"),
            (f"run={run}&after=4", "lost_place"),
            (f"run={run}", "invalid_request"),
            (f"run={run}&after=-1", "invalid_request"),
            ("after=0", "invalid_request"),
        ):
            with self.subTest(query=query):
                _, no = await self.small.ask("GET", f"/v1/events?{query}")
                self.assertEqual(no["error"], name)

    async def test_a_quiet_stream_shows_that_it_lives(self):
        begun = self.now()
        query = f"run={self.small.run}&after=3"
        _, read = await self.streams(query)
        self.assertEqual(read, 2 * b": keep-alive\n\n")
        self.assertAlmostEqual(self.now() - begun, 15, delta=0.1)


class Shipped(unittest.TestCase):
    def test_the_program_as_it_ships_names_the_vendors_that_it_knows(self):
        keys = {"writer": agent.Credential("a"), "reader": agent.Credential("b")}
        with self.assertRaisesRegex(agent.Refused, "it knows elevenlabs$"):
            known().cascade(parse(BRIEF, keys), "")

    def test_the_program_knows_openai_only_with_the_address_of_a_server(self):
        url = "http://127.0.0.1:8000"
        for vendors, hears, speaks in (
            (known(), False, False),
            (known(openai_stt=url), True, False),
            (known(openai_tts=url), False, True),
        ):
            with self.subTest(hears=hears, speaks=speaks):
                self.assertEqual("openai" in vendors.stt, hears)
                self.assertEqual("openai" in vendors.tts, speaks)


if __name__ == "__main__":
    unittest.main()
