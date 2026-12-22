import array
import asyncio
import math
import time
from pathlib import Path

from puppetroid.adapter import calls, connect
from puppetroid.adapter.frames import Audio, Start

HERE = Path("/run/tone")
TONE = 440


def tone(start: int, count: int, rate: int) -> bytes:
    turn = 2 * math.pi * TONE / rate
    return array.array(
        "h", (int(12000 * math.sin(turn * n)) for n in range(start, start + count))
    ).tobytes()


async def talk(audio: calls.CallAudio) -> None:
    rate = played = 0
    silent = False
    with (HERE / "heard").open("wb") as heard:
        while (frame := await audio.read()) is not None:
            match frame:
                case Start():
                    rate = frame.rate
                    print(f"start {rate}", flush=True)
                case Audio(samples):
                    heard.write(samples)
                    heard.flush()
                    if (HERE / "quiet").exists():
                        if not silent:
                            silent = True
                            (HERE / "silent").write_text(str(time.monotonic()))
                        continue
                    count = len(samples) // 2
                    await audio.play(tone(played, count, rate))
                    played += count
    print("audio closed", flush=True)


async def main() -> None:
    connection = await connect("agent")
    talks: set[asyncio.Task[None]] = set()
    async for event in calls.events(connection):
        print(event, flush=True)
        match event:
            case calls.Ringing(call):
                print(await calls.answer(connection, call), flush=True)
            case calls.Active(call):
                audio = await calls.audio(connection, call)
                if isinstance(audio, calls.CallAudio):
                    talks.add(asyncio.create_task(talk(audio)))
                else:
                    print(audio, flush=True)


asyncio.run(main())
