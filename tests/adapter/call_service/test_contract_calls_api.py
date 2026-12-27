import asyncio
import inspect
import json
import re
import struct
import time
import unittest
from collections.abc import Awaitable, Iterator
from dataclasses import fields
from types import MappingProxyType
from typing import Any, TypeAliasType, get_args
from unittest import mock

from aiohttp import ClientWebSocketResponse, WSMsgType, web
from bench import (
    DIALS,
    NUMBER,
    RATE,
    STRANGER,
    UPGRADE,
    WAIT,
    FakeLink,
    Phone,
    Service,
    error,
)
from bench import call as shown
from fakecompanion import described
from test_call_audio import LINKED

from contract import (
    CLOSES,
    CONTRACT,
    ERRORS,
    LIMITS,
    MESSAGES,
    ROUTES,
    SHAPES,
    VALUES,
    fits,
    listed,
)
from puppetroid import audio, companion
from puppetroid.adapter import frames
from puppetroid.adapter.call_service import api, call, desk, dials, talk

SHOWN = [name for name in SHAPES["call"] if name in VALUES]
TO_CLIENT, TO_SERVICE = MESSAGES["to_client"], MESSAGES["to_service"]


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
    def test_the_routes_are_the_ones_that_the_service_serves(self):
        served = api.Api(mock.Mock(), {}).app().router.routes()
        self.assertCountEqual(
            ROUTES,
            [
                (route.method, route.resource.canonical)
                for route in served
                if route.resource is not None
            ],
        )
        for (_, path), route in ROUTES.items():
            self.assertTrue(path.startswith("/v1/"), path)
            self.assertEqual(
                {
                    name: given["kind"]
                    for name, given in route.get("params", {}).items()
                },
                dict.fromkeys(re.findall(r"\{(\w+)\}", path), "string"),
                path,
            )

    def test_the_shapes_are_the_ones_that_the_service_writes(self):
        for name, kind in (
            ("call", call.View),
            ("calls", desk.Listing),
            ("dial", dials.Placed),
            ("error", desk.Refusal),
        ):
            self.assertEqual(
                list(SHAPES[name]), [field.name for field in fields(kind)], name
            )

    def test_the_values_are_the_ones_that_the_service_has(self):
        self.assertCountEqual(VALUES["state"], words(call.Shown))
        self.assertCountEqual(VALUES["held_by"], words(call.HeldBy))
        self.assertCountEqual(VALUES["why"], words(call.Why))
        self.assertCountEqual(VALUES["caller"], words(call.Caller))
        self.assertCountEqual(VALUES["dial_state"], words(dials.State))
        self.assertCountEqual(VALUES["dial_reason"], words(dials.Reason))

    def test_the_errors_are_the_ones_that_the_service_has(self):
        self.assertCountEqual(words(call.Error), api.STATUS)
        self.assertEqual(
            ERRORS,
            {"unauthorized": 401}
            | api.STATUS
            | {name: status for status, name in api.HTTP_ERRORS.items()},
        )

    def test_the_messages_are_the_ones_that_the_service_sends_and_takes(self):
        source = inspect.getsource(talk)
        self.assertCountEqual(TO_CLIENT, re.findall(r'_tell\(\s*type="(\w+)"', source))
        self.assertCountEqual(TO_SERVICE, re.findall(r'case \{"type": "(\w+)"', source))

    def test_the_close_codes_of_the_service_have_their_reason(self):
        self.assertEqual(
            {
                code: close["reason"]
                for code, close in CLOSES.items()
                if "reason" in close
            },
            {
                str(close.code): close.reason
                for close in vars(talk).values()
                if isinstance(close, talk.Close)
            },
        )

    def test_the_limits_are_the_ones_of_the_code(self):
        ws = web.WebSocketResponse(heartbeat=talk.HEARTBEAT_S)
        self.assertEqual(
            LIMITS,
            {
                "reopen_seconds": desk.REOPEN_S,
                "mark_name_bytes": frames.MAX_MARK,
                "waiting_marks": audio.MAX_MARKS,
                "message_bytes": talk.MAX_MESSAGE,
                "unsent_audio_seconds": talk.MAX_UNSENT_S,
                "slow_reader_seconds": talk.SLOW_S,
                "ping_seconds": talk.HEARTBEAT_S,
                "pong_seconds": ws._pong_heartbeat,
                "keep_alive_seconds": api.KEEPALIVE_S,
                "unread_events": desk.MAX_NEWS,
                "remembered_calls": desk.KEPT,
                "idle_connection_seconds": api.IDLE_S,
                "dial_number_characters": api.MAX_NUMBER,
                "client_key_characters": api.MAX_KEY,
            },
        )

    def test_each_example_has_the_shape_that_is_listed(self):
        for name, route in ROUTES.items():
            response = route["response"]
            with self.subTest(route=name):
                if "example" in response:
                    self.assertTrue(fits(response["example"], response["body"]))
                for event, example in response.get("examples", {}).items():
                    self.assertTrue(fits(example, response["events"][event]))
        for side, messages in MESSAGES.items():
            for name, message in messages.items():
                if "example" not in message:
                    continue
                with self.subTest(side=side, message=name):
                    self.assertEqual(message["example"]["type"], name)
                    self.assertTrue(listed(message["example"], side))

    def test_each_named_thing_says_what_it_means(self):
        objects = [
            *SHAPES.values(),
            *(
                message["fields"]
                for side in MESSAGES.values()
                for message in side.values()
            ),
        ]
        for part in (
            CONTRACT["errors"],
            CONTRACT["limits"],
            ROUTES,
            *(route.get("params", {}) for route in ROUTES.values()),
            *(route.get("query", {}) for route in ROUTES.values()),
            CLOSES,
            *MESSAGES.values(),
            *objects,
        ):
            for name, given in part.items():
                self.assertTrue(given.get("description"), name)
        for each in objects:
            for name, field in each.items():
                self.assertIs(field.get("required"), True, name)
        for name, meanings in VALUES.items():
            self.assertTrue(all(meanings.values()), name)


