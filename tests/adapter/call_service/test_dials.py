import asyncio
import contextlib
import io
import json
import sqlite3
import unittest
from types import MappingProxyType
from typing import Any
from unittest import mock

from aiohttp import ClientWebSocketResponse
from bench import (
    DIALS,
    NUMBER,
    RATE,
    RING,
    STRANGER,
    WAIT,
    Client,
    Events,
    Phone,
    Timed,
    call,
    error,
)
from fakecompanion import described
from test_call_audio import LINKED

from puppetroid import companion
from puppetroid.adapter import calls
from puppetroid.adapter.call_service import cli, desk
from puppetroid.adapter.call_service.dials import DAY_S
from puppetroid.adapter.call_service.numbers import Home
from puppetroid.adapter.call_service.store import Store
from puppetroid.adapter.frames import Audio, Frame

ABROAD = "+821000000001"
SHORT = "15880000"
LATER_S = 90


class Dialing(Timed):
    config = DIALS
    takers = frozenset({"second"})
    dialers = MappingProxyType({"first": "listed", "third": "any"})

    async def sent(self, phone: Phone, number: str = NUMBER) -> dict[str, Any]:
        asked = await phone.receive()
        assert asked is not None
        self.assertEqual((asked["type"], asked["number"]), ("dial", number))
        return asked

    def shows(self, phone: Phone, asked: dict[str, Any], state: str, **said: Any):
        marked = described("c9", state, asked["number"], dialed=True, **said)
        phone.send(type="call", **marked, request=asked["request"])

    async def dialing(
        self, client: Client | None = None, number: str = NUMBER
    ) -> tuple[Phone, Events, dict[str, Any], dict[str, Any]]:
        phone, events = await self.started()
        placing = asyncio.create_task((client or self.first).dial(number))
        asked = await self.sent(phone, number)
        phone.send(type="result", id=asked["id"], outcome="executed")
        self.shows(phone, asked, "dialing")
        status, dial = await placing
        self.assertEqual((status, dial["state"], dial["call"]), (200, "placed", "c9"))
        return phone, events, asked, dial

    async def picked_up(self) -> tuple[Phone, Events, dict[str, Any]]:
        phone, events, asked, _ = await self.dialing()
        self.shows(phone, asked, "active")
        await events.until("active")
        return phone, events, asked

    async def call(self, client: Client | None = None) -> tuple[str, str | None]:
        _, shown = await (client or self.first).show("c9")
        return shown["state"], shown["held_by"]

    async def hung_up(self, phone: Phone, asked: dict[str, Any]) -> None:
        request = await self.asked(phone, "end", "c9")
        phone.send(type="result", id=request["id"], outcome="executed")
        self.shows(phone, asked, "ended", cause="host", ms=900)

    def count(self) -> int:
        return self.dials.since(self.today - DAY_S)

    async def joined(self, client: Client) -> ClientWebSocketResponse:
        ws = await client.talk("c9")
        self.addAsyncCleanup(ws.close)
        return ws

    def reading(self, ws: ClientWebSocketResponse) -> None:
        async def read() -> None:
            async for _ in ws:
                pass

        self.addCleanup(asyncio.create_task(read()).cancel)


