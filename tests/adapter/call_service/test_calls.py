import asyncio
import sqlite3
import unittest
from typing import Any
from unittest import mock

from aiohttp import WSServerHandshakeError
from bench import NUMBER, STRANGER, TOKENS, WAIT, Events, Phone, Service

from puppetroid import audio, companion
from puppetroid.adapter.call_service import api, desk
from puppetroid.adapter.call_service.numbers import Numbers, Standing

NOT_FOUND = (404, {"error": "not_found"})


WITHDRAWN = {
    "id": "c7",
    "number": None,
    "caller": None,
    "state": "withdrawn",
    "held_by": None,
    "why": None,
}


def call(
    state: str,
    held_by: str | None = None,
    why: str | None = None,
    caller: str = "listed",
) -> dict[str, str | None]:
    return {
        "id": "c7",
        "number": NUMBER,
        "caller": caller,
        "state": state,
        "held_by": held_by,
        "why": why,
    }


class Access(Service):
    async def test_a_request_without_a_known_token_is_refused(self):
        for header in (
            {},
            {"Authorization": "Bearer guessed"},
            {"Authorization": f"Basic {TOKENS['first']}"},
        ):
            for path in ("/v1/calls", "/v1/events", "/v1/calls/c7/audio", "/other"):
                async with self.first.session.get(
                    self.url + path, headers={"Authorization": ""} | header
                ) as response:
                    self.assertEqual(response.status, 401)
                    self.assertEqual(await response.json(), {"error": "unauthorized"})

    async def test_what_is_no_route_is_refused(self):
        self.assertEqual(await self.first.get("/v1/other"), NOT_FOUND)
        self.assertEqual(
            await self.first.post("/v1/calls"), (405, {"error": "method_not_allowed"})
        )

    async def test_no_route_changes_the_list(self):
        for method in ("PUT", "DELETE", "PATCH"):
            for path in ("/v1/calls", "/v1/numbers", "/v1/allowed"):
                status, _ = await self.first.ask(method, path)
                self.assertIn(status, (404, 405))
        self.assertEqual(self.numbers.numbers(Standing.LISTED), [NUMBER])


class Strangers(Service):
    async def asyncSetUp(self) -> None:
        self.enterContext(mock.patch.object(api, "IDLE_S", 0.3))
        self.enterContext(mock.patch.object(api, "MAX_WAITING", 5))
        await super().asyncSetUp()

    async def knock(self, said: bytes = b"") -> asyncio.StreamReader:
        port = int(self.url.rpartition(":")[2])
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        self.addCleanup(writer.close)
        writer.write(said)
        return reader

    async def test_a_connection_without_a_whole_request_is_closed(self):
        for said in (
            b"",
            b"GET /v1/calls HT",
            b"GET /v1/calls HTTP/1.1\r\nHost: a\r\n",
        ):
            with self.subTest(said=said):
                reader = await self.knock(said)
                with self.assertRaises(TimeoutError):
                    await asyncio.wait_for(reader.read(), 0.1)
                self.assertEqual(await asyncio.wait_for(reader.read(), WAIT), b"")

    async def test_a_connection_without_a_known_token_is_closed_at_once(self):
        reader = await self.knock(
            b"GET /v1/calls HTTP/1.1\r\nHost: a\r\nAuthorization: Bearer no\r\n\r\n"
        )
        self.assertIn(b" 401 ", await asyncio.wait_for(reader.read(), 0.2))

    async def test_a_new_connection_takes_the_place_of_the_oldest_silent_one(self):
        self.serve()
        phone = await self.up()
        await self.said("the owner tells of calls")
        events = await self.follow(self.first)
        silent = [await self.knock() for _ in range(4)]
        await asyncio.sleep(0.05)
        self.assertEqual([one.at_eof() for one in silent], [False] * 4)
        silent += [await self.knock() for _ in range(3)]
        self.assertEqual(await self.second.calls(), [])
        self.assertEqual([one.at_eof() for one in silent], [True] * 3 + [False] * 4)
        await asyncio.sleep(0.4)
        phone.call("c7", "ringing", NUMBER)
        self.assertEqual(await events.next(), call("ringing"))


