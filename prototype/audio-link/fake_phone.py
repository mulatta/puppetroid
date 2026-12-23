import asyncio
import json
import logging
import os
import sys
import time
from pathlib import Path

from bumble import hci, hfp, rfcomm
from bumble.core import BaseBumbleError, PhysicalTransport
from bumble.device import Device, DeviceConfiguration
from bumble.pairing import PairingConfig, PairingDelegate
from bumble.transport import open_transport

VOICES = {
    wide: Path(os.environ[name]).read_bytes()
    for wide, name in ((True, "VOICE_MSBC"), (False, "VOICE_CVSD"))
}
HERE = "C0:FF:EE:00:00:01"
ME = os.environ.get("ME", "phone")
H2 = (0x08, 0x38, 0xC8, 0xF8)
CONFIG = hfp.AgConfiguration(
    supported_ag_features=[
        hfp.AgFeature.CODEC_NEGOTIATION,
        hfp.AgFeature.ESCO_S4_SETTINGS_SUPPORTED,
        hfp.AgFeature.ENHANCED_CALL_STATUS,
    ],
    supported_ag_indicators=[
        hfp.AgIndicatorState.call(),
        hfp.AgIndicatorState.callsetup(),
        hfp.AgIndicatorState.callheld(),
        hfp.AgIndicatorState.service(),
        hfp.AgIndicatorState.signal(),
        hfp.AgIndicatorState.roam(),
        hfp.AgIndicatorState.battchg(),
    ],
    supported_hf_indicators=[],
    supported_ag_call_hold_operations=[],
    supported_audio_codecs=[hfp.AudioCodec.CVSD, hfp.AudioCodec.MSBC],
)


class Gateway(hfp.AgProtocol):
    def _on_cmer(self, mode, keypad=None, display=None, indicator=b"", *buffer):
        super()._on_cmer(mode, keypad, display, indicator)


class Screen(PairingDelegate):
    def __init__(self):
        super().__init__(PairingDelegate.IoCapability(int(os.environ.get("IO", "1"))))
        self.shown = None
        self.answer = None

    async def compare_numbers(self, number, digits):
        self.shown = f"{number:0{digits}}"
        self.answer = asyncio.get_running_loop().create_future()
        try:
            return await self.answer
        finally:
            self.shown = None


