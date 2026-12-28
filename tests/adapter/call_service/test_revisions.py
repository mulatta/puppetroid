import unittest
from typing import Any
from unittest import mock

from bench import NUMBER, STRANGER, WITHDRAWN, Phone, Service, call, error

from puppetroid.adapter.call_service import api, desk

NOT_FOUND = (404, error("not_found", call=None))


def pair(shown: dict[str, Any]) -> tuple[int, int]:
    return shown["run"], shown["rev"]


class Counted(Service):
    async def test_each_change_takes_the_next_number_of_one_counter(self):
        phone, events = await self.started()
        self.assertEqual(events.listing, {"run": self.run, "rev": 0, "calls": []})
        phone.call("c1", "ringing", NUMBER)
        phone.call("c2", "ringing", NUMBER)
        phone.call("c1", "active", NUMBER)
        phone.call("c2", "ended", NUMBER, cause="remote", ms=None)
        told = [await events.next() for _ in range(4)]
        self.assertEqual(
            [(one["id"], one["rev"]) for one in told],
            [("c1", 1), ("c2", 2), ("c1", 3), ("c2", 4)],
        )
        self.assertEqual({one["run"] for one in told}, {self.run})

    async def test_a_list_an_error_and_a_call_show_the_pair_of_their_moment(self):
        phone, events = await self.ringing()
        phone.call("c8", "ringing", NUMBER)
        await events.until("ringing", "c8")
        _, listing = await self.first.get("/v1/calls")
        self.assertEqual(
            (listing["rev"], [c["rev"] for c in listing["calls"]]), (2, [1, 2])
        )
        self.assertEqual((await self.first.show("c7"))[1]["rev"], 1)
        _, missing = await self.first.show("c9")
        self.assertEqual(pair(missing), (self.run, 2))
        _, refused = await self.first.end(hold="no hold")
        self.assertEqual((refused["rev"], refused["call"]["rev"]), (2, 1))
        _, refused = await self.first.get("/v1/other")
        self.assertEqual(pair(refused), (self.run, 2))

    async def test_nothing_is_counted_that_no_client_can_see(self):
        phone, events = await self.started()
        phone.call("c8", "ringing", STRANGER)
        phone.call("c8", "ended", STRANGER, cause="remote", ms=None)
        phone.call("c7", "ringing", NUMBER)
        self.assertEqual((await events.next())["rev"], 1)


class Noticed(Service):
    async def several(self) -> tuple[Phone, Any]:
        phone, events = await self.started()
        for id in ("c1", "c2"):
            phone.call(id, "ringing", NUMBER)
            await events.until("ringing", id)
        return phone, events

    async def test_a_list_notices_each_call_with_a_number_of_its_own(self):
        _, events = await self.several()
        self.numbers.deny(NUMBER)
        self.assertEqual(
            (await self.first.get("/v1/calls"))[1],
            {"run": self.run, "rev": 4, "calls": []},
        )
        told = [await events.next() for _ in range(2)]
        self.assertEqual([one["state"] for one in told], ["withdrawn"] * 2)
        self.assertEqual(
            [(one["id"], one["rev"]) for one in told], [("c1", 3), ("c2", 4)]
        )

    async def test_a_request_notices_the_call_that_it_names_alone(self):
        _, events = await self.several()
        self.numbers.deny(NUMBER)
        self.assertEqual(await self.first.show("c2"), NOT_FOUND)
        self.assertEqual(await events.next(), WITHDRAWN | {"id": "c2", "rev": 3})
        self.assertEqual((await self.first.show("c1"))[1]["rev"], 4)
        self.assertEqual(await events.next(), WITHDRAWN | {"id": "c1", "rev": 4})

    async def test_what_changes_nothing_to_see_takes_no_number(self):
        _, _ = await self.ringing()
        self.numbers.allow(NUMBER)
        for _ in range(2):
            self.assertEqual((await self.first.show())[1]["rev"], 1)

    async def test_a_stream_hears_of_no_call_that_it_was_never_shown(self):
        phone, events = await self.ringing()
        self.numbers.deny(NUMBER)
        late = await self.follow(self.second)
        self.assertEqual((late.listing["rev"], late.listing["calls"]), (2, []))
        self.assertEqual((await events.next())["state"], "withdrawn")
        phone.call("c7", "active", NUMBER)
        phone.call("c7", "ended", NUMBER, cause="remote", ms=9)
        await self.said("call c7 ended")
        self.numbers.allow(NUMBER)
        phone.call("c8", "ringing", NUMBER)
        for each in (events, late):
            self.assertEqual((await each.next())["id"], "c8")

    async def test_a_call_that_is_over_is_noticed_too(self):
        phone, events = await self.ringing()
        phone.call("c7", "ended", NUMBER, cause="remote", ms=None)
        ended = await events.until("ended")
        self.numbers.deny(NUMBER)
        self.assertEqual(await self.first.show(), NOT_FOUND)
        self.assertEqual(await events.next(), WITHDRAWN | {"rev": ended["rev"] + 1})
        self.numbers.allow(NUMBER)
        again = (200, call("ended", why="remote") | {"rev": ended["rev"] + 2})
        self.assertEqual(await self.first.show(), again)
        self.assertEqual(await events.next(), again[1])


