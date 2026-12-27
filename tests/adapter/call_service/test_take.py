import asyncio
import contextlib
import unittest
from typing import Any
from unittest import mock

from aiohttp import ClientWebSocketResponse, WSServerHandshakeError
from bench import NUMBER, WAIT, Client, Events, FakeLink, Phone, Timed, call, error

from puppetroid import companion
from puppetroid.adapter import calls
from puppetroid.adapter.call_service import desk, talk
from puppetroid.adapter.call_service.call import Open


class Taking(Timed):
    takers = frozenset({"second", "third"})

    async def takes(self, client: Client, link: FakeLink) -> ClientWebSocketResponse:
        ws = await client.take()
        self.addAsyncCleanup(ws.close)
        await self.starts(link, ws)
        return ws

    async def why(self, client: Client) -> tuple[int, object]:
        status, refused = await client.refused_take()
        return status, refused["error"]

    async def holder(self) -> list[str]:
        return [
            name
            for name in ("first", "second", "third")
            for call in await getattr(self, name).calls()
            if call["held_by"] == "you"
        ]

    def reading(self, ws: ClientWebSocketResponse) -> None:
        async def read() -> None:
            async for _ in ws:
                pass

        self.addCleanup(asyncio.create_task(read()).cancel)

    async def carried(self, link: FakeLink, seconds: float) -> None:
        until = self.now() + seconds
        while self.now() < until:
            await link.exchange(b"\0\0")
            await asyncio.sleep(1)

    async def ending(self, client: Client) -> asyncio.Task[tuple[int, Any]]:
        hold = await client.hold()
        return asyncio.create_task(client.end(hold=hold))


class Audit(Taking):
    def refs(self) -> list[tuple[str, str | None]]:
        return [
            (op["op"], op.get("ref"))
            for op in self.recorded.records("op")
            if op["op"] in ("call.answer", "call.audio", "call.end")
        ]

    async def test_the_audit_names_the_client_of_each_request(self):
        phone, events, link, _ = await self.conversing()
        ws = await self.takes(self.second, link)
        await ws.send_json({"type": "end"})
        await self.ends(phone, events, "client")
        self.assertEqual(
            self.refs(),
            [
                ("call.answer", "client:first"),
                ("call.audio", "client:first"),
                ("call.audio", "client:second"),
                ("call.end", "client:second"),
            ],
        )

    async def test_the_audit_names_no_client_when_the_service_ends_the_call(self):
        phone, events, _, ws = await self.conversing()
        await ws.close()
        await asyncio.sleep(desk.REOPEN_S)
        await self.ends(phone, events, "unattended")
        self.assertEqual(self.refs()[-1], ("call.end", None))