class Contracted(Service):
    config = DIALS
    takers = frozenset({"second"})
    dialers = MappingProxyType({"first": "listed", "third": "any"})

    async def places(
        self, phone: Phone, id: str, number: str = NUMBER, client: str = "first"
    ) -> dict[str, Any]:
        placing = asyncio.create_task(
            getattr(self, client).dial(number, f"key-of-{id}")
        )
        asked = await phone.receive()
        assert asked is not None
        self.assertEqual(asked["type"], "dial")
        phone.send(type="result", id=asked["id"], outcome="executed")
        marked = described(id, "dialing", number, dialed=True)
        phone.send(type="call", **marked, request=asked["request"])
        self.assertEqual((await placing)[0], 200)
        return marked | {"request": asked["request"]}

    async def executes(self, phone: Phone, op: str, id: str) -> None:
        request = await self.asked(phone, op, id)
        phone.send(type="result", id=request["id"], outcome="executed")

    async def holding(self, phone: Phone, id: str) -> None:
        phone.call(id, "ringing", NUMBER)
        await self.rung(id)
        answering = asyncio.create_task(self.first.answer(id))
        await self.executes(phone, "answer", id)
        self.assertEqual((await answering)[0], 200)
        phone.call(id, "active", NUMBER)

    async def rung(self, id: str) -> None:
        async with asyncio.timeout(WAIT):
            while id not in [call["id"] for call in await self.first.calls()]:
                await asyncio.sleep(0.005)

    async def message(self, ws: ClientWebSocketResponse) -> dict[str, Any]:
        while isinstance(told := await self.told(ws), bytes):
            pass
        self.assertTrue(listed(told, "to_client"), told)
        return told

    async def joined(self, link: FakeLink) -> ClientWebSocketResponse:
        ws = await self.first.talk()
        self.addAsyncCleanup(ws.close)
        await self.starts(link, ws)
        return ws


