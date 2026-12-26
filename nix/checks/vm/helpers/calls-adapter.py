import asyncio
import dataclasses
import json
import sys
import time
from pathlib import Path

from puppetroid.adapter import Refused, connect
from puppetroid.adapter.calls import (
    CallAudio,
    Dialed,
    answer,
    any_event,
    audio,
    dial,
    end,
    new_request,
    subscribe,
)

OPS = {"answer": answer, "end": end}


def show(**entry):
    print(json.dumps({"time": time.time(), **entry}), flush=True)


async def main():
    connection = await connect(sys.argv[2] if len(sys.argv) > 2 else "agent")
    show(op="hello")
    await connection.call("device.wait_ready")
    show(op="device.wait_ready")
    await subscribe(connection)
    show(op="call.subscribe")
    call = ""
    for step, *args in json.loads(sys.argv[1]):
        if step == "expect":
            told = await any_event(connection)
            kind = type(told).__name__.lower()
            show(event=kind, **dataclasses.asdict(told))
            if kind != args[0]:
                sys.exit(f"expected {args[0]}, got {kind}")
            call = told.call
        elif step == "listen":
            stream = await audio(connection, call)
            if not isinstance(stream, CallAudio):
                sys.exit(f"cannot listen: {stream}")
            show(op="call.audio", call=call)
            while await stream.read() is not None:
                pass
            await stream.close()
        elif step == "until":
            while not Path(args[0]).exists():
                await asyncio.sleep(0.1)
        else:
            sent = time.time()
            try:
                if step == "dial":
                    outcome = await dial(connection, args[0], new_request())
                    if isinstance(outcome, Dialed):
                        call = outcome.call
                else:
                    outcome = await OPS[step](connection, call)
            except Refused as e:
                show(op=f"call.{step}", sent=sent, refused=str(e))
                continue
            show(
                op=f"call.{step}",
                sent=sent,
                outcome=type(outcome).__name__.lower(),
                **dataclasses.asdict(outcome),
            )


asyncio.run(main())
