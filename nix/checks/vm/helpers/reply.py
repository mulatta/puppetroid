import asyncio
import json
import sys

from puppetroid.adapter import connect


async def main(session, key, text):
    connection = await connect("test")
    target = {"session": session, "key": key, "action": 0}
    outcome = await connection.call("notifications.reply", **target, text=text)
    print(json.dumps(outcome))


asyncio.run(main(*sys.argv[1:]))