class Placing(Dialing):
    async def test_a_dial_reaches_the_phone_and_its_call_is_the_dialers(self):
        _phone, events, asked, dial = await self.dialing()
        told = await events.until("dialing")
        self.assertEqual(told, call("dialing", "you", id="c9"))
        self.assertEqual(told["hold_key"], "dial-key")
        self.assertEqual(told["dial_key"], "dial-key")
        self.assertEqual(
            dial,
            {
                "id": asked["request"],
                "number": NUMBER,
                "state": "placed",
                "call": "c9",
                "hold": told["hold"],
                "run": self.run,
                "reason": None,
            },
        )
        self.assertEqual(await self.call(self.second), ("dialing", "another"))
        self.assertEqual(await self.first.dialed(dial["id"]), (200, dial))

    async def test_a_client_reads_no_dial_of_another(self):
        _, _, _, dial = await self.dialing()
        status, _ = await self.third.dialed(dial["id"])
        self.assertEqual(status, 404)

    async def test_the_same_key_gives_the_same_dial_and_dials_once(self):
        phone, _, _, dial = await self.dialing()
        self.assertEqual(await self.first.dial(NUMBER), (200, dial))
        self.assertEqual(await self.first.dial("+1 (555) 010-0123"), (200, dial))
        await self.quiet(phone)

    async def test_a_second_request_waits_for_the_first_and_dials_once(self):
        phone, _ = await self.started()
        both = [asyncio.create_task(self.first.dial(NUMBER)) for _ in range(2)]
        asked = await self.sent(phone)
        await self.quiet(phone)
        phone.send(type="result", id=asked["id"], outcome="executed")
        self.shows(phone, asked, "dialing")
        first, second = await asyncio.gather(*both)
        self.assertEqual(first, second)
        self.assertEqual(first[1]["state"], "placed")
        await self.quiet(phone)

    async def test_a_waiter_that_goes_takes_no_dial_from_the_other(self):
        phone, _ = await self.started()
        waiters = [
            asyncio.create_task(self.desk.dial("first", NUMBER, "key-1"))
            for _ in range(2)
        ]
        asked = await self.sent(phone)
        waiters[0].cancel()
        await asyncio.wait({waiters[0]})
        self.shows(phone, asked, "dialing")
        self.assertEqual((await waiters[1]).state, "placed")

    async def test_a_late_word_on_a_dial_that_is_settled_leaves_the_next_one_alone(
        self,
    ):
        phone, events = await self.started()
        told, asks = asyncio.Event(), calls.dial

        async def late(*args: Any, **named: Any) -> Any:
            outcome = await asks(*args, **named)
            await told.wait()
            return outcome

        self.enterContext(mock.patch.object(calls, "dial", late))
        placing = asyncio.create_task(self.first.dial(NUMBER, "key-1"))
        asked = await self.sent(phone)
        self.shows(phone, asked, "dialing")
        self.shows(phone, asked, "ended", cause="remote", ms=None)
        phone.send(type="result", id=asked["id"], outcome="executed")
        _, one = await placing
        await events.until("ended")
        placing = asyncio.create_task(self.first.dial(NUMBER, "key-2"))
        asked = await self.sent(phone)
        told.set()
        await asyncio.sleep(0.1)
        phone.send(type="result", id=asked["id"], outcome="executed")
        marked = described("c10", "dialing", NUMBER, dialed=True)
        phone.send(type="call", **marked, request=asked["request"])
        status, two = await asyncio.wait_for(placing, WAIT)
        self.assertEqual((status, two["state"], two["call"]), (200, "placed", "c10"))
        self.assertEqual((await self.first.dialed(one["id"]))[1]["call"], "c9")
        await self.quiet(phone)

    async def test_the_same_key_with_another_number_is_refused(self):
        phone, _, _, _ = await self.dialing(self.third)
        self.assertEqual(
            await self.third.dial(STRANGER), (409, error("idempotency_conflict"))
        )
        await self.quiet(phone)

    async def test_two_clients_may_use_the_same_key(self):
        phone, _, asked, _ = await self.dialing()
        self.shows(phone, asked, "ended", cause="remote", ms=None)
        placing = asyncio.create_task(self.third.dial(NUMBER))
        await self.sent(phone)
        placing.cancel()

    async def test_the_audit_names_the_client_that_dials(self):
        await self.dialing()
        refs = [
            op.get("ref")
            for op in self.recorded.records("op")
            if op["op"] == "call.dial"
        ]
        self.assertEqual(refs, ["client:first"])


class Refusals(Dialing):
    async def refused(self, client: Client, number: str, key: str = "k1") -> Any:
        phone, _ = await self.started()
        answer = await client.dial(number, key)
        await self.quiet(phone)
        self.assertEqual(self.count(), 0)
        return answer

    async def test_a_client_without_the_right_dials_nothing(self):
        self.assertEqual(
            await self.refused(self.second, NUMBER),
            (403, error("dial_not_allowed")),
        )

    async def test_a_listed_client_dials_no_other_number(self):
        self.assertEqual(
            await self.refused(self.first, STRANGER),
            (403, error("number_not_allowed")),
        )

    async def test_no_client_dials_a_blocked_number(self):
        self.numbers.block(NUMBER)
        self.numbers.block(SHORT)
        for client in (self.first, self.third):
            for number in (NUMBER, SHORT):
                with self.subTest(client=client, number=number):
                    status, _ = await client.dial(number)
                    self.assertEqual(status, 403)
        self.assertEqual(self.count(), 0)

    async def test_a_client_with_any_dials_abroad_or_without_a_country_code_never(self):
        self.numbers.allow(ABROAD)
        self.numbers.allow(SHORT)
        phone, _ = await self.started()
        for number in (ABROAD, SHORT, "911"):
            with self.subTest(number=number):
                self.assertEqual(
                    await self.third.dial(number),
                    (403, error("number_not_allowed")),
                )
        await self.quiet(phone)
        self.assertEqual(self.count(), 0)

    async def test_a_listed_client_dials_no_allowed_number_abroad(self):
        self.numbers.allow(ABROAD)
        self.assertEqual(
            await self.refused(self.first, ABROAD),
            (403, error("number_not_allowed")),
        )

    async def test_a_listed_client_dials_no_other_number_without_a_country_code(self):
        self.assertEqual(
            await self.refused(self.first, SHORT),
            (403, error("number_not_allowed")),
        )

    async def test_what_is_no_number_is_refused(self):
        for number in ("11", "*21*5550100#", "+82 010 0000 0001", "call me"):
            with self.subTest(number=number):
                answer = await self.third.dial(number)
                self.assertEqual(answer, (422, error("invalid_number")))

    async def test_a_request_without_a_number_and_a_key_is_refused(self):
        for body in ({"number": NUMBER}, {"client_key": "k"}, [], "x", None):
            with self.subTest(body=body):
                answer = await self.third.post("/v1/dials", body)
                self.assertEqual(answer, (400, error("invalid_request")))

    async def test_no_dial_beside_a_call_that_the_service_shows(self):
        phone, _events = await self.ringing()
        self.assertEqual(await self.third.dial(STRANGER), (409, error("busy")))
        await self.quiet(phone)
        self.assertEqual(self.count(), 0)

    async def test_no_dial_without_the_owner(self):
        self.assertEqual(await self.third.dial(STRANGER), (503, error("not_connected")))
        self.assertEqual(self.count(), 0)


