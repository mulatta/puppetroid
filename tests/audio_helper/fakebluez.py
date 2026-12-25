import asyncio
from collections.abc import Callable
from typing import Any, cast

from dbus_fast import Message, MessageFlag, MessageType, Variant
from dbus_fast.aio import MessageBus

from puppetroid.audio_helper.bus import ADAPTER, BLUEZ, DEVICE, Bus

NAME, STRANGER = ":1.1", ":1.66"
FIRST, SECOND = "/org/bluez/hci0", "/org/bluez/hci1"


def controller(powered: bool = False) -> dict[str, dict[str, Variant]]:
    return {
        ADAPTER: {
            "Address": Variant("s", "02:00:00:00:00:01"),
            "Powered": Variant("b", powered),
            "Discoverable": Variant("b", False),
        }
    }


def device(adapter: str, address: str) -> dict[str, dict[str, Variant]]:
    return {
        DEVICE: {
            "Address": Variant("s", address),
            "Adapter": Variant("o", adapter),
            "Bonded": Variant("b", True),
            "Connected": Variant("b", False),
        }
    }


class FakeBluez:
    def __init__(self, objects: dict[str, Any] | None = None) -> None:
        self.objects = {FIRST: controller()} if objects is None else objects
        self.there = True
        self.started = False
        self.hangs: set[str] = set()
        self.busy = 0
        self.unreached = ""
        self.did: list[tuple[str, object]] = []
        self.opening: asyncio.Future[Message] | None = None
        self.receive: Callable[[Message], None] | None = None

    def bus(self) -> Bus:
        return Bus(cast(MessageBus, self))

    def add_message_handler(self, receive: Callable[[Message], None]) -> None:
        self.receive = receive

    def says(self, path: str, member: str, *body: object, sender: str = NAME) -> None:
        assert self.receive is not None
        self.receive(
            Message(
                message_type=MessageType.SIGNAL,
                sender=sender,
                path=path,
                interface="org.freedesktop.DBus.Properties",
                member=member,
                signature="s",
                body=list(body),
            )
        )

    def turned(self, on: bool, sender: str = NAME) -> None:
        power = {"Powered": Variant("b", on)}
        self.says(FIRST, "PropertiesChanged", ADAPTER, power, [], sender=sender)

    def export(self, *_: object) -> None:
        pass

    async def call(self, message: Message) -> Message:
        if message.destination == BLUEZ and not self.there:
            self.started = MessageFlag.NO_AUTOSTART not in message.flags
            return self.refusal("org.freedesktop.DBus.Error.ServiceUnknown")
        if message.destination == BLUEZ and message.member in self.hangs:
            await asyncio.Event().wait()
        match message.member:
            case "NameHasOwner":
                return self.reply("b", message.body[0] != BLUEZ or self.there)
            case "GetNameOwner":
                return self.reply("s", NAME)
            case "GetManagedObjects" if message.destination == BLUEZ:
                return self.reply("a{oa{sa{sv}}}", self.objects)
            case "GetManagedObjects":
                return self.reply("a{oa{sa{sv}}}", {})
            case "Open":
                self.opening = asyncio.get_running_loop().create_future()
                return await asyncio.shield(self.opening)
            case "Set" if self.busy:
                self.busy -= 1
                return self.refusal(f"{BLUEZ}.Error.Busy")
            case "ConnectProfile" if self.unreached:
                return self.refusal(f"{BLUEZ}.Error.Failed", self.unreached)
            case "Get" if message.path not in self.objects:
                return self.refusal("org.freedesktop.DBus.Error.UnknownObject")
            case "Set":
                name, value = message.body[1], message.body[2].value
                self.did.append((name, value))
                if name == "Powered":
                    self.turned(value)
        return Message(message_type=MessageType.METHOD_RETURN, reply_serial=1)

    @staticmethod
    def refusal(name: str, text: str = "refused") -> Message:
        return Message(
            message_type=MessageType.ERROR,
            reply_serial=1,
            error_name=name,
            signature="s",
            body=[text],
        )

    @staticmethod
    def reply(
        signature: str, *body: object, unix_fds: list[int] | None = None
    ) -> Message:
        return Message(
            message_type=MessageType.METHOD_RETURN,
            reply_serial=1,
            signature=signature,
            body=list(body),
            unix_fds=unix_fds or [],
        )
