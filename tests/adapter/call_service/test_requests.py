import asyncio
import unittest
from types import MappingProxyType
from typing import Any
from unittest import mock

from bench import (
    DIALS,
    NUMBER,
    STRANGER,
    UPGRADE,
    WITHDRAWN,
    Client,
    Events,
    Phone,
    Timed,
    call,
    error,
)
from fakecompanion import described

from puppetroid import companion
from puppetroid.adapter.call_service import desk
from puppetroid.adapter.call_service.call import Answer
from puppetroid.adapter.call_service.call import Client as Rights
from puppetroid.adapter.call_service.numbers import Home

NOT_HELD = (409, error("not_held"))
NOT_FOUND = (404, error("not_found", call=None))
ENDING = (409, error("ending"))
KEY, OTHER_KEY = "key-of-one-try", "key-of-another-try"


class Requests(Timed):
    config = DIALS
    takers = frozenset({"second"})
    dialers = MappingProxyType({"first": "listed", "third": "any"})

    async def result(self, phone: Phone, op: str, outcome: str, id: str = "c7") -> None:
        request = await self.asked(phone, op, id)
        phone.send(type="result", id=request["id"], outcome=outcome)

    async def lost_owner(self, events: Events) -> None:
        self.lose_the_owner()
        self.assertEqual((await events.until("ended"))["why"], "owner")

    async def dialing(self, phone: Phone, key: str = "dial-key") -> dict[str, Any]:
        placing = asyncio.create_task(self.first.dial(NUMBER, key))
        asked = await phone.receive()
        assert asked is not None
        phone.send(type="result", id=asked["id"], outcome="executed")
        self.dialed(phone, asked["request"], "dialing")
        status, dial = await placing
        self.assertEqual((status, dial["state"]), (200, "placed"))
        return dial

    def dialed(self, phone: Phone, request: str, state: str, **said: Any) -> None:
        marked = described("c9", state, NUMBER, dialed=True, **said)
        phone.send(type="call", **marked, request=request)


class Joined(Requests):
    async def test_a_waiter_that_goes_takes_no_answer_from_the_other(self):
        phone, _ = await self.ringing()
        asks = Answer(self.run, KEY)
        waiters = [
            asyncio.create_task(self.desk.answer("first", "c7", asks)) for _ in range(2)
        ]
        request = await self.asked(phone, "answer", "c7")
        waiters[0].cancel()
        await asyncio.wait({waiters[0]})
        phone.send(type="result", id=request["id"], outcome="executed")
        self.assertEqual((await waiters[1]).held_by, "you")

    async def test_two_copies_of_an_answer_bring_the_very_same_answer(self):
        self.enterContext(mock.patch.object(desk, "REOPEN_S", 1))
        phone, events = await self.ringing()
        answering = [asyncio.create_task(self.first.answer(key=KEY)) for _ in range(2)]
        await self.asked(phone, "answer", "c7")
        phone.close()
        (first, again) = [await one for one in answering]
        self.assertEqual(first, (504, error("unknown", call=call("ringing", "you"))))
        self.assertEqual(again, first)
        phone = await self.up()
        self.listed(phone, "ringing", answered=False)
        while (told := await events.next())["held_by"] is not None:
            pass
        self.assertGreater(told["rev"], first[1]["rev"])
        self.assertEqual(await self.first.answer(key=KEY), NOT_HELD)
        await self.quiet(phone)

    async def test_the_answer_shows_the_call_as_it_was_when_the_phone_said_it(self):
        phone, _ = await self.ringing()
        answering = asyncio.create_task(self.first.answer(key=KEY))
        await self.result(phone, "answer", "executed")
        status, then = await answering
        self.assertEqual((status, then["state"]), (200, "ringing"))
        phone.call("c7", "active", NUMBER)
        while (await self.first.show())[1]["state"] != "active":
            await asyncio.sleep(0.01)
        status, now = await self.first.answer(key=KEY)
        self.assertEqual((status, now), (200, call("active", "you")))
        self.assertGreater(now["rev"], then["rev"])

    async def test_an_answer_that_got_no_word_repeats_its_error_with_the_call_now(self):
        phone, events = await self.ringing()
        answering = asyncio.create_task(self.first.answer(key=KEY))
        await self.asked(phone, "answer", "c7")
        self.assertEqual((await answering)[0], 504)
        phone.call("c7", "active", NUMBER)
        await events.until("active")
        again = await self.first.answer(key=KEY)
        self.assertEqual(again, (504, error("unknown", call=call("active", "you"))))

    async def test_a_key_is_one_request_whether_it_answers_or_takes(self):
        link = await self.sounding()
        phone, _ = await self.ringing()
        hold = await self.answered(phone, key=KEY)
        ws = await self.first.take(key=KEY)
        self.addAsyncCleanup(ws.close)
        self.assertEqual(await self.starts(link, ws), 59)
        self.assertEqual(await self.first.hold(), hold)
        taken = await self.second.take(key=OTHER_KEY)
        self.addAsyncCleanup(taken.close)
        self.assertEqual(
            await self.second.answer(key=OTHER_KEY), (200, call("active", "you"))
        )
        self.assertEqual(await self.first.answer(key=KEY), NOT_HELD)
        self.assertEqual(await self.first.refused_take(key=KEY), NOT_HELD)
        await self.quiet(phone)

    async def test_two_ends_are_two_requests_and_the_phone_ends_the_call_once(self):
        phone, events = await self.held()
        hold = await self.first.hold()
        ends = [asyncio.create_task(self.first.end(hold=hold)) for _ in range(2)]
        await self.result(phone, "end", "executed")
        for end in ends:
            self.assertEqual(await end, (200, call("active", "you")))
        phone.call("c7", "ended", NUMBER, cause="host", ms=9)
        self.assertEqual((await events.until("ended"))["why"], "client")
        await self.quiet(phone)