class Phone:
    def __init__(self, device, screen):
        self.device, self.screen = device, screen
        self.ag = self.sco = self.connection = None
        self.said, self.heard, self.events = [], [], []
        self.speaks = None
        self.stopped_speaking = False
        self.mute = False
        self.packets = b""
        channel = rfcomm.Server(device).listen(self.on_dlc)
        device.sdp_service_records = {1: hfp.make_ag_sdp_records(1, channel, CONFIG)}
        device.on("sco_connection", self.on_sco)
        device.on("connection", self.on_connection)

    def note(self, what, **more):
        self.events.append({"t": time.monotonic(), "what": what, **more})
        print(json.dumps(self.events[-1]), flush=True)

    def on_connection(self, connection):
        self.connection = connection
        if ME == "stranger":
            connection.pairing_peer_io_capability = 1
            connection.pairing_peer_authentication_requirements = 5
        self.note("acl up")
        connection.on("disconnection", self.on_gone)

    def on_gone(self, reason):
        self.note("acl down", reason=int(reason))
        self.connection = self.ag = self.sco = None

    def on_dlc(self, dlc):
        self.ag = Gateway(dlc, CONFIG)
        self.negotiated = None
        read = self.ag._read_at

        def heard(data):
            for line in bytes(data).split(b"\r"):
                if line:
                    self.said.append(line.decode())
            if not self.mute:
                read(data)

        dlc.sink = heard
        self.ag.on("codec_connection_request", lambda: self.codec(hfp.AudioCodec.MSBC))
        self.note("rfcomm up")

    def codec(self, codec):
        self.negotiated = codec
        asyncio.ensure_future(self.ag.negotiate_codec(codec))

    def on_sco(self, link):
        self.sco = link
        self.heard = []
        self.note("sco up", codec=int(self.ag.active_codec))
        link.sink = lambda packet: self.heard.append(
            (time.monotonic(), bytes(packet.data))
        )
        link.on("disconnection", self.on_sco_gone)
        self.speaks = asyncio.ensure_future(self.speak(link))

    def on_sco_gone(self, reason):
        self.note("sco down", reason=int(reason))
        self.sco = None
        if self.speaks:
            self.speaks.cancel()

    async def speak(self, link):
        wide = self.ag.active_codec == hfp.AudioCodec.MSBC
        size, tick = (57, 0.0075) if wide else (60, 60 / 16000)
        voice = VOICES[wide]
        n, start = 0, time.monotonic()
        while True:
            at = n * size % (len(voice) - len(voice) % size)
            chunk = voice[at : at + size]
            if wide:
                chunk = bytes((0x01, H2[n % 4])) + chunk + b"\0"
            if not self.stopped_speaking:
                self.device.host.send_sco_sdu(link.handle, chunk)
            n += 1
            await asyncio.sleep(max(0, start + n * tick - time.monotonic()))

    async def do(self, op, *args):
        if op == "pair":
            c = self.connection or await self.device.connect(
                args[0], transport=PhysicalTransport.BR_EDR
            )
            asyncio.ensure_future(self.pair(c))
        elif op == "screen":
            return self.screen.shown
        elif op == "io":
            self.screen.io_capability = PairingDelegate.IoCapability(int(args[0]))
        elif op == "sneak":
            await self.simple_pairing(False)
            c = self.connection or await self.device.connect(
                args[0], transport=PhysicalTransport.BR_EDR
            )
            await asyncio.sleep(1)
            channel, *_ = await hfp.find_hf_sdp_record(c)
            await self.simple_pairing(True)
            mux = await rfcomm.Client(c).start()
            self.on_dlc(await mux.open_dlc(channel))
        elif op == "tap":
            self.screen.answer.set_result(args[0] == "yes")
        elif op == "connect":
            c = self.connection or await self.device.connect(
                args[0], transport=PhysicalTransport.BR_EDR
            )
            await c.authenticate()
            await c.encrypt()
            channel, *_ = await hfp.find_hf_sdp_record(c)
            mux = await rfcomm.Client(c).start()
            self.on_dlc(await mux.open_dlc(channel))
        elif op == "services":
            from bumble import core, sdp

            async with sdp.Client(self.connection) as client:
                found = await client.search_attributes(
                    [
                        core.BT_PUBLIC_BROWSE_ROOT
                        if hasattr(core, "BT_PUBLIC_BROWSE_ROOT")
                        else core.BT_L2CAP_PROTOCOL_ID
                    ],
                    [sdp.SDP_SERVICE_CLASS_ID_LIST_ATTRIBUTE_ID],
                )
            return [str(a.value) for r in found for a in r]
        elif op == "call":
            codec = hfp.AudioCodec[args[0]]
            self.ag.send_ring()
            self.ag.update_ag_indicator(hfp.AgIndicator.CALL, 1)
            if self.negotiated != codec and "at once" not in args:
                await self.ag.negotiate_codec(codec)
                self.negotiated = codec
            await self.open_sco()
        elif op == "sco":
            await self.open_sco()
        elif op == "hangup":
            self.ag.update_ag_indicator(hfp.AgIndicator.CALL, 0)
            if self.sco:
                await self.sco.disconnect()
        elif op == "speak":
            self.stopped_speaking = args[0] == "off"
        elif op == "mute":
            self.mute = args[0]
        elif op == "drop":
            await self.connection.disconnect()
        elif op == "said":
            return self.said
        elif op == "events":
            return self.events
        elif op == "visible":
            await self.device.set_discoverable(True)
        elif op == "keys":
            return len(await self.device.keystore.get_all())
        elif op == "forget":
            await self.device.keystore.delete_all()
        elif op == "heard":
            return self.write_heard(args[0])
        elif op == "seconds":
            wide = self.ag.active_codec == hfp.AudioCodec.MSBC
            return sum(len(p) for _, p in self.heard) / (8000 if wide else 16000)
        elif op == "state":
            return {
                "acl": self.connection is not None,
                "encrypted": bool(self.connection and self.connection.is_encrypted),
                "slc": bool(self.ag and self.ag.indicator_report_enabled),
                "codec": int(self.ag.active_codec) if self.ag else None,
                "sco": self.sco is not None,
            }

    async def simple_pairing(self, on):
        await self.device.send_sync_command(
            hci.HCI_Write_Simple_Pairing_Mode_Command(simple_pairing_mode=int(on))
        )

    def write_heard(self, name):
        Path(name).write_bytes(b"".join(p for _, p in self.heard))
        Path(name + ".json").write_text(
            json.dumps([[t, len(p)] for t, p in self.heard])
        )
        return len(self.heard)

    async def pair(self, c):
        try:
            await c.authenticate()
            await c.encrypt()
            self.note("paired")
        except BaseBumbleError as e:
            self.note("pairing failed", why=repr(e))

    async def open_sco(self):
        params = hfp.ESCO_PARAMETERS[
            hfp.DefaultCodecParameters.ESCO_MSBC_T2
            if self.ag.active_codec == hfp.AudioCodec.MSBC
            else hfp.DefaultCodecParameters.ESCO_CVSD_S4
        ]
        await self.device.send_async_command(
            hci.HCI_Enhanced_Setup_Synchronous_Connection_Command(
                connection_handle=self.connection.handle, **params.asdict()
            )
        )


async def main():
    logging.basicConfig(level=os.environ.get("LOG", "INFO"))
    async with await open_transport(sys.argv[1]) as transport:
        device = Device.from_config_with_hci(
            DeviceConfiguration(
                name=os.environ.get("NAME", "fake phone"),
                address=hci.Address(HERE),
                class_of_device=0x5A020C,
                classic_enabled=True,
                le_enabled=False,
                classic_ssp_enabled=True,
                classic_sc_enabled=True,
                keystore=f"JsonKeyStore:/var/tmp/{ME}.json",
            ),
            transport.source,
            transport.sink,
        )
        screen = Screen()
        device.pairing_config_factory = lambda c: PairingConfig(
            sc=True, mitm=screen.io_capability != 3, bonding=True, delegate=screen
        )
        phone = Phone(device, screen)
        await device.power_on()
        await device.set_connectable(True)
        await device.set_discoverable("NAME" in os.environ)
        print("address", device.public_address, flush=True)

        async def serve(reader, writer):
            line = json.loads(await reader.readline())
            try:
                reply = {"ok": await asyncio.wait_for(phone.do(*line), 30)}
            except Exception as e:
                logging.getLogger(ME).exception("op %s", line)
                reply = {"error": f"{e!r}: {e}"}
            writer.write(json.dumps(reply).encode() + b"\n")
            await writer.drain()
            writer.close()

        await asyncio.start_unix_server(serve, f"/run/{ME}/phone.sock")
        await transport.source.terminated


asyncio.run(main())
