import asyncio

from bumble.device import Device, DeviceConfiguration
from bumble.transport import open_transport


async def main() -> None:
    async with (
        await open_transport("android-netsim:name=neighbor") as radio,
        await open_transport("android-netsim:name=host") as controller,
    ):
        neighbor = Device.from_config_with_hci(
            DeviceConfiguration(
                name="puppetroid 000027",
                classic_enabled=True,
                le_enabled=False,
            ),
            radio.source,
            radio.sink,
        )
        await neighbor.power_on()
        await neighbor.set_discoverable(True)
        async with await open_transport("vhci") as host:
            controller.source.set_packet_sink(host.sink)
            host.source.set_packet_sink(controller.sink)
            await host.source.terminated


asyncio.run(main())