class Meeting(Requests):
    async def test_an_end_that_came_first_keeps_every_take_out(self):
        phone, _ = await self.held()
        hold = await self.first.hold()
        ending = asyncio.create_task(self.first.end(hold=hold))
        request = await self.asked(phone, "end", "c7")
        for client in (self.first, self.second):
            self.assertEqual(await client.refused_take(), ENDING)
        phone.send(type="result", id=request["id"], outcome="executed")
        self.assertEqual((await ending)[0], 200)
        self.assertEqual(await self.second.refused_take(), ENDING)

    async def test_an_end_that_names_an_earlier_hold_reaches_no_phone(self):
        phone, _ = await self.held()
        hold = await self.first.hold()
        self.assertEqual(
            await self.second.refused_take(), (503, error("no_audio_link"))
        )
        shown = call("active", "another")
        self.assertEqual(
            await self.first.end(hold=hold), (409, error("not_held", call=shown))
        )
        await self.quiet(phone)

    async def test_no_take_comes_between_the_word_on_an_answer_and_its_end(self):
        phone, _ = await self.ringing()
        answering = asyncio.create_task(self.first.answer(key=KEY))
        request = await self.asked(phone, "answer", "c7")
        ending = asyncio.create_task(self.first.give_up(KEY))
        phone.call("c7", "active", NUMBER)
        while (await self.first.show())[1]["state"] != "active":
            await asyncio.sleep(0.01)
        self.assertEqual(await self.second.refused_take(), ENDING)
        phone.send(type="result", id=request["id"], outcome="executed")
        self.assertEqual((await answering)[0], 200)
        self.assertEqual(await self.second.refused_take(), ENDING)
        await self.result(phone, "end", "executed")
        self.assertEqual((await ending)[0], 200)


