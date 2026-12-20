import asyncio
import hashlib
import json
import sys
import time
from pathlib import Path

from puppetroid.adapter import connect

log_path, test_package = sys.argv[1], sys.argv[2]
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
    connection = await connect("test")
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
                if action["inputs"]:
                    result = await connection.call(
                        "notifications.reply",
                        **target,
                        action=action["index"],
                        text="답장 확인",
                    )
                    record({"reply": result})
                else:
                    result = await connection.call(
                        "notifications.act", **target, action=action["index"]
                    )
                    record({"act": result})
        if event["text"] == "keep-1" and not restarted:
            holding = True
        if not holding and not unread:
            await connection.call(
                "notifications.ack", session=event["session"], seq=event["seq"]
            )


asyncio.run(main())