class Answers(Contracted):
    async def test_each_route_needs_a_token(self):
        self.assertTrue(all(route["token"] for route in ROUTES.values()))
        for method, path in ROUTES:
            async with self.first.session.request(
                method, self.url + path, headers={"Authorization": ""}
            ) as response:
                self.assertEqual(response.status, 401, path)
                self.assertEqual(response.headers["WWW-Authenticate"], "Bearer")

    async def test_each_required_field_is_asked_for(self):
        whole = {"run": self.run, "client_key": "a-key", "number": NUMBER}
        for (method, path), route in ROUTES.items():
            given = route.get("body") or route.get("query") or {}
            needed = {name for name, field in given.items() if field.get("required")}
            for name in needed:
                fields = {each: whole[each] for each in needed - {name}}
                sent = {"json": fields} if method == "POST" else {"params": fields}
                async with self.first.session.request(
                    method,
                    self.url + path.replace("{id}", "c7"),
                    headers=UPGRADE,
                    **sent,
                ) as response:
                    with self.subTest(path=path, without=name):
                        self.assertEqual(response.status, ERRORS["invalid_request"])

    async def test_each_answer_has_its_status_and_its_shape(self):
        await self.sounding()
        phone = await self.up()
        self.serve()
        phone.call("c6", "ringing", NUMBER)
        await self.rung("c6")
        declining = asyncio.create_task(self.first.decline("c6"))
        await self.executes(phone, "end", "c6")
        self.assertEqual((await declining)[0], 200)
        phone.call("c6", "ended", NUMBER, cause="host", ms=None)
        await self.holding(phone, "c7")
        self.assertEqual([one["id"] for one in await self.first.calls()], ["c7"])
        self.assertEqual((await self.first.show())[0], 200)
        ending = asyncio.create_task(self.first.end())
        await self.executes(phone, "end", "c7")
        self.assertEqual((await ending)[0], 200)
        audio = ROUTES["GET", "/v1/calls/{id}/audio"]["response"]
        ws = await self.first.talk()
        self.addAsyncCleanup(ws.close)
        self.assertEqual(ws._response.status, audio["status"])
        self.assertEqual(ws._response.headers["Upgrade"], audio["content_type"])
        phone.call("c7", "ended", NUMBER, cause="host", ms=9)
        while await self.first.calls():
            await asyncio.sleep(0.005)
        dialed = await self.places(phone, "c8")
        for path in (f"/{dialed['request']}", "?client_key=key-of-c8"):
            self.assertEqual((await self.first.get(f"/v1/dials{path}"))[0], 200)

    async def test_the_stream_sends_the_listed_events(self):
        phone, _ = await self.ringing()
        response = ROUTES["GET", "/v1/events"]["response"]
        async with self.first.session.get(f"{self.url}/v1/events") as stream:
            self.assertEqual(stream.status, response["status"])
            self.assertEqual(stream.content_type, response["content_type"])
            phone.call("c7", "active", NUMBER)
            for name, kind in response["events"].items():
                async with asyncio.timeout(WAIT):
                    told = await stream.content.readuntil(b"\n\n")
                event, data = told.decode().splitlines()[:2]
                self.assertEqual(event, f"event: {name}")
                self.assertTrue(fits(json.loads(data.removeprefix("data: ")), kind))


