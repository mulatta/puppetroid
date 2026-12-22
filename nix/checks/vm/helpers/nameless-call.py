import asyncio
import sys

from dbus_fast import BusType, Message
from dbus_fast.aio import MessageBus


async def main(name, path, member):
    bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
    reply = await bus.call(Message(destination=name, path=path, member=member))
    print(reply.error_name or "answered", *reply.body)


asyncio.run(main(*sys.argv[1:]))
