import os
import wave

from script import (
    TICK_MS,
    After,
    Into,
    Left,
    Pause,
    Piece,
    Reader,
    Script,
    Speech,
    Turn,
)

AUDIBLE = 300

READER = Reader(
    first_ms=110,
    character_ms=60,
    pieces=(640, 333, 1707, 1, 1024, 160, 641, 7),
    speed=5,
)

ORDER = Turn(
    After(200),
    (
        Speech(
            800,
            "I would like to book a table",
            started_ms=30,
            final_ms=200,
            partials=((300, "I would"), (600, "I would like to book")),
        ),
    ),
    (Piece(250, "Gladly. "), Piece(60, "For how many people "), Piece(60, "is it?")),
)
LAST = (Piece(250, "All right, thank you."),)

PLAIN = Script(
    (
        ORDER,
        Turn(After(300), (Speech(500, "for four", 30, 200),), LAST),
    ),
    hang_up=After(200),
    reader=READER,
)

MIDDLE = Script(
    (
        ORDER,
        Turn(Into(1200), (Speech(500, "wait, for five", 23, 200),), ORDER.reply),
        Turn(Into(900), (Speech(500, "no, for six", 34, 200),), LAST),
    ),
    hang_up=After(200),
    reader=READER,
)

START = Script(
    (ORDER, Turn(Into(100), (Speech(500, "sorry, not a table", 27, 200),), LAST)),
    hang_up=After(200),
    reader=READER,
)

SENT = Script(
    (ORDER, Turn(Left(100), (Speech(500, "for four", 27, 200),), LAST)),
    hang_up=After(200),
    reader=READER,
)

PAUSE = Script(
    (
        Turn(
            After(200),
            (
                Speech(600, "I would like to book", 30, 200),
                Pause(700),
                Speech(500, "a table for four", 30, 200),
            ),
            LAST,
        ),
    ),
    hang_up=After(200),
    reader=READER,
)

GONE = Script((ORDER,), hang_up=Into(800), reader=READER)

SCRIPTS = {
    "plain": PLAIN,
    "middle": MIDDLE,
    "start": START,
    "sent": SENT,
    "pause": PAUSE,
    "gone": GONE,
}


def _line(name: str, rate: int) -> bytes:
    with wave.open(os.path.join(os.environ["VOICE_BENCH_LINES"], name)) as line:
        if line.getframerate() != rate:
            raise ValueError(f"{name} does not have {rate} samples a second")
        pcm = line.readframes(line.getnframes())
    samples = memoryview(pcm).cast("h")
    loud = [at for at, sample in enumerate(samples) if abs(sample) > AUDIBLE]
    voice = pcm[2 * loud[0] : 2 * loud[-1] + 2]
    tick = 2 * rate * TICK_MS // 1000
    return bytes(-len(voice) % tick) + voice


def _said(name: str, text: str, started_ms: int, rate: int) -> Speech:
    voice = _line(name, rate)
    return Speech(
        len(voice) // 2 * 1000 // rate, text, started_ms, final_ms=200, voice=voice
    )


def scripts(rate: int = 16000) -> dict[str, Script]:
    if "VOICE_BENCH_LINES" not in os.environ:
        return SCRIPTS
    korean = _said("ko.wav", "네 명 자리를 예약하고 싶어요", 30, rate)
    english = _said("en.wav", "no, for six please", 34, rate)
    return SCRIPTS | {
        "voice": Script(
            (
                Turn(After(200), (korean,), ORDER.reply),
                Turn(Into(900), (english,), LAST),
            ),
            hang_up=After(200),
            reader=READER,
        )
    }
