import json
import socket
import sys
import time
from pathlib import Path

log_path, test_package = sys.argv[1], sys.argv[2]
connection = socket.socket(socket.AF_UNIX)
connection.connect("/run/puppetroid/owner.sock")
stream = connection.makefile("rwb")
backlog = []
restarted = Path(log_path).exists()
holding = False
counter = 0


def call(op, **args):
    global counter
    counter += 1
    stream.write(json.dumps({"id": counter, "op": op, "args": args}).encode() + b"\n")
    stream.flush()
    while True:
        message = json.loads(stream.readline())
        if "event" in message:
            backlog.append(message)
        elif message["id"] == counter:
            if not message["ok"]:
                raise SystemExit(message["error"])
            return message["result"]


def record(entry):
    with open(log_path, "a") as log:
        log.write(json.dumps(entry, ensure_ascii=False) + "\n")


call("hello", adapter="test", protocol=1)
call("device.wait_ready")
call("notifications.subscribe")
record({"subscribed": time.time()})
while True:
    event = backlog.pop(0) if backlog else json.loads(stream.readline())
    record({"received": time.time()} | event)
    if event["event"] != "posted":
        continue
    if event["package"] == test_package:
        target = {"session": event["session"], "key": event["key"]}
        for action in event["actions"]:
            if action["inputs"]:
                result = call(
                    "notifications.reply",
                    **target,
                    action=action["index"],
                    text="답장 확인",
                )
                record({"reply": result})
            else:
                result = call("notifications.act", **target, action=action["index"])
                record({"act": result})
    if event["text"] == "keep-1" and not restarted:
        holding = True
    if not holding:
        call("notifications.ack", session=event["session"], seq=event["seq"])
