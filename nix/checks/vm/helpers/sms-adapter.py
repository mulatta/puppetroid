import asyncio
import dataclasses
import json
import sys
import time

from puppetroid.adapter import Refused, connect
from puppetroid.adapter.sms import Cursor, follow, send

log_path, address = sys.argv[1], sys.argv[2]


def record(entry):
    with open(log_path, "a") as log:
        log.write(json.dumps(entry, ensure_ascii=False) + "\n")


async def follow_rows(connection):
    async for batch in follow(connection, Cursor()):
        for row in batch.rows:
            record({"received": time.time()} | dataclasses.asdict(row))


async def main():
    sender = await connect("texts")
    await sender.call("device.wait_ready")
    reading = asyncio.create_task(follow_rows(await connect("texts")))
    try:
        outcome = await send(sender, address, "puppetroid sent")
    except Refused as e:
        record({"refused": str(e), "at": time.time()})
    else:
        kind = type(outcome).__name__
        record({"sent": dataclasses.asdict(outcome) | {"outcome": kind}})
    await reading


asyncio.run(main())
