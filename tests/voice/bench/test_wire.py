import asyncio
import unittest

from aiohttp import ClientSession, WSMsgType, web
from wire import Frames, Hop

HEAD = b"GET /audio HTTP/1.1\r\nUpgrade: websocket\r\n\r\n"


class FramesTest(unittest.TestCase):
    def test_a_masked_frame_cut_at_any_byte(self):
        data = HEAD + b"\x82\x84\x01\x02\x03\x04" + b"\x00\x00\x00\x00" + b"\x81\x02hi"
        for cut in range(len(data)):
            with self.subTest(cut=cut):
                frames = Frames()
                self.assertEqual(
                    [*frames.feed(data[:cut]), *frames.feed(data[cut:])],
                    [(2, b"\x01\x02\x03\x04"), (1, b"hi")],
                )

    def test_the_two_longer_sizes(self):
        for head, size in (
            (b"\x82\x7e\x01\x00", 256),
            (b"\x82\x7f\0\0\0\0\0\x01\0\0", 65536),
        ):
            with self.subTest(size=size):
                self.assertEqual(
                    list(Frames().feed(HEAD + head + bytes(size))), [(2, bytes(size))]
                )

    def test_a_request_that_is_no_websocket_has_no_frames(self):
        plain = b"GET /v1/events HTTP/1.1\r\n\r\n" + b"\x82\x02hi"
        self.assertEqual(list(Frames().feed(plain)), [])


class HopTest(unittest.IsolatedAsyncioTestCase):
    async def test_both_ways_are_late_and_seen(self):
        async def echo(request: web.Request) -> web.WebSocketResponse:
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            async for message in ws:
                await ws.send_bytes(message.data + b"!")
            return ws

        app = web.Application()
        app.router.add_get("/audio", echo)
        runner = web.AppRunner(app)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        await web.TCPSite(runner, "127.0.0.1", 0).start()

        seen: list[tuple[str, bytes]] = []
        hop = Hop(
            runner.addresses[0][1],
            delay_ms=20,
            jitter_ms=5,
            seed=1,
            sent=lambda kind, data: seen.append(("sent", data)),
            given=lambda kind, data: seen.append(("given", data)),
        )
        loop = asyncio.get_running_loop()
        async with hop.open() as port, ClientSession() as session:
            url = f"http://127.0.0.1:{port}/audio"
            async with session.ws_connect(url) as ws:
                before = loop.time()
                await ws.send_bytes(b"one")
                await ws.send_bytes(b"two")
                one, two = await ws.receive(), await ws.receive()
                self.assertGreaterEqual(loop.time() - before, 0.04)
        self.assertEqual((one.type, one.data), (WSMsgType.BINARY, b"one!"))
        self.assertEqual(two.data, b"two!")
        self.assertEqual(
            [data for way, data in seen if way == "sent"], [b"one", b"two"]
        )
        self.assertEqual(
            [data for way, data in seen if way == "given"], [b"one!", b"two!"]
        )


if __name__ == "__main__":
    unittest.main()
