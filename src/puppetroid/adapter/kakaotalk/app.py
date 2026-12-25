from collections.abc import Sequence

from puppetroid.adapter.chat import cli
from puppetroid.adapter.chat.notification import App
from puppetroid.adapter.kakaotalk.parser import parse_posted
from puppetroid.adapter.kakaotalk.phrases import kind

CUT_AT = 500


def truncated(text: str) -> bool:
    return len(text.encode("utf-16-le")) // 2 >= CUT_AT


KAKAOTALK = App("kakaotalk", "KakaoTalk", parse_posted, kind, truncated)


def main(argv: Sequence[str] | None = None) -> int:
    return cli.main(KAKAOTALK, argv)
