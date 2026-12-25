import re
from enum import Enum
from urllib.parse import unquote

from puppetroid.adapter.chat.model import Missing, NotKept


class Kind(Enum):
    TEXT = "text"
    PHOTO = "photo"
    PHOTOS = "photos"
    VIDEO = "video"
    EMOTICON = "emoticon"


PHRASES: dict[Kind, re.Pattern[str]] = {
    Kind.PHOTO: re.compile(r"사진을 보냈습니다\."),
    Kind.PHOTOS: re.compile(r"사진 ([0-9]+)장을 보냈습니다\."),
    Kind.VIDEO: re.compile(r"동영상을 보냈습니다\."),
    Kind.EMOTICON: re.compile(r"이모티콘을 보냈습니다\."),
}
FILE = re.compile(r"파일: (.+)", re.DOTALL)
MOST_PHOTOS = 30
COUNTS = {str(count): count for count in range(1, MOST_PHOTOS + 1)}
PERCENT_ENCODED = re.compile(
    r"(?:[!-$&-~]|%(?!3[0-9]|[46][1-9A-F]|[57][0-9A])[0-9A-F]{2})+",
    re.ASCII | re.IGNORECASE,
)


def kind(text: str) -> str:
    for found, phrase in PHRASES.items():
        if phrase.fullmatch(text):
            return found.value
    return Kind.TEXT.value


def told_files(text: str) -> list[NotKept]:
    if PHRASES[Kind.PHOTO].fullmatch(text) or PHRASES[Kind.VIDEO].fullmatch(text):
        return [NotKept(Missing.NOT_CARRIED)]
    if photos := PHRASES[Kind.PHOTOS].fullmatch(text):
        return [NotKept(Missing.NOT_CARRIED)] * COUNTS.get(photos[1], 0)
    if file := FILE.fullmatch(text):
        return [NotKept(Missing.NOT_CARRIED, name=_decoded(file[1]))]
    return []


def _decoded(name: str) -> str:
    if not PERCENT_ENCODED.fullmatch(name):
        return name
    try:
        return unquote(name, errors="strict")
    except UnicodeDecodeError:
        return name