class Rings(Service):
    async def test_an_allowed_call_reaches_every_client(self):
        phone, events = await self.started()
        others = await self.follow(self.second)
        phone.call("c7", "ringing", "(555) 010-0123".replace("(", "0("))
        for told in (events, others):
            self.assertEqual(await told.next(), call("ringing"))
        for client in (self.first, self.second):
            self.assertEqual(await client.calls(), [call("ringing")])
            self.assertEqual(await client.get("/v1/calls/c7"), (200, call("ringing")))
        phone.call("c7", "ended", NUMBER, cause="remote", ms=None)
        self.assertEqual(await events.next(), call("ended", why="remote"))
        self.assertEqual(await self.first.calls(), [])
        self.assertEqual(
            await self.first.get("/v1/calls/c7"),
            (200, call("ended", why="remote")),
        )

    async def test_a_stream_begins_with_the_calls_that_are_on(self):
        await self.ringing()
        self.assertEqual(await (await self.follow(self.second)).next(), call("ringing"))

    async def test_a_stream_that_nobody_reads_ends(self):
        phone, events = await self.started()
        with (
            mock.patch.object(desk, "MAX_NEWS", 3),
            self.desk.watch("first") as unread,
        ):
            for n in range(5):
                phone.call(f"c{n}", "ringing", NUMBER)
                await events.until("ringing")
        told = [unread.get_nowait() for _ in range(unread.qsize())]
        self.assertEqual([one and one.id for one in told], ["c0", "c1", "c2", None])

    async def test_another_number_and_a_withheld_one_reach_no_client(self):
        phone, events = await self.started()
        for id, number in (("c1", STRANGER), ("c2", None), ("c3", "unknown")):
            phone.call(id, "ringing", number)
        await self.said("no client is served", 3)
        for id in ("c1", "c2", "c3"):
            self.assertEqual(await self.first.get(f"/v1/calls/{id}"), NOT_FOUND)
            self.assertEqual(
                await self.first.get(f"/v1/calls/{id}/audio"),
                (426, {"error": "upgrade_required"}),
            )
            for op in ("answer", "end"):
                self.assertEqual(
                    await self.first.post(f"/v1/calls/{id}/{op}"), NOT_FOUND
                )
            with self.assertRaises(WSServerHandshakeError) as refused:
                await self.first.talk(id)
            self.assertEqual(refused.exception.status, 404)
        self.assertEqual(await self.first.calls(), [])
        phone.call("c1", "active", STRANGER)
        phone.call("c1", "ended", STRANGER, cause="remote", ms=5)
        await self.quiet(phone)
        phone.call("c7", "ringing", NUMBER)
        self.assertEqual((await events.next())["id"], "c7")

    async def test_a_number_that_is_denied_while_it_rings_is_served_no_more(self):
        phone, _ = await self.ringing()
        self.numbers.deny(NUMBER)
        self.assertEqual(await self.first.calls(), [])
        self.assertEqual(await self.first.post("/v1/calls/c7/answer"), NOT_FOUND)
        await self.quiet(phone)

    async def test_a_number_that_was_denied_goes_out_no_more(self):
        phone, events = await self.ringing()
        self.numbers.deny(NUMBER)
        late = await self.follow(self.second)
        phone.call("c7", "active", NUMBER)
        self.assertEqual(await events.next(), WITHDRAWN)
        phone.call("c7", "ended", NUMBER, cause="remote", ms=5)
        self.numbers.allow(STRANGER)
        phone.call("c8", "ringing", STRANGER)
        for told in (events, late):
            self.assertEqual((await told.next())["id"], "c8")
        self.assertEqual(await self.first.get("/v1/calls/c7"), NOT_FOUND)

    async def test_a_decline_of_a_number_denied_meanwhile_does_not_show_it(self):
        phone, events = await self.ringing()
        ending = asyncio.create_task(self.first.post("/v1/calls/c7/end"))
        request = await self.asked(phone, "end", "c7")
        self.numbers.deny(NUMBER)
        phone.send(type="result", id=request["id"], outcome="executed")
        self.assertEqual(await ending, (200, WITHDRAWN))
        phone.call("c7", "ended", NUMBER, cause="host", ms=None)
        self.assertEqual(await events.next(), WITHDRAWN)

    async def test_a_held_call_goes_on_when_its_number_is_denied(self):
        phone, events = await self.held()
        self.numbers.deny(NUMBER)
        self.assertEqual(
            await self.first.calls(), [call("active", "you", caller="stranger")]
        )
        phone.call("c7", "ended", NUMBER, cause="remote", ms=5)
        self.assertEqual(
            await events.next(), call("ended", "you", "remote", "stranger")
        )


