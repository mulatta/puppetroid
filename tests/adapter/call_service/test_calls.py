import asyncio
import sqlite3
import unittest
from typing import Any
from unittest import mock

from bench import (
    NUMBER,
    STRANGER,
    TOKENS,
    WAIT,
    WITHDRAWN,
    Events,
    Phone,
    Service,
    Timed,
    call,
    error,
)

from puppetroid import companion
from puppetroid.adapter.call_service import api, desk
from puppetroid.adapter.call_service.numbers import Numbers, Standing

NOT_FOUND = (404, error("not_found"))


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
                    self.assertEqual(
                        await response.json(),
                        {"error": "unauthorized", "run": None, "rev": None}
                        | {"call": None},
                    )

    async def test_what_is_no_route_is_refused(self):
        self.assertEqual(await self.first.get("/v1/other"), NOT_FOUND)
        self.assertEqual(
            await self.first.post("/v1/calls"), (405, error("method_not_allowed"))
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

    async def test_a_request_whose_body_does_not_come_is_closed(self):
        for sent in (b"", b'{"number": "+1'):
            with self.subTest(sent=sent):
                reader = await self.knock(
                    b"POST /v1/dials HTTP/1.1\r\nHost: a\r\nContent-Length: 60\r\n"
                    + f"Authorization: Bearer {TOKENS['first']}\r\n\r\n".encode()
                    + sent
                )
                with self.assertRaises(TimeoutError):
                    await asyncio.wait_for(reader.read(), 0.1)
                self.assertEqual(await asyncio.wait_for(reader.read(), WAIT), b"")
        self.assertFalse([line for line in self.logs if "ERROR" in line])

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
            self.assertEqual(await client.show(), (200, call("ringing")))
        phone.call("c7", "ended", NUMBER, cause="remote", ms=None)
        self.assertEqual(await events.next(), call("ended", why="remote"))
        self.assertEqual(await self.first.calls(), [])
        self.assertEqual(
            await self.first.show(),
            (200, call("ended", why="remote")),
        )

    async def test_a_stream_begins_with_the_calls_that_are_on(self):
        phone, _ = await self.ringing()
        late = await self.follow(self.second)
        self.assertEqual(late.listing["calls"], [call("ringing")])
        phone.call("c7", "active", NUMBER)
        self.assertEqual(await late.next(), call("active"))

    async def test_a_stream_that_nobody_reads_ends(self):
        phone, events = await self.started()
        with (
            mock.patch.object(desk, "MAX_NEWS", 3),
            self.desk.watch("first") as (_, unread),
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
            self.assertEqual(await self.first.show(id), NOT_FOUND)
            self.assertEqual(
                await self.first.get(f"/v1/calls/{id}/audio"),
                (426, error("upgrade_required")),
            )
            for asked in (
                self.first.answer(id),
                self.first.decline(id),
                self.first.end(id),
                self.first.give_up("one try", id),
                self.first.refused_talk(id),
                self.first.refused_take(id),
            ):
                self.assertEqual(await asked, NOT_FOUND)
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
        self.assertEqual(await self.first.answer(), NOT_FOUND)
        await self.quiet(phone)

    async def test_a_number_that_was_denied_goes_out_no_more(self):
        phone, events = await self.ringing()
        self.numbers.deny(NUMBER)
        late = await self.follow(self.second)
        self.assertEqual(late.listing["calls"], [])
        self.assertEqual(await events.next(), WITHDRAWN)
        phone.call("c7", "active", NUMBER)
        phone.call("c7", "ended", NUMBER, cause="remote", ms=5)
        self.numbers.allow(STRANGER)
        phone.call("c8", "ringing", STRANGER)
        for told in (events, late):
            self.assertEqual((await told.next())["id"], "c8")
        self.assertEqual(await self.first.show(), NOT_FOUND)

    async def test_a_decline_of_a_number_denied_meanwhile_does_not_show_it(self):
        phone, events = await self.ringing()
        declining = asyncio.create_task(self.first.decline())
        request = await self.asked(phone, "end", "c7")
        self.numbers.deny(NUMBER)
        phone.send(type="result", id=request["id"], outcome="executed")
        self.assertEqual(await declining, (200, WITHDRAWN))
        self.assertEqual(await events.next(), WITHDRAWN)
        phone.call("c7", "ended", NUMBER, cause="host", ms=None)
        await self.said("call c7 ended: client")
        self.assertEqual(await self.first.show(), NOT_FOUND)

    async def test_a_held_call_goes_on_when_its_number_is_denied(self):
        phone, events = await self.held()
        self.numbers.deny(NUMBER)
        self.assertEqual(
            await self.first.calls(), [call("active", "you", caller="stranger")]
        )
        self.assertEqual(
            await self.second.calls(),
            [call("active", "another", caller="stranger") | {"number": None}],
        )
        phone.call("c7", "ended", NUMBER, cause="remote", ms=5)
        self.assertEqual(
            await events.until("ended"), call("ended", "you", "remote", "stranger")
        )


class Answers(Service):
    async def test_the_client_that_answers_holds_the_call_and_no_other_has_it(self):
        phone, _ = await self.held()
        self.assertEqual(await self.first.calls(), [call("active", "you")])
        self.assertEqual(await self.second.calls(), [call("active", "another")])
        hold = await self.first.hold()
        for asked, name in (
            (self.second.answer(), "not_ringing"),
            (self.second.decline(), "not_ringing"),
            (self.second.end(hold=hold), "not_held"),
            (self.second.refused_talk(hold=hold), "not_held"),
            (self.second.refused_take(), "held_by_another"),
        ):
            self.assertEqual(await asked, (409, error(name)))
        await self.quiet(phone)

    async def test_of_two_answers_at_once_one_wins(self):
        phone, _ = await self.ringing()
        answers = [
            asyncio.create_task(client.answer())
            for client in (self.first, self.first, self.second)
        ]
        await self.settle(phone, "answer")
        self.assertEqual(sorted([(await a)[0] for a in answers]), [200, 409, 409])
        await self.quiet(phone)

    async def test_a_repeated_answer_reaches_the_phone_once(self):
        phone, _ = await self.ringing()
        key = "one try"
        answers = [asyncio.create_task(self.first.answer(key=key)) for _ in range(2)]
        await self.settle(phone, "answer")
        phone.call("c7", "active", NUMBER)
        for answer in (*answers, self.first.answer(key=key)):
            self.assertEqual((await answer)[0], 200)
        await self.quiet(phone)

    async def repeated(self, outcome: str) -> list[tuple[int, Any]]:
        phone, events = await self.ringing()
        first = asyncio.create_task(self.first.answer(key="one try"))
        request = await self.asked(phone, "answer", "c7")
        phone.call("c7", "active", NUMBER)
        self.assertEqual(await events.until("active"), call("active", "you"))
        again = asyncio.create_task(self.first.answer(key="one try"))
        await self.quiet(phone)
        self.assertFalse(again.done())
        phone.send(type="result", id=request["id"], outcome=outcome)
        return [await first, await again]

    async def test_a_repeated_answer_during_the_call_waits_for_the_first(self):
        first, again = await self.repeated("executed")
        self.assertEqual(first, (200, call("active", "you")))
        self.assertEqual(again, first)

    async def test_a_repeated_answer_is_refused_with_the_first(self):
        first, again = await self.repeated("failed")
        self.assertEqual(first, (502, error("rejected", call=call("active"))))
        self.assertEqual(again, first)

    async def test_an_answer_that_the_phone_refused_leaves_the_call_to_others(self):
        phone, _ = await self.ringing()
        answering = asyncio.create_task(self.first.answer())
        await self.settle(phone, "answer", "failed")
        self.assertEqual(await answering, (502, error("rejected")))
        self.assertEqual(await self.first.calls(), [call("ringing")])
        answering = asyncio.create_task(self.second.answer())
        await self.settle(phone, "answer")
        self.assertEqual((await answering)[0], 200)

    async def test_the_others_learn_that_the_phone_refused_an_answer(self):
        phone, events = await self.ringing()
        others = await self.follow(self.second)
        answering = asyncio.create_task(self.second.answer())
        request = await self.asked(phone, "answer", "c7")
        self.assertEqual(
            await self.first.answer(),
            (409, error("held_by_another")),
        )
        phone.send(type="result", id=request["id"], outcome="failed")
        self.assertEqual((await answering)[0], 502)
        phone.call("c7", "ended", NUMBER, cause="remote", ms=None)
        for told, held_by in ((events, "another"), (others, "you")):
            self.assertEqual(await told.next(), call("ringing", held_by))
            self.assertEqual(await told.next(), call("ringing"))
            self.assertEqual(await told.next(), call("ended", why="remote"))

    async def test_a_stream_that_showed_you_learns_that_the_phone_refused(self):
        phone, _ = await self.ringing()
        answering = asyncio.create_task(self.first.answer())
        request = await self.asked(phone, "answer", "c7")
        late = await self.follow(self.first)
        self.assertEqual(late.listing["calls"], [call("ringing", "you")])
        phone.send(type="result", id=request["id"], outcome="failed")
        self.assertEqual((await answering)[0], 502)
        self.assertEqual(await late.next(), call("ringing"))

    async def test_a_refused_answer_to_a_number_blocked_meanwhile_withdraws_it(self):
        phone, events = await self.ringing()
        answering = asyncio.create_task(self.second.answer())
        request = await self.asked(phone, "answer", "c7")
        self.numbers.block(NUMBER)
        phone.send(type="result", id=request["id"], outcome="failed")
        self.assertEqual(await answering, (502, error("rejected", call=WITHDRAWN)))
        self.assertEqual(await events.next(), call("ringing", "another"))
        self.assertEqual(await events.next(), WITHDRAWN)

    async def test_an_answer_that_the_phone_refused_leaves_an_active_call_to_nobody(
        self,
    ):
        phone, events = await self.ringing()
        answering = asyncio.create_task(self.first.answer())
        request = await self.asked(phone, "answer", "c7")
        phone.call("c7", "active", NUMBER)
        self.assertEqual(await events.until("active"), call("active", "you"))
        phone.send(type="result", id=request["id"], outcome="failed")
        self.assertEqual(await answering, (502, error("rejected", call=call("active"))))
        self.assertEqual(await events.next(), call("active"))
        await self.hangs_up(phone)
        self.assertEqual(await events.next(), call("ended", why="other"))

    async def test_an_active_call_that_nobody_holds_is_the_services_to_end(self):
        phone, events = await self.ringing()
        phone.call("c7", "active", NUMBER)
        self.assertEqual(await events.next(), call("active"))
        self.assertEqual(
            await self.first.answer(),
            (409, error("ending")),
        )
        self.assertEqual(await self.first.decline(), (409, error("not_ringing")))
        self.assertEqual(await self.first.end(), (409, error("not_held")))
        await self.hangs_up(phone)
        self.assertEqual(await events.next(), call("ended", why="other"))
        await self.quiet(phone)

    async def test_a_second_call_rings_and_is_busy(self):
        phone, events = await self.held()
        phone.call("c8", "ringing", NUMBER)
        self.assertEqual((await events.next())["id"], "c8")
        for client in (self.first, self.second):
            self.assertEqual(await client.answer("c8"), (409, error("busy")))
        await self.quiet(phone)
        self.assertEqual((await self.first.show())[1]["state"], "active")


class Ends(Service):
    reopen_s = 0.4

    async def test_a_client_declines_a_ringing_call(self):
        phone, events = await self.ringing()
        declining = asyncio.create_task(self.second.decline())
        await self.ends(phone, events, "client")
        self.assertEqual((await declining)[0], 200)
        for again in (self.second.decline(), self.second.end(hold="never held")):
            self.assertEqual(await again, (200, call("ended", why="client")))
        self.assertEqual(await self.first.answer(), (409, error("ended")))
        await self.quiet(phone)

    async def test_a_decline_that_comes_too_late_says_that_the_call_does_not_ring(self):
        phone, events = await self.ringing()
        declining = asyncio.create_task(self.first.decline())
        request = await self.asked(phone, "end", "c7")
        phone.call("c7", "active", NUMBER)
        phone.send(
            type="result", id=request["id"], outcome="failed", reason="not ringing"
        )
        self.assertEqual(
            await declining, (409, error("not_ringing", call=call("active")))
        )
        self.assertEqual(await events.next(), call("active"))
        phone.call("c7", "ended", NUMBER, cause="remote", ms=9)
        self.assertEqual(await events.next(), call("ended", why="remote"))

    async def lost_answer(self) -> tuple[Phone, Events]:
        phone, events = await self.ringing()
        answering = asyncio.create_task(self.first.answer())
        await self.asked(phone, "answer", "c7")
        phone.call("c7", "active", NUMBER)
        await events.until("active")
        phone.close()
        self.assertEqual(
            await answering, (504, error("unknown", call=call("active", "you")))
        )
        self.assertEqual(await events.next(), call("active", "you"))
        phone = await self.up()
        self.listed(phone, "active", answered=False)
        return phone, events

    async def test_an_answer_that_never_reached_the_phone_declines_no_call(self):
        phone, events = await self.ringing()
        answering = asyncio.create_task(self.first.answer())
        await self.asked(phone, "answer", "c7")
        phone.close()
        self.assertEqual((await answering)[0], 504)
        for _ in range(2):
            self.assertEqual(await events.next(), call("ringing", "you"))
        phone = await self.up()
        self.listed(phone, "ringing", answered=False)
        self.assertEqual(await events.next(), call("ringing"))
        await self.quiet(phone)
        answering = asyncio.create_task(self.second.answer())
        await self.settle(phone, "answer")
        self.assertEqual((await answering)[0], 200)

    async def test_a_hold_that_the_phone_took_after_one_that_it_did_not_is_ended(self):
        phone, _ = await self.ringing()
        answering = asyncio.create_task(self.first.answer())
        await self.asked(phone, "answer", "c7")
        phone.close()
        self.assertEqual((await answering)[0], 504)
        phone = await self.up()
        self.listed(phone, "ringing", answered=False)
        async with asyncio.timeout(WAIT):
            while (await self.first.calls())[0]["held_by"] is not None:
                await asyncio.sleep(0.005)
        await self.answered(phone, self.second)
        for _ in range(2):
            await self.settle(phone, "end", "failed")
        await self.ends(phone, await self.follow(self.first), "unattended")

    async def test_a_lost_answer_keeps_an_active_call_until_the_service_ended_it(self):
        phone, events = await self.lost_answer()
        for _ in range(3):
            await self.settle(phone, "end", "failed")
            self.assertEqual(await self.first.calls(), [call("active", "you")])
        await self.ends(phone, events, "unattended")

    async def test_an_active_call_that_the_owner_gave_nobody_is_let_go(self):
        phone, events = await self.ringing()
        answering = asyncio.create_task(self.first.answer())
        await self.asked(phone, "answer", "c7")
        phone.close()
        self.assertEqual((await answering)[0], 504)
        phone = await self.up()
        self.listed(phone, "ringing", answered=False)
        phone.call("c7", "active", NUMBER)
        self.assertEqual(await events.until("active"), call("active", "you"))
        self.assertEqual(
            await self.first.refused_talk(),
            (409, error("not_held", call=call("active"))),
        )
        self.assertEqual(await events.next(), call("active"))
        await self.hangs_up(phone)
        self.assertEqual(await events.next(), call("ended", why="other"))

    async def test_an_end_after_an_answer_that_the_phone_did_not_take_says_so(self):
        phone, events = await self.ringing()
        answering = asyncio.create_task(self.first.answer())
        await self.asked(phone, "answer", "c7")
        phone.close()
        self.assertEqual((await answering)[0], 504)
        self.listed(await self.up(), "ringing", answered=False)
        async with asyncio.timeout(WAIT):
            while (ended := await self.first.end())[0] == 503:
                await asyncio.sleep(0.005)
        self.assertEqual(ended, (409, error("not_held", call=call("ringing"))))
        for held_by in ("you", "you", None):
            self.assertEqual(await events.next(), call("ringing", held_by))

    async def test_the_holder_ends_the_call(self):
        phone, events = await self.held()
        ending = asyncio.create_task(self.first.end())
        await self.ends(phone, events, "client")
        self.assertEqual((await ending)[0], 200)

    async def test_an_end_that_the_phone_refused_is_no_cause(self):
        phone, events = await self.held()
        ending = asyncio.create_task(self.first.end())
        await self.settle(phone, "end", "failed")
        self.assertEqual(await ending, (502, error("rejected")))
        phone.call("c7", "ended", NUMBER, cause="remote", ms=9)
        self.assertEqual(await events.next(), call("ended", "you", "remote"))

    async def ending_early(self, outcome: str) -> tuple[Phone, asyncio.Task[Any]]:
        phone, _ = await self.ringing()
        answering = asyncio.create_task(self.first.answer())
        request = await self.asked(phone, "answer", "c7")
        ending = asyncio.create_task(self.first.end())
        phone.call("c7", "active", NUMBER)
        await self.quiet(phone)
        phone.send(type="result", id=request["id"], outcome=outcome)
        await answering
        return phone, ending

    async def test_an_end_waits_for_the_answer(self):
        phone, ending = await self.ending_early("executed")
        await self.settle(phone, "end")
        self.assertEqual((await ending)[0], 200)

    async def test_an_end_of_a_refused_answer_finds_no_hold(self):
        _, ending = await self.ending_early("failed")
        self.assertEqual(await ending, (409, error("not_held", call=call("active"))))

    async def test_an_end_of_a_refused_answer_leaves_the_call_to_others(self):
        phone, _ = await self.ringing()
        answering = asyncio.create_task(self.first.answer())
        request = await self.asked(phone, "answer", "c7")
        ending = asyncio.create_task(self.first.end())
        await self.quiet(phone)
        phone.send(type="result", id=request["id"], outcome="failed")
        self.assertEqual((await answering)[0], 502)
        await self.quiet(phone)
        self.assertEqual(await ending, (409, error("not_held")))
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


class Causes(Service):
    reopen_s = 0.4

    async def over(self, phone: Phone, events: Events, why: str) -> None:
        phone.call("c7", "ended", NUMBER, cause="host", ms=9)
        self.assertEqual((await events.until("ended"))["why"], why)

    async def test_a_decline_that_the_phone_refused_ended_no_call(self):
        phone, events = await self.ringing()
        declining = asyncio.create_task(self.first.decline())
        await self.settle(phone, "end", "failed")
        self.assertEqual((await declining)[0], 502)
        phone.call("c7", "active", NUMBER)
        await self.settle(phone, "end")
        await self.over(phone, events, "other")

    async def test_a_decline_keeps_the_call_from_an_answer_and_ends_it(self):
        phone, events = await self.ringing()
        declining = asyncio.create_task(self.first.decline())
        request = await self.asked(phone, "end", "c7")
        self.assertEqual(await self.second.answer(), (409, error("ending")))
        phone.send(type="result", id=request["id"], outcome="executed")
        self.assertEqual((await declining)[0], 200)
        await self.over(phone, events, "client")

    async def test_an_end_of_a_client_after_one_that_the_phone_refused(self):
        phone, events = await self.held()
        await self.settle(phone, "end", "failed")
        with mock.patch.object(desk, "RETRY_S", 1):
            await self.settle(phone, "end", "failed")
            ending = asyncio.create_task(self.first.end())
            await self.settle(phone, "end")
            self.assertEqual((await ending)[0], 200)
            await self.over(phone, events, "client")

    async def test_the_end_that_came_first_is_the_cause(self):
        phone, events = await self.held()
        ending = asyncio.create_task(self.first.end())
        request = await self.asked(phone, "end", "c7")
        await asyncio.sleep(self.reopen_s + 0.1)
        phone.send(type="result", id=request["id"], outcome="executed")
        self.assertEqual((await ending)[0], 200)
        await self.over(phone, events, "client")


class Owner(Service):
    async def lost_with_both_links(self) -> tuple[Phone, Events]:
        phone, events = await self.ringing()
        answering = asyncio.create_task(self.first.answer())
        await self.asked(phone, "answer", "c7")
        phone.close()
        self.lose_the_owner()
        self.assertEqual(
            await answering, (504, error("unknown", call=call("ringing", "you")))
        )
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

    async def test_a_ringing_call_comes_back_with_the_connection(self):
        _, events = await self.ringing()
        self.lose_the_owner()
        self.assertEqual(await events.next(), call("ended", why="owner"))
        self.assertEqual(await events.next(), call("ringing"))

    async def test_a_ring_that_comes_after_the_end_rings_for_nobody(self):
        self.enterContext(mock.patch.object(desk, "KEPT", 1))
        phone, events = await self.ringing()
        phone.call("c7", "ended", NUMBER, cause="remote", ms=None)
        await events.until("ended")
        for next_one, known in (("c8", "remembers"), ("c9", "forgot")):
            with self.subTest(f"a call that the service {known}"):
                phone.call("c7", "ringing", NUMBER)
                phone.call(next_one, "ringing", NUMBER)
                self.assertEqual((await events.next())["id"], next_one)
                self.assertEqual(
                    [c["id"] for c in await self.first.calls()], [next_one]
                )
                self.assertNotEqual((await self.first.answer())[0], 200)
                for id in ("c7", next_one):
                    phone.call(id, "ended", NUMBER, cause="remote", ms=None)
                await events.until("ended", next_one)
        self.assertEqual(await self.first.show(), NOT_FOUND)
        await self.quiet(phone)

    async def test_a_ring_after_the_end_of_a_call_that_no_client_saw_rings_for_nobody(
        self,
    ):
        phone, events = await self.started()
        phone.call("c7", "ringing", STRANGER)
        phone.call("c7", "ended", STRANGER, cause="remote", ms=None)
        phone.call("c8", "ringing", NUMBER)
        await events.until("ringing", "c8")
        self.numbers.allow(STRANGER)
        phone.call("c7", "ringing", STRANGER)
        phone.call("c9", "ringing", NUMBER)
        self.assertEqual((await events.next())["id"], "c9")

    async def test_a_call_that_is_connected_after_its_end_is_ended(self):
        phone, events = await self.ringing()
        phone.call("c7", "ended", NUMBER, cause="remote", ms=None)
        await events.until("ended")
        phone.call("c7", "active", NUMBER)
        await self.hangs_up(phone)
        self.assertEqual(await self.first.calls(), [])

    async def test_a_lost_answer_brings_back_a_call_that_still_rings(self):
        phone, events = await self.lost_with_both_links()
        phone = await self.up()
        self.listed(phone, "ringing", answered=False)
        self.assertEqual(await events.next(), call("ringing"))
        self.assertEqual(await self.first.calls(), [call("ringing")])
        answering = asyncio.create_task(self.second.answer())
        await self.settle(phone, "answer")
        self.assertEqual((await answering)[0], 200)

    async def test_a_call_that_became_active_without_the_owner_is_ended(self):
        await self.lost_with_both_links()
        phone = await self.up()
        self.listed(phone, "active", answered=False)
        await self.hangs_up(phone)
        await self.quiet(phone)
        self.assertEqual(await self.first.calls(), [])

    async def test_a_call_that_ends_with_its_refused_answer_stays_ended(self):
        phone, events = await self.ringing()
        answering = asyncio.create_task(self.first.answer())
        request = await self.asked(phone, "answer", "c7")
        self.lose_the_owner()
        self.assertEqual(
            await answering, (504, error("unknown", call=call("ringing", "you")))
        )
        await events.until("ended")
        self.assertEqual(await events.next(), call("ringing"))
        phone.send(type="result", id=request["id"], outcome="failed")
        phone.call("c7", "ended", NUMBER, cause="remote", ms=None)
        phone.call("c8", "ringing", NUMBER)
        async with asyncio.timeout(WAIT):
            while (await events.next())["id"] != "c8":
                pass
        await asyncio.sleep(0.1)
        self.assertEqual([c["id"] for c in await self.first.calls()], ["c8"])

    async def test_an_active_call_stays_ended_with_the_connection(self):
        phone, events = await self.ringing()
        phone.call("c7", "active", NUMBER)
        await events.until("active")
        self.lose_the_owner()
        self.assertEqual(await events.next(), call("ended", why="owner"))
        await self.said("the owner tells of calls", 2)
        phone.call("c7", "ended", NUMBER, cause="remote", ms=9)
        phone.call("c8", "ringing", NUMBER)
        self.assertEqual((await events.next())["id"], "c8")
        self.assertEqual(await self.first.show(), (200, call("ended", why="owner")))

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
        self.assertEqual(await self.first.show("c2"), NOT_FOUND)
        self.assertEqual((await self.first.show())[0], 200)

    async def test_an_answer_while_the_phone_is_away_says_so(self):
        phone, _ = await self.ringing()
        phone.close()
        self.enterContext(mock.patch.object(companion, "RETRY", 9))
        async with asyncio.timeout(WAIT):
            while "companion link closed" not in self.stderr.getvalue():
                await asyncio.sleep(0.005)
        self.assertEqual(
            await self.first.answer(),
            (503, error("not_connected")),
        )
        self.assertEqual(await self.first.calls(), [call("ringing")])


class Unheld(Service):
    async def test_a_call_that_was_held_before_a_restart_is_ended(self):
        phone, _ = await self.held()
        await self.starts_again()
        await self.settle(phone, "end")
        self.assertEqual(await self.first.calls(), [])
        phone.call("c7", "ended", NUMBER, cause="host", ms=9)
        await self.quiet(phone)

    async def test_an_answered_call_that_rings_after_a_restart_is_ended_once_active(
        self,
    ):
        phone, _ = await self.ringing()
        answering = asyncio.create_task(self.first.answer())
        await self.settle(phone, "answer")
        self.assertEqual((await answering)[0], 200)
        await self.starts_again()
        await self.said("call c7 rings")
        self.assertEqual(await self.first.answer(), (409, error("busy")))
        await self.quiet(phone)
        phone.call("c7", "active", NUMBER)
        await self.settle(phone, "end")
        phone.call("c7", "ended", NUMBER, cause="host", ms=9)
        await self.said("call c7 ended: other")

    async def test_an_active_call_that_no_client_was_served_is_ended(self):
        phone, _ = await self.started()
        phone.call("c8", "ringing", STRANGER)
        await self.said("no client is served")
        await self.quiet(phone)
        phone.call("c8", "active", STRANGER)
        await self.hangs_up(phone, "c8")
        await self.quiet(phone)
        self.assertEqual(await self.first.show("c8"), NOT_FOUND)

    async def test_a_dialed_call_that_no_dial_waits_for_is_ended(self):
        phone, _ = await self.started()
        for id, state, request in (
            ("c1", "dialing", None),
            ("c2", "dialing", "0" * 32),
            ("c3", "active", None),
        ):
            phone.call(id, state, NUMBER, dialed=True, request=request)
            self.assertEqual(await self.first.calls(), [])
            await self.hangs_up(phone, id)
        await self.quiet(phone)
        self.assertEqual(await self.first.calls(), [])

    async def test_a_call_that_the_phone_does_not_end_is_asked_to_end_again(self):
        phone, _ = await self.started()
        phone.call("c1", "active", NUMBER, dialed=True)
        for _ in range(3):
            request = await self.asked(phone, "end", "c1")
            phone.send(type="result", id=request["id"], outcome="failed")
        await self.hangs_up(phone, "c1")
        await self.quiet(phone)

    async def test_a_call_that_rings_is_left_to_ring(self):
        phone, _ = await self.ringing()
        await asyncio.sleep(0.1)
        await self.quiet(phone)


class Declining(Service):
    async def declining(self, phone: Phone, id: str = "c8") -> str:
        request = await self.asked(phone, "end", id)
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
        self.assertEqual(await self.first.show("c8"), NOT_FOUND)
        for asked in (self.first.answer("c8"), self.first.decline("c8")):
            self.assertEqual(await asked, NOT_FOUND)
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
        self.assertEqual(await self.first.answer(), NOT_FOUND)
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
            await events.until("ended"), call("ended", "you", "remote", "stranger")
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
            self.assertEqual(await self.first.show(id), NOT_FOUND)
        phone.call("c7", "ringing", NUMBER)
        self.assertEqual(await events.next(), call("ringing"))
        await self.quiet(phone)
        self.assertNotIn(STRANGER[1:], "".join(self.logs + self.recorded.lines))

    async def test_the_audit_tells_the_decline_from_the_one_of_a_client(self):
        phone, events = await self.ringing()
        declining = asyncio.create_task(self.first.decline())
        await self.ends(phone, events, "client")
        await declining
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

    async def test_a_call_that_becomes_active_meanwhile_is_ended_all_the_same(self):
        phone, _ = await self.started()
        phone.call("c8", "ringing", STRANGER)
        request = await self.declining(phone)
        phone.call("c8", "active", STRANGER)
        await self.said("nobody holds call c8")
        phone.send(type="result", id=request, outcome="failed")
        await self.hangs_up(phone, "c8")
        await self.quiet(phone)

    async def test_a_decline_without_a_result_is_repeated_while_the_call_rings(self):
        self.enterContext(mock.patch.object(companion, "REPLY_TIMEOUT", 0.05))
        phone, _ = await self.started()
        phone.call("c8", "ringing", STRANGER)
        await self.declining(phone)
        request = await self.declining(phone)
        phone.send(type="result", id=request, outcome="executed")
        phone.call("c8", "ended", STRANGER, cause="host", ms=None)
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
            self.assertEqual(await self.first.show(id), (200, ringing))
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
        answering = asyncio.create_task(self.first.answer())
        await self.settle(phone, "answer")
        self.assertEqual((await answering)[0], 200)
        phone.call("c7", "active", None)
        self.assertEqual(
            await events.until("active"),
            call("active", "you", caller="stranger") | {"number": None},
        )
        ending = asyncio.create_task(self.first.end())
        await self.ends(phone, events, "client")
        self.assertEqual((await ending)[0], 200)

    async def test_a_blocked_number_is_declined_and_reaches_no_client(self):
        self.numbers.block(STRANGER)
        phone, events = await self.started()
        phone.call("c8", "ringing", STRANGER)
        await self.declined(phone)
        self.assertEqual(await self.first.show("c8"), NOT_FOUND)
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
        self.assertEqual(await self.first.answer(), NOT_FOUND)
        await self.quiet(phone)


class NotTheirs(Service):
    longest_s = 0.8
    reopen_s = 0.2

    async def test_a_call_that_was_let_go_has_no_time_limit_any_more(self):
        phone, events = await self.ringing()
        answering = asyncio.create_task(self.first.answer())
        await self.asked(phone, "answer", "c7")
        phone.close()
        self.assertEqual((await answering)[0], 504)
        phone = await self.up()
        self.listed(phone, "ringing", answered=False)
        for held_by in ("you", "you", None):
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


class Late(Timed):
    longest_s = 3

    async def waits(self) -> tuple[Phone, Events, asyncio.Task[Any], str]:
        phone, events = await self.ringing()
        answering = asyncio.create_task(self.first.answer())
        request = await self.asked(phone, "answer", "c7")
        return phone, events, answering, request["id"]

    async def test_the_time_to_open_the_websocket_runs_from_the_word_of_the_phone(self):
        self.enterContext(mock.patch.object(desk, "REOPEN_S", 3))
        with mock.patch.object(self.desk, "_longest_s", 60):
            phone, events, answering, request = await self.waits()
            phone.call("c7", "active", NUMBER)
            await asyncio.sleep(4)
            await self.quiet(phone)
            phone.send(type="result", id=request, outcome="executed")
            self.assertEqual((await answering)[0], 200)
            began = self.now()
            await asyncio.sleep(2)
            await self.quiet(phone)
            await self.ends(phone, events, "unattended")
            self.assertAlmostEqual(self.now() - began, 3, delta=0.5)

    async def test_an_active_call_without_a_websocket_does_not_outwait_the_phone(self):
        link = await self.sounding()
        with mock.patch.object(self.desk, "_longest_s", 60):
            phone, events, answering, _ = await self.waits()
            phone.call("c7", "active", NUMBER)
            began = self.now()
            await asyncio.sleep(5)
            await link.exchange(bytes(320))
            await asyncio.sleep(4)
            await self.quiet(phone)
            await self.ends(phone, events, "unattended")
            self.assertAlmostEqual(self.now() - began, 10, delta=0.5)
            answering.cancel()

    async def test_a_short_longest_call_ends_once_the_phone_said_that_it_answered(self):
        phone, events, answering, request = await self.waits()
        phone.call("c7", "active", NUMBER)
        await asyncio.sleep(self.longest_s + 1)
        await self.quiet(phone)
        self.assertEqual((await self.second.refused_take())[1]["error"], "ending")
        phone.send(type="result", id=request, outcome="executed")
        self.assertEqual((await answering)[0], 200)
        await self.ends(phone, events, "time_limit")

    async def test_a_short_longest_call_leaves_a_refused_answer_to_others(self):
        phone, _, answering, request = await self.waits()
        with mock.patch.object(self.desk, "_longest_s", 60):
            await asyncio.sleep(self.longest_s + 1)
            phone.send(type="result", id=request, outcome="failed")
            self.assertEqual((await answering)[0], 502)
            await self.answered(phone, self.second)
        await self.quiet(phone)

    async def test_the_time_of_a_call_that_became_active_first_runs_from_there(self):
        phone, events, answering, request = await self.waits()
        phone.call("c7", "active", NUMBER)
        await events.until("active")
        began = self.now()
        await asyncio.sleep(1)
        phone.send(type="result", id=request, outcome="executed")
        self.assertEqual((await answering)[0], 200)
        await self.ends(phone, events, "time_limit")
        self.assertAlmostEqual(self.now() - began, self.longest_s, delta=0.5)


del Declining, Service, Timed

if __name__ == "__main__":
    unittest.main()
