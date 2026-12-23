import asyncio
import sys

from puppetroid.adapter import frames
from puppetroid.adapter.frames import Audio, Start, Tell

SOCKET = "/run/puppetroid/audio.sock"
RATE = 8000
CHUNK = 320
SILENCE = bytes(CHUNK)
VOICE = b"\xff\x7f" * (CHUNK // 2)


async def main():
    until = int(sys.argv[1])
    reader, writer = await asyncio.open_unix_connection(SOCKET)
    writer.write(frames.encode(Start(RATE)))
    heard = 0
    sounds = False
    while True:
        said = VOICE if heard >= until else SILENCE
        writer.write(frames.encode(Audio(said)))
        spoken = await frames.read(reader)
        while isinstance(spoken, Tell):
            spoken = await frames.read(reader)
        if spoken is None:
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
        await asyncio.sleep(0.02)


asyncio.run(main())
