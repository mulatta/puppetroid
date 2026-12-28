from array import array
from dataclasses import dataclass, field
from random import Random

from report import Limit
from run import ALONE, PLAIN
from script import After, Into, Piece, Reader, Script, Speech, Turn

READER = Reader(first_ms=50, character_ms=60, pieces=(640,), speed=5)

TALK = Script(
    (
        Turn(After(100), (Speech(200, "a table", 30, 60),), (Piece(60, "How many?"),)),
        Turn(After(100), (Speech(200, "for four", 30, 60),), (Piece(60, "Fine."),)),
    ),
    hang_up=After(60),
    reader=READER,
)
CUT = Script(
    (
        Turn(
            After(100),
            (Speech(200, "a table", 30, 60),),
            (Piece(60, "For how many people?"),),
        ),
        Turn(Into(200), (Speech(200, "never mind", 30, 60),), (Piece(60, "Fine."),)),
    ),
    hang_up=After(60),
    reader=READER,
)

NOISE = Random(1)
VOICED = Script(
    (
        Turn(
            After(100),
            (
                Speech(
                    200,
                    "a table",
                    30,
                    60,
                    voice=array(
                        "h", (NOISE.randrange(-9000, 9000) for _ in range(3200))
                    ).tobytes(),
                ),
            ),
            (Piece(60, "How many?"),),
        ),
    ),
    hang_up=After(60),
    reader=READER,
)


@dataclass(frozen=True, slots=True)
class Fault:
    name: str
    how: str = ""
    script: Script = TALK
    build: tuple[str, ...] = PLAIN
    calls: int = 1
    breaks: Limit | None = None
    says: str = ""
    exactly: dict[str, int | None] = field(default_factory=dict)
    least: dict[str, int] = field(default_factory=dict)


def _sound(
    name: str,
    how: str,
    fate: str,
    samples: int,
    where: str,
    build: tuple[str, ...] = PLAIN,
    exactly: dict[str, int | None] | None = None,
) -> Fault:
    return Fault(
        name,
        how,
        build=build,
        breaks=Limit.SOUND,
        says=f"{where}: {samples} samples {fate}",
        exactly={f"sound {fate} samples": samples, **(exactly or {})},
    )


_START, _MIDDLE, _END = (
    f"answer to turn 0, {place}" for place in ("start", "middle", "end")
)
_NO_HEAD = dict.fromkeys(
    f"turn 0 {stage} ms" for stage in ("speak", "queue", "build", "total")
)
_LATER = {f"turn 0 {stage} ms": 110 for stage in ("total", "build")}

