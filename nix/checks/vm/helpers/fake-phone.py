import asyncio
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any

from bumble import hci, hfp, l2cap, rfcomm
from bumble.core import BaseBumbleError, PhysicalTransport
from bumble.device import Connection, Device, DeviceConfiguration, ScoLink
from bumble.pairing import PairingConfig, PairingDelegate
from bumble.transport import open_transport

NAME, TRANSPORT = sys.argv[1:]
CVSD, MSBC = hfp.AudioCodec.CVSD, hfp.AudioCodec.MSBC
VOICES = {
    codec: Path(os.environ["VOICES"], codec.name).read_bytes() for codec in (CVSD, MSBC)
}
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
    supported_audio_codecs=[CVSD, MSBC],
)
SEQUENCE = (0x08, 0x38, 0xC8, 0xF8)


class Gateway(hfp.AgProtocol):
    # BlueALSA sends AT+CMER with a fifth value, which bumble does not take.
    def _on_cmer(
        self,
        mode: bytes,
        keypad: bytes | None = None,
        display: bytes | None = None,
        indicator: bytes = b"",
        *_: bytes,
    ) -> None:
        super()._on_cmer(mode, keypad, display, indicator)


class Shared(rfcomm.Multiplexer):
    # bumble takes no channel that the peer opens on a connection of bumble.
    def on_mcc_pn(self, c_r: bool, pn: rfcomm.RFCOMM_MCC_PN) -> None:
        if not c_r:
            return super().on_mcc_pn(c_r, pn)
        assert self.acceptor is not None
        size = self.acceptor(pn.dlci >> 1)
        assert size is not None
        channel = rfcomm.DLC(
            self, pn.dlci, pn.max_frame_size, pn.initial_credits, *size
        )
        self.dlcs[pn.dlci] = channel
        channel.on("open", lambda: self.emit("dlc", channel))
        channel.accept()


class Screen(PairingDelegate):
    def __init__(self) -> None:
        super().__init__(PairingDelegate.DISPLAY_OUTPUT_AND_YES_NO_INPUT)
        self.shown: str | None = None
        self.blind = False
        self.tapped: asyncio.Future[bool] | None = None

    async def compare_numbers(self, number: int, digits: int) -> bool:
        self.shown = f"{number:0{digits}}"
        self.tapped = asyncio.get_running_loop().create_future()
        try:
            return await self.tapped
        finally:
            self.shown = None