class Answers(Service):
    async def test_the_client_that_answers_holds_the_call_and_no_other_has_it(self):
        phone, _ = await self.held()
        self.assertEqual(await self.first.calls(), [call("active", "you")])
        self.assertEqual(await self.second.calls(), [call("active", "another")])
        refused = (409, {"error": "held_by_another"})
        for op in ("answer", "end"):
            self.assertEqual(await self.second.post(f"/v1/calls/c7/{op}"), refused)
        with self.assertRaises(WSServerHandshakeError) as handshake:
            await self.second.talk()
        self.assertEqual(handshake.exception.status, 409)
        await self.quiet(phone)

    async def test_of_two_answers_at_once_one_wins(self):
        phone, _ = await self.ringing()
        answers = [
            asyncio.create_task(client.post("/v1/calls/c7/answer"))
            for client in (self.first, self.second)
        ]
        await self.settle(phone, "answer")
        self.assertEqual(sorted([(await a)[0] for a in answers]), [200, 409])
        await self.quiet(phone)

    async def test_a_repeated_answer_reaches_the_phone_once(self):
        phone, _ = await self.ringing()
        answers = [
            asyncio.create_task(self.first.post("/v1/calls/c7/answer"))
            for _ in range(2)
        ]
        await self.settle(phone, "answer")
        phone.call("c7", "active", NUMBER)
        for answer in (*answers, self.first.post("/v1/calls/c7/answer")):
            self.assertEqual((await answer)[0], 200)
        await self.quiet(phone)

    async def repeated(self, outcome: str) -> list[tuple[int, Any]]:
        phone, events = await self.ringing()
        first = asyncio.create_task(self.first.post("/v1/calls/c7/answer"))
        request = await self.asked(phone, "answer", "c7")
        phone.call("c7", "active", NUMBER)
        self.assertEqual(await events.next(), call("active", "you"))
        again = asyncio.create_task(self.first.post("/v1/calls/c7/answer"))
        await self.quiet(phone)
        self.assertFalse(again.done())
        phone.send(type="result", id=request["id"], outcome=outcome)
        return [await first, await again]

    async def test_a_repeated_answer_during_the_call_waits_for_the_first(self):
        for answer in await self.repeated("executed"):
            self.assertEqual(answer, (200, call("active", "you")))

    async def test_a_repeated_answer_is_refused_with_the_first(self):
        for answer in await self.repeated("failed"):
            self.assertEqual(answer, (502, {"error": "rejected"}))

    async def test_an_answer_that_the_phone_refused_leaves_the_call_to_others(self):
        phone, _ = await self.ringing()
        answering = asyncio.create_task(self.first.post("/v1/calls/c7/answer"))
        await self.settle(phone, "answer", "failed")
        self.assertEqual(await answering, (502, {"error": "rejected"}))
        self.assertEqual(await self.first.calls(), [call("ringing")])
        answering = asyncio.create_task(self.second.post("/v1/calls/c7/answer"))
        await self.settle(phone, "answer")
        self.assertEqual((await answering)[0], 200)

    async def test_the_others_learn_that_the_phone_refused_an_answer(self):
        phone, events = await self.ringing()
        others = await self.follow(self.second)
        self.assertEqual(await others.next(), call("ringing"))
        answering = asyncio.create_task(self.second.post("/v1/calls/c7/answer"))
        request = await self.asked(phone, "answer", "c7")
        self.assertEqual(
            await self.first.post("/v1/calls/c7/answer"),
            (409, {"error": "held_by_another"}),
        )
        phone.send(type="result", id=request["id"], outcome="failed")
        self.assertEqual((await answering)[0], 502)
        self.assertEqual(await events.next(), call("ringing"))
        phone.call("c7", "ended", NUMBER, cause="remote", ms=None)
        self.assertEqual(await others.next(), call("ended", why="remote"))

    async def test_a_stream_that_showed_you_learns_that_the_phone_refused(self):
        phone, _ = await self.ringing()
        answering = asyncio.create_task(self.first.post("/v1/calls/c7/answer"))
        request = await self.asked(phone, "answer", "c7")
        late = await self.follow(self.first)
        self.assertEqual(await late.next(), call("ringing", "you"))
        phone.send(type="result", id=request["id"], outcome="failed")
        self.assertEqual((await answering)[0], 502)
        self.assertEqual(await late.next(), call("ringing"))

    async def test_a_refused_answer_to_a_number_blocked_meanwhile_withdraws_it(self):
        phone, events = await self.ringing()
        answering = asyncio.create_task(self.second.post("/v1/calls/c7/answer"))
        request = await self.asked(phone, "answer", "c7")
        self.numbers.block(NUMBER)
        phone.send(type="result", id=request["id"], outcome="failed")
        self.assertEqual((await answering)[0], 502)
        self.assertEqual(await events.next(), WITHDRAWN)

    async def test_clients_learn_that_a_person_was_faster(self):
        phone, events = await self.ringing()
        answering = asyncio.create_task(self.first.post("/v1/calls/c7/answer"))
        request = await self.asked(phone, "answer", "c7")
        phone.call("c7", "active", NUMBER)
        self.assertEqual(await events.next(), call("active", "you"))
        phone.send(type="result", id=request["id"], outcome="failed")
        self.assertEqual((await answering)[0], 502)
        self.assertEqual(await events.next(), call("active"))

    async def test_a_call_that_a_person_answered_is_theirs(self):
        phone, events = await self.ringing()
        phone.call("c7", "active", NUMBER)
        self.assertEqual(await events.next(), call("active"))
        self.assertEqual(
            await self.first.post("/v1/calls/c7/answer"),
            (409, {"error": "not_ringing"}),
        )
        self.assertEqual(
            await self.first.post("/v1/calls/c7/end"), (409, {"error": "not_held"})
        )
        await self.quiet(phone)

    async def test_a_second_call_rings_and_is_busy(self):
        phone, events = await self.held()
        phone.call("c8", "ringing", NUMBER)
        self.assertEqual((await events.next())["id"], "c8")
        for client in (self.first, self.second):
            self.assertEqual(
                await client.post("/v1/calls/c8/answer"), (409, {"error": "busy"})
            )
        await self.quiet(phone)
        self.assertEqual((await self.first.get("/v1/calls/c7"))[1]["state"], "active")


