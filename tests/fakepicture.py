import base64
from typing import Any

from fakescreen import PACKAGE

WIDTH, HEIGHT, TOP = 400, 820, 20
SMALL = {"width": 100, "height": 200}
JPEG = b"\xff\xd8\xff\xe0 invented picture \xff\xd9"


def front(**changed: Any) -> dict[str, Any]:
    return {
        "package": PACKAGE,
        "width": WIDTH,
        "height": HEIGHT,
        "rotation": 0,
        "windows": ["1 0 0 400 820 notes"],
    } | changed


def shot(**changed: Any) -> dict[str, Any]:
    return {
        "secure": False,
        "top": TOP,
        "picture": base64.b64encode(JPEG).decode(),
        **SMALL,
    } | changed


BLOCKED = shot(secure=True, picture=None, width=0, height=0)