class Phone:
    def __init__(self, device: Device, screen: Screen) -> None:
        self.device, self.screen = device, screen
        self.connection: Connection | None = None
        self.gateway: Gateway | None = None
        self.codec: hfp.AudioCodec | None = None
        self.ready = asyncio.Event()
        self.sco: ScoLink | None = None
        self.speaking: asyncio.Task[None] | None = None
        self.deaf = False
        self.unheard: list[tuple[Gateway, bytes]] = []
        self.lag = 0.0
        self.eager = False
        self.flees = False
        self.opens_sco = True
        self.waiting: list[Any] | None = None
        self.said: list[str] = []
        self.heard: list[tuple[float, bytes]] = []
        self.events: list[dict[str, Any]] = []
        self.tasks: set[asyncio.Task[None]] = set()
        self.server = rfcomm.Server(device)
        channel = self.server.listen(self.on_channel)
        device.sdp_service_records = {1: hfp.make_ag_sdp_records(1, channel, CONFIG)}
        self.answer_search = device.sdp_server.on_pdu
        device.sdp_server.on_pdu = self.on_search
        manager = device.l2cap_channel_manager
        self.open_l2cap = manager.on_l2cap_connection_request
        manager.on_l2cap_connection_request = self.on_l2cap_request
        device.on("connection", self.on_connection)
        device.on("sco_connection", self.on_sco)

    def note(self, what: str, **more: Any) -> None:
        self.events.append({"t": time.monotonic(), "what": what, **more})
        print(json.dumps(self.events[-1]), flush=True)

    def start(self, work: Any) -> asyncio.Task[None]:
        task = asyncio.create_task(work)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task

    def on_connection(self, connection: Connection) -> None:
        self.connection = connection
        self.note("connected")
        connection.on("disconnection", self.on_disconnection)
        if self.eager:
            self.waiting = []
            self.start(self.open_first(connection))

    def on_l2cap_request(self, *request: Any) -> None:
        if self.waiting is not None:
            self.waiting.append(request)
        elif self.lag:
            loop = asyncio.get_running_loop()
            loop.call_later(self.lag, self.open_l2cap, *request)
        else:
            self.open_l2cap(*request)

    def on_search(self, request: bytes) -> None:
        self.note("searched")
        self.answer_search(request)

    def on_disconnection(self, _: int) -> None:
        self.note("disconnected")
        self.connection = self.gateway = self.sco = None

    def on_channel(self, channel: rfcomm.DLC) -> None:
        gateway = self.gateway = Gateway(channel, CONFIG)
        self.codec = None
        self.ready = asyncio.Event()
        gateway.on("slc_complete", self.ready.set)
        read = gateway._read_at

        def hear(data: bytes) -> None:
            self.said += [line.decode() for line in bytes(data).split(b"\r") if line]
            if self.deaf:
                self.unheard.append((gateway, data))
            elif self.gateway is gateway:
                read(data)

        channel.sink = hear
        gateway.on("codec_connection_request", lambda: self.start(self.offer(gateway)))
        self.note("profile")
        if self.flees:
            self.start(self.leave())

    async def choose(self, gateway: Gateway, codec: hfp.AudioCodec) -> None:
        if gateway.supported_audio_codecs and self.codec != codec:
            await gateway.negotiate_codec(codec)
            self.codec = codec
            self.note("codec", codec=codec.name)

    async def offer(self, gateway: Gateway) -> None:
        wide = MSBC in gateway.supported_audio_codecs
        await self.choose(gateway, MSBC if wide else CVSD)

    def on_sco(self, link: ScoLink) -> None:
        assert self.gateway is not None
        codec = self.gateway.active_codec
        self.sco = link
        self.heard = []
        self.note("sco", codec=codec.name)
        link.sink = lambda packet: self.heard.append(
            (time.monotonic(), bytes(packet.data))
        )
        link.on("disconnection", self.on_sco_disconnection)
        self.speaking = self.start(self.speak(link, codec))

    def on_sco_disconnection(self, _: int) -> None:
        self.note("sco gone")
        self.sco = None
        if self.speaking is not None:
            self.speaking.cancel()

    async def speak(self, link: ScoLink, codec: hfp.AudioCodec) -> None:
        size, tick = (57, 0.0075) if codec == MSBC else (60, 60 / 16000)
        voice = VOICES[codec]
        packets = [
            voice[at : at + size] for at in range(0, len(voice) - size + 1, size)
        ]
        sent, began = 0, time.monotonic()
        while True:
            packet = packets[sent % len(packets)]
            if codec == MSBC:
                packet = bytes((0x01, SEQUENCE[sent % 4])) + packet + b"\0"
            self.device.host.send_sco_sdu(link.handle, packet)
            sent += 1
            await asyncio.sleep(max(0, began + sent * tick - time.monotonic()))

    async def reach(self, host: str) -> Connection:
        return self.connection or await self.device.connect(
            host, transport=PhysicalTransport.BR_EDR
        )

    async def pair(self, host: str) -> None:
        connection = await self.reach(host)
        self.start(self.authenticate(connection))

    async def authenticate(self, connection: Connection) -> None:
        try:
            await connection.authenticate()
            await connection.encrypt()
            self.note("paired")
        except BaseBumbleError:
            self.note("not paired")

    async def connect(self, host: str) -> None:
        connection = await self.reach(host)
        await connection.authenticate()
        await connection.encrypt()
        found = await hfp.find_hf_sdp_record(connection)
        assert found is not None
        multiplexer = await rfcomm.Client(connection).start()
        self.on_channel(await multiplexer.open_dlc(found[0]))

    async def barge_in(self, host: str) -> None:
        connection = await self.reach(host)
        found = await hfp.find_hf_sdp_record(connection)
        assert found is not None
        self.start(self.open_channel(connection, found[0]))

    async def open_channel(self, connection: Connection, channel: int) -> None:
        try:
            await connection.authenticate()
            await connection.encrypt()
            multiplexer = await rfcomm.Client(connection).start()
            await multiplexer.open_dlc(channel)
            self.note("barged in")
        except BaseBumbleError:
            self.note("not let in")

    async def open_first(self, connection: Connection) -> None:
        try:
            await connection.authenticate()
            await connection.encrypt()
            found = await hfp.find_hf_sdp_record(connection)
            assert found is not None
            multiplexer = Shared(
                await connection.create_l2cap_channel(
                    l2cap.ClassicChannelSpec(
                        psm=rfcomm.RFCOMM_PSM, mtu=rfcomm.RFCOMM_DEFAULT_L2CAP_MTU
                    )
                ),
                rfcomm.Multiplexer.Role.INITIATOR,
            )
            multiplexer.acceptor = self.server.accept_dlc
            multiplexer.on("dlc", self.server.on_dlc)
            await multiplexer.connect()
            self.on_channel(await multiplexer.open_dlc(found[0]))
            self.note("was first")
        except BaseBumbleError:
            self.note("was refused")
        finally:
            requests, self.waiting = self.waiting or [], None
            for request in requests:
                self.open_l2cap(*request)

    async def sneak(self, host: str) -> None:
        await self.show_pairing(False)
        connection = await self.reach(host)
        await asyncio.sleep(1)
        found = await hfp.find_hf_sdp_record(connection)
        assert found is not None
        await self.show_pairing(True)
        self.screen.blind = True
        try:
            multiplexer = await rfcomm.Client(connection).start()
            self.on_channel(await multiplexer.open_dlc(found[0]))
        finally:
            self.screen.blind = False

    async def show_pairing(self, on: bool) -> None:
        await self.device.send_sync_command(
            hci.HCI_Write_Simple_Pairing_Mode_Command(simple_pairing_mode=int(on))
        )

    async def screen_shows(self) -> str | None:
        return self.screen.shown

    async def tap(self, yes: bool) -> None:
        assert self.screen.tapped is not None
        if not self.screen.tapped.done():
            self.screen.tapped.set_result(yes)

    async def call(self, name: str) -> None:
        assert self.gateway is not None and self.connection is not None
        await asyncio.wait_for(self.ready.wait(), 5)
        codec = hfp.AudioCodec[name]
        self.gateway.send_ring()
        self.gateway.update_ag_indicator(hfp.AgIndicator.CALL, 1)
        await self.choose(self.gateway, codec)
        if not self.opens_sco:
            return
        setting = (
            hfp.DefaultCodecParameters.ESCO_MSBC_T2
            if codec == MSBC
            else hfp.DefaultCodecParameters.ESCO_CVSD_S4
        )
        await self.device.send_async_command(
            hci.HCI_Enhanced_Setup_Synchronous_Connection_Command(
                connection_handle=self.connection.handle,
                **hfp.ESCO_PARAMETERS[setting].asdict(),
            )
        )

    async def hang_up(self) -> None:
        if self.gateway is not None:
            self.gateway.update_ag_indicator(hfp.AgIndicator.CALL, 0)
        if self.sco is not None:
            await self.sco.disconnect()

    async def leave(self) -> None:
        if self.connection is not None:
            await self.connection.disconnect()

    async def turn_deaf(self, deaf: bool) -> None:
        self.deaf = deaf
        unheard, self.unheard = self.unheard, []
        for gateway, data in unheard:
            if self.gateway is gateway:
                gateway._read_at(data)

    async def turn_eager(self, eager: bool) -> None:
        self.eager = eager

    async def turn_fleeing(self, flees: bool) -> None:
        self.flees = flees

    async def open_sco(self, opens: bool) -> None:
        self.opens_sco = opens

    async def answer_late(self, seconds: float) -> None:
        self.lag = seconds

    async def bonds(self) -> tuple[str, list[str]]:
        assert self.device.keystore is not None
        devices = await self.device.keystore.get_all()
        return self.device.public_address.to_string(False), [
            name.removesuffix("/P") for name, _ in devices
        ]

    async def state(self) -> dict[str, Any]:
        return {
            "connected": self.connection is not None,
            "sco": self.sco is not None,
            "bonds": len(await self.device.keystore.get_all())
            if self.device.keystore
            else 0,
        }

    async def list_said(self) -> list[str]:
        return self.said

    async def list_events(self) -> list[dict[str, Any]]:
        return self.events

    async def save_heard(self, path: str) -> None:
        Path(path).write_bytes(b"".join(packet for _, packet in self.heard))
        Path(path + ".json").write_text(
            json.dumps([[at, len(packet)] for at, packet in self.heard])
        )