class Ends(Service):
    reopen_s = 0.4

    async def test_a_client_declines_a_ringing_call(self):
        phone, events = await self.ringing()
        ending = asyncio.create_task(self.second.post("/v1/calls/c7/end"))
        await self.ends(phone, events, "client")
        self.assertEqual((await ending)[0], 200)
        self.assertEqual(
            await self.second.post("/v1/calls/c7/end"),
            (200, call("ended", why="client")),
        )
        self.assertEqual(
            await self.first.post("/v1/calls/c7/answer"), (409, {"error": "ended"})
        )
        await self.quiet(phone)

    async def test_a_client_that_declines_too_late_ends_no_call_of_a_person(self):
        phone, events = await self.ringing()
        ending = asyncio.create_task(self.first.post("/v1/calls/c7/end"))
        request = await self.asked(phone, "end", "c7")
        phone.call("c7", "active", NUMBER)
        phone.send(
            type="result", id=request["id"], outcome="failed", reason="not ringing"
        )
        self.assertEqual(await ending, (409, {"error": "not_held"}))
        self.assertEqual(await events.next(), call("active"))
        phone.call("c7", "ended", NUMBER, cause="remote", ms=9)
        self.assertEqual(await events.next(), call("ended", why="remote"))
        await self.quiet(phone)

    async def lost_answer(self) -> tuple[Phone, Events]:
        phone, events = await self.ringing()
        answering = asyncio.create_task(self.first.post("/v1/calls/c7/answer"))
        await self.asked(phone, "answer", "c7")
        phone.call("c7", "active", NUMBER)
        await events.until("active")
        phone.close()
        self.assertEqual(await answering, (504, {"error": "unknown"}))
        self.assertEqual(await events.next(), call("active", "you"))
        phone = await self.up()
        self.listed(phone, "active", answered=False)
        return phone, events

    async def test_an_answer_that_never_reached_the_phone_declines_no_call(self):
        phone, events = await self.ringing()
        answering = asyncio.create_task(self.first.post("/v1/calls/c7/answer"))
        await self.asked(phone, "answer", "c7")
        phone.close()
        self.assertEqual((await answering)[0], 504)
        self.assertEqual(await events.next(), call("ringing", "you"))
        phone = await self.up()
        self.listed(phone, "ringing", answered=False)
        self.assertEqual(await events.next(), call("ringing"))
        await self.quiet(phone)
        answering = asyncio.create_task(self.second.post("/v1/calls/c7/answer"))
        await self.settle(phone, "answer")
        self.assertEqual((await answering)[0], 200)

    async def test_a_lost_answer_leaves_the_call_to_the_person_who_has_it(self):
        phone, events = await self.lost_answer()
        self.assertEqual(await events.next(), call("active"))
        self.assertEqual(
            await self.first.post("/v1/calls/c7/end"), (409, {"error": "not_held"})
        )
        await self.quiet(phone)

    async def test_an_end_after_a_lost_answer_says_that_a_person_has_the_call(self):
        phone, events = await self.lost_answer()
        async with asyncio.timeout(WAIT):
            while (ended := await self.first.post("/v1/calls/c7/end"))[0] == 503:
                await asyncio.sleep(0.005)
        self.assertEqual(ended, (409, {"error": "not_held"}))
        self.assertEqual(await events.next(), call("active"))
        await asyncio.sleep(self.reopen_s + 0.1)
        await self.quiet(phone)

    async def test_the_holder_ends_the_call(self):
        phone, events = await self.held()
        ending = asyncio.create_task(self.first.post("/v1/calls/c7/end"))
        await self.ends(phone, events, "client")
        self.assertEqual((await ending)[0], 200)

    async def test_an_end_that_the_phone_refused_is_no_cause(self):
        phone, events = await self.held()
        ending = asyncio.create_task(self.first.post("/v1/calls/c7/end"))
        await self.settle(phone, "end", "failed")
        self.assertEqual(await ending, (502, {"error": "rejected"}))
        phone.call("c7", "ended", NUMBER, cause="remote", ms=9)
        self.assertEqual(await events.next(), call("ended", "you", "remote"))

    async def ending_early(self, outcome: str) -> tuple[Phone, asyncio.Task[Any]]:
        phone, _ = await self.ringing()
        answering = asyncio.create_task(self.first.post("/v1/calls/c7/answer"))
        request = await self.asked(phone, "answer", "c7")
        ending = asyncio.create_task(self.first.post("/v1/calls/c7/end"))
        phone.call("c7", "active", NUMBER)
        await self.quiet(phone)
        phone.send(type="result", id=request["id"], outcome=outcome)
        await answering
        return phone, ending

    async def test_an_end_waits_for_the_answer(self):
        phone, ending = await self.ending_early("executed")
        await self.settle(phone, "end")
        self.assertEqual((await ending)[0], 200)

    async def test_an_end_spares_the_call_that_a_person_answered_first(self):
        phone, ending = await self.ending_early("failed")
        self.assertEqual(await ending, (409, {"error": "not_held"}))
        await self.quiet(phone)

    async def test_an_end_of_a_refused_answer_leaves_the_call_to_others(self):
        phone, _ = await self.ringing()
        answering = asyncio.create_task(self.first.post("/v1/calls/c7/answer"))
        request = await self.asked(phone, "answer", "c7")
        ending = asyncio.create_task(self.first.post("/v1/calls/c7/end"))
        await self.quiet(phone)
        phone.send(type="result", id=request["id"], outcome="failed")
        self.assertEqual((await answering)[0], 502)
        await self.quiet(phone)
        self.assertEqual(await ending, (409, {"error": "not_held"}))
        self.assertEqual(await self.second.calls(), [call("ringing")])

    async def test_a_call_that_got_no_websocket_ends(self):
        phone, events = await self.held()
        await self.quiet(phone)
        await self.ends(phone, events, "unattended")

    async def test_an_end_that_failed_is_sent_again(self):
        phone, events = await self.held()
        for _ in range(3):
            await self.settle(phone, "end", "failed")
        await self.ends(phone, events, "unattended")
        await self.quiet(phone)

    async def test_an_end_that_had_no_effect_is_sent_again(self):
        self.enterContext(mock.patch.object(companion, "END_AGAIN", 0.05))
        phone, events = await self.held()
        for _ in range(3):
            await self.settle(phone, "end")
        await self.ends(phone, events, "unattended")
        await self.quiet(phone)