class Values(Contracted):
    async def test_the_calls_bring_each_listed_value(self):
        link = await self.sounding()
        phone, events = await self.started()
        others = await self.follow(self.second)
        seen: dict[str, set[str | None]] = {name: set() for name in SHOWN}

        async def until(id: str, state: str) -> str | None:
            for each in (events, others):
                while True:
                    told = await each.next()
                    for name in SHOWN:
                        seen[name].add(told[name])
                    if (told["id"], told["state"]) == (id, state):
                        break
            return told["why"]

        async def hung_up(id: str, why: str) -> None:
            await self.executes(phone, "end", id)
            phone.call(id, "ended", NUMBER, cause="host", ms=9)
            self.assertEqual(await until(id, "ended"), why)

        for why in ("remote", "link", "other"):
            phone.call(why, "ringing", NUMBER)
            phone.call(why, "ended", NUMBER, cause=why, ms=None)
            self.assertEqual(await until(why, "ended"), why)

        phone.call("declined", "ringing", NUMBER)
        await until("declined", "ringing")
        declining = asyncio.create_task(self.first.decline("declined"))
        await hung_up("declined", "client")
        await declining

        with mock.patch.object(desk, "REOPEN_S", 0.1):
            await self.holding(phone, "alone")
            await hung_up("alone", "unattended")

        with mock.patch.object(self.desk, "_longest_s", 0.1):
            await self.holding(phone, "long")
        ws = await self.first.talk("long")
        self.addAsyncCleanup(ws.close)
        least = TO_CLIENT["start"]["fields"]["seconds_left"]["minimum"]
        await self.opened_to(1)
        await link.exchange(b"\x01\x00")
        self.assertEqual((await self.message(ws))["type"], "held")
        start = await self.message(ws)
        self.assertEqual((start["type"], start["seconds_left"]), ("start", least))
        await hung_up("long", "time_limit")
        self.assertEqual((await self.message(ws))["why"], "time_limit")

        await self.holding(phone, "cut")
        ws = await self.first.talk("cut")
        self.addAsyncCleanup(ws.close)
        await self.starts(link, ws)
        link.drop()
        await hung_up("cut", "audio_link")
        self.assertEqual((await self.message(ws))["why"], "audio_link")

        dialed = await self.places(phone, "dialed")
        await until("dialed", "dialing")
        phone.send(type="call", **dialed | {"state": "ended"}, cause="remote", ms=9)
        await until("dialed", "ended")

        phone.call("denied", "ringing", NUMBER)
        await until("denied", "ringing")
        self.numbers.deny(NUMBER)
        phone.call("denied", "active", NUMBER)
        await until("denied", "withdrawn")
        self.numbers.allow(NUMBER)

        with mock.patch.object(self.desk, "_others", "serve"):
            phone.call("stranger", "ringing", None)
            phone.call("stranger", "ended", None, cause="remote", ms=None)
            await until("stranger", "ended")

        phone.call("lost", "ringing", NUMBER)
        await until("lost", "ringing")
        self.lose_the_owner()
        self.assertEqual(await until("lost", "ended"), "owner")

        self.assertEqual(seen["state"], VALUES["state"].keys())
        self.assertEqual(seen["caller"], VALUES["caller"].keys() | {None})
        self.assertEqual(seen["held_by"], VALUES["held_by"].keys() | {None})
        self.assertEqual(seen["why"], VALUES["why"].keys() | {None})

    async def test_the_dials_bring_each_listed_value(self):
        phone, _ = await self.started()
        seen: dict[str, set[str | None]] = {"state": set(), "reason": set()}

        async def dialed(key: str, **result: str) -> None:
            placing = asyncio.create_task(self.first.dial(NUMBER, key))
            if result:
                asked = await phone.receive()
                assert asked is not None
                _, flying = await self.first.dialed(asked["request"])
                seen["state"].add(flying["state"])
                phone.send(type="result", id=asked["id"], **result)
            _, dial = await placing
            for name, values in seen.items():
                values.add(dial[name])

        await self.sounding()
        await dialed("refused", outcome="failed", reason="emergency number")
        phone.call("hidden", "ringing", STRANGER)
        await dialed("busy")
        phone.call("hidden", "ended", STRANGER, cause="remote", ms=None)
        self.path.write_text(json.dumps(LINKED))
        self.assertTrue(self.owner.load())
        await dialed("off")
        self.path.write_text(json.dumps(DIALS))
        self.assertTrue(self.owner.load())
        dial = await self.places(phone, "placed")
        seen["state"].add("placed")
        phone.send(type="call", **dial | {"state": "ended"}, cause="remote", ms=9)
        while await self.first.calls():
            await asyncio.sleep(0.005)
        with mock.patch.object(companion, "DIAL_WAIT", 0.05):
            await dialed("no call", outcome="executed")
        self.enterContext(mock.patch.object(companion, "RETRY", 9))
        phone.close()
        await dialed("away")
        self.assertEqual(seen["state"], VALUES["dial_state"].keys())
        self.assertEqual(
            seen["reason"] | {"no_audio_link"}, VALUES["dial_reason"].keys() | {None}
        )