class Ending(Requests):
    async def asyncSetUp(self) -> None:
        self.enterContext(mock.patch.object(companion, "END_AGAIN", 0))
        await super().asyncSetUp()
        self.enterContext(mock.patch.object(desk, "RETRY_S", 1))

    async def nobody_gets_it(self) -> None:
        for client in (self.first, self.second):
            self.assertEqual(await client.answer(), ENDING)
            self.assertEqual(await client.refused_take(), ENDING)

    async def asked_until_it_is_over(self, phone: Phone, events: Events) -> None:
        for _ in range(3):
            await self.result(phone, "end", "executed")
            await self.nobody_gets_it()
        phone.call("c7", "ended", NUMBER, cause="host", ms=None)
        ended = await events.until("ended")
        self.assertEqual((ended["held_by"], ended["why"]), (None, "client"))
        await self.quiet(phone)

    async def test_a_call_whose_decline_the_phone_took_is_nobodys_to_answer(self):
        phone, events = await self.ringing()
        declining = asyncio.create_task(self.first.decline())
        request = await self.asked(phone, "end", "c7")
        await self.nobody_gets_it()
        phone.send(type="result", id=request["id"], outcome="executed")
        self.assertEqual((await declining)[0], 200)
        await self.nobody_gets_it()
        await self.asked_until_it_is_over(phone, events)

    async def test_a_call_whose_decline_got_no_word_is_nobodys_to_answer(self):
        self.enterContext(mock.patch.object(companion, "REPLY_TIMEOUT", 1))
        phone, events = await self.ringing()
        declining = asyncio.create_task(self.first.decline())
        await self.asked(phone, "end", "c7")
        self.assertEqual(await declining, (504, error("unknown", call=call("ringing"))))
        await self.asked_until_it_is_over(phone, events)

    async def test_a_decline_that_the_phone_refused_leaves_the_call_to_an_answer(self):
        phone, _ = await self.ringing()
        declining = asyncio.create_task(self.first.decline())
        await self.result(phone, "end", "failed")
        self.assertEqual((await declining)[0], 502)
        await self.answered(phone, self.second)
        await self.quiet(phone)

    async def test_a_second_decline_that_the_phone_refused_frees_no_call(self):
        phone, events = await self.ringing()
        for outcome, status in (("executed", 200), ("failed", 502)):
            declining = asyncio.create_task(self.first.decline())
            await self.result(phone, "end", outcome)
            self.assertEqual((await declining)[0], status)
            await self.nobody_gets_it()
        await self.asked_until_it_is_over(phone, events)

    async def test_an_end_outlives_the_hold_that_the_phone_never_took(self):
        phone, events = await self.ringing()
        with mock.patch.object(companion, "REPLY_TIMEOUT", 1):
            answering = asyncio.create_task(self.first.answer(key=KEY))
            await self.asked(phone, "answer", "c7")
            self.assertEqual((await answering)[0], 504)
        giving_up = asyncio.create_task(self.first.give_up(KEY))
        await self.asked(phone, "end", "c7")
        phone.close()
        self.assertEqual((await giving_up)[0], 504)
        phone = await self.up()
        self.listed(phone, "ringing", answered=False)
        while (await events.next())["held_by"] is not None:
            pass
        self.assertEqual(await self.first.give_up(KEY), NOT_HELD)
        await self.asked_until_it_is_over(phone, events)

    async def test_a_decline_outlives_the_connection_to_the_owner(self):
        phone, events = await self.ringing()
        declining = asyncio.create_task(self.first.decline())
        await self.result(phone, "end", "executed")
        self.assertEqual((await declining)[0], 200)
        await self.lost_owner(events)
        await events.until("ringing")
        await self.nobody_gets_it()
        await self.asked_until_it_is_over(phone, events)

    async def test_a_ringing_call_that_its_holder_ends_is_not_taken_later(self):
        phone, events = await self.ringing()
        answering = asyncio.create_task(self.first.answer())
        await self.result(phone, "answer", "executed")
        self.assertEqual((await answering)[0], 200)
        ending = asyncio.create_task(self.first.end())
        await self.result(phone, "end", "executed")
        self.assertEqual((await ending)[0], 200)
        await self.nobody_gets_it()
        phone.call("c7", "active", NUMBER)
        await events.until("active")
        await self.nobody_gets_it()


