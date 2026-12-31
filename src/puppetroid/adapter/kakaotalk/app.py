from collections.abc import Sequence
from functools import partial

from puppetroid.adapter.chat import cli
from puppetroid.adapter.chat.notification import App
from puppetroid.adapter.kakaotalk.parser import parse_posted
from puppetroid.adapter.kakaotalk.phrases import kind

CUT_AT = 500
REFUSED = (".apk", ".exe")


def truncated(text: str) -> bool:
    return len(text.encode("utf-16-le")) // 2 >= CUT_AT


KAKAOTALK = App("kakaotalk", "KakaoTalk", parse_posted, kind, truncated)


def refuses(name: str) -> bool:
    return name.lower().endswith(REFUSED)


def main(argv: Sequence[str] | None = None) -> int:
    return cli.main(KAKAOTALK, argv, partial(KAKAOTALK.sharing, refuses))
