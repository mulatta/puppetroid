import asyncio
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from time import monotonic
from typing import Literal

from . import phone
from .adapter.nodes import Bounds, Node
from .adb import reached
from .bond import Bonds
from .helper import AudioLink, Helper
from .phone import Point
from .reconcile import CommandFailed, phone_bonds
from .tell import PASSKEY, CancelPairing, Confirm, Ends, LinkState, Pair, Refuse
from .uiautomator import CALL_TIMEOUT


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


type View = NewDevice | Devices | Dialog | CancelOnly


@dataclass(frozen=True, slots=True)
class _Labels:
    connected: str
    new: str
    available: str
    question: str


_LABELS = (
    _Labels(
        "Connected devices", "Pair new device", "Available devices", "Pair with {}?"
    ),
    _Labels(
        "연결된 기기",
        "새 기기와 페어링",
        "사용할 수 있는 기기",
        "{}과(와) 페어링하시겠습니까?",
    ),
)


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
        or title.text not in (labels.question.format(name) for labels in _LABELS)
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


def view(screen: Sequence[Node], name: str) -> View | None:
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
    for labels in _LABELS:
        if page in (labels.connected, labels.new):
            break
    else:
        return None
    rows = [n for n in screen if n.res_id == "android:id/title"]
    if page == labels.connected:
        links = [n for n in rows if n.text == labels.new]
        if len(links) != 1 or (target := _target(links[0])) is None:
            return None
        return NewDevice(target)
    headings = [i for i, row in enumerate(rows) if row.text == labels.available]
    if len(headings) != 1:
        return None
    hosts = [i for i, row in enumerate(rows) if row.text == name]
    if not hosts:
        return Devices(None)
    if len(hosts) != 1 or hosts[0] <= headings[0]:
        return None
    if not rows[hosts[0]].enabled:
        return Devices(None)
    target = _target(rows[hosts[0]])
    return Devices(target) if target is not None else None


WINDOW = 120
FINISH = 30
POLL = 0.25
DRAW = 10


class UnknownScreen(Exception):
    pass


class Locked(Exception):
    pass


def require_unlocked(name: str) -> None:
    with reached(name) as device:
        window = device.shell("dumpsys", "window")
    states = {
        line.strip() for line in window.splitlines() if "isKeyguardShowing" in line
    }
    if states == {"isKeyguardShowing=true"}:
        raise Locked
    if states != {"isKeyguardShowing=false"}:
        raise CommandFailed()


def reread(name: str, address: str) -> Bonds:
    with reached(name) as device:
        bonds = phone_bonds(device)
    if bonds.address != address:
        raise CommandFailed()
    return bonds