class GivenUp(Requests):
    async def test_a_key_that_was_given_up_first_answers_nothing(self):
        phone, _ = await self.ringing()
        self.assertEqual(
            await self.first.give_up(KEY),
            (409, error("not_held", call=call("ringing"))),
        )
        self.assertEqual(await self.first.answer(key=KEY), NOT_HELD)
        self.assertEqual(await self.first.refused_take(key=KEY), NOT_HELD)
        await self.quiet(phone)
        await self.answered(phone, self.second, KEY)

    async def test_a_key_that_holds_ends_the_call_and_holds_no_second_time(self):
        phone, events = await self.ringing()
        await self.answered(phone, key=KEY)
        giving_up = asyncio.create_task(self.first.give_up(KEY))
        await self.result(phone, "end", "executed")
        self.assertEqual(await giving_up, (200, call("active", "you")))
        phone.call("c7", "ended", NUMBER, cause="host", ms=9)
        await events.until("ended")
        self.assertEqual(
            await self.first.give_up(KEY), (200, call("ended", "you", "client"))
        )
        self.assertEqual(await self.first.answer(key=KEY), (409, error("ended")))

    async def test_an_end_by_key_that_had_no_effect_is_sent_again(self):
        phone, _ = await self.ringing()
        await self.answered(phone, key=KEY)
        for outcome, status in (("failed", 502), ("executed", 200)):
            giving_up = asyncio.create_task(self.first.give_up(KEY))
            await self.result(phone, "end", outcome)
            self.assertEqual((await giving_up)[0], status)

    async def test_a_take_that_comes_late_is_kept_out_by_its_given_up_key(self):
        phone, _ = await self.held()
        self.assertEqual(
            await self.second.give_up(KEY),
            (409, error("not_held", call=call("active", "another"))),
        )
        self.assertEqual(await self.second.refused_take(key=KEY), NOT_HELD)
        self.assertEqual((await self.first.show())[1]["held_by"], "you")
        await self.quiet(phone)

    async def test_a_take_that_came_after_a_look_at_the_call_is_given_up_by_key(self):
        phone, _ = await self.held()
        self.assertEqual((await self.second.show())[1]["held_by"], "another")
        self.assertEqual(
            await self.second.refused_take(key=KEY), (503, error("no_audio_link"))
        )
        giving_up = asyncio.create_task(self.second.give_up(KEY))
        await self.result(phone, "end", "executed")
        self.assertEqual(await giving_up, (200, call("active", "you")))

    async def test_a_call_that_is_hidden_uses_up_no_key(self):
        phone, _ = await self.ringing()
        self.numbers.deny(NUMBER)
        self.assertEqual(await self.first.give_up(KEY), NOT_FOUND)
        self.numbers.allow(NUMBER)
        await self.answered(phone, key=KEY)
        self.assertEqual(await self.first.answer(key=KEY), (200, call("active", "you")))

    async def test_the_key_of_a_dial_ends_its_call(self):
        phone, _ = await self.started()
        dial = await self.dialing(phone)
        giving_up = asyncio.create_task(self.first.give_up("dial-key", "c9"))
        await self.result(phone, "end", "executed", "c9")
        self.assertEqual((await giving_up)[0], 200)
        self.dialed(phone, dial["id"], "ended", cause="host", ms=None)
        await self.quiet(phone)


