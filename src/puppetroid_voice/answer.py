from collections.abc import Iterator
from dataclasses import dataclass, field

from puppetroid_voice.speech import Context, Contexts


class OutOfPlace(ValueError):
    def __init__(self, at: int) -> None:
        super().__init__(f"the text goes on at {at}")
        self.at = at


@dataclass(frozen=True, slots=True)
class Heard:
    text: str
    whole: bool


@dataclass(eq=False, slots=True)
class Part:
    speech: "Speech"
    start: int
    end: int

    def reached(self, sound: Context) -> int:
        if not sound.ended:
            return self.start
        if sound.heard == sound.made:
            return self.end
        text = self.speech.text
        at = self.start + sound.heard * (self.end - self.start) // sound.made
        while at > self.start and not text[at].isspace():
            at -= 1
        return at


@dataclass(eq=False, slots=True)
class Speech:
    turn: int | None
    kept: bool = False
    text: str = ""
    open: bool = True
    cut: bool = False
    passed: bool = False
    read: int = field(default=0, repr=False)

    def take(self, at: int, piece: str) -> str:
        have = len(self.text)
        if at > have or self.text[at : at + len(piece)] != piece[: have - at]:
            raise OutOfPlace(have)
        new = piece[have - at :]
        self.text += new
        return new


class Script:
    def __init__(self) -> None:
        self.unsettled: list[Speech] = []
        self._parts: dict[str, Part] = {}

    def begins(self, turn: int | None, kept: bool = False) -> Speech:
        speech = Speech(turn, kept)
        self.unsettled.append(speech)
        return speech

    def reads(self, speech: Speech, context: str, words: str) -> None:
        if speech not in self.unsettled:
            return
        start = speech.text.find(words, speech.read)
        if start < 0:
            start, words = speech.read, ""
        speech.read = start + len(words)
        part = self._parts.setdefault(context, Part(speech, start, start))
        part.end = speech.read

    def sounds(self, speech: Speech, contexts: Contexts) -> bool:
        return any(
            part.speech is speech and not sound.cut and not sound.done
            for part, sound in self._sounds(contexts)
        )

    def reached(self, contexts: Contexts) -> dict[Speech, Heard]:
        ends = dict.fromkeys(self.unsettled, 0)
        read = {part.speech for part in self._parts.values()}
        missed = {one for one in ends if one.text.strip() and one not in read}
        cut = False
        for part, sound in self._sounds(contexts):
            if sound.heard and not cut:
                ends[part.speech] = part.reached(sound)
            cut = cut or sound.heard < sound.made
            if cut or not sound.made:
                missed.add(part.speech)
        return {
            speech: Heard(speech.text, True)
            if speech.passed and speech not in missed
            else Heard(speech.text[:end].rstrip(), False)
            for speech, end in ends.items()
        }

    def _sounds(self, contexts: Contexts) -> Iterator[tuple[Part, Context]]:
        for name, part in self._parts.items():
            if (sound := contexts.of(name)) is not None:
                yield part, sound

    def settled(self, speech: Speech) -> None:
        self.unsettled.remove(speech)
        self._parts = {
            context: part
            for context, part in self._parts.items()
            if part.speech is not speech
        }