class Owner(Service):
    async def lost_with_both_links(self) -> tuple[Phone, Events]:
        phone, events = await self.ringing()
        answering = asyncio.create_task(self.first.post("/v1/calls/c7/answer"))
        await self.asked(phone, "answer", "c7")
        phone.close()
        self.lose_the_owner()
        self.assertEqual(await answering, (504, {"error": "unknown"}))
        self.assertEqual(await events.until("ended"), call("ended", "you", "owner"))
        return phone, events

    async def test_without_the_owner_there_is_no_call(self):
        self.serve()
        await self.up()
        await self.said("the owner tells of calls")
        self.assertEqual(await self.first.calls(), [])

    async def test_a_held_call_that_outlives_the_connection_is_ended(self):
        phone, events = await self.held()
        self.lose_the_owner()
        self.assertEqual(await events.next(), call("ended", "you", "owner"))
        await self.settle(phone, "end")
        phone.call("c7", "ended", NUMBER, cause="host", ms=9)
        phone.call("c8", "ringing", NUMBER)
        self.assertEqual((await events.next())["id"], "c8")
        self.assertEqual([c["id"] for c in await self.first.calls()], ["c8"])

    async def test_an_answered_call_is_nobodys_after_a_restart_and_is_ended(self):
        self.enterContext(mock.patch.object(audio, "UNATTENDED", 0.2))
        await self.sounding()
        phone, _ = await self.ringing()
        answering = asyncio.create_task(self.first.post("/v1/calls/c7/answer"))
        await self.settle(phone, "answer")
        self.assertEqual((await answering)[0], 200)
        await self.stop()
        self.desk = desk.Desk(
            self.numbers, "+1", adapter="agent", socket=self.socket, dials=self.dials
        )
        self.serve()
        await self.said("the owner tells of calls", 2)
        await self.said("call c7 rings", 2)
        with self.assertRaises(desk.Declined) as declined:
            await self.desk.answer("first", "c7")
        self.assertEqual(declined.exception.error, "busy")
        phone.call("c7", "active", NUMBER)
        await self.asked(phone, "end", "c7")
        self.assertEqual(self.desk.now(), [desk.Seen("c7", NUMBER, "listed", "active")])

    async def test_a_ringing_call_comes_back_with_the_connection(self):
        _, events = await self.ringing()
        self.lose_the_owner()
        self.assertEqual(await events.next(), call("ended", why="owner"))
        self.assertEqual(await events.next(), call("ringing"))

    async def test_a_lost_answer_brings_back_a_call_that_still_rings(self):
        phone, events = await self.lost_with_both_links()
        phone = await self.up()
        self.listed(phone, "ringing", answered=False)
        self.assertEqual(await events.next(), call("ringing"))
        self.assertEqual(await self.first.calls(), [call("ringing")])
        answering = asyncio.create_task(self.second.post("/v1/calls/c7/answer"))
        await self.settle(phone, "answer")
        self.assertEqual((await answering)[0], 200)

    async def test_a_lost_answer_shows_no_call_that_a_person_picked_up(self):
        self.enterContext(mock.patch.object(desk, "RETRY_S", 0.3))
        phone, events = await self.lost_with_both_links()
        await self.said("call c7 outlived the last owner connection")
        await asyncio.sleep(0.05)
        phone = await self.up()
        self.listed(phone, "active", answered=False)
        await self.said("call c7 outlived the last owner connection", 2)
        await asyncio.sleep(0.6)
        self.assertEqual(await self.first.calls(), [])
        phone.call("c8", "ringing", NUMBER)
        self.assertEqual((await events.next())["id"], "c8")
        await self.quiet(phone)

    async def test_a_call_that_ends_with_its_refused_answer_stays_ended(self):
        phone, events = await self.ringing()
        answering = asyncio.create_task(self.first.post("/v1/calls/c7/answer"))
        request = await self.asked(phone, "answer", "c7")
        self.lose_the_owner()
        self.assertEqual(await answering, (504, {"error": "unknown"}))
        await self.said("call c7 outlived the last owner connection")
        await self.quiet(phone)
        phone.send(type="result", id=request["id"], outcome="failed")
        phone.call("c7", "ended", NUMBER, cause="remote", ms=None)
        phone.call("c8", "ringing", NUMBER)
        async with asyncio.timeout(WAIT):
            while (await events.next())["id"] != "c8":
                pass
        await asyncio.sleep(0.1)
        self.assertEqual([c["id"] for c in await self.first.calls()], ["c8"])

    async def test_a_call_that_a_person_has_stays_ended_with_the_connection(self):
        phone, events = await self.ringing()
        phone.call("c7", "active", NUMBER)
        await events.until("active")
        self.lose_the_owner()
        self.assertEqual(await events.next(), call("ended", why="owner"))
        await self.said("the owner tells of calls", 2)
        phone.call("c7", "ended", NUMBER, cause="remote", ms=9)
        phone.call("c8", "ringing", NUMBER)
        self.assertEqual((await events.next())["id"], "c8")
        self.assertEqual(
            await self.first.get("/v1/calls/c7"), (200, call("ended", why="owner"))
        )

    async def test_the_last_calls_are_kept_and_older_ones_forgotten(self):
        self.enterContext(mock.patch.object(desk, "KEPT", 1))
        phone, events = await self.started()
        for id in ("c1", "c2", "c7"):
            phone.call(id, "ringing", NUMBER)
            await events.until("ringing")
        self.lose_the_owner()
        await self.said("the owner tells of calls", 2)
        self.assertEqual(len(await self.first.calls()), 3)
        for id in ("c1", "c2", "c7"):
            phone.call(id, "ended", NUMBER, cause="remote", ms=None)
            await events.until("ended")
        await self.said("call c7 ended: remote")
        self.assertEqual(await self.first.get("/v1/calls/c2"), NOT_FOUND)
        self.assertEqual((await self.first.get("/v1/calls/c7"))[0], 200)

    async def test_an_answer_while_the_phone_is_away_says_so(self):
        phone, _ = await self.ringing()
        phone.close()
        self.enterContext(mock.patch.object(companion, "RETRY", 9))
        async with asyncio.timeout(WAIT):
            while "companion link closed" not in self.stderr.getvalue():
                await asyncio.sleep(0.005)
        self.assertEqual(
            await self.first.post("/v1/calls/c7/answer"),
            (503, {"error": "not_connected"}),
        )
        self.assertEqual(await self.first.calls(), [call("ringing")])


