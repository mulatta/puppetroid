import asyncio
from asyncio.subprocess import PIPE
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from record import now
from script import TICK_MS

SIZE = 640


@asynccontextmanager
async def timed(trips: list[int]) -> AsyncGenerator[None]:
    echo = await asyncio.create_subprocess_exec("cat", stdin=PIPE, stdout=PIPE)
    out, back = echo.stdin, echo.stdout
    assert out is not None and back is not None

    async def go() -> None:
        while True:
            await asyncio.sleep(TICK_MS / 1000)
            begun = now()
            out.write(bytes(SIZE))
            await back.readexactly(SIZE)
            trips.append(now() - begun)

    going = asyncio.create_task(go())
    try:
        yield
    finally:
        going.cancel()
        out.close()
        await echo.wait()
