import asyncio
import unittest

from fakescreen import PACKAGE
from test_grants import APP_SHOWN, OTHER, SETTINGS, Granted

from puppetroid.adapter import Connection, Refused, connect
from puppetroid.adapter.screen import Failed

WAIT = 5


class Macro(Granted):
    async def phone_of(self, name: str = "macros") -> Connection:
        self.users.connect_as(name)
        phone = await asyncio.wait_for(connect(name, self.socket), WAIT)
        self.addAsyncCleanup(phone.close)
        return phone

    def leases(self) -> list[tuple[str | None, str | None]]:
        return [
            (lease.get("grant"), lease.get("why"))
            for lease in self.recorded.records("lease")
        ]

    async def test_a_macro_runs_in_a_lease_of_its_grant(self):
        phone = await self.phone_of()
        async with phone.screen("send") as d:
            await d.app_start(PACKAGE)
            await d(resourceId="field").set_text("달걀")
            await d(resourceId="send").click()
            [row] = await d(resourceId="list").nodes()
            self.assertEqual(row["text"], "우유")
        await self.owner.settle()
        self.assertEqual(self.written(), ["am start", "setText", "click"])
        self.assertEqual(
            self.leases(), [("send", None), (None, "the lease was closed")]
        )

    async def test_a_tap_that_the_grant_lacks_is_refused_with_the_owners_words(self):
        phone = await self.phone_of()
        with self.assertRaises(Refused) as refused:
            async with phone.screen("watch") as d:
                await d(resourceId="send").click()
        self.assertEqual(
            str(refused.exception), "adapter 'macros' has no grant for input.tap"
        )
        await self.owner.settle()
        self.assertEqual(self.leases()[-1], (None, "the lease was closed"))
        self.assertEqual(self.written(), [])

    async def test_an_app_behind_another_fails_with_the_reason(self):
        self.show(SETTINGS, OTHER)
        phone = await self.phone_of()
        async with phone.screen("send") as d:
            for act in (lambda: d.press("back"), lambda: d.info, lambda: d.last_toast):
                with self.assertRaises(Failed) as failed:
                    await act()
                self.assertEqual(failed.exception.reason, "outside_grant")
            self.show(APP_SHOWN, PACKAGE)
            self.assertEqual(await d.app_current(), {"package": PACKAGE})

    async def test_an_error_inside_the_block_closes_the_lease_and_comes_out(self):
        phone = await self.phone_of()
        with self.assertRaisesRegex(ZeroDivisionError, "own"):
            async with phone.screen("send") as d:
                await d(resourceId="send").click()
                raise ZeroDivisionError("the adapter's own")
        await self.owner.settle()
        self.assertEqual(self.leases()[-1], (None, "the lease was closed"))
        async with phone.screen("send", wait=0):
            pass

    async def test_a_cancelled_block_closes_the_lease(self):
        phone = await self.phone_of()
        inside = asyncio.Event()

        async def macro() -> None:
            async with phone.screen("send"):
                inside.set()
                await asyncio.sleep(WAIT)

        task = asyncio.create_task(macro())
        await asyncio.wait_for(inside.wait(), WAIT)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        await self.owner.settle()
        self.assertEqual(self.owner.turns["phone"].leases(), [])

    async def test_a_macro_that_stops_waiting_for_the_phone_gets_no_lease(self):
        holder = await self.leased()
        phone = await self.phone_of()
        with self.assertRaises(TimeoutError):
            async with asyncio.timeout(0.1), phone.screen("send"):
                self.fail("the lease opened beside another")
        await self.until(lambda: len(self.owner.turns["phone"].leases()) == 1)
        await holder.call("lease.close")
        await self.owner.settle()
        self.assertEqual(self.owner.turns["phone"].leases(), [])

    async def test_a_macro_may_ask_not_to_wait_for_another_party(self):
        holder = await self.leased()
        phone = await self.phone_of()
        with self.assertRaises(Refused) as refused:
            async with phone.screen("send", unless_in_use=True):
                self.fail("the lease opened beside another")
        self.assertEqual(refused.exception.reason, "screen_in_use")
        await holder.call("lease.close")
        async with phone.screen("send", unless_in_use=True):
            pass

    async def test_macros_of_one_adapter_take_turns(self):
        phone = await self.phone_of()
        order: list[str] = []

        async def macro(name: str) -> None:
            async with phone.screen("send"):
                order.append(f"{name} in")
                await asyncio.sleep(0.05)
                order.append(f"{name} out")

        await asyncio.wait_for(asyncio.gather(macro("a"), macro("b")), WAIT)
        self.assertEqual(order, ["a in", "a out", "b in", "b out"])

    async def test_the_lease_lasts_as_long_as_it_is_asked_to(self):
        phone = await self.phone_of()
        async with phone.screen("send", timeout=7):
            self.assertEqual(self.recorded.records("lease")[-1]["timeout"], 7)
        with self.assertRaisesRegex(Refused, "60 s"):
            async with phone.screen("send", timeout=61):
                self.fail("the lease opened")

    async def test_a_lease_that_ended_early_shows_the_owners_error(self):
        phone = await self.phone_of()
        with self.assertRaisesRegex(Refused, "timed out"):
            async with phone.screen("send") as d:
                [lease] = self.owner.turns["phone"].leases()
                self.owner.end_lease(lease, "the lease timed out")
                await d.nodes()

    async def test_an_adapter_with_the_whole_screen_has_no_macro(self):
        phone = await self.phone_of("test")
        with self.assertRaisesRegex(Refused, "grant is for an adapter with grants"):
            async with phone.screen("send"):
                self.fail("the lease opened")


if __name__ == "__main__":
    unittest.main()
