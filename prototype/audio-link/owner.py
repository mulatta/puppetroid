import asyncio
import json
import math
import struct
import sys
import time
from pathlib import Path

from puppetroid.adapter import frames

TELL = 6
HEARD = Path("/run/owner/heard.raw")


class Owner:
    def __init__(self):
        self.wire = None
        self.events = []
        self.heard = bytearray()
        self.got = 0
        self.rate = 0
        self.play = True
        self.phase = 0

    def note(self, what, **more):
        self.events.append({"t": time.monotonic(), "what": what, **more})
        print(json.dumps(self.events[-1]), flush=True)

    def tone(self, size):
        n = size // 2
        out = struct.pack(
            f"<{n}h",
            *(
                int(12000 * math.sin(2 * math.pi * 440 * (self.phase + i) / self.rate))
                for i in range(n)
            ),
        )
        self.phase += n
        return out

    async def helper(self, reader, writer):
        self.wire = writer
        self.note("helper connected")
        try:
            while True:
                kind, size = frames.HEADER.unpack(await reader.readexactly(3))
                data = await reader.readexactly(size)
                if kind == TELL:
                    self.note("told", **json.loads(data))
                elif kind == frames.START:
                    self.rate = json.loads(data)["rate"]
                    self.heard.clear()
                    self.got = 0
                    self.note("start", rate=self.rate)
                elif kind == frames.STOP:
                    HEARD.write_bytes(self.heard)
                    self.note("stop", bytes=self.got)
                elif kind == frames.AUDIO:
                    if not self.got:
                        self.note("first audio", size=size)
                    self.got += size
                    self.heard += data
                    writer.write(
                        frames.encode(
                            frames.Audio(self.tone(size) if self.play else bytes(size))
                        )
                    )
        except asyncio.IncompleteReadError:
            self.note("helper gone")
            self.wire = None

    async def ask(self, reader, writer):
        op, *args = json.loads(await reader.readline())
        reply = None
        if op == "tell":
            data = json.dumps(args[0]).encode()
            self.wire.write(frames.HEADER.pack(TELL, len(data)) + data)
        elif op == "events":
            reply = self.events
        elif op == "play":
            self.play = args[0]
            self.note("play", on=args[0])
            reply = self.events[-1]["t"]
        elif op == "got":
            reply = self.got
        writer.write(json.dumps({"ok": reply}).encode() + b"\n")
        writer.close()


async def main():
    o = Owner()
    await asyncio.start_unix_server(o.helper, sys.argv[1])
    await asyncio.start_unix_server(o.ask, "/run/owner/ask.sock")
    await asyncio.Event().wait()


asyncio.run(main())
