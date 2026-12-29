from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class Text:
    text: str


@dataclass(frozen=True, slots=True)
class File:
    name: str
    sha256: str
    body: str = field(compare=False)


type Payload = Text | File