class WithoutTheLink(Contracted):
    fake_helper = False

    async def test_a_dial_fails_for_the_listed_reason(self):
        phone, _ = await self.started()
        phone.calls()
        status, dial = await self.first.dial(NUMBER)
        self.assertEqual((status, dial["reason"]), (200, "no_audio_link"))


class Errors(Contracted):
    async def test_each_error_comes_with_its_status(self):
        phone, events = await self.started()
        seen: dict[str, int] = {}

        async def refused(name: str, asked: Awaitable[tuple[int, Any]]) -> None:
            status, data = await asked
            self.assertEqual(data["error"], name)
            seen[name] = status

        async def meanwhile(
            name: str, asked: Awaitable[tuple[int, Any]], op: str, **result: str
        ) -> None:
            asking = asyncio.ensure_future(asked)
            request = await self.asked(phone, op, "c7")
            if result:
                phone.send(type="result", id=request["id"], **result)
            await refused(name, asking)

        first, second = self.first, self.second
        async with first.session.get(
            f"{self.url}/v1/calls", headers={"Authorization": "Bearer x"}
        ) as response:
            data = await response.json()
            self.assertEqual(
                data, dict.fromkeys(SHAPES["error"]) | error(data["error"])
            )
            seen[data["error"]] = response.status
        await refused("not_found", first.get("/v1/other"))
        await refused("not_found", first.show())
        await refused("method_not_allowed", first.post("/v1/calls"))
        await refused("invalid_request", first.post("/v1/dials", {"number": NUMBER}))
        await refused("dial_not_allowed", second.dial(NUMBER))
        await refused("number_not_allowed", first.dial(STRANGER))
        await refused("invalid_number", first.dial("home"))
        with mock.patch.object(self.desk, "_dials_per_day", 0):
            await refused("dial_limit", first.dial(NUMBER))
        placing = asyncio.create_task(first.dial(NUMBER))
        asked = await phone.receive()
        assert asked is not None
        phone.send(type="result", id=asked["id"], outcome="failed", reason="no")
        await placing
        await refused("idempotency_conflict", first.dial("+15550100124"))
        phone.call("c7", "ringing", NUMBER)
        await events.until("ringing")
        await refused("another_run", first.decline(run=self.run + 1))
        await refused("upgrade_required", first.get("/v1/calls/c7/audio"))
        await refused("not_held", first.refused_talk())
        await meanwhile("rejected", first.answer(), "answer", outcome="failed")
        phone.call("c8", "ringing", NUMBER)
        await self.rung("c8")
        answering = asyncio.create_task(first.answer("c8"))
        await self.executes(phone, "answer", "c8")
        await answering
        await refused("held_by_another", second.answer("c8"))
        await refused("not_active", second.refused_take("c8"))
        phone.call("c8", "active", NUMBER)
        await events.until("active")
        ending = asyncio.create_task(first.end("c8"))
        await self.executes(phone, "end", "c8")
        await ending
        await refused("ending", second.refused_take("c8"))
        await refused("no_audio_link", first.refused_talk("c8"))
        await refused("busy", first.answer("c7"))
        phone.call("c8", "ended", NUMBER, cause="remote", ms=9)
        await events.until("ended")
        await refused("ended", first.answer("c8"))
        with mock.patch.object(companion, "REPLY_TIMEOUT", 0.05):
            await meanwhile("unknown", first.decline(), "end")
        phone.call("c7", "active", NUMBER)
        await events.until("active")
        await refused("not_ringing", first.decline("c7"))
        phone.call("c9", "ringing", NUMBER)
        await events.until("ringing", "c9")
        self.enterContext(mock.patch.object(companion, "RETRY", 9))
        phone.close()
        await refused("not_connected", first.answer("c9"))
        self.assertEqual(seen, ERRORS)