class Numbers(Dialing):
    async def test_each_way_to_write_a_number_dials_the_same_number(self):
        phone, _ = await self.started()
        for key, number in enumerate(
            ("+15550100123", "+1 555-010-0123", "(0555) 010.0123")
        ):
            with self.subTest(number=number):
                placing = asyncio.create_task(self.first.dial(number, str(key)))
                asked = await self.sent(phone)
                phone.send(type="result", id=asked["id"], outcome="failed", reason="x")
                self.assertEqual((await placing)[1]["number"], NUMBER)

    async def test_a_listed_client_dials_a_number_that_is_written_otherwise(self):
        phone, _ = await self.started()
        placing = asyncio.create_task(self.first.dial("0555 010 0123"))
        await self.sent(phone)
        placing.cancel()

    async def test_a_client_with_any_dials_a_number_that_is_not_listed(self):
        phone, _ = await self.started()
        placing = asyncio.create_task(self.third.dial(STRANGER))
        await self.sent(phone, STRANGER)
        placing.cancel()

    async def test_a_listed_client_dials_an_allowed_number_without_a_country_code(self):
        self.numbers.allow(SHORT)
        _, events, _, dial = await self.dialing(number=SHORT)
        self.assertEqual(dial["number"], SHORT)
        told = await events.until("dialing")
        self.assertEqual((told["number"], told["held_by"]), (SHORT, "you"))


class Never(Dialing):
    never_dial = ("+1900", "+1555010")

    async def test_no_client_dials_a_number_that_starts_as_the_host_names(self):
        phone, _ = await self.started()
        for client, number in (
            (self.first, NUMBER),
            (self.first, "0555 010 0123"),
            (self.third, NUMBER),
            (self.third, STRANGER),
            (self.third, "+1 900 555 0100"),
        ):
            with self.subTest(client=client, number=number):
                self.assertEqual(
                    await client.dial(number), (403, error("number_not_allowed"))
                )
        await self.quiet(phone)
        self.assertEqual(self.count(), 0)

    async def test_a_number_that_starts_otherwise_is_dialed(self):
        await self.dialing(self.third, "+15550200123")


class Prefixes(Dialing):
    def blocks(self, number: str) -> int:
        with contextlib.redirect_stderr(io.StringIO()):
            return cli.main(["--state-dir", str(self.state), "block", number])

    async def reaches(self, number: str, dialed: str) -> None:
        phone, _ = await self.started()
        placing = asyncio.create_task(self.third.dial(number))
        await self.sent(phone, dialed)
        placing.cancel()
        self.assertEqual(self.blocks(number), 0)
        self.assertEqual(
            await self.third.dial(number, "blocked"), (403, error("number_not_allowed"))
        )

    async def invalid(self, number: str) -> None:
        phone, _ = await self.started()
        self.assertEqual(self.blocks(number), 2)
        self.assertEqual(await self.third.dial(number), (422, error("invalid_number")))
        await self.quiet(phone)
        self.assertEqual(self.count(), 0)


class Tabled(Prefixes):
    home = Home.of("+82")

    async def test_the_national_form_is_dialed_with_the_country_code(self):
        await self.reaches("010-0000-0001", "+821000000001")

    async def test_the_0_after_the_country_code_is_refused(self):
        await self.invalid("+82 010 0000 0001")


class Kept(Prefixes):
    home = Home.of("+39")

    async def test_a_0_after_the_country_code_is_dialed(self):
        await self.reaches("+39 06 0000 0001", "+390600000001")

    async def test_no_number_without_a_plus_is_a_number_of_the_country(self):
        await self.invalid("06 0000 0001")


class Unset(Prefixes):
    home = Home("+82", "")

    async def test_the_host_knows_its_country_better_than_the_table(self):
        await self.reaches("+82 010 0000 0001", "+8201000000001")

    async def test_the_national_form_is_no_number(self):
        await self.invalid("010-0000-0001")