class Take(Taking):
    async def test_a_client_with_the_right_goes_on_with_the_call(self):
        phone, events, link, old = await self.conversing()
        new = await self.second.take()
        self.addAsyncCleanup(new.close)
        self.assertEqual(await self.closing(old), (4005, "taken"))
        await self.starts(link, new)
        self.assertEqual(await self.holder(), ["second"])
        self.assertEqual((await events.next())["held_by"], "another")
        await new.send_bytes(b"\x33\x33")
        async with asyncio.timeout(WAIT):
            while await link.exchange(b"\0\0") != b"\x33\x33":
                await asyncio.sleep(0.001)
        self.reading(new)
        await self.carried(link, 2 * self.reopen_s)
        await self.quiet(phone)

    async def test_two_clients_take_the_call_from_each_other(self):
        phone, _, link, ws = await self.conversing()
        for _ in range(3):
            for client in (self.second, self.third):
                old, ws = ws, await self.takes(client, link)
                self.assertEqual(await self.closing(old), (4005, "taken"))
        self.assertEqual(await self.holder(), ["third"])
        await self.quiet(phone)

    async def test_every_stream_hears_of_every_take(self):
        _, events, link, _ = await self.conversing()
        rev = (await self.first.show())[1]["rev"]
        for i in range(1, 4):
            await self.takes(self.second, link)
            told = await events.next()
            self.assertEqual(told, call("active", "another"))
            self.assertEqual(told["rev"], rev + i)

    async def test_the_right_of_another_client_changes_nothing(self):
        phone, _, link, _ = await self.conversing()
        taken = await self.takes(self.second, link)
        self.assertEqual(await self.why(self.first), (409, "held_by_another"))
        hold = await self.second.hold()
        self.assertEqual(
            await self.third.refused_talk(hold=hold), (409, error("not_held"))
        )
        self.assertEqual(await self.holder(), ["second"])
        self.assertFalse(taken.closed)
        await self.quiet(phone)

    async def test_another_program_of_the_holder_takes_the_call_without_the_right(self):
        phone, _, link, old = await self.conversing()
        hold = await self.first.hold()
        again = await self.takes(self.first, link)
        self.assertEqual(await self.closing(old), (4005, "taken"))
        self.assertNotEqual(await self.first.hold(), hold)
        for asked in (self.first.refused_talk(hold=hold), self.first.end(hold=hold)):
            self.assertEqual(await asked, (409, error("not_held")))
        self.assertFalse(again.closed)
        await self.quiet(phone)

    async def test_the_same_take_sent_again_opens_the_websocket_of_its_hold(self):
        phone, _, link, old = await self.conversing()
        ws = await self.second.take(key="one take")
        self.assertEqual(await self.closing(old), (4005, "taken"))
        await self.starts(link, ws)
        hold = await self.second.hold()
        again = await self.second.take(key="one take")
        self.addAsyncCleanup(again.close)
        self.assertEqual(await self.closing(ws), (4001, "replaced"))
        self.assertEqual((await self.welcomed(again))["hold"], hold)
        self.assertEqual(await self.holder(), ["second"])
        await self.quiet(phone)

    async def test_a_call_whose_holder_has_no_websocket_is_taken(self):
        link = await self.sounding()
        phone, _ = await self.held()
        await asyncio.sleep(self.reopen_s - 1)
        self.reading(await self.takes(self.second, link))
        await self.carried(link, 2 * self.reopen_s)
        await self.quiet(phone)

    async def test_of_two_takes_at_once_the_last_one_has_the_call(self):
        phone, _, link, old = await self.conversing()
        takes = [
            asyncio.create_task(client.take()) for client in (self.second, self.third)
        ]
        await asyncio.wait(takes)
        self.assertEqual(await self.closing(old), (4005, "taken"))
        (holder,) = await self.holder()
        won = takes[("second", "third").index(holder)].result()
        self.addAsyncCleanup(won.close)
        await self.starts(link, won)
        for take in takes:
            if isinstance(lost := take.exception(), WSServerHandshakeError):
                self.assertEqual(lost.status, 409)
            elif (ws := take.result()) is not won:
                self.assertEqual(await self.closing(ws), (4005, "taken"))
        await self.quiet(phone)

    async def test_a_client_that_lost_the_call_while_it_opened_hears_nothing(self):
        _, _, link, _ = await self.conversing()
        opened, going_on = asyncio.Event(), asyncio.Event()
        audio = calls.audio

        async def audio_late(*args: Any, **given: Any) -> Any:
            got = await audio(*args, **given)
            opened.set()
            await going_on.wait()
            return got

        with mock.patch.object(calls, "audio", audio_late):
            losing = asyncio.create_task(self.why(self.second))
            await opened.wait()
            winning = asyncio.create_task(self.third.take())
            async with asyncio.timeout(WAIT):
                while await self.holder() != ["third"]:
                    await asyncio.sleep(0.005)
            going_on.set()
            self.assertEqual(await losing, (409, "not_held"))
            won = await winning
        self.addAsyncCleanup(won.close)
        await self.starts(link, won)


