import json
import socket
import sys
import time

connection = socket.socket(socket.AF_UNIX)
connection.connect("/run/puppetroid/owner.sock")
stream = connection.makefile("rwb")
steps = json.loads(sys.argv[1])
steps.insert(0, ["hello", {"adapter": "test", "protocol": 1}])
for id, (op, args) in enumerate(steps):
    if op == "sleep":
        time.sleep(args)
        continue
    stream.write(json.dumps({"id": id, "op": op, "args": args}).encode() + b"\n")
    stream.flush()
    answer = json.loads(stream.readline())
    print(json.dumps({"op": op, "time": time.time(), **answer}), flush=True)