class Again(Requests):
    async def rings_again(self, phone: Phone, events: Events) -> dict[str, Any]:
        await self.lost_owner(events)
        return await events.until("ringing")

    async def test_a_used_key_answers_no_call_that_rings_again(self):
        phone, events = await self.ringing()
        answering = asyncio.create_task(self.first.answer(key=KEY))
        await self.result(phone, "answer", "failed")
        self.assertEqual((await answering)[0], 502)
        self.assertEqual(await self.first.give_up(OTHER_KEY), NOT_HELD)
        before = (await self.first.show())[1]["rev"]
        again = await self.rings_again(phone, events)
        self.assertGreater(again["rev"], before)
        for key in (KEY, OTHER_KEY):
            self.assertEqual(await self.first.answer(key=key), NOT_HELD)
        await self.quiet(phone)
        await self.answered(phone)

    async def test_a_used_key_stays_used_after_the_service_forgot_its_call(self):
        self.enterContext(mock.patch.object(desk, "KEPT", 1))
        self.enterContext(mock.patch.object(desk, "RETRY_S", 1))
        phone, events = await self.ringing()
        phone.call("c8", "ringing", NUMBER)
        await events.until("ringing", "c8")
        self.assertEqual(await self.first.give_up(KEY), NOT_HELD)
        self.lose_the_owner()
        await events.until("ended", "c8")
        status, refused = await self.first.show()
        self.assertEqual((status, refused), NOT_FOUND)
        again = await events.until("ringing", "c7")
        self.assertGreater(again["rev"], refused["rev"])
        self.assertEqual(await self.first.answer(key=KEY), NOT_HELD)
        await self.quiet(phone)

    async def test_a_late_decline_turns_away_the_call_that_rings_again(self):
        phone, events = await self.ringing()
        await self.rings_again(phone, events)
        declining = asyncio.create_task(self.first.decline())
        await self.ends(phone, events, "client")
        self.assertEqual((await declining)[0], 200)

    async def test_a_number_that_comes_back_ended_no_call(self):
        _, events = await self.ringing()
        self.numbers.deny(NUMBER)
        status, refused = await self.first.show()
        self.assertEqual((status, refused), NOT_FOUND)
        self.assertEqual(await events.next(), WITHDRAWN)
        self.numbers.allow(NUMBER)
        status, shown = await self.first.show()
        self.assertEqual((status, shown), (200, call("ringing")))
        self.assertGreater(shown["rev"], refused["rev"])
        self.assertEqual(await events.next(), call("ringing"))


class Ended(Requests):
    async def test_a_late_refusal_changes_nothing_of_a_call_that_is_over(self):
        phone, events = await self.ringing()
        answering = asyncio.create_task(self.first.answer(key=KEY))
        request = await self.asked(phone, "answer", "c7")
        phone.call("c7", "ended", NUMBER, cause="remote", ms=None)
        ended = await events.until("ended")
        phone.send(type="result", id=request["id"], outcome="failed")
        self.assertEqual(await answering, (409, error("ended", call=ended)))
        self.assertEqual(await self.first.show(), (200, ended))
        self.assertEqual(await self.first.give_up(KEY), (200, ended))


class Restarted(Requests):
    async def test_a_request_from_before_a_restart_does_nothing(self):
        phone, _ = await self.ringing()
        before = self.run
        await self.starts_again()
        await self.said("call c7 rings")
        self.assertEqual(self.run, before + 1)
        refused = (409, error("another_run", run=self.run, call=None))
        for asked in (
            self.first.answer(key=KEY, run=before),
            self.first.decline(run=before),
            self.first.end(hold="a hold", run=before),
            self.first.give_up(KEY, run=before),
            self.first.refused(run=before, hold="a hold"),
            self.first.refused(run=before, take="true", client_key=KEY),
            self.first.answer(run=self.run + 1),
        ):
            self.assertEqual(await asked, refused)
        await self.quiet(phone)
        await self.answered(phone, key=KEY)

    async def test_a_new_run_begins_its_count_and_knows_no_hold(self):
        phone, events = await self.held()
        hold, before = await self.first.hold(), self.run
        await self.starts_again()
        self.assertGreater(self.run, before)
        events = await self.follow(self.first)
        self.assertEqual((events.listing["run"], events.listing["rev"]), (self.run, 0))
        self.assertEqual(await self.first.end(hold=hold), NOT_FOUND)
        await self.result(phone, "end", "executed")

    async def test_the_dials_and_their_keys_outlive_it(self):
        phone, _ = await self.started()
        dial = await self.dialing(phone)
        await self.starts_again()
        for asked in (
            self.first.dial(NUMBER),
            self.first.get("/v1/dials?client_key=dial-key"),
            self.first.dialed(dial["id"]),
        ):
            self.assertEqual(await asked, (200, dial | {"hold": None, "run": self.run}))
        await self.result(phone, "end", "executed", "c9")


