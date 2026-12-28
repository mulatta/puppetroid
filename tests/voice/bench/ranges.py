from collections.abc import Iterable, Iterator
from dataclasses import dataclass


def _joined(found: Iterable[tuple[int, int]]) -> Iterator[tuple[int, int]]:
    begun = over = None
    for first, end in sorted(part for part in found if part[0] < part[1]):
        if begun is None or over is None:
            begun, over = first, end
        elif first > over:
            yield begun, over
            begun, over = first, end
        else:
            over = max(over, end)
    if begun is not None and over is not None:
        yield begun, over


@dataclass(frozen=True, slots=True, init=False)
class Ranges:
    parts: tuple[tuple[int, int], ...]

    def __init__(self, found: Iterable[tuple[int, int]] = ()) -> None:
        object.__setattr__(self, "parts", tuple(_joined(found)))

    @property
    def count(self) -> int:
        return sum(end - first for first, end in self.parts)

    def __bool__(self) -> bool:
        return bool(self.parts)

    def __contains__(self, one: int) -> bool:
        return any(first <= one < end for first, end in self.parts)

    def __or__(self, other: "Ranges") -> "Ranges":
        return Ranges((*self.parts, *other.parts))

    def __and__(self, other: "Ranges") -> "Ranges":
        return Ranges(
            (max(one[0], two[0]), min(one[1], two[1]))
            for one in self.parts
            for two in other.parts
        )

    def __sub__(self, other: "Ranges") -> "Ranges":
        left = []
        for first, end in self.parts:
            for gone, until in other.parts:
                if until <= first or gone >= end:
                    continue
                left.append((first, gone))
                first = until
            left.append((first, end))
        return Ranges(left)
