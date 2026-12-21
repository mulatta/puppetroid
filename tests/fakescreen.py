from typing import Any

from puppetroid.uiautomator import MethodFailed, Unanswered

PACKAGE = "org.example.notes"
INFO = {
    "displayWidth": 320,
    "displayHeight": 640,
    "displayRotation": 1,
    "currentPackageName": PACKAGE,
}
TOAST = "이미 찬 자리입니다"


def element(kind: str, *children: str, **attributes: str) -> str:
    values = {
        "class": f"android.widget.{kind}",
        "package": PACKAGE,
        "text": "",
        "resource-id": "",
        "content-desc": "",
        "clickable": "false",
        "long-clickable": "false",
        "enabled": "true",
        "checked": "false",
        "selected": "false",
        "bounds": "[0,0][0,0]",
        **{name.replace("_", "-"): value for name, value in attributes.items()},
    }
    written = " ".join(f'{name}="{value}"' for name, value in values.items())
    return f"<node {written}>{''.join(children)}</node>"


def hierarchy(*roots: str) -> str:
    return f'<hierarchy rotation="0">{"".join(roots)}</hierarchy>'


def row(desc: str, item: str, top: int) -> str:
    return element(
        "LinearLayout",
        element("TextView", text=item, bounds=f"[0,{top}][240,{top + 48}]"),
        element(
            "Button",
            text="지우기",
            clickable="true",
            bounds=f"[240,{top}][320,{top + 48}]",
        ),
        resource_id=f"{PACKAGE}:id/row",
        content_desc=desc,
        bounds=f"[0,{top}][320,{top + 48}]",
    )


TITLE = element(
    "TextView",
    text="장보기",
    resource_id=f"{PACKAGE}:id/title",
    bounds="[0,24][320,56]",
)
FIELD = element(
    "EditText",
    resource_id=f"{PACKAGE}:id/new_item",
    clickable="true",
    long_clickable="true",
    bounds="[0,152][320,200]",
)
NOTES = hierarchy(
    element(
        "FrameLayout",
        TITLE,
        row("첫째 줄", "우유", 56),
        row("둘째 줄", "두부", 104),
        FIELD,
        bounds="[0,0][320,480]",
    )
)
DUMP = "dumpWindowHierarchy"
IDLE = "waitForIdle"


class Screen:
    def __init__(self, *dumps: str):
        self.dumps = list(dumps)
        self.calls: list[tuple[str, list[Any]]] = []
        self.answers: dict[str, Any] = {}
        self.unanswered: set[str] = set()
        self.errors: dict[str, str] = {}

    def call(self, method: str, params: list[Any], timeout: float) -> Any:
        self.calls.append((method, params))
        if method in self.unanswered:
            raise Unanswered(f"{method} got no answer")
        if method in self.errors:
            raise MethodFailed(f"{method}: {self.errors[method]}")
        if method == DUMP:
            return self.dumps.pop(0) if len(self.dumps) > 1 else self.dumps[0]
        if method == IDLE:
            del self.dumps[:-1]
            return None
        return self.answers.get(method, True)

    def writes(self) -> list[tuple[str, list[Any]]]:
        return [call for call in self.calls if call[0] not in (DUMP, IDLE)]