@dataclass(repr=False)
class Session:
    link: AudioLink
    helper: Helper
    ends: Ends
    bonds: Bonds
    radio: str
    call: phone.Call
    current: Callable[[], bool]
    deadline: float = field(init=False)

    def _check(self) -> None:
        if not self.current() or self.link.helper is not self.helper:
            raise CommandFailed()
        if monotonic() >= self.deadline:
            raise TimeoutError

    def _open(self) -> None:
        self._check()
        if self.helper.moved.state is not LinkState.PAIRING or self.helper.ends != Ends(
            self.ends.host, None
        ):
            raise CommandFailed()

    async def _unlocked(self) -> None:
        self._open()
        await asyncio.to_thread(require_unlocked, self.link.name)
        self._open()

    async def _read(self, expected: str) -> View:
        self._open()
        drawn = monotonic() + DRAW
        while True:
            screen = await asyncio.to_thread(phone.read_screen, self.call)
            await self._unlocked()
            page = view(screen, self.radio)
            if page is not None:
                return page
            if monotonic() >= drawn:
                raise UnknownScreen(expected)
            await asyncio.sleep(POLL)

    async def _tap(self, point: Point) -> None:
        result = await asyncio.to_thread(phone.tap, self.call, point, False)
        if not isinstance(result, phone.Done):
            raise CommandFailed()

    async def _phone_bonded(self) -> bool:
        self._open()
        now = await asyncio.to_thread(reread, self.link.name, self.bonds.address)
        await self._unlocked()
        return self.ends.host in now.devices

    async def _stop_retry(self) -> bool:
        if await self._phone_bonded():
            raise CommandFailed()
        return self.helper.passkey is not None

    async def _select(self, *, retry: bool = False) -> None:
        opened = await asyncio.to_thread(phone.open_bluetooth, self.link.name)
        if not isinstance(opened, phone.Done):
            raise CommandFailed()
        page = await self._read("Bluetooth settings")
        if isinstance(page, NewDevice):
            if retry and await self._stop_retry():
                return
            await self._tap(page.target)
            while isinstance(page, NewDevice):
                await asyncio.sleep(POLL)
                page = await self._read("available devices")
        while isinstance(page, Devices) and page.host is None:
            await asyncio.sleep(POLL)
            page = await self._read("available devices")
        if retry and await self._stop_retry():
            return
        if not isinstance(page, Devices) or page.host is None:
            raise UnknownScreen("one available host")
        await self._tap(page.host)

    async def _dialog(self) -> Dialog | CancelOnly:
        await self._unlocked()
        await self._select()
        if self.ends.host in self.bonds.devices:
            while self.helper.passkey is None:
                await asyncio.sleep(POLL)
                if not await self._phone_bonded():
                    if self.helper.passkey is None:
                        await self._select(retry=True)
                    break
        while True:
            await asyncio.sleep(POLL)
            self._open()
            await asyncio.to_thread(
                self.call, "waitForIdle", [phone.SETTLE_MS], CALL_TIMEOUT
            )
            page = await self._read("a pairing dialog")
            if isinstance(page, (Dialog, CancelOnly)):
                return page
            if not isinstance(page, Devices):
                raise UnknownScreen("a pairing dialog")

    async def _finish(self, point: Point) -> None:
        self.deadline = monotonic() + FINISH
        await self._tap(point)
        while self.helper.moved.state is LinkState.PAIRING:
            self._check()
            await asyncio.sleep(POLL)
        self._check()
        if self.helper.moved.state is not LinkState.DOWN or self.helper.ends != Ends(
            self.ends.host, self.bonds.address
        ):
            raise CommandFailed()

    async def run(self) -> Literal["confirmed", "passkeys differ", "refused"]:
        self.deadline = monotonic() + WINDOW
        self._check()
        before = self.helper.moved
        if self.helper.ends != self.ends or before.state not in (
            LinkState.DOWN,
            LinkState.UNBONDED,
        ):
            raise CommandFailed()
        self.link.bonds = None
        self.link.ask(Pair(WINDOW))
        answer: Confirm | Refuse | None = None
        try:
            while self.helper.moved is before:
                self._check()
                await asyncio.sleep(POLL)
            first = await self._dialog()
            while (key := self.helper.passkey) is None:
                self._open()
                await asyncio.sleep(POLL)
            last = await self._read("the same pairing dialog")
            if self.helper.passkey != key:
                raise CommandFailed()
            if not isinstance(last, (Dialog, CancelOnly)):
                raise UnknownScreen("the same pairing dialog")
            if isinstance(last, Dialog) and first == last and last.passkey == key:
                answer = Confirm(key)
                self.link.ask(answer)
                await self._finish(last.confirm)
                return "confirmed"
            answer = Refuse(key)
            self.link.ask(answer)
            await self._tap(last.cancel)
            if isinstance(last, Dialog) and last.passkey != key:
                return "passkeys differ"
            return "refused"
        finally:
            if self.link.helper is self.helper:
                if answer is None and self.helper.passkey is not None:
                    self.link.ask(Refuse(self.helper.passkey))
                elif answer is None or (
                    isinstance(answer, Confirm)
                    and self.helper.moved.state is LinkState.PAIRING
                ):
                    self.link.ask(CancelPairing())
