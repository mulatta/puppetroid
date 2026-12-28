from dataclasses import dataclass


class RateMismatch(ValueError):
    def __init__(self, wanted: int, got: int) -> None:
        super().__init__(f"a sound of {got} samples a second met {wanted}")
        self.wanted = wanted
        self.got = got


@dataclass(frozen=True, slots=True)
class Sound[R: int]:
    rate: R
    pcm: bytes

    def __post_init__(self) -> None:
        if self.rate <= 0 or isinstance(self.rate, bool):
            raise ValueError("a sound has a rate above zero")
        if len(self.pcm) % 2:
            raise ValueError("a sound holds whole samples of two bytes")

    @property
    def samples(self) -> int:
        return len(self.pcm) // 2

    def __add__(self, other: "Sound[R]") -> "Sound[R]":
        if other.rate != self.rate:
            raise RateMismatch(self.rate, other.rate)
        return Sound(self.rate, self.pcm + other.pcm)