class Declining(Service):
    async def declining(self, phone: Phone, id: str = "c8") -> str:
        request = await self.asked(phone, "end", id)
        self.assertTrue(request["decline"])
        return request["id"]

    async def declined(self, phone: Phone, id: str = "c8") -> None:
        phone.send(
            type="result", id=await self.declining(phone, id), outcome="executed"
        )
        phone.call(id, "ended", STRANGER, cause="host", ms=None)
        await self.said(f"call {id} was declined")


class Blocked(Declining):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.numbers.block(STRANGER)

    async def test_a_blocked_number_is_declined_and_reaches_no_client(self):
        phone, events = await self.started()
        phone.call("c8", "ringing", STRANGER)
        request = await self.declining(phone)
        self.assertEqual(await self.first.calls(), [])
        self.assertEqual(await self.first.get("/v1/calls/c8"), NOT_FOUND)
        for op in ("answer", "end"):
            self.assertEqual(await self.first.post(f"/v1/calls/c8/{op}"), NOT_FOUND)
        phone.send(type="result", id=request, outcome="executed")
        phone.call("c8", "ended", STRANGER, cause="host", ms=None)
        await self.said("call c8 was declined")
        phone.call("c7", "ringing", NUMBER)
        self.assertEqual(await events.next(), call("ringing"))
        await self.quiet(phone)
        self.assertNotIn(STRANGER[1:], "".join(self.logs + self.recorded.lines))

    async def test_a_listed_number_that_is_blocked_is_declined(self):
        phone, _ = await self.started()
        self.numbers.allow(STRANGER)
        self.numbers.block(STRANGER)
        phone.call("c8", "ringing", STRANGER)
        await self.declined(phone)

    async def test_a_blocked_call_that_already_rings_is_declined(self):
        phone = await self.up()
        phone.call("c8", "ringing", STRANGER)
        self.serve()
        await self.declined(phone)

    async def test_the_decline_goes_on_after_the_owner_connection_was_lost(self):
        phone, _ = await self.started()
        phone.call("c8", "ringing", STRANGER)
        request = await self.declining(phone)
        self.lose_the_owner()
        await self.said("the owner tells of calls", 2)
        phone.send(type="result", id=request, outcome="failed")
        await self.declined(phone)
        await self.quiet(phone)

    async def test_a_number_that_is_unblocked_while_it_rings_is_declined_no_more(self):
        phone, _ = await self.started()
        phone.call("c8", "ringing", STRANGER)
        request = await self.declining(phone)
        self.numbers.unblock(STRANGER)
        phone.send(type="result", id=request, outcome="failed")
        await self.quiet(phone)
        self.assertEqual(await self.first.calls(), [])

    async def test_a_number_that_is_blocked_while_it_rings_is_served_no_more(self):
        phone, events = await self.ringing()
        self.numbers.block(NUMBER)
        self.assertEqual(await self.first.calls(), [])
        self.assertEqual(await self.first.post("/v1/calls/c7/answer"), NOT_FOUND)
        await self.quiet(phone)
        phone.call("c7", "ended", NUMBER, cause="remote", ms=None)
        self.assertEqual(await events.next(), WITHDRAWN)
        phone.call("c8", "ringing", NUMBER)
        await self.declined(phone)

    async def test_a_held_call_goes_on_when_its_number_is_blocked(self):
        phone, events = await self.held()
        self.numbers.block(NUMBER)
        self.assertEqual(
            await self.first.calls(), [call("active", "you", caller="stranger")]
        )
        await self.quiet(phone)
        phone.call("c7", "ended", NUMBER, cause="remote", ms=5)
        self.assertEqual(
            await events.next(), call("ended", "you", "remote", "stranger")
        )

    async def test_without_a_country_only_the_national_form_escapes_a_block(self):
        self.desk._country = None
        phone, _ = await self.started()
        phone.call("c1", "ringing", "0(555) 010-0199")
        await self.said("no client is served")
        await self.quiet(phone)
        self.assertEqual(await self.first.calls(), [])
        phone.call("c8", "ringing", STRANGER)
        await self.declined(phone)


