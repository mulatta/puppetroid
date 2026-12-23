import asyncio
import errno
import os

from bumble.device import Device, DeviceConfiguration
from bumble.transport import open_transport
from bumble.transport.common import StreamPacketSink, Transport


class VhciSink:
    def __init__(self, host: Transport) -> None:
        assert isinstance(host.sink, StreamPacketSink)
        self.fd = host.sink.transport.get_extra_info("pipe").fileno()
        self.terminated = host.source.terminated

    def on_packet(self, packet: bytes) -> None:
        try:
            os.write(self.fd, packet)
        except OSError as error:
            if error.errno == errno.ENXIO:
                print("vhci rejected a packet after power off", flush=True)
            elif not self.terminated.done():
                self.terminated.set_exception(error)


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
            controller.source.set_packet_sink(VhciSink(host))
            host.source.set_packet_sink(controller.sink)
            await host.source.terminated


asyncio.run(main())
