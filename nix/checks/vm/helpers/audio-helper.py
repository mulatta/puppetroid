import asyncio
import json
import sys

from puppetroid.adapter import frames
from puppetroid.adapter.frames import Audio, Start, Stop, Tell

SOCKET = "/run/puppetroid/audio.sock"
RATE = 8000
CHUNK = 320
SILENCE = bytes(CHUNK)
VOICE = b"\xff\x7f" * (CHUNK // 2)


def tell(**message):
    return frames.encode(Tell(json.dumps(message).encode()))


async def main():
    until = int(sys.argv[1])
    reader, writer = await asyncio.open_unix_connection(SOCKET)
    writer.write(tell(host=sys.argv[2], phone=sys.argv[3]))
    writer.write(tell(state="down", why=None))
    heard = 0
    sounds = False
    up = False
    while True:
        spoken = await frames.read(reader)
        if isinstance(spoken, Tell):
            wanted = json.loads(spoken.text)["link"] == "up"
            if wanted == up:
                continue
            up = wanted
            if up:
                writer.write(tell(state="idle", why=None))
                writer.write(frames.encode(Start(RATE)))
                writer.write(frames.encode(Audio(SILENCE)))
            else:
                writer.write(frames.encode(Stop()))
                writer.write(tell(state="down", why=None))
            continue
        if not isinstance(spoken, Audio):
            sys.exit("the owner closed the audio link")
        if any(spoken.samples) is not sounds:
            sounds = not sounds
            print("sound begins" if sounds else "sound ends", flush=True)
        if sounds:
            heard += 1
            if heard in (1, until):
                print(f"chunks with sound: {heard}", flush=True)
        elif heard >= until:
            print("silence after sound", flush=True)
            heard = 0
        if not up:
            assert not sounds
            continue
        await asyncio.sleep(0.02)
        said = VOICE if heard >= until else SILENCE
        writer.write(frames.encode(Audio(said)))


asyncio.run(main())
