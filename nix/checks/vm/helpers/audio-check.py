import array
import math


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