class Other(Prefixes):
    home = Home("+1", "1")

    async def test_the_prefix_gives_way_to_the_country_code(self):
        await self.reaches("1 555 010 0199", STRANGER)

    async def test_a_0_is_no_prefix(self):
        await self.invalid("0555 010 0199")

    async def test_a_dial_from_before_the_country_was_kept_is_the_same_by_its_number(
        self,
    ):
        self.store.do(
            lambda db: db.execute(
                "INSERT INTO dials (id, client, client_key, number, state, call, at)"
                " VALUES ('d1', 'third', 'old', '15550100199', 'placed', 'c1', 1.0)"
            )
        )
        phone, _ = await self.started()
        _, kept = await self.third.get("/v1/dials?client_key=old")
        self.assertEqual(kept["number"], "15550100199")
        self.assertEqual(await self.third.dial(kept["number"], "old"), (200, kept))
        self.assertEqual(
            await self.third.dial("15550100198", "old"),
            (409, error("idempotency_conflict")),
        )
        await self.quiet(phone)


class Repeated(Prefixes):
    home = Home("+7", "8")

    async def test_a_number_that_starts_as_the_prefix_does_is_dialed(self):
        await self.reaches("8 (812) 000-00-01", "+78120000001")

    async def test_such_a_number_is_dialed_with_its_country_code_too(self):
        await self.reaches("+7 812 000 00 01", "+78120000001")


class Long(Dialing):
    home = Home.of("+82")

    async def test_no_number_of_the_country_is_refused_by_default(self):
        await self.dialing(self.third, "+82601234567")

    async def test_a_number_that_is_too_long_with_its_country_is_refused(self):
        phone, _ = await self.started()
        self.assertEqual(
            await self.third.dial("0" + "1" * 14), (422, error("invalid_number"))
        )
        await self.quiet(phone)
        self.assertEqual(self.count(), 0)


class Limit(Dialing):
    dials_per_day = 2

    async def gets_no_answer(self, phone: Phone, key: str) -> None:
        placing = asyncio.create_task(self.third.dial(STRANGER, key))
        asked = await self.sent(phone, STRANGER)
        phone.send(type="result", id=asked["id"], outcome="executed")
        status, dial = await placing
        self.assertEqual((status, dial["state"]), (200, "unknown"))
        await asyncio.sleep(LATER_S)

    async def test_the_clients_together_dial_so_often_in_a_day(self):
        phone, _ = await self.started()
        await self.gets_no_answer(phone, "a")
        await self.gets_no_answer(phone, "b")
        for client in (self.third, self.first):
            self.assertEqual(await client.dial(NUMBER, "c"), (429, error("dial_limit")))
        await self.quiet(phone)
        status, dial = await self.third.dial(STRANGER, "a")
        self.assertEqual((status, dial["state"]), (200, "unknown"))
        self.today += DAY_S
        await self.gets_no_answer(phone, "c")

    async def test_a_dial_that_failed_does_not_count(self):
        phone, _ = await self.started()
        for key in "abc":
            placing = asyncio.create_task(self.third.dial(STRANGER, key))
            asked = await self.sent(phone, STRANGER)
            phone.send(type="result", id=asked["id"], outcome="failed", reason="x")
            status, dial = await placing
            self.assertEqual(
                (status, dial["state"], dial["reason"]), (200, "failed", "rejected")
            )
        self.assertEqual(self.count(), 0)
        await self.starts_again()
        self.assertEqual(self.count(), 0)

    def counted_on_disk(self) -> list[tuple[str, str]]:
        path = f"file:{self.state / 'state.db'}?mode=ro"
        with contextlib.closing(sqlite3.connect(path, uri=True)) as disk:
            return disk.execute(
                "SELECT id, state FROM dials WHERE at > ? AND state != 'failed'",
                (self.today - DAY_S,),
            ).fetchall()

    async def test_the_count_is_on_disk_before_the_dial_is_sent(self):
        phone, _ = await self.started()
        self.assertEqual(self.counted_on_disk(), [])
        placing = asyncio.create_task(self.third.dial(STRANGER))
        asked = await self.sent(phone, STRANGER)
        self.assertEqual(self.counted_on_disk(), [(asked["request"], "sent")])
        _, dial = await self.third.dialed(asked["request"])
        self.assertEqual(dial["state"], "sent")
        placing.cancel()


