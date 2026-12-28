import asyncio
import hashlib
import io
import json
import random
import sys
import time

from puppetroid.adapter import Refused, connect
from puppetroid.adapter.screen import Device


def show(op, **answer):
    print(json.dumps({"op": op, "time": time.time(), **answer}), flush=True)


STATE = """
dumpsys activity activities | grep ResumedActivity
dumpsys window | grep -E 'mCurrentFocus|mFocusedApp|imeLayeringTarget'
dumpsys input_method | grep mInputShown
dumpsys window InputMethod | grep -E 'mHasSurface|isOnScreen'
"""


async def answer(connection, op, args):
    try:
        return {"ok": True, "result": await connection.call(op, **args)}
    except Refused as e:
        return {"ok": False, "error": str(e)}


async def put(connection, file, size):
    data = random.Random(size).randbytes(size)
    started = time.monotonic()
    await Device(connection.call).put_file(file, io.BytesIO(data))
    return {
        "seconds": time.monotonic() - started,
        "sha256": hashlib.sha256(data).hexdigest(),
    }


async def main():
    connection = await connect(sys.argv[1])
    show("hello", ok=True, result={"device": connection.device})
    for op, args, *want in json.loads(sys.argv[2]):
        if op == "sleep":
            await asyncio.sleep(args)
            continue
        if op == "put":
            show(op, **await put(connection, **args))
            continue
        got = await answer(connection, op, args)
        show(op, **got)
        if not want or got["ok"] and want[0].items() <= got["result"].items():
            continue
        show("unexpected", step=[op, args], want=want[0], got=got)
        for op, args in (
            ("screen.read", {"all": True}),
            ("test.shell", {"script": STATE}),
        ):
            show(op, **await answer(connection, op, args))
        break


asyncio.run(main())
