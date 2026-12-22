import asyncio
import sys
from pathlib import Path

from invented import RIGHTS, picture, posted, ready

from puppetroid.adapter.request import PIECE
from puppetroid.adapter.testing import FakeOwner

MEDIA = "invented-media"


async def main(path: Path, copy: Path) -> None:
    photo = picture(PIECE + 1)
    copy.write_bytes(photo)
    owner = FakeOwner("invented", RIGHTS, path)
    owner.post(posted(1, 3001))
    event = posted(2, 3002, media=ready(MEDIA, photo))
    owner.hold(event, {MEDIA: photo})
    owner.post(event)
    await owner.start()
    path.chmod(0o666)
    await asyncio.Event().wait()


asyncio.run(main(*map(Path, sys.argv[1:])))