class Exceptions(Contracted):
    async def call(self) -> tuple[str, str | None]:
        _, one = await self.first.show()
        return one["state"], one["held_by"]

    async def test_after_a_restart_an_event_brings_the_call_that_still_rings(self):
        phone = await self.up()
        phone.call("c7", "ringing", NUMBER)
        events = await self.follow(self.first)
        self.assertEqual(await self.first.answer(), (404, error("not_found")))
        self.serve()
        self.assertEqual(await events.next(), shown("ringing"))
        await self.answered(phone)

    async def test_an_answer_that_the_phone_did_not_take_leaves_the_call_to_others(
        self,
    ):
        self.enterContext(mock.patch.object(desk, "REOPEN_S", 0.1))
        phone, events = await self.ringing()
        answering = asyncio.create_task(self.first.answer())
        await self.asked(phone, "answer", "c7")
        phone.close()
        self.assertEqual(await answering, (504, error("unknown")))
        phone = await self.up()
        self.listed(phone, "ringing", answered=False)
        while (await events.next())["held_by"] is not None:
            pass
        await self.answered(phone, self.second)

    async def test_only_an_open_websocket_stops_the_time_to_open_it(self):
        self.enterContext(mock.patch.object(desk, "REOPEN_S", 1))
        phone, _ = await self.held()
        answered = time.monotonic()
        await asyncio.sleep(0.6)
        self.assertEqual((await self.first.refused_talk())[0], 503)
        await self.asked(phone, "end", "c7")
        self.assertLess(time.monotonic() - answered, 1.5)

    async def test_a_refused_websocket_still_takes_the_place_of_the_open_one(self):
        _, _, _, ws = await self.conversing()
        self.socket.unlink()
        self.assertEqual(await self.first.refused_talk(), (503, error("not_connected")))
        self.assertEqual(await self.closing(ws), (4001, "replaced"))

    async def test_a_take_that_was_refused_may_have_taken_the_call(self):
        _, _, _, ws = await self.conversing()
        self.socket.unlink()
        status, refused = await self.second.refused_take(key="a-key-that-took")
        self.assertEqual((status, refused["error"]), (503, "not_connected"))
        self.assertEqual(refused["call"], shown("active", "you"))
        self.assertEqual(refused["call"]["hold_key"], "a-key-that-took")
        self.assertEqual(await self.closing(ws), (4005, "taken"))
        self.assertEqual(await self.call(), ("active", "another"))

    async def test_an_end_that_had_no_effect_is_asked_again_by_the_service(self):
        self.enterContext(mock.patch.object(companion, "END_AGAIN", 0.05))
        phone, _ = await self.held()
        ending = asyncio.create_task(self.first.end())
        await self.settle(phone, "end")
        self.assertEqual(await ending, (200, shown("active", "you")))
        for _ in range(3):
            await self.settle(phone, "end")


class Messages(Contracted):
    async def test_each_message_does_what_is_listed_and_an_unknown_field_nothing(self):
        phone, _, _, ws = await self.conversing()
        mark, clear, end = (
            TO_SERVICE[name]["example"] | {"later": 1}
            for name in ("mark", "clear", "end")
        )
        await ws.send_bytes(b"\x11\x11")
        await ws.send_json(mark)
        await ws.send_json(clear)
        self.assertEqual(await self.message(ws), TO_SERVICE["mark"]["example"])
        await ws.send_json(end)
        await self.settle(phone, "end")
        phone.call("c7", "ended", NUMBER, cause="host", ms=9)
        self.assertEqual(await self.message(ws), {"type": "ended", "why": "client"})

    async def test_only_end_may_come_before_start(self):
        await self.sounding()
        phone, _ = await self.held()
        for name, message in TO_SERVICE.items():
            ws = await self.first.talk()
            self.addAsyncCleanup(ws.close)
            await self.welcomed(ws)
            await ws.send_json(message["example"])
            if name == "end":
                await self.settle(phone, "end")
            else:
                self.assertEqual((await self.told(ws))[0], 1008)
        phone.call("c7", "ended", NUMBER, cause="host", ms=9)
        self.assertEqual((await self.message(ws))["type"], "ended")