class Refusals(Taking):
    async def test_a_call_that_a_client_may_not_see(self):
        phone, _ = await self.ringing()
        self.assertEqual(await self.why(self.second), (409, "not_held"))
        self.numbers.deny(NUMBER)
        self.assertEqual(await self.why(self.second), (404, "not_found"))
        phone.call("c7", "active", NUMBER)
        await self.asked(phone, "end", "c7")
        self.assertEqual(await self.why(self.second), (404, "not_found"))

    async def test_a_call_that_is_active_and_that_nobody_holds(self):
        phone, events = await self.ringing()
        phone.call("c7", "active", NUMBER)
        await events.until("active")
        self.assertEqual(await self.why(self.second), (409, "ending"))
        self.assertEqual(await self.holder(), [])
        await self.hangs_up(phone)
        self.assertEqual((await events.until("ended"))["why"], "other")

    async def test_a_call_that_still_rings_until_an_event_says_it_does_not(self):
        link = await self.sounding()
        phone, events = await self.ringing()
        answering = asyncio.create_task(self.first.answer())
        request = await self.asked(phone, "answer", "c7")
        self.assertEqual(await self.why(self.second), (409, "not_active"))
        phone.call("c7", "active", NUMBER)
        await events.until("active")
        self.assertEqual(await self.why(self.second), (409, "not_active"))
        phone.send(type="result", id=request["id"], outcome="executed")
        self.assertEqual((await events.next())["held_by"], "you")
        await self.takes(self.second, link)
        self.assertEqual((await answering)[0], 200)

    async def test_a_ringing_call_whose_answer_the_phone_took(self):
        phone, _ = await self.ringing()
        answering = asyncio.create_task(self.first.answer())
        await self.settle(phone, "answer")
        self.assertEqual((await answering)[0], 200)
        self.assertEqual(await self.why(self.second), (409, "not_active"))

    async def test_a_call_that_is_over(self):
        phone, events, _, _ = await self.conversing()
        phone.call("c7", "ended", NUMBER, cause="remote", ms=9)
        await events.until("ended")
        self.assertEqual(await self.why(self.second), (409, "ended"))


class Ending(Taking):
    async def test_an_end_that_waits_for_its_answer_keeps_the_call(self):
        phone, events, _, _ = await self.conversing()
        ending = await self.ending(self.first)
        request = await self.asked(phone, "end", "c7")
        self.assertEqual(await self.why(self.second), (409, "ending"))
        self.assertEqual(await self.why(self.third), (409, "ending"))
        phone.send(type="result", id=request["id"], outcome="executed")
        self.assertEqual((await ending)[0], 200)
        self.assertEqual(await self.why(self.second), (409, "ending"))
        phone.call("c7", "ended", NUMBER, cause="host", ms=9)
        ended = await events.until("ended")
        self.assertEqual((ended["held_by"], ended["why"]), ("you", "client"))

    async def test_an_end_that_the_phone_refused_leaves_the_call_to_a_take(self):
        phone, _, link, _ = await self.conversing()
        ending = await self.ending(self.first)
        await self.settle(phone, "end", "failed")
        self.assertEqual((await ending)[0], 502)
        await self.takes(self.second, link)
        await self.quiet(phone)

    async def goes_on(self, phone: Phone, link: FakeLink, seconds: int) -> int:
        ends, until = 0, self.now() + seconds
        while self.now() < until:
            await link.exchange(b"\0\0")
            for client in (self.first, self.second):
                self.assertEqual(await self.why(client), (409, "ending"))
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(1):
                    await self.settle(phone, "end")
                    ends += 1
        return ends

    async def is_over(self, phone: Phone, events: Events) -> None:
        phone.call("c7", "ended", NUMBER, cause="host", ms=9)
        ended = await events.until("ended")
        self.assertEqual((ended["held_by"], ended["why"]), ("you", "client"))
        await self.quiet(phone)

    async def test_an_end_without_effect_is_asked_again_until_the_call_is_over(self):
        self.enterContext(mock.patch.object(desk, "RETRY_S", 1))
        phone, events, link, ws = await self.conversing()
        self.reading(ws)
        ending = await self.ending(self.first)
        await self.settle(phone, "end")
        self.assertEqual((await ending)[0], 200)
        self.assertGreater(await self.goes_on(phone, link, 30), 4)
        await self.is_over(phone, events)

    async def test_an_end_without_an_answer_is_asked_again_until_the_call_is_over(
        self,
    ):
        self.enterContext(mock.patch.object(companion, "REPLY_TIMEOUT", 1))
        self.enterContext(mock.patch.object(desk, "RETRY_S", 1))
        phone, events, link, ws = await self.conversing()
        self.reading(ws)
        ending = await self.ending(self.first)
        await self.asked(phone, "end", "c7")
        self.assertEqual((await ending)[0], 504)
        self.assertGreater(await self.goes_on(phone, link, 30), 4)
        await self.is_over(phone, events)

    async def test_an_end_that_the_phone_refuses_later_frees_no_call(self):
        self.enterContext(mock.patch.object(companion, "END_AGAIN", 0))
        phone, events, _, _ = await self.conversing()
        ending = await self.ending(self.first)
        await self.settle(phone, "end")
        self.assertEqual((await ending)[0], 200)
        for _ in range(3):
            await self.settle(phone, "end", "failed")
            self.assertEqual(await self.why(self.second), (409, "ending"))
        await self.settle(phone, "end")
        await self.is_over(phone, events)

    async def test_an_end_that_failed_beside_one_under_way_frees_no_call(self):
        phone, _, link, _ = await self.conversing()
        end, slow = calls.end, asyncio.Event()

        async def end_late(*args: Any, **given: Any) -> calls.Outcome:
            await slow.wait()
            return await end(*args, **given)

        with mock.patch.object(calls, "end", end_late):
            late = await self.ending(self.first)
            await asyncio.sleep(0.1)
        early = await self.ending(self.first)
        await self.settle(phone, "end", "failed")
        self.assertEqual((await early)[0], 502)
        self.assertEqual(await self.why(self.second), (409, "ending"))
        slow.set()
        await self.settle(phone, "end", "failed")
        self.assertEqual((await late)[0], 502)
        await self.takes(self.second, link)

    async def test_an_end_over_the_websocket_keeps_the_call(self):
        phone, events, _, ws = await self.conversing()
        await ws.send_json({"type": "end"})
        request = await self.asked(phone, "end", "c7")
        self.assertEqual(await self.why(self.second), (409, "ending"))
        phone.send(type="result", id=request["id"], outcome="failed")
        await self.settle(phone, "end")
        self.assertEqual(await self.why(self.second), (409, "ending"))
        phone.call("c7", "ended", NUMBER, cause="host", ms=9)
        self.assertEqual((await events.until("ended"))["why"], "client")

    async def test_the_client_that_lost_the_call_cannot_end_it(self):
        phone, _ = await self.held()
        link = await self.sounding()
        hold = await self.first.hold()
        opening = Open(self.run, hold)
        async with self.desk.attend("first", "c7", opening) as (live, seat, _, _):
            taking = asyncio.create_task(self.takes(self.second, link))
            await asyncio.wait_for(seat.shut.wait(), WAIT)
            self.desk.hang_up(live, seat.held)
            await self.quiet(phone)
        await taking
        self.assertEqual(await self.first.end(hold=hold), (409, error("not_held")))
        self.assertEqual(await self.first.answer(), (409, error("not_ringing")))
        await self.quiet(phone)
        self.assertEqual(await self.holder(), ["second"])

    async def test_the_new_holder_ends_the_call(self):
        phone, events, link, _ = await self.conversing()
        await self.takes(self.second, link)
        ending = await self.ending(self.second)
        await self.ends(phone, events, "client")
        self.assertEqual((await ending)[0], 200)


