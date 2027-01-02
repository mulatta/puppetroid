import json
import socket
import sys
import time

PATH = "/run/puppetroid/client.sock"


def exchange(stream, id, op, args):
    request = {"id": id, "op": op, "args": args}
    stream.write(json.dumps(request).encode() + b"\n")
    stream.flush()
    while line := stream.readline():
        answer = json.loads(line)
        if "event" not in answer:
            return answer
    return {"ok": False, "error": "closed"}


def ask(token, op, args):
    with socket.socket(socket.AF_UNIX) as s:
        s.connect(PATH)
        with s.makefile("rwb") as stream:
            said = {"token": token, "protocol": 2}
            greeted = exchange(stream, 1, "hello", said)
            if not greeted["ok"]:
                return greeted
            started = time.monotonic()
            answer = exchange(stream, 2, op, args)
            return answer | {"seconds": time.monotonic() - started}


def main():
    with open(sys.argv[1]) as file:
        token = file.read()
    if sys.argv[2] == "wrong":
        for n in range(int(sys.argv[3])):
            answer = ask(f"{token}-{n}", "screen.read", {})
            assert answer.get("reason") == "unknown_token", answer
        return
    for op, args in json.loads(sys.argv[2]):
        if op == "sleep":
            time.sleep(args)
            continue
        print(json.dumps({"op": op, **ask(token, op, args)}), flush=True)


main()
