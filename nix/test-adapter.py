import asyncio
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


async def main():
    connection = await connect("test")
    await connection.call("device.wait_ready")
    await connection.call("notifications.subscribe")
    record({"subscribed": time.time()})
    holding = False
    while True:
        event = await connection.event()
        record({"received": time.time()} | event)
        if event["event"] != "posted":
            continue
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
        if not holding:
            await connection.call(
                "notifications.ack", session=event["session"], seq=event["seq"]
            )


asyncio.run(main())
