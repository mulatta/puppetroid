import asyncio

from bumble.transport import android_netsim, open_transport

make_chip = android_netsim.Chip
android_netsim.Chip = lambda **chip: make_chip(address="00:11:22:33:44:55", **chip)


async def main():
    async with await open_transport("android-netsim") as controller:
        await asyncio.sleep(1)
        async with await open_transport("vhci") as host:
            controller.source.set_packet_sink(host.sink)
            host.source.set_packet_sink(controller.sink)
            await host.source.terminated


asyncio.run(main())
