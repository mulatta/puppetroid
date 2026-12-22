import array
import bisect
import itertools
import math

FRAME = 57
SYNC = b"\xad\x00\x00"


def level(samples, rate, tone):
    middle = array.array("h", samples[: len(samples) // 2 * 2])
    middle = middle[len(middle) // 4 : len(middle) // 4 + rate]
    k = 2 * math.cos(2 * math.pi * tone / rate)
    a = b = 0.0
    for x in middle:
        a, b = x + k * a - b, a
    return math.sqrt(max(0, a * a + b * b - k * a * b)) * 2 / max(1, len(middle))


def hears(samples, rate, tone):
    got = {f: round(level(samples, rate, f)) for f in (440, 700, 1000)}
    print("levels", got)
    assert got[tone] > 5000 and all(got[f] < 500 for f in got if f != tone), got


def msbc_frames(stream):
    at, found = 0, []
    while (at := stream.find(SYNC, at)) != -1:
        found.append(at)
        at += FRAME
    return found


def last_loud(samples, size, times):
    chunks = [samples[at : at + size] for at in range(0, len(samples), size)]
    loud = [
        time
        for time, chunk in zip(times, chunks, strict=False)
        if max(map(abs, array.array("h", chunk[: len(chunk) // 2 * 2])), default=0)
        > 1000
    ]
    return max(loud)


def arrivals(packets, ends):
    reached = list(itertools.accumulate(size for _, size in packets))
    return [
        packets[min(bisect.bisect_left(reached, end), len(packets) - 1)][0]
        for end in ends
    ]
