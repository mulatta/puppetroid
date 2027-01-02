import asyncio
import unittest
from contextlib import suppress
from unittest import mock

from bench import NUMBER, TOKENS
from line_scene import Scene

from puppetroid.call_client import exchange
from puppetroid.call_client.line import Line


class Changes(Scene):
    async def test_a_change_during_the_work_of_the_program_is_shown_next(self):
        await self.begin()
        line = await self.line()
        rings = line.ringing()
        self.assertEqual(await asyncio.wait_for(anext(rings), 5), [])
        self.shows("c7", "ringing")
        await self.until(lambda: "c7" in line._exchange.known.calls)
        shown = await asyncio.wait_for(anext(rings), 1)
        self.assertEqual([ring.number for ring in shown], [NUMBER])

    async def test_a_fault_of_the_line_ends_the_watch_of_its_rings(self):
        await self.begin()
        line = Line(self.front.url, TOKENS["first"])
        with suppress(RuntimeError):
            async with line:
                rings = line.ringing()
                await asyncio.wait_for(anext(rings), 5)
                fault = mock.patch.object(exchange, "planned", side_effect=KeyError)
                with fault, suppress(KeyError, RuntimeError):
                    async with line.dial(NUMBER):
                        pass
                with self.assertRaises(RuntimeError) as failed:
                    await asyncio.wait_for(anext(rings), 1)
                self.assertIsInstance(failed.exception.__cause__, KeyError)


if __name__ == "__main__":
    unittest.main()