class Streams(Service):
    async def test_an_event_shows_the_call_as_it_was_when_it_was_made(self):
        phone, events = await self.ringing()
        with self.desk.watch("second") as (listing, unread):
            self.assertEqual([one.rev for one in listing.calls], [1])
            phone.call("c7", "active", NUMBER)
            await events.until("active")
            self.numbers.deny(NUMBER)
            await self.first.show()
            made = [unread.get_nowait() for _ in range(unread.qsize())]
        self.assertEqual(
            [(one.rev, one.state, one.number) for one in made if one],
            [(2, "active", NUMBER), (3, "withdrawn", None)],
        )

    async def test_the_first_event_does_not_count_as_one_that_waits(self):
        phone, events = await self.started()
        for id in ("c1", "c2", "c3"):
            phone.call(id, "ringing", NUMBER)
            await events.until("ringing", id)
        with (
            mock.patch.object(desk, "MAX_NEWS", 1),
            self.desk.watch("first") as (listing, unread),
        ):
            self.assertEqual([one.id for one in listing.calls], ["c1", "c2", "c3"])
            self.assertEqual(unread.qsize(), 0)
            for state in ("active", "ended"):
                phone.call("c1", state, NUMBER, cause="remote", ms=1)
                await events.until(state)
            made = [unread.get_nowait() for _ in range(unread.qsize())]
        self.assertEqual([one and one.state for one in made], ["active", None])

    async def test_a_silent_stream_brings_a_comment(self):
        self.enterContext(mock.patch.object(api, "KEEPALIVE_S", 0.05))
        await self.ringing()
        async with self.first.session.get(f"{self.url}/v1/events") as response:
            await response.content.readuntil(b"\n\n")
            self.assertEqual(
                await response.content.readuntil(b"\n\n"), b": keep-alive\n\n"
            )

    async def test_the_changes_of_many_calls_reach_each_stream_in_their_order(self):
        phone, events = await self.started()
        others = await self.follow(self.second)
        ids = [f"c{n}" for n in range(20)]
        for id in ids:
            phone.call(id, "ringing", NUMBER)
        for id in reversed(ids):
            phone.call(id, "ended", NUMBER, cause="remote", ms=None)
        for each in (events, others):
            revs = [(await each.next())["rev"] for _ in range(40)]
            self.assertEqual(revs, list(range(1, 41)))


class Forgotten(Service):
    async def test_a_stream_hears_that_a_call_is_hidden_after_another_was_forgotten(
        self,
    ):
        self.enterContext(mock.patch.object(desk, "KEPT", 1))
        phone, events = await self.started()
        for id in ("c1", "c2"):
            phone.call(id, "ringing", NUMBER)
            phone.call(id, "ended", NUMBER, cause="remote", ms=None)
            await events.until("ended", id)
        self.numbers.deny(NUMBER)
        self.assertEqual(await self.first.show("c1"), NOT_FOUND)
        self.assertEqual(await self.first.calls(), [])
        self.assertEqual((await events.next())["id"], "c2")

    async def test_the_oldest_is_forgotten_as_one_more_call_ends(self):
        self.enterContext(mock.patch.object(desk, "KEPT", 2))
        phone, events = await self.started()
        for id in ("c1", "c2"):
            phone.call(id, "ringing", NUMBER)
            phone.call(id, "ended", NUMBER, cause="remote", ms=None)
            await events.until("ended", id)
        self.assertEqual((await self.first.show("c1"))[0], 200)
        phone.call("c3", "ringing", NUMBER)
        await events.until("ringing", "c3")
        self.assertEqual((await self.first.show("c1"))[0], 200)
        phone.call("c3", "ended", NUMBER, cause="remote", ms=None)
        last = await events.until("ended", "c3")
        status, missing = await self.first.show("c1")
        self.assertEqual((status, pair(missing)), (404, pair(last)))
        self.assertEqual((await self.first.show("c2"))[0], 200)


del Service

if __name__ == "__main__":
    unittest.main()
