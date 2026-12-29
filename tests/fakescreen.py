import re
import xml.etree.ElementTree as ET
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
        "checkable": "false",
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
SHOP_ID = "org.example.shop:id"
LONG = "오늘 들어온 과일과 채소를 한 상자에 담아 문 앞까지 보내 드립니다. " * 3
SHOP = hierarchy(
    element(
        "FrameLayout",
        element("TextView", text="가게", bounds="[0,0][200,48]"),
        element(
            "ImageButton",
            element("TextView", text="3", bounds="[300,0][320,16]"),
            content_desc="장바구니",
            clickable="true",
            resource_id=f"{SHOP_ID}/cart",
            bounds="[272,0][320,48]",
        ),
        element(
            "ImageButton",
            clickable="true",
            resource_id=f"{SHOP_ID}/menu",
            bounds="[224,0][272,48]",
        ),
        element(
            "Button",
            element("TextView", text="찾기", bounds="[0,48][60,96]"),
            content_desc="찾기",
            clickable="true",
            bounds="[0,48][60,96]",
        ),
        element(
            "EditText",
            clickable="true",
            long_clickable="true",
            resource_id=f"{SHOP_ID}/query",
            bounds="[60,48][320,96]",
        ),
        element(
            "LinearLayout",
            element("ImageView", bounds="[0,96][96,192]"),
            element("TextView", text="사과 한 상자", bounds="[96,96][272,144]"),
            element("TextView", text="12,000원", bounds="[96,144][272,192]"),
            element(
                "ImageButton",
                content_desc="찜",
                clickable="true",
                bounds="[272,96][320,144]",
            ),
            clickable="true",
            bounds="[0,96][320,192]",
        ),
        element(
            "CheckBox",
            text="무료 배송만",
            clickable="true",
            checkable="true",
            bounds="[0,192][160,240]",
        ),
        element(
            "Switch",
            text="알림",
            clickable="true",
            checkable="true",
            checked="true",
            bounds="[160,192][320,240]",
        ),
        element(
            "LinearLayout",
            element(
                "TextView",
                text="홈",
                clickable="true",
                selected="true",
                bounds="[0,240][160,288]",
            ),
            element(
                "TextView", text="주문", clickable="true", bounds="[160,240][320,288]"
            ),
            bounds="[0,240][320,288]",
        ),
        element(
            "Button",
            text="결제",
            clickable="true",
            enabled="false",
            bounds="[0,288][320,336]",
        ),
        element("TextView", text=LONG, bounds="[0,336][320,400]"),
        element("ImageView", content_desc="오늘의 할인", bounds="[0,400][320,480]"),
        element("Button", text="숨은 단추", clickable="true"),
        element("View", resource_id=f"{SHOP_ID}/gap", bounds="[0,480][320,640]"),
        bounds="[0,0][320,640]",
    )
)
DUMP = "dumpWindowHierarchy"
IDLE = "waitForIdle"
INFOS = "objInfoOfAllInstances"
EXIST = "exist"
ATTRIBUTES = {
    "text": "text",
    "description": "content-desc",
    "resourceId": "resource-id",
    "className": "class",
    "packageName": "package",
}


def matches(dump: str, selector: dict[str, Any]) -> list[ET.Element]:
    nodes = list(ET.fromstring(dump).iter("node"))
    scope = nodes
    found: list[ET.Element] = []
    for step in (selector, *selector["childOrSiblingSelector"]):
        found = [
            node
            for node in scope
            if all(
                node.get(attribute) == step[field]
                for field, attribute in ATTRIBUTES.items()
                if field in step
            )
        ]
        if "instance" in step:
            found = found[step["instance"] : step["instance"] + 1]
        under = {
            id(inner)
            for node in found
            for inner in node.iter("node")
            if inner is not node
        }
        scope = [node for node in nodes if id(node) in under]
    return found


def info(node: ET.Element) -> dict[str, Any]:
    left, top, right, bottom = map(int, re.findall(r"-?\d+", node.attrib["bounds"]))
    return {
        "className": node.attrib["class"],
        "text": node.attrib["text"],
        "contentDescription": node.attrib["content-desc"],
        "enabled": node.attrib["enabled"] == "true",
        "visibleBounds": {"left": left, "top": top, "right": right, "bottom": bottom},
    }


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
        if method in self.answers:
            return self.answers[method]
        if method == INFOS:
            return [info(node) for node in matches(self.dumps[0], params[0])]
        if method == EXIST:
            found = bool(matches(self.dumps[0], params[0]))
            if len(self.dumps) > 1:
                self.dumps.pop(0)
            return found
        return True

    def writes(self) -> list[tuple[str, list[Any]]]:
        return [call for call in self.calls if call[0] not in (DUMP, IDLE, INFOS)]
