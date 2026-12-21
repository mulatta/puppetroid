import asyncio
import hashlib
import json
import sys
import time
from pathlib import Path

from puppetroid.adapter import Refused, connect

log_path, test_package, *named = sys.argv[1:]
name, text = named or ("test", "답장 확인")
restarted = Path(log_path).exists()


def record(entry):
    with open(log_path, "a") as log:
        log.write(json.dumps(entry, ensure_ascii=False) + "\n")


def ready(posted):
    files = [message.get("media") for message in posted["messages"]]
    return [file for file in files if file and file["state"] == "ready"]


async def read(connection, posted):
    at = posted["session"], posted["seq"]
    for file in ready(posted):
        data = await connection.media(*at, file)
        digest = hashlib.sha256(data).hexdigest()
        read = {"key": posted["key"], "size": len(data), "sha256": digest}
        record({"media": read | {"read": time.time()}})
    await connection.call("notifications.ack", session=at[0], seq=at[1])


def counted(call):
    async def counting(op, **args):
        record({"called": op})
        return await call(op, **args)

    return counting


async def main():
    record({"called": "hello"})
    connection = await connect(name)
    connection.call = counted(connection.call)
    await connection.call("device.wait_ready")
    await connection.call("notifications.subscribe")
    record({"subscribed": time.time()})
    holding = False
    unread = {}
    while True:
        event = await connection.event()
        record({"received": time.time()} | event)
        if event["event"] == "removed" and event["key"] in unread:
            await read(connection, unread.pop(event["key"]))
        if event["event"] != "posted":
            continue
        if ready(event):
            unread[event["key"]] = event
        if event["package"] == test_package:
            target = {"session": event["session"], "key": event["key"]}
            for action in event["actions"]:
                kind, op, args = (
                    ("reply", "notifications.reply", {"text": text})
                    if action["inputs"]
                    else ("act", "notifications.act", {})
                )
                try:
                    result = await connection.call(
                        op, **target, action=action["index"], **args
                    )
                except Refused as e:
                    record({"refused": str(e), "op": op})
                else:
                    record({kind: result})
        if event["text"] == "keep-1" and not restarted:
            holding = True
        if not holding and not unread:
            await connection.call(
                "notifications.ack", session=event["session"], seq=event["seq"]
            )


asyncio.run(main())
