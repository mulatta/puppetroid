import asyncio

from puppetroid.adapter.frames import Audio, Frame, Start, Stop
from puppetroid.audio import Line


class FakeLink:
    def __init__(self, line: Line):
        self.line = line
        self.link = line.plug(self)
        self.sent: list[Frame] = []
        self.closed = False

    def send(self, frame: Frame) -> bool:
        self.sent.append(frame)
        return True

    def close(self) -> None:
        self.closed = True

    def _give(self, frame: Frame) -> None:
        assert self.link is not None
        self.line.received(self.link, frame)

    def start(self, rate: int = 8000) -> None:
        self._give(Start(rate))

    def stop(self) -> None:
        self._give(Stop())

    def drop(self) -> None:
        self.line.unplug(self.link)

    async def exchange(self, samples: bytes) -> bytes:
        await asyncio.sleep(0)
        self._give(Audio(samples))
        answer = self.sent.pop()
        assert isinstance(answer, Audio) and not self.sent, (answer, self.sent)
        return answer.samples
