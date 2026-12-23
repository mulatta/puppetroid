from collections.abc import Sequence
from dataclasses import dataclass, field

from .adapter.nodes import Bounds, Node
from .phone import Point
from .tell import PASSKEY


@dataclass(frozen=True, slots=True)
class NewDevice:
    target: Point


@dataclass(frozen=True, slots=True)
class Devices:
    host: Point | None


@dataclass(frozen=True, slots=True)
class Dialog:
    passkey: str = field(repr=False)
    confirm: Point
    cancel: Point


@dataclass(frozen=True, slots=True)
class CancelOnly:
    cancel: Point


def _target(node: Node) -> Point | None:
    left, top, right, bottom = node.bounds
    if not node.enabled or not (0 <= left < right and 0 <= top < bottom):
        return None
    return Point((left + right) // 2, (top + bottom) // 2)


def _overlap(a: Bounds, b: Bounds) -> bool:
    left, top, right, bottom = a
    x1, y1, x2, y2 = b
    return left < x2 and x1 < right and top < y2 and y1 < bottom


def _dialog(screen: Sequence[Node], name: str) -> Dialog | CancelOnly | None:
    def one(resource: str) -> Node | None:
        found = [n for n in screen if n.res_id == resource]
        return found[0] if len(found) == 1 else None

    title = one("com.android.settings:id/alertTitle")
    key = one("com.android.settings:id/pairing_subhead")
    contacts = one("com.android.settings:id/phonebook_sharing_message_confirm_pin")
    pair = one("android:id/button1")
    cancel = one("android:id/button2")
    if (
        title is None
        or title.text != f"Pair with {name}?"
        or key is None
        or not PASSKEY.fullmatch(key.text)
        or contacts is None
        or not contacts.checkable
        or pair is None
        or not pair.clickable
        or cancel is None
        or not cancel.clickable
    ):
        return None
    confirm = _target(pair)
    dismiss = _target(cancel)
    if confirm is None or dismiss is None or _overlap(pair.bounds, cancel.bounds):
        return None
    if any(n.checked for n in screen):
        return CancelOnly(dismiss)
    return Dialog(key.text, confirm, dismiss)


def view(
    screen: Sequence[Node], name: str
) -> NewDevice | Devices | Dialog | CancelOnly | None:
    if any(n.package != "com.android.settings" for n in screen):
        return None
    bars = [
        n for n in screen if n.res_id == "com.android.settings:id/collapsing_toolbar"
    ]
    if not bars:
        return _dialog(screen, name)
    if len(bars) != 1 or any(
        n.res_id == "com.android.settings:id/alertTitle" for n in screen
    ):
        return None
    page = bars[0].text or bars[0].desc
    rows = [n for n in screen if n.res_id == "android:id/title"]
    if page == "Connected devices":
        links = [n for n in rows if n.text == "Pair new device"]
        if len(links) != 1 or (target := _target(links[0])) is None:
            return None
        return NewDevice(target)
    if page != "Pair new device":
        return None
    headings = [i for i, row in enumerate(rows) if row.text == "Available devices"]
    if len(headings) != 1:
        return None
    hosts = [i for i, row in enumerate(rows) if row.text == name]
    if not hosts:
        return Devices(None)
    if len(hosts) != 1 or hosts[0] <= headings[0]:
        return None
    target = _target(rows[hosts[0]])
    return Devices(target) if target is not None else None