class Wait(Taking):
    async def ends_in_time(self, phone: Phone, events: Events, since: float) -> None:
        await asyncio.sleep(since + self.reopen_s - 0.5 - self.now())
        await self.quiet(phone)
        await self.ends(phone, events, "unattended")
        self.assertAlmostEqual(self.now() - since, self.reopen_s, delta=0.5)

    async def test_takes_without_audio_do_not_stop_the_time_to_open_it(self):
        phone, events = await self.held()
        answered = self.now()
        for client in (self.second, self.third, self.second):
            await asyncio.sleep(1)
            self.assertEqual(await self.why(client), (503, "no_audio_link"))
        self.assertEqual(await self.holder(), ["second"])
        await self.ends_in_time(phone, events, answered)

    async def test_an_audio_that_fails_to_open_after_the_answer_adds_no_time(self):
        await self.sounding()
        phone, events = await self.ringing()
        answering = asyncio.create_task(self.first.answer())
        request = await self.asked(phone, "answer", "c7")
        await self.opened(await self.agent(), "c7")
        opening = asyncio.create_task(self.first.refused_talk())
        await asyncio.sleep(0.1)
        phone.send(type="result", id=request["id"], outcome="executed")
        self.assertEqual((await answering)[0], 200)
        answered = self.now()
        self.assertEqual(await opening, (409, error("busy")))
        await self.ends_in_time(phone, events, answered)

    async def test_a_take_whose_audio_does_not_open_leaves_the_rest_of_the_time(self):
        phone, events, _, old = await self.conversing()
        await old.close()
        closed = self.now()
        await asyncio.sleep(2)
        self.socket.unlink()
        self.assertEqual(await self.why(self.second), (503, "not_connected"))
        await self.ends_in_time(phone, events, closed)

    async def test_a_take_that_the_owner_does_not_answer(self):
        phone, events, _, old = await self.conversing()
        with mock.patch.object(calls, "audio", lambda *_, **__: asyncio.Event().wait()):
            taking = asyncio.create_task(self.second.take())
            self.assertEqual(await self.closing(old), (4005, "taken"))
            await self.ends_in_time(phone, events, self.now())
        taking.cancel()

    async def test_a_new_holder_that_leaves_ends_the_call_after_a_while(self):
        phone, events, link, _ = await self.conversing()
        new = await self.takes(self.second, link)
        await self.carried(link, self.reopen_s)
        await new.close()
        closed = self.now()
        await self.ends_in_time(phone, events, closed)


