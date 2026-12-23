import asyncio
from typing import Any, cast

from dbus_fast import Message, MessageType, Variant
from dbus_fast.aio import MessageBus

from puppetroid.audio_helper.bus import ADAPTER, BLUEZ, DEVICE, Bus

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
        self.objects = objects or {FIRST: controller()}
        self.there = True
        self.hangs = False
        self.busy = 0
        self.did: list[tuple[str, object]] = []
        self.opening: asyncio.Future[Message] | None = None

    def bus(self) -> Bus:
        return Bus(cast(MessageBus, self))

    def add_message_handler(self, _: object) -> None:
        pass

    def export(self, *_: object) -> None:
        pass

    async def call(self, message: Message) -> Message:
        match message.member:
            case "NameHasOwner":
                return self.reply("b", message.body[0] != BLUEZ or self.there)
            case "GetNameOwner":
                return self.reply("s", ":1.1")
            case "GetManagedObjects" if message.destination == BLUEZ:
                return self.reply("a{oa{sa{sv}}}", self.objects)
            case "GetManagedObjects":
                return self.reply("a{oa{sa{sv}}}", {})
            case "Open":
                self.opening = asyncio.get_running_loop().create_future()
                return await asyncio.shield(self.opening)
            case "Set" if self.hangs:
                await asyncio.Event().wait()
            case "Set" if self.busy:
                self.busy -= 1
                return self.refusal(f"{BLUEZ}.Error.Busy")
            case "Get" if message.path not in self.objects:
                return self.refusal("org.freedesktop.DBus.Error.UnknownObject")
            case "Set":
                self.did.append((message.body[1], message.body[2].value))
        return Message(message_type=MessageType.METHOD_RETURN, reply_serial=1)

    @staticmethod
    def refusal(name: str) -> Message:
        return Message(
            message_type=MessageType.ERROR,
            reply_serial=1,
            error_name=name,
            signature="s",
            body=["refused"],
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
