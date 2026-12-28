import asyncio
from array import array
from typing import Any, cast

from aiohttp import ClientWebSocketResponse

from puppetroid.call_client.audio import Audio
from puppetroid_voice.brief import Credential, parse

RATE = 16000
PIECE_S = 0.04
SAMPLES = round(RATE * PIECE_S)

BRIEF = parse(
    {
        "model": {
            "kind": "cascade",
            "language": None,
            "stt": {"vendor": "bench", "name": "stt"},
            "tts": {
                "vendor": "bench",
                "name": "tts",
                "voice": {"kind": "preset", "name": "plain"},
            },
        },
        "announcement": None,
        "first": "Hello.",
        "goodbye": None,
        "end": {"seconds": 60},
    },
    {"bench": Credential("none")},
)


def piece(number: int, rate: int = RATE) -> bytes:
    return number.to_bytes(2, "little") * round(rate * PIECE_S)


def counted(first: int, count: int) -> bytes:
    return array("h", range(first, first + count)).tobytes()


class Socket:
    def __init__(self) -> None:
        self.wrote: list[Any] = []
        self.at: list[float] = []
        self.pcm = b""
        self.flows = asyncio.Event()
        self.flows.set()

    async def send_bytes(self, samples: bytes) -> None:
        self.pcm += samples
        await self._write(int.from_bytes(samples[:2], "little"))

    async def send_json(self, order: dict[str, str]) -> None:
        await self._write(order["type"])

    async def _write(self, what: Any) -> None:
        self.wrote.append(what)
        self.at.append(asyncio.get_running_loop().time())
        await self.flows.wait()

    @property
    def sounds(self) -> list[int]:
        return [what for what in self.wrote if isinstance(what, int)]


class Phone:
    def __init__(self, rate: int = RATE, resumed: bool = False) -> None:
        self.socket = Socket()
        self.audio = Audio(
            cast(ClientWebSocketResponse, self.socket), "hold", rate, 600, resumed
        )
        self.left = 0

    def takes(self, pieces: int) -> None:
        for _ in range(pieces):
            self.left += 1
            self.audio.came_back(str(self.left), True)

    async def plays(self) -> None:
        while True:
            await asyncio.sleep(PIECE_S)
            if self.left < self.socket.wrote.count("mark"):
                self.takes(1)
