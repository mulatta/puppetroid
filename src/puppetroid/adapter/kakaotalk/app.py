from collections.abc import Sequence

from puppetroid.adapter.chat import cli
from puppetroid.adapter.chat.notification import App
from puppetroid.adapter.kakaotalk.parser import parse_posted
from puppetroid.adapter.kakaotalk.phrases import kind

CUT_AT = 500
REFUSED = (".apk", ".exe")
SHOWN = (
    {"res_id": "com.kakao.talk:id/txt_size"},
    {"res_id": "com.kakao.talk:id/media_container"},
)


def truncated(text: str) -> bool:
    return len(text.encode("utf-16-le")) // 2 >= CUT_AT


def refuses(name: str) -> bool:
    return name.lower().endswith(REFUSED)


KAKAOTALK = App("kakaotalk", "KakaoTalk", parse_posted, kind, truncated)
WITH_FILES = KAKAOTALK.sharing(refuses, SHOWN)


def main(argv: Sequence[str] | None = None) -> int:
    return cli.main(KAKAOTALK, argv, WITH_FILES)
