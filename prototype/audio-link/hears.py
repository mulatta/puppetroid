import array
import json
import math
import sys
from pathlib import Path

rate = int(sys.argv[2])
data = Path(sys.argv[1]).read_bytes()
s = array.array("h", data[: len(data) // 2 * 2])
s = s[len(s) // 4 : len(s) // 4 + rate]


def level(f):
    k = 2 * math.cos(2 * math.pi * f / rate)
    a = b = 0.0
    for x in s:
        a, b = x + k * a - b, a
    return round(math.sqrt(max(0, a * a + b * b - k * a * b)) * 2 / max(1, len(s)))


print(
    json.dumps({"samples": len(s), **{f"{f} Hz": level(f) for f in (440, 700, 1000)}})
)