class Outcomes(Dialing):
    async def test_a_phone_that_does_not_dial_is_a_failed_dial(self):
        phone, _ = await self.started()
        placing = asyncio.create_task(self.first.dial(NUMBER))
        asked = await self.sent(phone)
        phone.send(
            type="result", id=asked["id"], outcome="failed", reason="emergency number"
        )
        status, dial = await placing
        self.assertEqual(
            (status, dial["state"], dial["reason"], dial["call"]),
            (200, "failed", "rejected", None),
        )
        self.assertEqual(await self.first.dial(NUMBER), (200, dial))
        await self.quiet(phone)

    async def test_a_dial_without_an_answer_is_unknown_and_is_not_sent_again(self):
        phone, _ = await self.started()
        placing = asyncio.create_task(self.first.dial(NUMBER))
        asked = await self.sent(phone)
        phone.send(type="result", id=asked["id"], outcome="executed")
        status, dial = await placing
        self.assertEqual((status, dial["state"], dial["call"]), (200, "unknown", None))
        self.assertEqual(await self.first.dial(NUMBER), (200, dial))
        await self.quiet(phone)

    async def test_a_dial_beside_a_call_that_no_client_sees_fails_as_busy(self):
        phone, _ = await self.started()
        phone.call("c1", "ringing", STRANGER)
        await self.said("a call rings that no client is served")
        status, dial = await self.first.dial(NUMBER)
        self.assertEqual(
            (status, dial["state"], dial["reason"]), (200, "failed", "busy")
        )
        await self.quiet(phone)

    async def test_the_call_of_an_unknown_dial_that_shows_late_is_ended(self):
        phone, _ = await self.started()
        placing = asyncio.create_task(self.first.dial(NUMBER))
        asked = await self.sent(phone)
        await asyncio.sleep(companion.DIAL_WAIT + 1)
        self.assertTrue(placing.done())
        self.shows(phone, asked, "dialing")
        await self.hung_up(phone, asked)
        self.assertEqual((await placing)[1]["state"], "unknown")
        self.assertEqual((await self.first.show("c9"))[0], 404)
        _, dial = await self.first.dialed(asked["request"])
        self.assertEqual(dial["state"], "unknown")

    async def test_a_lost_owner_makes_the_dial_unknown(self):
        phone, _ = await self.started()
        placing = asyncio.create_task(self.first.dial(NUMBER))
        await self.sent(phone)
        self.lose_the_owner()
        status, dial = await placing
        self.assertEqual((status, dial["state"]), (200, "unknown"))

    async def test_a_call_that_ends_before_the_answer_is_still_placed(self):
        phone, events = await self.started()
        placing = asyncio.create_task(self.first.dial(NUMBER))
        asked = await self.sent(phone)
        self.shows(phone, asked, "dialing")
        self.shows(phone, asked, "ended", cause="remote", ms=None)
        phone.send(type="result", id=asked["id"], outcome="executed")
        status, dial = await placing
        self.assertEqual((status, dial["state"], dial["call"]), (200, "placed", "c9"))
        self.assertEqual((await events.until("ended"))["why"], "remote")

    async def test_a_phone_whose_dialing_is_off_is_a_failed_dial(self):
        self.path.write_text(json.dumps(LINKED))
        self.assertTrue(self.owner.load())
        phone, _ = await self.started()
        status, dial = await self.first.dial(NUMBER)
        self.assertEqual(
            (status, dial["state"], dial["reason"]), (200, "failed", "not_enabled")
        )
        await self.quiet(phone)


class Lost(Dialing):
    async def dials_again(self, phone: Phone) -> None:
        placing = asyncio.create_task(self.first.dial(NUMBER, "the next"))
        asked = await self.sent(phone)
        phone.send(type="result", id=asked["id"], outcome="failed", reason="x")
        self.assertEqual((await placing)[1]["state"], "failed")

    async def comes_back(self, named: bool) -> None:
        phone, events, asked, dial = await self.dialing()
        request = asked["request"] if named else None
        phone.call("c10", "dialing", NUMBER, dialed=True, request=request)
        await self.hangs_up(phone, "c10")
        self.assertEqual(await self.call(), ("dialing", "you"))
        phone.calls()
        self.assertEqual((await events.until("ended", "c9"))["why"], "other")
        self.assertEqual(await self.first.calls(), [])
        self.assertEqual((await self.first.show("c10"))[0], 404)
        self.assertEqual(await self.first.dial(NUMBER), (200, dial | {"hold": None}))
        await self.dials_again(phone)
        await self.quiet(phone)

    async def test_a_call_that_comes_back_under_another_id_is_nobodys(self):
        await self.comes_back(named=False)

    async def test_a_second_call_with_the_name_of_a_dial_is_nobodys(self):
        await self.comes_back(named=True)

    async def test_a_list_that_drops_the_call_first_ends_the_one_that_came_back(self):
        phone, events, _, _ = await self.dialing()
        phone.close()
        phone = await self.up()
        phone.calls(described("c10", "active", NUMBER, dialed=True))
        self.assertEqual((await events.until("ended", "c9"))["why"], "other")
        await self.hangs_up(phone, "c10")
        await self.dials_again(phone)
        self.assertEqual(await self.first.calls(), [])

    async def test_a_dial_whose_call_lost_its_name_leaves_nothing_behind(self):
        phone, _ = await self.started()
        placing = asyncio.create_task(self.first.dial(NUMBER))
        await self.sent(phone)
        phone.close()
        phone = await self.up()
        phone.calls(described("c10", "dialing", NUMBER, dialed=True))
        self.assertEqual((await placing)[1]["state"], "unknown")
        await self.hangs_up(phone, "c10")
        await asyncio.sleep(LATER_S)
        await self.dials_again(phone)


