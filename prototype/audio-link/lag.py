import array
import itertools
import json
import sys
from pathlib import Path

name, codec, stopped = sys.argv[1], sys.argv[2], float(sys.argv[3])
data = Path(name).read_bytes()
packets = json.loads(Path(name + ".json").read_text())
ends = list(itertools.accumulate(size for _, size in packets))
if codec == "MSBC":
    frames, at, i, k = [], [], 0, 0
    while (i := data.find(b"\xad\x00\x00", i)) != -1:
        while ends[k] < i + 57 and k < len(ends) - 1:
            k += 1
        frames.append(data[i : i + 57])
        at.append(packets[k][0])
        i += 57
    silence = set(frames[-60:])
    loud = [t for t, frame in zip(at, frames, strict=True) if frame not in silence]
else:
    loud = [
        t
        for (t, size), end in zip(packets, ends, strict=True)
        if max(map(abs, array.array("h", data[end - size : end])), default=0) > 1000
    ]
late = [t for t in loud if t > stopped]
gaps = [b - a for (a, _), (b, _) in itertools.pairwise(packets)]
print(
    json.dumps(
        {
            "packets with a tone": len(loud),
            "ms from the owner's silence to the last tone": round(
                (max(late, default=stopped) - stopped) * 1000, 1
            ),
            "longest gap in ms": round(max(gaps) * 1000, 1),
        }
    )
)
