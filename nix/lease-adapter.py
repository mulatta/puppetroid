import asyncio
import json
import sys
import time

from puppetroid.adapter import Refused, connect


def show(op, **answer):
    print(json.dumps({"op": op, "time": time.time(), **answer}), flush=True)


async def main():
    connection = await connect("test")
    show("hello", ok=True, result={"device": connection.device})
    for op, args in json.loads(sys.argv[1]):
        if op == "sleep":
            await asyncio.sleep(args)
            continue
        try:
            show(op, ok=True, result=await connection.call(op, **args))
        except Refused as e:
            show(op, ok=False, error=str(e))


asyncio.run(main())