class Closes(Contracted):
    async def test_each_close_code_comes_with_its_reason(self):
        phone, _, link, ws = await self.conversing()
        seen = {}

        async def closed(ws: ClientWebSocketResponse) -> ClientWebSocketResponse:
            code, reason = await self.closing(ws)
            seen[str(code)] = reason
            return await self.joined(link)

        ws._writer.transport.write(b"\xc3\x80\0\0\0\0")
        ws = await closed(ws)
        await ws._writer.send_frame(b"\xff", WSMsgType.TEXT)
        ws = await closed(ws)
        await ws.send_json({"type": "invented"})
        ws = await closed(ws)
        ws._writer.transport.write(
            b"\x82\xff" + struct.pack("!Q", LIMITS["message_bytes"]) + bytes(4)
        )
        ws = await closed(ws)
        newer = await self.joined(link)
        self.assertEqual(await self.closing(ws), (4001, "replaced"))
        seen["4001"] = "replaced"
        await newer.send_bytes(bytes(LIMITS["unsent_audio_seconds"] * RATE * 2 + 2))
        ws = await closed(newer)
        with mock.patch.object(talk, "OVER_S", 0.1):
            await ws.send_bytes(b"\x11\x11")
            for _ in range(LIMITS["waiting_marks"] + 1):
                await ws.send_json({"type": "mark", "name": "m"})
            ws = await closed(ws)
        with mock.patch.object(talk, "SLOW_S", 0.2):
            connection = ws._response.connection
            assert connection is not None and connection.transport is not None
            connection.transport.pause_reading()
            async with asyncio.timeout(WAIT * 5):
                while not any("too_slow" in line for line in self.logs):
                    await link.exchange(bytes(8000))
                    await asyncio.sleep(0.002)
            connection.transport.resume_reading()
            ws = await closed(ws)
        old, ws = ws, await self.second.take()
        self.addAsyncCleanup(ws.close)
        code, reason = await self.closing(old)
        seen[str(code)] = reason
        await self.starts(link, ws)
        phone.call("c7", "ended", NUMBER, cause="remote", ms=9)
        code, reason = await self.closing(ws)
        seen[str(code)] = reason
        phone.call("c8", "ringing", NUMBER)
        await self.rung("c8")
        answering = asyncio.create_task(self.first.answer("c8"))
        request = await self.asked(phone, "answer", "c8")
        ws = await self.first.talk("c8")
        phone.send(type="result", id=request["id"], outcome="failed")
        self.assertEqual((await answering)[0], 502)
        code, reason = await self.closing(ws)
        seen[str(code)] = reason
        self.assertEqual(seen.keys(), CLOSES.keys())
        for code, close in CLOSES.items():
            if "reason" in close:
                self.assertEqual(seen[code], close["reason"])


class Limits(Contracted):
    async def test_what_is_at_a_limit_passes(self):
        _, _, _, ws = await self.conversing()
        name = "\u00e9" * (LIMITS["mark_name_bytes"] // 2)
        await ws.send_json({"type": "mark", "name": name})
        self.assertEqual((await self.message(ws))["name"], name)
        await ws.send_str('{"type": "clear"}'.ljust(LIMITS["message_bytes"] - 1))
        await ws.send_bytes(bytes(LIMITS["unsent_audio_seconds"] * RATE * 2))
        for _ in range(LIMITS["waiting_marks"]):
            await ws.send_json({"type": "mark", "name": "m"})
        await ws.send_json({"type": "clear"})
        for _ in range(LIMITS["waiting_marks"]):
            self.assertEqual((await self.message(ws))["name"], "m")
        await ws.send_json({"type": "mark", "name": name + "m"})
        self.assertEqual((await self.closing(ws))[0], 1008)


del Contracted, Service

if __name__ == "__main__":
    unittest.main()