class Disk(Dialing):
    async def is_told(self, id: str, state: str) -> None:
        for asked in (
            self.first.dial(NUMBER),
            self.first.get("/v1/dials?client_key=dial-key"),
            self.first.dialed(id),
        ):
            status, dial = await asked
            self.assertEqual((status, dial["id"], dial["state"]), (200, id, state))

    def state_on_disk(self, store: Store) -> list[tuple[str]]:
        return store.db.execute("SELECT state FROM dials").fetchall()

    async def test_a_dial_that_the_disk_does_not_take_is_placed_for_each_request(self):
        phone, events = await self.started()
        placing = asyncio.create_task(self.first.dial(NUMBER))
        asked = await self.sent(phone)
        self.fill_the_disk()
        self.shows(phone, asked, "dialing")
        status, dial = await asyncio.wait_for(placing, WAIT)
        self.assertEqual((status, dial["state"], dial["call"]), (200, "placed", "c9"))
        self.assertEqual((await events.until("dialing"))["held_by"], "you")
        self.write_through()
        await self.said(f"the disk did not take that dial {dial['id']} is placed")
        self.assertEqual(self.state_on_disk(self.store), [("sent",)])
        await self.is_told(dial["id"], "placed")
        self.assertEqual(self.state_on_disk(self.after_a_crash()), [("unknown",)])
        self.free_the_disk()
        self.comes_true(lambda: self.state_on_disk(self.store) == [("placed",)])
        self.assertEqual(self.state_on_disk(self.after_a_crash()), [("placed",)])
        await self.starts_again()
        await self.is_told(dial["id"], "placed")

    async def test_a_store_that_closes_writes_what_the_disk_had_refused(self):
        phone, _ = await self.started()
        placing = asyncio.create_task(self.first.dial(NUMBER))
        asked = await self.sent(phone)
        self.fill_the_disk()
        self.shows(phone, asked, "dialing")
        await placing
        await self.stop()
        await self.door.aclose()
        self.free_the_disk()
        self.store.close()
        self.assertEqual(self.state_on_disk(self.after_a_crash()), [("placed",)])

    async def test_a_dial_that_failed_counts_for_nothing_on_a_full_disk(self):
        phone, _ = await self.started()
        placing = asyncio.create_task(self.first.dial(NUMBER))
        asked = await self.sent(phone)
        self.fill_the_disk()
        phone.send(type="result", id=asked["id"], outcome="failed", reason="x")
        status, dial = await asyncio.wait_for(placing, WAIT)
        self.assertEqual((status, dial["state"]), (200, "failed"))
        await self.is_told(dial["id"], "failed")
        self.assertEqual(self.count(), 0)
        self.free_the_disk()
        placing = asyncio.create_task(self.third.dial(STRANGER, "b"))
        await self.sent(phone, STRANGER)
        self.assertEqual(self.count(), 1)
        placing.cancel()

    async def test_a_dial_that_the_disk_does_not_take_is_not_sent(self):
        phone, _ = await self.started()
        self.fill_the_disk()
        url, body = f"{self.url}/v1/dials", {"number": STRANGER, "client_key": "a"}
        async with self.third.session.post(url, json=body) as response:
            self.assertEqual(response.status, 500)
        await self.quiet(phone)
        self.free_the_disk()
        placing = asyncio.create_task(self.third.dial(STRANGER, "b"))
        await self.sent(phone, STRANGER)
        placing.cancel()