class Dials(Requests):
    async def test_a_dial_that_has_no_result_is_read_at_once_as_sent(self):
        phone, _ = await self.started()
        placing = asyncio.create_task(self.first.dial(NUMBER))
        asked = await phone.receive()
        assert asked is not None
        for path in (asked["request"], "?client_key=dial-key"):
            async with asyncio.timeout(1):
                status, dial = await self.first.get(
                    f"/v1/dials/{path}".replace("/?", "?")
                )
            self.assertEqual((status, dial["state"], dial["hold"]), (200, "sent", None))
        phone.send(type="result", id=asked["id"], outcome="failed", reason="no")
        self.assertEqual((await placing)[1]["state"], "failed")

    async def test_a_key_without_a_dial_is_not_found_and_dials_nothing(self):
        phone, _ = await self.started()
        dial = await self.dialing(phone)
        for client, path in (
            (self.first, "?client_key=never-used"),
            (self.first, "/never-made"),
            (self.third, "?client_key=dial-key"),
            (self.third, f"/{dial['id']}"),
        ):
            self.assertEqual(await client.get(f"/v1/dials{path}"), NOT_FOUND)
        await self.quiet(phone)

    async def test_the_dial_shows_its_hold_only_while_the_call_has_it(self):
        link = await self.sounding()
        phone, events = await self.started()
        dial = await self.dialing(phone)
        self.dialed(phone, dial["id"], "active")
        await events.until("active")
        ws = await self.first.audio("c9", hold=dial["hold"])
        self.addAsyncCleanup(ws.close)
        await self.starts(link, ws)
        taken = await self.second.take("c9")
        self.addAsyncCleanup(taken.close)
        self.assertEqual(await self.closing(ws), (4005, "taken"))
        self.assertEqual(await self.first.dial(NUMBER), (200, dial | {"hold": None}))
        _, shown = await self.first.show("c9")
        self.assertEqual(
            (shown["held_by"], shown["hold_key"], shown["dial_key"]),
            ("another", None, "dial-key"),
        )
        _, others = await self.second.show("c9")
        self.assertEqual((others["held_by"], others["dial_key"]), ("you", None))
        self.assertEqual(await self.first.refused_talk("c9", dial["hold"]), NOT_HELD)

    async def test_the_key_of_the_dial_is_a_used_key_of_its_call(self):
        phone, _ = await self.started()
        await self.dialing(phone)
        answered = await self.first.answer("c9", "dial-key")
        self.assertEqual(answered, (200, call("dialing", "you", id="c9")))

    async def test_a_known_key_brings_its_dial_before_any_other_check(self):
        phone, _ = await self.started()
        dial = await self.dialing(phone)
        self.numbers.block(NUMBER)
        self.desk._clients["first"] = Rights("first")
        with mock.patch.object(self.desk, "_dials_per_day", 0):
            self.assertEqual(await self.first.dial(NUMBER), (200, dial))
            self.assertEqual(await self.first.dial("0555 010 0123"), (200, dial))
            for number in (STRANGER, "home"):
                self.assertEqual(
                    await self.first.dial(number), (409, error("idempotency_conflict"))
                )

    async def test_a_number_is_read_with_the_country_that_the_dial_had(self):
        phone, _ = await self.started()
        dial = await self.dialing(phone)
        self.desk._home = Home.of("+44")
        self.assertEqual(await self.first.dial("0555 010 0123"), (200, dial))
        self.assertEqual(await self.first.dial(NUMBER), (200, dial))
        self.assertEqual(
            await self.first.dial("0555 010 0124"),
            (409, error("idempotency_conflict")),
        )
        self.desk._home = None
        self.assertEqual(await self.first.dial("0555 010 0123"), (200, dial))

    async def test_a_number_is_read_with_the_prefix_that_the_dial_had(self):
        phone, _ = await self.started()
        dial = await self.dialing(phone)
        self.desk._home = Home("+1", "1")
        self.assertEqual(await self.first.dial("0555 010 0123"), (200, dial))
        self.assertEqual(
            await self.first.dial("1 555 010 0123"),
            (409, error("idempotency_conflict")),
        )

    async def test_a_dial_from_before_its_country_was_kept_is_read_with_the_one_now(
        self,
    ):
        await self.started()
        self.store.db.execute(
            "INSERT INTO dials VALUES"
            " ('d', 'first', 'old', ?, NULL, 'placed', 'c1', NULL, 1.0, NULL)",
            (NUMBER,),
        )
        status, dial = await self.first.dial("0555 010 0123", "old")
        self.assertEqual((status, dial["id"]), (200, "d"))
        self.desk._home = Home.of("+44")
        self.assertEqual(
            await self.first.dial("0555 010 0123", "old"),
            (409, error("idempotency_conflict")),
        )
        self.assertEqual((await self.first.dial(NUMBER, "old"))[1]["id"], "d")

    async def test_the_key_of_a_dial_on_its_way_is_no_key_of_another_client(self):
        phone, _ = await self.started()
        placing = asyncio.create_task(self.first.dial(NUMBER, KEY))
        asked = await phone.receive()
        assert asked is not None
        others = asyncio.create_task(self.third.dial(NUMBER, KEY))
        self.assertEqual(await self.third.get(f"/v1/dials?client_key={KEY}"), NOT_FOUND)
        phone.send(type="result", id=asked["id"], outcome="failed", reason="no")
        self.assertEqual((await placing)[1]["state"], "failed")
        self.assertEqual(await others, (409, error("busy")))

    async def test_the_checks_of_a_dial_come_in_their_order(self):
        phone, _ = await self.started()
        await self.quiet(phone)
        with mock.patch.object(self.desk, "_dials_per_day", 0):
            phone.call("c7", "ringing", NUMBER)
            await self.said("call c7 rings")
            with mock.patch.object(self.desk, "_owner", None):
                for client, number, name in (
                    (self.second, "home", "dial_not_allowed"),
                    (self.first, "home", "invalid_number"),
                    (self.first, STRANGER, "number_not_allowed"),
                    (self.first, NUMBER, "not_connected"),
                ):
                    self.assertEqual((await client.dial(number))[1]["error"], name)
            self.assertEqual((await self.first.dial(NUMBER))[1]["error"], "busy")
            phone.call("c7", "ended", NUMBER, cause="remote", ms=None)
            await self.said("call c7 ended")
            self.assertEqual((await self.first.dial(NUMBER))[1]["error"], "dial_limit")


