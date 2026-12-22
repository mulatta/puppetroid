import asyncio

from bumble.transport import open_transport


async def main():
    async with await open_transport("android-netsim") as controller:
        await asyncio.sleep(1)
        async with await open_transport("vhci") as host:
            controller.source.set_packet_sink(host.sink)
            host.source.set_packet_sink(controller.sink)
            await host.source.terminated


asyncio.run(main())