class Restart(Dialing):
    async def test_a_sent_dial_is_unknown_after_a_restart_and_is_not_sent_again(self):
        phone, _ = await self.started()
        placing = asyncio.create_task(self.first.dial(NUMBER))
        asked = await self.sent(phone)
        await self.starts_again()
        placing.cancel()
        status, dial = await self.first.dial(NUMBER)
        self.assertEqual(
            (status, dial["id"], dial["state"]), (200, asked["request"], "unknown")
        )
        await self.quiet(phone)
        self.shows(phone, asked, "dialing")
        await self.hung_up(phone, asked)

    async def test_the_call_of_a_sent_dial_that_lives_is_ended_after_a_restart(self):
        phone, _ = await self.started()
        placing = asyncio.create_task(self.first.dial(NUMBER))
        asked = await self.sent(phone)
        await self.stop()
        self.shows(phone, asked, "dialing")
        await self.starts_again()
        placing.cancel()
        await self.hung_up(phone, asked)
        _, dial = await self.first.dialed(asked["request"])
        self.assertEqual(dial["state"], "unknown")

    async def test_a_placed_call_is_ended_after_a_restart_while_it_rings(self):
        phone, _, asked, dial = await self.dialing()
        await self.starts_again()
        await self.hung_up(phone, asked)
        self.assertEqual(
            await self.first.dial(NUMBER),
            (200, dial | {"hold": None, "run": self.run}),
        )
        await self.quiet(phone)

    async def test_a_placed_call_is_ended_after_a_restart_once_it_was_picked_up(self):
        phone, _, asked = await self.picked_up()
        await self.starts_again()
        await self.hung_up(phone, asked)

    async def test_a_failed_and_an_unknown_dial_stay_as_they_are(self):
        phone, _ = await self.started()
        placing = asyncio.create_task(self.first.dial(NUMBER, "failed"))
        asked = await self.sent(phone)
        phone.send(type="result", id=asked["id"], outcome="failed", reason="x")
        _, failed = await placing
        placing = asyncio.create_task(self.first.dial(NUMBER, "unknown"))
        asked = await self.sent(phone)
        _, unknown = await placing
        await self.starts_again()
        for key, dial in (("failed", failed), ("unknown", unknown)):
            self.assertEqual(
                await self.first.dial(NUMBER, key), (200, dial | {"run": self.run})
            )
        await self.quiet(phone)


class Ringing(Dialing):
    async def test_a_call_that_still_rings_there_is_not_ended_for_its_silence(self):
        phone, _, _, _ = await self.dialing()
        await asyncio.sleep(2 * desk.REOPEN_S)
        await self.quiet(phone)
        self.assertEqual(await self.call(), ("dialing", "you"))

    async def test_the_wait_begins_when_the_other_party_picks_up(self):
        phone, events, asked = await self.picked_up()
        await asyncio.sleep(desk.REOPEN_S - 0.5)
        await self.quiet(phone)
        await asyncio.sleep(1)
        await self.hung_up(phone, asked)
        self.assertEqual((await events.until("ended"))["why"], "unattended")

    async def test_the_dialer_cancels_before_the_other_party_picks_up(self):
        phone, events, asked, _ = await self.dialing()
        ending = asyncio.create_task(self.first.end("c9"))
        await self.hung_up(phone, asked)
        self.assertEqual((await ending)[0], 200)
        self.assertEqual((await events.until("ended"))["why"], "client")

    async def test_no_other_client_ends_or_answers_the_dialed_call(self):
        phone, _, _, _ = await self.dialing()
        hold = await self.first.hold("c9")
        for asked, name in (
            (self.third.end("c9", hold), "not_held"),
            (self.third.answer("c9"), "not_ringing"),
            (self.third.decline("c9"), "not_ringing"),
        ):
            self.assertEqual(await asked, (409, error(name)))
        await self.quiet(phone)

    async def test_the_owner_ends_a_call_that_nobody_picks_up(self):
        phone, events, asked, _ = await self.dialing()
        await asyncio.sleep(RING + 1)
        await self.hung_up(phone, asked)
        self.assertEqual((await events.until("ended"))["why"], "time_limit")


class Talking(Dialing):
    async def test_the_dialer_opens_the_audio_while_it_rings_and_hears_from_the_pickup(
        self,
    ):
        link = await self.sounding()
        phone, events, asked, _ = await self.dialing()
        ws = await self.joined(self.first)
        self.shows(phone, asked, "active")
        await events.until("active")
        await self.starts(link, ws)
        await asyncio.sleep(2 * desk.REOPEN_S)
        self.assertEqual(await self.call(), ("active", "you"))

    async def test_a_dialed_call_is_taken_only_once_it_was_picked_up(self):
        link = await self.sounding()
        phone, events, asked, _ = await self.dialing()
        self.assertEqual(
            await self.second.refused_take("c9"), (409, error("not_active"))
        )
        old = await self.joined(self.first)
        self.shows(phone, asked, "active")
        await events.until("active")
        await self.starts(link, old)
        new = await self.second.take("c9")
        self.addAsyncCleanup(new.close)
        self.assertEqual(await self.closing(old), (4005, "taken"))
        await self.starts(link, new)
        self.assertEqual(await self.call(self.second), ("active", "you"))
        self.assertEqual(await self.call(), ("active", "another"))

    async def test_an_audio_that_fails_to_open_after_the_pickup_adds_no_time(self):
        await self.sounding()
        phone, events, asked, _ = await self.dialing()
        await self.opened(await self.agent(), "c9")
        opening = asyncio.create_task(self.first.refused_talk("c9"))
        await asyncio.sleep(0.1)
        self.shows(phone, asked, "active")
        await events.until("active")
        picked_up = asyncio.get_running_loop().time()
        self.assertEqual(await opening, (409, error("busy")))
        async with asyncio.timeout(4 * desk.REOPEN_S):
            while True:
                with contextlib.suppress(TimeoutError):
                    await self.hung_up(phone, asked)
                    break
        silent = asyncio.get_running_loop().time() - picked_up
        self.assertAlmostEqual(silent, desk.REOPEN_S, delta=0.05)
        self.assertEqual((await events.until("ended"))["why"], "unattended")

    async def test_the_service_ends_a_dialed_call_at_its_longest(self):
        link = await self.sounding()
        phone, events, asked = await self.picked_up()
        ws = await self.joined(self.first)
        await self.starts(link, ws)
        self.reading(ws)
        for _ in range(int(self.longest_s)):
            await link.exchange(b"\0\0")
            await asyncio.sleep(1)
        await self.hung_up(phone, asked)
        self.assertEqual((await events.until("ended"))["why"], "time_limit")