class Read(Requests):
    async def refuses(self, client: Client, path: str, body: Any) -> None:
        with self.subTest(path=path, body=body):
            self.assertEqual(
                await client.post(path, body),
                (400, error("invalid_request", call=None)),
            )

    async def test_a_body_that_the_route_does_not_take_is_refused(self):
        key, hold, run = {"client_key": KEY}, {"hold": "a hold"}, {"run": self.run}
        for body in (
            None,
            [],
            "run",
            {},
            key,
            run,
            run | {"client_key": ""},
            run | {"client_key": "k" * 201},
            run | {"client_key": 7},
            run | {"client_key": None},
            run | {"client_key": "\ud800"},
            key | {"run": None},
            key | {"run": "1"},
            key | {"run": 1.0},
            key | {"run": True},
            key | {"run": 0},
            key | {"run": -1},
        ):
            await self.refuses(self.first, "/v1/calls/c7/answer", body)
            await self.refuses(self.first, "/v1/calls/c7/end", body)
        for body in (
            hold,
            run | hold | key,
            run | {"hold": ""},
            run | {"hold": None},
            run | {"hold": None} | key,
        ):
            await self.refuses(self.first, "/v1/calls/c7/end", body)
        for body in (None, {}, key, {"run": "1"}):
            await self.refuses(self.first, "/v1/calls/c7/decline", body)
        for body in (
            key | {"number": ""},
            key | {"number": "1" * 41},
            key | {"number": 7},
            key,
            {"number": NUMBER},
            {"number": NUMBER, "client_key": "\ud800"},
        ):
            await self.refuses(self.first, "/v1/dials", body)

    async def test_a_body_that_is_no_json_is_refused(self):
        url = f"{self.url}/v1/calls/c7/answer"
        for said in (b"", b"{", b"\xff", b"[" * 100000):
            async with self.first.session.post(url, data=said) as response:
                self.assertEqual(response.status, 400)
                self.assertEqual((await response.json())["error"], "invalid_request")

    async def test_a_query_that_the_audio_does_not_take_is_refused(self):
        await self.held()
        hold = await self.first.hold()
        for query in (
            "",
            f"run={self.run}",
            f"hold={hold}",
            f"run={self.run}&hold={hold}&take=true&client_key={KEY}",
            f"run={self.run}&hold={hold}&client_key={KEY}",
            f"run={self.run}&hold={hold}&take=true",
            f"run={self.run}&hold={hold}&hold={hold}",
            f"run={self.run}&run={self.run}&hold={hold}",
            f"run={self.run}&hold=",
            f"run={self.run}&take=true",
            f"run={self.run}&client_key={KEY}",
            f"run={self.run}&take=false&client_key={KEY}",
            f"run={self.run}&take=1&client_key={KEY}",
            f"run={self.run}&take=&client_key={KEY}",
            f"run={self.run}&take=true&take=true&client_key={KEY}",
            f"run=0&hold={hold}",
            f"run=-1&hold={hold}",
            f"run={self.run}.0&hold={hold}",
            f"run=%D9%A1&hold={hold}",
            f"run={'9' * 5000}&hold={hold}",
        ):
            with self.subTest(query=query[:60]):
                url = f"{self.url}/v1/calls/c7/audio?{query}"
                async with self.first.session.get(url, headers=UPGRADE) as response:
                    self.assertEqual(response.status, 400)
                    self.assertEqual(
                        await response.json(), error("invalid_request", call=None)
                    )
        for query in ("", "client_key=", "client_key=a&client_key=a"):
            self.assertEqual(
                await self.first.get(f"/v1/dials?{query}"),
                (400, error("invalid_request")),
            )

    async def test_a_field_that_is_not_known_is_ignored(self):
        phone, _ = await self.ringing()
        body = {"run": self.run, "client_key": KEY, "later": 1, "hold": "a hold"}
        answering = asyncio.create_task(self.first.post("/v1/calls/c7/answer", body))
        await self.result(phone, "answer", "executed")
        self.assertEqual((await answering)[0], 200)
        self.assertEqual(
            await self.first.refused(hold=await self.first.hold(), later="1"),
            (503, error("no_audio_link")),
        )

    async def test_the_checks_before_the_call_come_in_their_order(self):
        async def asks(method: str, path: str, **given: Any) -> tuple[int, str]:
            async with self.first.session.request(
                method, self.url + path, **given
            ) as response:
                return response.status, (await response.json())["error"]

        stranger = {"Authorization": "Bearer guessed"}
        for method, path in (
            ("GET", "/v1/other"),
            ("DELETE", "/v1/calls"),
            ("GET", "/v1/calls/c7/audio"),
            ("POST", "/v1/calls/c7/answer"),
        ):
            self.assertEqual(
                await asks(method, path, headers=stranger), (401, "unauthorized")
            )
        self.assertEqual(await asks("GET", "/v2/calls"), (404, "not_found"))
        self.assertEqual(
            await asks("POST", "/v1/calls/c7", data=b"{"), (405, "method_not_allowed")
        )
        self.assertEqual(
            await asks("GET", "/v1/calls/c7/audio?run=x"), (426, "upgrade_required")
        )
        self.assertEqual(
            await asks("GET", "/v1/calls/c7/audio?run=7", headers=UPGRADE),
            (400, "invalid_request"),
        )
        self.assertEqual(
            await asks("POST", "/v1/calls/c7/end", json={"run": 7}),
            (400, "invalid_request"),
        )
        self.assertEqual(
            await asks("POST", "/v1/calls/c7/decline", json={"run": 7}),
            (409, "another_run"),
        )
        self.assertEqual(
            await asks("POST", "/v1/calls/c7/decline", json={"run": self.run}),
            (404, "not_found"),
        )


del Requests, Timed

if __name__ == "__main__":
    unittest.main()