FAULTS = (
    Fault("no fault"),
    Fault("no fault, cut", script=CUT),
    Fault("no fault, two calls", calls=2),
    Fault("no fault, the transport alone, two calls", build=ALONE, calls=2),
    Fault(
        "the program ends with its first call",
        "--one-call",
        calls=2,
        breaks=Limit.NEXT,
        says="the build ended with 0",
    ),
    Fault("no fault, the transport alone", build=ALONE),
    Fault("no fault, the transport alone, cut", script=CUT, build=ALONE),
    Fault("silence is kept from the vendor", "--gate"),
    _sound("the head is lost", "--spoil 0:drop", "lost", 640, _START, exactly=_NO_HEAD),
    _sound("a piece is lost", "--spoil 5:drop", "lost", 640, _MIDDLE),
    _sound("the tail is lost", "--spoil 13:drop", "lost", 320, _END),
    _sound("a transport loses a piece", "--spoil 5:drop", "lost", 640, _MIDDLE, ALONE),
    _sound(
        "the head is silence",
        "--spoil 0:silence",
        "silenced",
        640,
        _START,
        exactly=_NO_HEAD,
    ),
    _sound("a piece is silence", "--spoil 5:silence", "silenced", 640, _MIDDLE),
    _sound("the tail is silence", "--spoil 13:silence", "silenced", 320, _END),
    _sound("a piece goes out twice", "--spoil 5:double", "twice", 640, _MIDDLE),
    _sound("two pieces change places", "--spoil 5:swap", "out of order", 640, _MIDDLE),
    _sound(
        "a tail is played in the next answer",
        "--spoil 13:swap",
        "out of order",
        320,
        _END,
    ),
    Fault(
        "a hole in an answer",
        "--spoil 5:stall --stall-ms 400",
        breaks=Limit.HOLE,
        says="samples late",
        least={"sound late samples": 5440},
    ),
    Fault(
        "all is silence",
        "--mute",
        breaks=Limit.WHOLE,
        says="13440 silenced",
    ),
    Fault(
        "the first sound of the caller is lost",
        "--drop-speech",
        breaks=Limit.SPEECH,
        says="speech 0.0, start: 320 samples",
        exactly={"speech played samples": 6080},
    ),
    Fault("the words of the caller are cut anywhere", "--cut-at 625", VOICED),
    Fault(
        "the voice of the caller is all but silent",
        "--faint",
        VOICED,
        breaks=Limit.WHOLE,
        says="3200 strange",
    ),
    Fault(
        "a slow way to the speech to text",
        "--hear-ms 110",
        breaks=Limit.ANSWER,
        least={"turn 0 hear ms": 110, **_LATER},
    ),
    Fault(
        "a slow decision",
        "--decide-ms 110",
        breaks=Limit.ANSWER,
        says="turn 0: 11",
        least={"turn 0 decide ms": 110, **_LATER},
    ),
    Fault(
        "a slow way to the text to speech",
        "--gather-ms 110",
        breaks=Limit.ANSWER,
        least={"turn 0 gather ms": 110, **_LATER},
    ),
    Fault(
        "a slow first sound",
        "--speak-ms 110",
        breaks=Limit.ANSWER,
        least={"turn 0 speak ms": 110, **_LATER},
    ),
    Fault(
        "no pacing",
        "--lead-ms 50000",
        CUT,
        breaks=Limit.LEAD,
        least={"largest lead ms": 600},
    ),
    Fault(
        "silence goes out before the sound",
        "--pad-ms 500",
        breaks=Limit.LEAD,
        least={"turn 0 queue ms": 499, "turn 0 build ms": 499},
    ),
    Fault(
        "the caller is ignored",
        "--deaf",
        CUT,
        breaks=Limit.CLEAR,
        says="cut 1.0: 0 clears",
        exactly={"cut 1.0 clear ms": None},
    ),
    Fault(
        "a transport ignores the caller",
        "--deaf",
        CUT,
        ALONE,
        breaks=Limit.CLEAR,
        says="cut 1.0: 0 clears",
    ),
    Fault(
        "a piece follows the clear",
        "--stale-chunks 1",
        CUT,
        breaks=Limit.OLD_SOUND,
        says="of old sound left after the clear",
        exactly={"sound after its clear samples": 640},
    ),
    Fault(
        "old sound is sent again",
        "--again-chunks 2",
        CUT,
        breaks=Limit.CLEAR,
        exactly={"cut 1.0 sent after clear samples": 1280},
    ),
    Fault(
        "old sound goes out between two clears",
        "--again-chunks 1 --reclear",
        CUT,
        breaks=Limit.CLEAR,
        says="cut 1.0: 2 clears, 640 samples of the old answer",
        exactly={"cut 1.0 sent after clear samples": 640},
    ),
    Fault(
        "the heard position is off",
        "--heard-off 700",
        CUT,
        breaks=Limit.HEARD,
        says="samples more than the marks had proved",
    ),
    Fault(
        "the heard position is a guess",
        "--says-heard 640 --marks 0",
        CUT,
        breaks=Limit.HEARD,
        exactly={"cut 1.0 unproved samples": 640},
    ),
    Fault(
        "one mark vouches for all that follows",
        "--says-heard 1280 --marks 1",
        CUT,
        breaks=Limit.HEARD,
        exactly={"cut 1.0 unproved samples": 640},
    ),
    Fault(
        "the marks are not used",
        "--says-heard 0",
        CUT,
        breaks=Limit.HEARD,
        says="less than the marks had proved",
    ),
    Fault(
        "a crash in the call",
        "--spoil 5:crash",
        breaks=Limit.WHOLE,
        says="the build ended with 17",
    ),
    Fault(
        "a crash at the end",
        "--crash-at-close",
        breaks=Limit.WHOLE,
        says="the build ended with 17 after the call",
    ),
)