class Others(Declining):
    others = "decline"

    async def test_a_number_that_is_unblocked_is_still_declined_as_any_other(self):
        self.numbers.block(STRANGER)
        phone, _ = await self.started()
        phone.call("c8", "ringing", STRANGER)
        request = await self.declining(phone)
        self.numbers.unblock(STRANGER)
        phone.send(type="result", id=request, outcome="failed")
        await self.declined(phone)

    async def test_calls_of_no_allowed_number_are_declined_and_reach_no_client(self):
        phone, events = await self.started()
        for id, number in (("c1", STRANGER), ("c2", None), ("c3", "unknown")):
            phone.call(id, "ringing", number)
            await self.declined(phone, id)
            self.assertEqual(await self.first.get(f"/v1/calls/{id}"), NOT_FOUND)
        phone.call("c7", "ringing", NUMBER)
        self.assertEqual(await events.next(), call("ringing"))
        await self.quiet(phone)
        self.assertNotIn(STRANGER[1:], "".join(self.logs + self.recorded.lines))

    async def test_the_audit_tells_the_decline_from_the_one_of_a_client(self):
        phone, events = await self.ringing()
        ending = asyncio.create_task(self.first.post("/v1/calls/c7/end"))
        await self.ends(phone, events, "client")
        await ending
        phone.call("c8", "ringing", STRANGER)
        await self.declined(phone)
        self.assertEqual(
            [
                (op["args"], op.get("ref"))
                for op in self.recorded.records("op")
                if op["op"] == "call.end"
            ],
            [({"call": "c7"}, "client:first"), ({"call": "c8"}, "not_allowed")],
        )

    async def test_a_call_that_already_rings_is_declined(self):
        phone = await self.up()
        phone.call("c8", "ringing", STRANGER)
        self.serve()
        await self.declined(phone)

    async def test_a_call_that_a_person_picks_up_meanwhile_goes_on(self):
        phone, _ = await self.started()
        phone.call("c8", "ringing", STRANGER)
        request = await self.declining(phone)
        phone.call("c8", "active", STRANGER)
        phone.send(type="result", id=request, outcome="failed", reason="not ringing")
        await self.quiet(phone)

    async def test_a_decline_without_a_result_is_repeated_while_the_call_rings(self):
        self.enterContext(mock.patch.object(companion, "REPLY_TIMEOUT", 0.05))
        phone, _ = await self.started()
        phone.call("c8", "ringing", STRANGER)
        await self.declining(phone)
        request = await self.declining(phone)
        phone.call("c8", "active", STRANGER)
        phone.send(type="result", id=request, outcome="failed")
        await self.quiet(phone)

    async def test_a_caller_who_gives_up_meanwhile_was_not_declined(self):
        phone, _ = await self.started()
        phone.call("c8", "ringing", STRANGER)
        request = await self.declining(phone)
        phone.call("c8", "ended", STRANGER, cause="remote", ms=None)
        phone.send(type="result", id=request, outcome="failed", reason="unknown call")
        await self.quiet(phone)
        self.assertNotIn("was declined", "".join(self.logs))

    async def test_a_decline_goes_on_after_the_owner_connection_was_lost(self):
        phone, _ = await self.started()
        phone.call("c8", "ringing", STRANGER)
        request = await self.declining(phone)
        self.lose_the_owner()
        await self.said("the owner tells of calls", 2)
        phone.send(type="result", id=request, outcome="failed")
        await self.declined(phone)
        await self.quiet(phone)

    async def test_a_second_call_is_declined_and_the_held_one_goes_on(self):
        phone, _ = await self.held()
        phone.call("c8", "ringing", STRANGER)
        await self.declined(phone)
        self.assertEqual(await self.first.calls(), [call("active", "you")])
        await self.quiet(phone)

    async def test_a_number_that_is_denied_while_it_rings_rings_on(self):
        phone, _ = await self.ringing()
        self.numbers.deny(NUMBER)
        self.assertEqual(await self.first.calls(), [])
        await self.quiet(phone)

    async def test_a_number_that_is_allowed_while_it_rings_is_declined_no_more(self):
        phone, _ = await self.started()
        phone.call("c8", "ringing", STRANGER)
        request = await self.declining(phone)
        self.numbers.allow(STRANGER)
        phone.send(type="result", id=request, outcome="failed")
        await self.quiet(phone)
        self.assertEqual(await self.first.calls(), [])

    async def test_without_a_readable_list_nothing_is_declined(self):
        phone, _ = await self.started()
        broken = mock.patch.object(Numbers, "standing", side_effect=sqlite3.Error)
        with broken, self.assertRaises(sqlite3.Error):
            phone.call("c8", "ringing", STRANGER)
            await asyncio.wait_for(self.following, WAIT)
        await self.quiet(phone)


