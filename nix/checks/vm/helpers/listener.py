import asyncio
import sys

from dbus_fast import BusType, Message, MessageType
from dbus_fast.aio import MessageBus


def heard(message):
    if message.message_type is MessageType.SIGNAL and message.member != "NameAcquired":
        print(sys.argv[1], message.path, message.member, flush=True)


async def main():
    bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
    bus.add_message_handler(heard)
    await bus.call(
        Message(
            destination="org.freedesktop.DBus",
            path="/org/freedesktop/DBus",
            interface="org.freedesktop.DBus",
            member="AddMatch",
            signature="s",
            body=[f"type='signal',sender='{sys.argv[1]}'"],
        )
    )
    print("listening", flush=True)
    await asyncio.Future()


asyncio.run(main())