class Logged(Dialing):
    async def line(self, call: str = "c9") -> str:
        await self.said(f"call {call} audio:")
        (line,) = [line for line in self.logs if f"call {call} audio:" in line]
        return line

    async def test_a_line_says_that_the_audio_of_an_answered_call_was_open(self):
        phone, events, _, ws = await self.conversing()
        await ws.send_json({"type": "end"})
        await self.ends(phone, events, "client")
        self.assertIn(
            "the client sent 0.0 s that were not silent", await self.line("c7")
        )

    async def test_a_line_says_how_much_audio_arrived_after_the_end(self):
        read = calls.CallAudio.read
        slow, over = asyncio.Event(), asyncio.Event()
        self.addCleanup(over.set)

        async def reads_late(audio: calls.CallAudio) -> Frame | None:
            frame = await read(audio)
            if slow.is_set() and isinstance(frame, Audio):
                await over.wait()
            return frame

        self.enterContext(mock.patch.object(calls.CallAudio, "read", reads_late))
        phone, events, link, ws = await self.conversing()
        slow.set()
        await link.exchange(bytes(320))
        phone.call("c7", "ended", NUMBER, cause="remote", ms=9)
        await events.until("ended")
        over.set()
        self.assertEqual(await self.told(ws), bytes(320))
        self.assertTrue(
            (await self.line("c7")).endswith(
                "the client sent 0.0 s that were not silent,"
                " 160 samples arrived after the end with remote"
            )
        )

    async def test_a_line_says_when_the_audio_was_open_and_how_long_the_client_spoke(
        self,
    ):
        link = await self.sounding()
        phone, events, asked = await self.picked_up()
        ws = await self.joined(self.first)
        await self.starts(link, ws)
        spoken = b"\x01\x00" * (RATE // 2)
        await ws.send_bytes(spoken)
        await ws.send_bytes(bytes(len(spoken)))
        await ws.send_bytes(spoken)
        await ws.send_json({"type": "mark", "name": "said"})
        await ws.send_json({"type": "clear"})
        while await self.told(ws) != {"type": "mark", "name": "said"}:
            pass
        self.today += 60
        self.shows(phone, asked, "ended", cause="remote", ms=None)
        await events.until("ended")
        self.assertEqual(
            await self.line(),
            "INFO:puppetroid.adapter.call_service.desk:call c9 audio:"
            " opened 1970-01-12T13:46:40+00:00, closed 1970-01-12T13:47:40+00:00,"
            " the client sent 1.0 s that were not silent,"
            " 0 samples arrived after the end with remote",
        )
        self.assertFalse([line for line in self.logs if NUMBER in line])

    async def refused(self, why: str) -> None:
        phone, _ = await self.started()
        placing = asyncio.create_task(self.first.dial(NUMBER))
        asked = await self.sent(phone)
        phone.send(type="result", id=asked["id"], outcome="failed", reason=why)
        await placing

    async def test_a_line_says_why_the_phone_did_not_dial(self):
        await self.refused("emergency number")
        self.assertTrue(
            [line for line in self.logs if line.endswith("failed: emergency number")]
        )

    async def test_no_line_holds_a_number_that_the_phone_names(self):
        await self.refused(f"no route to {NUMBER}")
        self.assertEqual([line for line in self.logs if NUMBER in line], [])

    async def test_a_line_says_that_the_audio_of_a_held_call_never_opened(self):
        phone, events, asked = await self.picked_up()
        self.shows(phone, asked, "ended", cause="remote", ms=None)
        await events.until("ended")
        self.assertTrue((await self.line()).endswith("call c9 audio: never opened"))


del Timed

if __name__ == "__main__":
    unittest.main()