class Meanwhile(Taking):
    async def taking(
        self,
    ) -> tuple[Phone, Events, asyncio.Task[ClientWebSocketResponse], asyncio.Event]:
        phone, events, _, old = await self.conversing()
        audio, going_on = calls.audio, asyncio.Event()

        async def audio_late(*args: Any, **given: Any) -> Any:
            await going_on.wait()
            return await audio(*args, **given)

        self.enterContext(mock.patch.object(calls, "audio", audio_late))
        taking = asyncio.create_task(self.second.take())
        self.assertEqual(await self.closing(old), (4005, "taken"))
        return phone, events, taking, going_on

    async def over(self, taking: asyncio.Task[ClientWebSocketResponse]) -> None:
        try:
            ws = await taking
        except WSServerHandshakeError as refused:
            self.assertIn(refused.status, (409, 503))
        else:
            self.assertEqual(await self.closing(ws), (1000, "ended"))

    async def test_the_other_party_hangs_up_during_a_take(self):
        phone, events, taking, going_on = await self.taking()
        phone.call("c7", "ended", NUMBER, cause="remote", ms=9)
        self.assertEqual((await events.until("ended"))["why"], "remote")
        going_on.set()
        await self.over(taking)
        await self.quiet(phone)

    async def test_the_owner_is_lost_during_a_take(self):
        self.enterContext(mock.patch.object(talk, "OVER_S", 0.2))
        phone, events, taking, going_on = await self.taking()
        self.lose_the_owner()
        self.assertEqual((await events.until("ended"))["why"], "owner")
        going_on.set()
        await self.over(taking)
        await self.settle(phone, "end")

    async def test_a_number_that_was_denied_changes_no_take(self):
        _, _, link, _ = await self.conversing()
        self.numbers.deny(NUMBER)
        await self.takes(self.second, link)
        self.assertEqual(await self.holder(), ["second"])


class Longest(Taking):
    longest_s = 60
    longest_taken_s = 600

    async def test_a_call_that_was_taken_ends_at_its_own_longest_time(self):
        link = await self.sounding()
        phone, _ = await self.held()
        answered = self.now()
        ws = await self.first.talk()
        self.addAsyncCleanup(ws.close)
        self.assertAlmostEqual(await self.starts(link, ws), 60, delta=2)
        self.reading(ws)
        clients = [self.second, self.third] * 20
        while self.now() < answered + 550:
            await self.carried(link, 50)
            ws = await clients.pop().take()
            self.addAsyncCleanup(ws.close)
            left = await self.starts(link, ws)
            self.reading(ws)
            self.assertAlmostEqual(left, 600 - (self.now() - answered), delta=2)
        await self.carried(link, answered + 598 - self.now())
        await self.quiet(phone)
        events = await self.follow(self.first)
        await self.ends(phone, events, "time_limit")
        self.assertAlmostEqual(self.now() - answered, 600, delta=1)


class Shorter(Longest):
    longest_s = 600
    longest_taken_s = 60

    async def test_a_call_that_was_taken_ends_at_its_own_longest_time(self):
        _, _, link, _ = await self.conversing()
        ws = await self.second.take()
        self.addAsyncCleanup(ws.close)
        self.assertAlmostEqual(await self.starts(link, ws), 600, delta=2)


del Taking, Timed

if __name__ == "__main__":
    unittest.main()