class Serving(Declining):
    others = "serve"

    async def test_calls_of_others_are_shown_as_strangers(self):
        phone, events = await self.started()
        for id, given, number in (
            ("c1", STRANGER, STRANGER),
            ("c2", None, None),
            ("c3", "unknown", None),
        ):
            phone.call(id, "ringing", given)
            ringing = call("ringing", caller="stranger") | {"id": id, "number": number}
            self.assertEqual(await events.next(), ringing)
            self.assertEqual(await self.first.get(f"/v1/calls/{id}"), (200, ringing))
            phone.call(id, "ended", given, cause="remote", ms=None)
            self.assertEqual(
                await events.next(), ringing | {"state": "ended", "why": "remote"}
            )
        phone.call("c7", "ringing", NUMBER)
        self.assertEqual(await events.next(), call("ringing"))
        await self.quiet(phone)
        self.assertNotIn(STRANGER[1:], "".join(self.logs + self.recorded.lines))

    async def test_a_client_answers_and_ends_the_call_of_a_hidden_number(self):
        phone, events = await self.started()
        phone.call("c7", "ringing", None)
        await events.until("ringing")
        answering = asyncio.create_task(self.first.post("/v1/calls/c7/answer"))
        await self.settle(phone, "answer")
        self.assertEqual((await answering)[0], 200)
        phone.call("c7", "active", None)
        self.assertEqual(
            await events.until("active"),
            call("active", "you", caller="stranger") | {"number": None},
        )
        ending = asyncio.create_task(self.first.post("/v1/calls/c7/end"))
        await self.ends(phone, events, "client")
        self.assertEqual((await ending)[0], 200)

    async def test_a_blocked_number_is_declined_and_reaches_no_client(self):
        self.numbers.block(STRANGER)
        phone, events = await self.started()
        phone.call("c8", "ringing", STRANGER)
        await self.declined(phone)
        self.assertEqual(await self.first.get("/v1/calls/c8"), NOT_FOUND)
        phone.call("c7", "ringing", NUMBER)
        self.assertEqual((await events.next())["id"], "c7")

    async def test_the_caller_is_the_one_that_the_number_is_now(self):
        phone, _ = await self.ringing()
        self.numbers.deny(NUMBER)
        self.assertEqual(await self.first.calls(), [call("ringing", caller="stranger")])
        self.numbers.allow(NUMBER)
        self.assertEqual(await self.first.calls(), [call("ringing")])
        self.numbers.block(NUMBER)
        self.assertEqual(await self.first.calls(), [])
        self.assertEqual(await self.first.post("/v1/calls/c7/answer"), NOT_FOUND)
        await self.quiet(phone)


class NotTheirs(Service):
    longest_s = 0.8
    reopen_s = 0.2

    async def test_a_call_that_was_let_go_has_no_time_limit_any_more(self):
        phone, events = await self.ringing()
        answering = asyncio.create_task(self.first.post("/v1/calls/c7/answer"))
        await self.asked(phone, "answer", "c7")
        phone.close()
        self.assertEqual((await answering)[0], 504)
        phone = await self.up()
        self.listed(phone, "ringing", answered=False)
        for held_by in ("you", None):
            self.assertEqual(await events.next(), call("ringing", held_by))
        await asyncio.sleep(1)
        phone.call("c7", "ended", NUMBER, cause="remote", ms=None)
        self.assertEqual(await events.next(), call("ended", why="remote"))


class Longest(Service):
    longest_s = 0.6

    async def test_a_call_ends_at_its_longest_time(self):
        phone, events, _, ws = await self.conversing()
        await self.quiet(phone)
        await self.ends(phone, events, "time_limit")
        self.assertEqual(await self.told(ws), {"type": "ended", "why": "time_limit"})


del Declining, Service

if __name__ == "__main__":
    unittest.main()
