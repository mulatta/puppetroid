import asyncio
import json
import os
import socket
import sys
import time
from functools import partial
from pathlib import Path
from typing import Any

from puppetroid import companion, owner
from puppetroid.reconcile import Outcome
from puppetroid.tell import Confirm, Pair, Refuse, Want

PHONE = "/run/phone/ask.sock"
NUMBER = "+15550100123"
events: list[dict[str, Any]] = []
owners: list[owner.Owner] = []


def note(what: str, **more: Any) -> None:
    events.append({"t": time.monotonic(), "what": what, **more})
    print(json.dumps(events[-1]), flush=True)


async def phone(*op: object) -> None:
    reader, writer = await asyncio.open_unix_connection(PHONE)
    writer.write(json.dumps(op).encode() + b"\n")
    note("phone", op=op, answer=json.loads(await reader.readline()))
    writer.close()


class App:
    def __init__(self) -> None:
        self.writer: asyncio.StreamWriter | None = None
        self.codec = "MSBC"
        self.calls = 0

    async def open(self, _: str, token: str, start: companion.Start) -> socket.socket:
        ours, theirs = socket.socketpair()
        reader, self.writer = await asyncio.open_connection(sock=theirs)
        self.say(
            type="hello",
            token=token,
            session="s1",
            version=companion.VERSION,
            dropped=0,
        )
        self.say(type="keys", keys=[], last=True)
        self.say(type="calls", calls=[])
        self.serving = asyncio.create_task(self.serve(reader))
        return ours

    def say(self, **message: Any) -> None:
        assert self.writer is not None
        self.writer.write(json.dumps(message).encode() + b"\n")

    def tell(self, state: str, **more: Any) -> None:
        self.say(
            type="call",
            call=f"c{self.calls}",
            state=state,
            number=NUMBER,
            dialed=False,
            app=False,
            **more,
        )

    def ring(self, codec: str) -> None:
        self.codec = codec
        self.calls += 1
        self.tell("ringing")

    async def serve(self, reader: asyncio.StreamReader) -> None:
        while line := await reader.readline():
            message = json.loads(line)
            if message["type"] == "ping":
                self.say(type="pong")
            elif message["type"] == "answer":
                self.say(type="result", id=message["id"], outcome="executed")
                self.tell("active")
                await phone("call", self.codec)
            elif message["type"] == "end":
                self.say(type="result", id=message["id"], outcome="executed")
                await phone("hang_up")
                self.tell("ended", cause="host", ms=1000)
                note("ended by the owner")

    async def hang_up(self) -> None:
        await phone("hang_up")
        self.tell("ended", cause="remote", ms=1000)


async def control(app: App) -> None:
    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        op, *args = json.loads(await reader.readline())
        link = owners[0].audio_links["phone"]
        answer: object = None
        match op:
            case "want":
                link.want(Want(args[0]))
            case "pair":
                answer = link.ask(Pair(args[0]))
            case "confirm":
                answer = link.ask(Confirm(args[0]))
            case "refuse":
                answer = link.ask(Refuse(args[0]))
            case "ring":
                app.ring(args[0])
            case "hang_up":
                await app.hang_up()
            case "events":
                answer = events
            case "link" if link.helper is not None:
                answer = {
                    "state": link.helper.moved.state.value,
                    "why": link.helper.moved.why,
                    "passkey": link.helper.passkey,
                    "bonded": link.helper.ends is not None
                    and link.helper.ends.phone is not None,
                }
        writer.write(json.dumps({"ok": answer}).encode() + b"\n")
        writer.close()

    await asyncio.start_unix_server(serve, "/run/puppetroid/ask.sock")


async def watch() -> None:
    said = None
    while True:
        links = owners[0].audio_links if owners else {}
        helper = links["phone"].helper if links else None
        state = helper.moved.state.value if helper is not None else None
        if state != said:
            said = state
            note("link", state=state)
        await asyncio.sleep(0.005)


async def main() -> int:
    app = App()

    def create(*args: Any, **kwargs: Any) -> owner.Owner:
        owners.append(real(*args, **kwargs))
        return owners[0]

    real = partial(
        owner.Owner,
        run=lambda *_: Outcome([]),
        open_link=app.open,
        boot=lambda _: None,
    )
    serial = Path(os.environ["CREDENTIALS_DIRECTORY"], "serial-phone").read_text()
    setattr(owner, "Owner", create)  # noqa: B010
    setattr(owner, "parse_devices", lambda _: {serial: "device"})  # noqa: B010
    await control(app)
    watching = asyncio.create_task(watch())
    config = Path("/etc/puppetroid/config.json")
    try:
        return await owner.serve(config, 300, "puppetroid-adapters")
    finally:
        watching.cancel()


sys.exit(asyncio.run(main()))
