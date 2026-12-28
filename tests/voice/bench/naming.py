import array
from dataclasses import dataclass
from functools import cache

LOUD = 1 << 14
LOW = LOUD - 1


@dataclass(frozen=True, slots=True)
class Run:
    at: int
    first: int
    count: int

    @property
    def end(self) -> int:
        return self.first + self.count


def _sample(name: int) -> int:
    pair = name // 2
    return LOUD + (pair & LOW) if name % 2 else -LOUD - (pair >> 14)


def named(first: int, count: int) -> bytes:
    return array.array("h", map(_sample, range(first, first + count))).tobytes()


def _name(one: int, two: int) -> int | None:
    if one <= -LOUD and two >= LOUD:
        return 2 * ((-one - LOUD) << 14 | (two - LOUD))
    if one >= LOUD and two <= -LOUD:
        return 2 * ((-two - LOUD) << 14 | ((one - LOUD + 1) & LOW)) - 1
    return None


def runs(pcm: bytes) -> tuple[list[Run], int]:
    samples = memoryview(pcm).cast("h")
    found: list[Run] = []
    strange = at = 0
    while at < len(samples):
        if samples[at] == 0:
            at += 1
            continue
        first = _name(samples[at], samples[at + 1]) if at + 1 < len(samples) else None
        if first is None:
            strange += 1
            at += 1
            continue
        end = at + 2
        while end < len(samples) and samples[end] == _sample(first + end - at):
            end += 1
        if end < len(samples) and samples[end] >= LOUD and (first + end - at) % 2:
            end -= 1
        found.append(Run(at, first, end - at))
        at = end
    return found, strange


WINDOW = 20


@cache
def _bits(count: int) -> bytes:
    bits = bytearray(b"\1" * WINDOW)
    while len(bits) < count:
        bits.append(bits[-WINDOW] ^ bits[-WINDOW + 3])
    return bytes(bits)


def tagged(first: int, voice: bytes) -> bytes:
    samples = memoryview(voice).cast("h")
    end = first + len(samples)
    bits = _bits(end)[first:end]
    return array.array(
        "h",
        ((sample & ~1 or 2) | bit for sample, bit in zip(samples, bits, strict=True)),
    ).tobytes()


@cache
def _places(said: bytes) -> dict[bytes, int]:
    last = len(said) // 2 - WINDOW
    return {said[2 * at : 2 * (at + WINDOW)]: at for at in range(last + 1)}


def matches(pcm: bytes, said: bytes) -> tuple[list[Run], int]:
    samples, whole = memoryview(pcm).cast("h"), memoryview(said).cast("h")
    places = _places(said)
    found: list[Run] = []
    strange = at = 0
    while at < len(samples):
        if samples[at] == 0:
            at += 1
            continue
        first = places.get(pcm[2 * at : 2 * (at + WINDOW)])
        if first is None:
            strange += 1
            at += 1
            continue
        most = min(len(samples) - at, len(whole) - first)
        count = next(
            (n for n in range(WINDOW, most) if samples[at + n] != whole[first + n]),
            most,
        )
        found.append(Run(at, first, count))
        at += count
    return found, strange
