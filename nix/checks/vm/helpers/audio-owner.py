import asyncio
import json
import os
import socket
import sys
import time
from functools import partial
from pathlib import Path
from types import MappingProxyType
from typing import Any

from puppetroid import companion, helper, owner
from puppetroid.adapter.frames import Tell
from puppetroid.bond import Bonds, Policy
from puppetroid.reconcile import Outcome
from puppetroid.tell import Confirm, Pair, Refuse, Want

PHONE = "/run/phone/ask.sock"
NUMBER = "+15550100123"
events: list[dict[str, Any]] = []
owners: list[owner.Owner] = []
listed: Bonds | None = None


def note(what: str, **more: Any) -> None:
    events.append({"t": time.monotonic(), "what": what, **more})
    print(json.dumps(events[-1]), flush=True)


async def phone(*op: object) -> dict[str, Any]:
    reader, writer = await asyncio.open_unix_connection(PHONE)
    writer.write(json.dumps(op).encode() + b"\n")
    answer = json.loads(await reader.readline())
    writer.close()
    if op != ("bonds",):
        note("phone", op=op, answer=answer)
    return answer


def observe(*_: object) -> Outcome:
    global listed
    if Path(PHONE).exists():
        address, devices = asyncio.run(phone("bonds"))["ok"]
        policies = MappingProxyType(dict.fromkeys(devices, Policy.FORBIDDEN))
        listed = Bonds(address, frozenset(devices), policies)
    return Outcome([], bonds=listed)


class NoUi(owner.Uiautomator):
    def stop(self) -> None:
        pass


class App:
    def __init__(self) -> None:
        self.writer: asyncio.StreamWriter | None = None
        self.codec = "MSBC"
        self.calls = 0
        self.dials = False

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

    def dial(self, dials: bool) -> None:
        if dials != self.dials:
            self.dials = dials
            self.say(
                type="call",
                call="dialed",
                state="dialing" if dials else "ended",
                number=NUMBER,
                dialed=True,
                app=True,
                **({} if dials else {"cause": "other", "ms": None}),
            )

    def ring(self, codec: str) -> None:
        self.dial(False)
        self.codec = codec
        self.calls += 1
        self.tell("ringing")

    async def serve(self, reader: asyncio.StreamReader) -> None:
        while line := await reader.readline():
            message = json.loads(line)
            if message["type"] == "ping":
                self.say(type="pong")
            elif message["type"] == "answer":
                note("answered")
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
                app.dial(Want(args[0]) is Want.DOWN)
            case "observe":
                await owners[0].reconcile_now("phone")
                answer = link.bonded()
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


def told(link: helper.AudioLink, said: Tell) -> None:
    before = link.helper.moved.state if link.helper is not None else None
    hears(link, said)
    if link.helper is not None and link.helper.moved.state is not before:
        note("link", state=link.helper.moved.state.value)


hears = helper.AudioLink.told


async def main() -> int:
    app = App()

    def create(*args: Any, **kwargs: Any) -> owner.Owner:
        owners.append(real(*args, **kwargs))
        return owners[0]

    real = partial(
        owner.Owner,
        run=observe,
        server=NoUi,
        open_link=app.open,
        boot=lambda _: None,
    )
    serial = Path(os.environ["CREDENTIALS_DIRECTORY"], "serial-phone").read_text()
    setattr(owner, "Owner", create)  # noqa: B010
    setattr(helper.AudioLink, "told", told)  # noqa: B010
    setattr(owner, "parse_devices", lambda _: {serial: "device"})  # noqa: B010
    await control(app)
    config = Path("/etc/puppetroid/config.json")
    return await owner.serve(config, 300, "puppetroid-adapters")


sys.exit(asyncio.run(main()))