async def main() -> None:
    logging.basicConfig(level="WARNING")
    async with await open_transport(TRANSPORT) as transport:
        device = Device.from_config_with_hci(
            DeviceConfiguration(
                name=NAME,
                class_of_device=0x5A020C,
                classic_enabled=True,
                le_enabled=False,
                classic_ssp_enabled=True,
                classic_sc_enabled=True,
                keystore=f"JsonKeyStore:/var/lib/{NAME}/keys.json",
            ),
            transport.source,
            transport.sink,
        )
        screen = Screen()
        device.pairing_config_factory = lambda _: PairingConfig(
            sc=True,
            mitm=not screen.blind,
            bonding=True,
            delegate=PairingDelegate() if screen.blind else screen,
        )
        phone = Phone(device, screen)
        ops = {
            "pair": phone.pair,
            "connect": phone.connect,
            "barge_in": phone.barge_in,
            "sneak": phone.sneak,
            "screen": phone.screen_shows,
            "tap": phone.tap,
            "call": phone.call,
            "hang_up": phone.hang_up,
            "leave": phone.leave,
            "deaf": phone.turn_deaf,
            "eager": phone.turn_eager,
            "flees": phone.turn_fleeing,
            "lag": phone.answer_late,
            "sco": phone.open_sco,
            "state": phone.state,
            "bonds": phone.bonds,
            "said": phone.list_said,
            "events": phone.list_events,
            "heard": phone.save_heard,
        }
        await device.power_on()
        await device.set_connectable(True)

        async def serve(
            reader: asyncio.StreamReader, writer: asyncio.StreamWriter
        ) -> None:
            op, *args = json.loads(await reader.readline())
            try:
                reply = {"ok": await asyncio.wait_for(ops[op](*args), 30)}
            except Exception as e:
                logging.getLogger(NAME).exception("%s failed", op)
                reply = {"error": repr(e)}
            writer.write(json.dumps(reply).encode() + b"\n")
            await writer.drain()
            writer.close()

        socket = Path(f"/run/{NAME}/ask.sock")
        await asyncio.start_unix_server(serve, socket)
        socket.chmod(0o666)
        await transport.source.terminated


asyncio.run(main())
