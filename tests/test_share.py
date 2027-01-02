import asyncio
import base64
import hashlib
import io
import json
from collections.abc import Sequence
from typing import Any
from unittest import mock

from fakeadb import FakeAdb
from fakecompanion import Adapter, Phone
from recorded import Recorded
from test_companion import MSG, OwnerSocket
from test_open_share import CHAT, SharePhone

from puppetroid import adb
from puppetroid.adapter import Connection, connect
from puppetroid.adapter.nodes import Failed, Failure
from puppetroid.adapter.request import PIECE
from puppetroid.adapter.screen import Device
from puppetroid.phone import Done, Offered, Outcome, Unknown, open_share

PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 1000
SHOP = "com.example.shop"
CONFIG: dict[str, Any] = {
    "version": 1,
    "devices": {"phone": {"notifications": [MSG], "screen": True}},
    "adapters": {
        "messenger": {
            "device": "phone",
            "user": "messenger",
            "requires": {"notifications": [MSG], "screen": True},
            "claims": [f"notifications/{MSG}"],
        },
        "sms": {
            "device": "phone",
            "user": "sms",
            "requires": {"notifications": [MSG], "screen": True},
        },
    },
}


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


class Files(OwnerSocket):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.configure(CONFIG)
        self.owner.open_share = self.open_share
        self.started: list[tuple[str, str, Sequence[Offered]]] = []
        self.start: Outcome = Done()
        self.answer: dict[str, Any] | None = {"outcome": "executed"}
        self.phone = await self.up()
        self.stored: dict[str, bytes] = {}
        self.whole: set[str] = set()
        self.heard: list[str] = []
        self.clears = 0
        self.withdraws = True
        self.spoil: dict[str, Any] = {}
        self.serving = asyncio.create_task(self.serve(self.phone))
        self.addCleanup(self.serving.cancel)

    def configure(self, config: dict[str, Any]) -> None:
        self.config.write_text(json.dumps(config))
        self.assertTrue(self.owner.load())

    async def serve(self, phone: Phone) -> None:
        while (message := await phone.reader.readline()) != b"":
            said = json.loads(message)
            self.heard.append(said["type"])
            if said["type"] == "withdraw" and self.withdraws:
                offered = {file.stream for *_, files in self.started for file in files}
                for stream in offered:
                    self.stored.pop(stream, None)
                phone.send(type="withdrawn", id=said["id"], streams=list(offered))
            if said["type"] == "clear":
                self.clears += 1
                for stream in said["streams"]:
                    self.stored.pop(stream, None)
                    self.whole.discard(stream)
            if said["type"] != "piece":
                continue
            stream = said["stream"]
            data = self.stored.get(stream, b"") + base64.b64decode(said["data"])
            self.stored[stream] = data
            if not said["last"]:
                continue
            self.whole.add(stream)
            answer = {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            phone.send(
                type="stored",
                id=said["id"],
                **(answer | self.spoil if "reason" not in self.spoil else self.spoil),
            )

    def open_share(
        self,
        name: str,
        id: str,
        package: str,
        shortcut: str,
        files: Sequence[Offered],
    ) -> Outcome:
        self.started.append((package, shortcut, files))
        answer = self.answer
        if answer is not None:
            asyncio.run_coroutine_threadsafe(self.tell(id, answer), self.loop).result()
        return self.start

    async def tell(self, id: str, answer: dict[str, Any]) -> None:
        self.phone.send(type="shared", id=id, **answer)

    @property
    def loop(self) -> asyncio.AbstractEventLoop:
        return self.serving.get_loop()

    async def leased(self, name: str = "messenger", **args: Any) -> Adapter:
        adapter = await self.adapter(name)
        await adapter.call("lease.open", **args)
        return adapter

    async def put(
        self, adapter: Adapter, file: str = "a.png", data: bytes = PNG
    ) -> None:
        for at in range(0, len(data), PIECE):
            cut = data[at : at + PIECE]
            last = at + PIECE >= len(data)
            await adapter.call("files.put", file=file, data=b64(cut), last=last)

    async def piece(
        self,
        adapter: Adapter,
        data: bytes = b"ab",
        last: bool = False,
        file: str = "a.png",
    ) -> dict[str, Any]:
        return await adapter.request("files.put", file=file, data=b64(data), last=last)

    async def share(
        self,
        adapter: Adapter,
        *files: str,
        package: str = MSG,
        mime: str = "image/png",
    ) -> dict[str, Any]:
        return await adapter.request(
            "share.send",
            package=package,
            shortcut=CHAT,
            files=[
                {"file": file, "name": file, "mime": mime}
                for file in files or ("a.png",)
            ],
        )

    async def cleared(self, times: int = 1) -> None:
        async with asyncio.timeout(5):
            while self.clears < times:
                await asyncio.sleep(0.01)

    def refused(self, response: dict[str, Any], reason: str | None) -> None:
        self.assertEqual((response["ok"], response.get("reason")), (False, reason))


class Put(Files):
    async def test_the_phone_holds_the_bytes_that_the_adapter_put(self):
        adapter = await self.leased()
        await self.put(adapter)
        self.assertEqual([*self.stored.values()], [PNG])
        self.assertEqual(self.whole, set(self.stored))

    async def library(self) -> Connection:
        self.users.connect_as("messenger")
        connection = await connect("messenger", self.socket)
        self.addAsyncCleanup(connection.close)
        return connection

    async def test_a_file_of_any_size_arrives_whole_and_goes_with_its_block(self):
        phone = await self.library()
        for size in (0, 1, 179999, 180000, 180001, 360000):
            with self.subTest(size=size):
                data = bytes(n % 251 for n in range(size))
                async with phone.put_file("a.png", "image/png", io.BytesIO(data)):
                    self.assertEqual([*self.stored.values()], [data])
                    self.assertEqual(self.whole, set(self.stored))
                async with asyncio.timeout(5):
                    while self.stored:
                        await asyncio.sleep(0.01)

    async def test_files_are_shared_in_a_lease_that_opens_after_them(self):
        phone = await self.library()
        async with (
            phone.put_file("a.png", "image/png", io.BytesIO(PNG)) as picture,
            phone.put_file("b.pdf", "application/pdf", io.BytesIO(b"%PDF")) as pdf,
        ):
            device = Device((await self.leased()).call, MSG)
            shared = await device.share(CHAT, [picture, pdf])
            self.assertEqual(shared, {"outcome": "executed"})
            ((package, shortcut, files),) = self.started
            self.assertEqual((package, shortcut), (MSG, CHAT))
            self.assertEqual(
                [(self.stored[f.stream], f.name, f.mime) for f in files],
                [(PNG, "a.png", "image/png"), (b"%PDF", "b.pdf", "application/pdf")],
            )

    async def test_a_file_that_is_put_again_has_nothing_of_the_one_before(self):
        phone = await self.library()

        class Breaks(io.BytesIO):
            def read(self, size: int | None = -1) -> bytes:
                if self.tell() > PIECE:
                    raise OSError
                return super().read(size)

        with self.assertRaises(OSError):
            async with phone.put_file("a.png", "image/png", Breaks(PNG * 2)):
                pass
        await self.cleared()
        async with (
            phone.put_file("a.png", "image/png", io.BytesIO(PNG)),
            phone.put_file("a.png", "image/png", io.BytesIO(PNG[::-1])),
        ):
            self.assertEqual([*self.stored.values()], [PNG, PNG[::-1]])

    async def test_a_phone_that_reads_nothing_loses_the_file(self):
        adapter = await self.leased()
        self.serving.cancel()
        with mock.patch("puppetroid.companion.REPLY_TIMEOUT", 0.2):
            async with asyncio.timeout(5):
                while (answer := await self.piece(adapter, bytes(PIECE)))["ok"]:
                    pass
        self.refused(answer, "lost")

    async def test_a_file_that_went_with_its_link_takes_no_room(self):
        limited = json.loads(json.dumps(CONFIG))
        limited["devices"]["phone"]["share"] = {"maxBytes": 3}
        self.configure(limited)
        adapter = await self.leased()
        await self.piece(adapter, b"abc", last=True)
        self.phone.close()
        self.serving.cancel()
        self.phone = await self.up()
        serving = asyncio.create_task(self.serve(self.phone))
        self.addCleanup(serving.cancel)
        self.refused(await self.piece(adapter), "lost")
        self.assertTrue((await self.piece(adapter, b"abc", True, "b.png"))["ok"])

    async def test_a_piece_after_the_last_is_refused(self):
        adapter = await self.leased()
        await self.put(adapter)
        self.refused(await self.piece(adapter), "ended")
        self.assertEqual([*self.stored.values()], [PNG])

    async def test_a_file_goes_to_the_phone_while_another_adapter_has_the_screen(self):
        await self.leased("sms")
        adapter = await self.adapter("messenger")
        async with asyncio.timeout(5):
            await self.put(adapter)
        self.assertEqual([*self.stored.values()], [PNG])

    async def test_an_id_that_another_connection_took_is_refused(self):
        first, second = [await self.adapter("messenger") for _ in range(2)]
        await self.piece(first)
        self.refused(await self.piece(second, last=True), "taken")
        self.assertEqual([*self.stored.values()], [b"ab"])

    async def test_the_limit_counts_the_files_of_every_connection(self):
        limited = json.loads(json.dumps(CONFIG))
        limited["devices"]["phone"]["share"] = {"maxBytes": 3}
        self.configure(limited)
        first, second = [await self.adapter("messenger") for _ in range(2)]
        other = await self.adapter("sms")
        await self.piece(first, last=True)
        self.refused(await self.piece(second, file="b.png"), "too_large")
        self.assertTrue((await self.piece(other, last=True))["ok"])
        await first.close()
        await self.cleared()
        self.assertTrue((await self.piece(second, last=True, file="b.png"))["ok"])

    async def test_data_that_is_no_piece_is_refused(self):
        adapter = await self.leased()
        for data in ("not base64", b64(bytes(180001))):
            with self.subTest(data=data[:10]):
                response = await adapter.request(
                    "files.put", file="a.png", data=data, last=True
                )
                self.assertFalse(response["ok"])
        self.assertEqual(self.stored, {})

    async def test_a_piece_beyond_a_limit_of_the_device_changes_nothing(self):
        limited = json.loads(json.dumps(CONFIG))
        limited["devices"]["phone"]["share"] = {"maxBytes": 5}
        limited["devices"]["phone"]["media"] = {"maxFileBytes": 1, "maxTotalBytes": 1}
        self.configure(limited)
        adapter = await self.leased()
        await self.piece(adapter, b"ab")
        self.refused(await self.piece(adapter, b"cdef"), "too_large")
        self.assertTrue((await self.piece(adapter, b"c", last=True))["ok"])
        self.refused(await self.piece(adapter, b"def", file="b.png"), "too_large")
        self.assertTrue((await self.piece(adapter, b"de", True, "b.png"))["ok"])
        self.assertEqual([*self.stored.values()], [b"abc", b"de"])

    async def test_a_file_that_the_phone_did_not_store_whole_is_lost(self):
        for spoil in (
            {"size": 1},
            {"sha256": "0" * 64},
            {"reason": "IOException"},
        ):
            with self.subTest(spoil):
                adapter = await self.leased()
                self.spoil = spoil
                self.refused(await self.piece(adapter, last=True), "lost")
                self.spoil = {}
                self.refused(await self.piece(adapter, last=True), "lost")
                self.refused(await self.share(adapter), "lost")
                self.assertTrue((await self.piece(adapter, file="b.png"))["ok"])
                await adapter.close()
                await self.owner.settle()
        self.assertEqual(self.started, [])

    async def test_a_link_that_broke_loses_what_was_put_before(self):
        adapter = await self.leased()
        await self.put(adapter)
        await self.piece(adapter, file="half.png")
        self.phone.close()
        self.serving.cancel()
        self.phone = await self.up()
        serving = asyncio.create_task(self.serve(self.phone))
        self.addCleanup(serving.cancel)
        self.refused(await self.piece(adapter, last=True, file="half.png"), "lost")
        self.refused(await self.share(adapter), "lost")
        await self.put(adapter, "again.png")
        self.assertEqual(
            (await self.share(adapter, "again.png"))["result"], {"outcome": "executed"}
        )

    async def test_without_a_link_nothing_is_put(self):
        adapter = await self.leased()
        self.phone.close()
        async with asyncio.timeout(5):
            while self.owner.companions["phone"].posted("s1") is not None:
                await asyncio.sleep(0.01)
        self.refused(await self.piece(adapter), "not_connected")


class Send(Files):
    async def test_a_share_names_the_conversation_and_the_files(self):
        adapter = await self.leased()
        await self.put(adapter)
        response = await self.share(adapter)
        self.assertEqual(response["result"], {"outcome": "executed"})
        [stream] = self.stored
        self.assertEqual(
            self.started, [(MSG, CHAT, [Offered(stream, "a.png", "image/png")])]
        )

    async def test_a_share_of_a_file_that_is_not_whole_is_refused(self):
        adapter = await self.leased()
        await self.piece(adapter)
        self.refused(await self.share(adapter), "incomplete")
        self.refused(await self.share(adapter, "other.png"), "unknown_file")
        self.assertEqual(self.started, [])

    async def test_a_share_without_a_lease_is_refused(self):
        adapter = await self.leased()
        await self.put(adapter)
        await adapter.call("lease.close")
        response = await self.share(adapter)
        self.assertEqual(response["error"], "the lease was closed")
        self.assertEqual(self.started, [])

    async def test_an_adapter_has_no_file_of_another(self):
        await self.put(await self.adapter("sms"))
        self.refused(await self.share(await self.leased()), "unknown_file")

    async def test_only_the_claimant_shares_to_an_app(self):
        reader = await self.leased("sms")
        await self.put(reader)
        response = await self.share(reader)
        self.assertEqual(
            response["error"], f"adapter 'sms' holds no claim notifications/{MSG}"
        )
        await reader.close()
        claimant = await self.leased()
        await self.put(claimant)
        response = await self.share(claimant, package=SHOP)
        self.assertEqual(
            response["error"],
            f"adapter 'messenger' holds no claim notifications/{SHOP}",
        )
        self.assertEqual(self.started, [])

    async def test_a_grant_that_lists_no_node_shares_to_its_app(self):
        granted = CONFIG["adapters"]["messenger"] | {
            "requires": {"notifications": [MSG]},
            "grants": {"send": {"app": MSG}},
        }
        self.configure(CONFIG | {"adapters": {"messenger": granted}})
        adapter = await self.leased(grant="send")
        await self.put(adapter)
        self.assertEqual((await self.share(adapter))["result"], {"outcome": "executed"})
        response = await self.share(adapter, package=SHOP)
        self.assertEqual(
            response["error"], "adapter 'messenger' has no grant for share.send"
        )

    async def test_what_the_phone_refuses_is_a_failed_outcome(self):
        adapter = await self.leased()
        await self.put(adapter)
        for start, answer, result in (
            (Failed(Failure.NO_HANDLER), None, {"reason": "no_handler"}),
            (Failed(Failure.UNKNOWN_SHORTCUT), None, {"reason": "unknown_shortcut"}),
            (Done(), {"reason": "locked"}, {"reason": "locked"}),
            (Done(), {"reason": "asleep"}, {"reason": "asleep"}),
            (Done(), {"reason": "lost"}, {"reason": "lost"}),
            (
                Done(),
                {"reason": "rejected", "detail": "SecurityException"},
                {"reason": "rejected", "detail": "SecurityException"},
            ),
        ):
            with self.subTest(result):
                self.start = start
                self.answer = answer and {"outcome": "failed"} | answer
                self.assertEqual(
                    (await self.share(adapter))["result"],
                    {"outcome": "failed"} | result,
                )

    async def test_a_share_whose_answer_never_came_is_unknown(self):
        adapter = await self.leased()
        await self.put(adapter)
        self.answer = None
        sharing = asyncio.create_task(self.share(adapter))
        async with asyncio.timeout(5):
            while not self.started:
                await asyncio.sleep(0.01)
        self.phone.close()
        self.assertEqual((await sharing)["result"], {"outcome": "unknown"})

    async def test_an_answer_counts_when_adb_did_not_tell_whether_the_share_ran(self):
        adapter = await self.leased()
        await self.put(adapter)
        self.start = Unknown()
        self.assertEqual((await self.share(adapter))["result"], {"outcome": "executed"})

    async def test_a_share_is_a_write_on_the_screen(self):
        adapter = await self.leased()
        await self.put(adapter)
        before = self.owner.turns["phone"].version
        await self.share(adapter)
        self.assertGreater(self.owner.turns["phone"].version, before)

    async def test_files_that_name_no_type_are_refused(self):
        adapter = await self.leased()
        await self.put(adapter)
        for mime in ("image/", "image/*", "png", "image/png\n"):
            with self.subTest(mime):
                self.assertFalse((await self.share(adapter, mime=mime))["ok"])
        for files in (
            [],
            ["a.png"],
            [{"file": "a.png", "name": "a.png"}],
            [{"file": "a.png", "mime": "image/png"}],
            [{"name": "a.png", "mime": "image/png"}],
        ):
            with self.subTest(files):
                response = await adapter.request(
                    "share.send", package=MSG, shortcut=CHAT, files=files
                )
                self.assertFalse(response["ok"])
        self.assertEqual(self.started, [])


class Fetched(Files):
    async def fetched(
        self, adapter: Adapter, timeout: int = 5, file: str = "a.png"
    ) -> dict[str, Any]:
        return await adapter.request("files.fetched", file=file, timeout=timeout)

    async def test_it_waits_until_the_app_has_read_the_file_to_its_end(self):
        adapter = await self.leased()
        await self.put(adapter)
        await self.put(adapter, "b.png")
        await self.share(adapter)
        first, second = self.stored
        waiting = asyncio.create_task(self.fetched(adapter))
        self.phone.send(type="fetched", stream=second)
        self.assertEqual(
            (await self.fetched(adapter, 0, "b.png"))["result"], {"fetched": True}
        )
        self.assertFalse(waiting.done())
        self.phone.send(type="fetched", stream=first)
        self.assertEqual((await waiting)["result"], {"fetched": True})

    async def test_a_file_that_no_app_fetched_in_time_is_not_fetched(self):
        adapter = await self.adapter("messenger")
        await self.put(adapter)
        self.assertEqual((await self.fetched(adapter, 0))["result"], {"fetched": False})
        self.phone.send(type="fetched", stream="nobody put this")
        self.assertEqual((await self.fetched(adapter, 1))["result"], {"fetched": False})

    async def test_any_connection_of_the_adapter_asks_and_no_other_adapter(self):
        first, second = [await self.adapter("messenger") for _ in range(2)]
        await self.put(first)
        [stream] = self.stored
        self.phone.send(type="fetched", stream=stream)
        self.assertEqual((await self.fetched(second))["result"], {"fetched": True})
        self.refused(await self.fetched(await self.adapter("sms")), "unknown_file")
        await self.piece(first, file="half.png")
        self.refused(await self.fetched(second, file="half.png"), "incomplete")

    async def test_a_file_that_goes_while_the_adapter_waits_is_lost(self):
        async def closes(holder: Adapter) -> None:
            await holder.close()

        async def breaks(holder: Adapter) -> None:
            self.phone.close()

        for goes in (closes, breaks):
            with self.subTest(goes=goes.__name__):
                holder, asker = [await self.adapter("messenger") for _ in range(2)]
                await self.put(holder)
                waiting = asyncio.create_task(self.fetched(asker))
                await asyncio.sleep(0.05)
                self.assertFalse(waiting.done())
                await goes(holder)
                async with asyncio.timeout(2):
                    self.refused(await waiting, "lost")


class Audited(Files):
    async def test_the_audit_names_no_file_no_conversation_and_no_bytes(self):
        recorded = Recorded()
        self.owner.audit = recorded.audit
        written = recorded.to_real_sinks(self)
        self.enterContext(mock.patch.object(adb, "run", FakeAdb(SharePhone())))

        def share(name: str, id: str, *given: Any) -> Outcome:
            asyncio.run_coroutine_threadsafe(
                self.tell(id, {"outcome": "executed"}), self.loop
            ).result()
            return open_share(name, id, *given)

        self.owner.open_share = share
        adapter = await self.leased()
        await self.put(adapter, "우리집.png")
        response = await self.share(adapter, "우리집.png")
        self.assertEqual(response["result"], {"outcome": "executed"})
        [*_, put] = [r for r in recorded.records("op") if r["op"] == "files.put"]
        hashed = recorded.audit.hash
        self.assertEqual(
            put["args"],
            {
                "file": hashed("우리집.png"),
                "data": len(b64(PNG[180000:])),
                "last": True,
            },
        )
        [op] = [r for r in recorded.records("op") if r["op"] == "share.send"]
        self.assertEqual(
            (op["args"], op["claim"], op["result"]),
            (
                {"package": MSG, "shortcut": hashed(CHAT), "files": 1},
                f"notifications/{MSG}",
                "executed",
            ),
        )
        [started] = [
            r["argv"]
            for r in recorded.records("adb")
            if r["argv"][1:3] == ["am", "start"]
        ]
        self.assertEqual(started[-1][:2], "h:")
        kept = written().decode()
        for secret in ("우리집", "\\uc6b0", CHAT, b64(PNG[:60]), *self.stored):
            self.assertNotIn(secret, kept)


class Gone(Files):
    async def test_a_connection_that_closes_takes_its_files_along(self):
        first, second = [await self.adapter("messenger") for _ in range(2)]
        await self.put(first)
        await self.piece(first, file="half.png")
        await self.put(second, "b.png", b"hi!")
        await first.close()
        await self.cleared()
        self.assertEqual([*self.stored.values()], [b"hi!"])

    async def test_a_file_that_was_lost_goes_with_the_others(self):
        adapter = await self.adapter("messenger")
        self.spoil = {"size": 1}
        await self.piece(adapter, last=True)
        self.assertEqual(len(self.stored), 1)
        await adapter.close()
        await self.cleared()
        self.assertEqual(self.stored, {})

    async def test_an_adapter_that_left_the_config_leaves_no_file(self):
        adapter = await self.adapter("messenger")
        await self.put(adapter)
        self.configure(CONFIG | {"adapters": {"sms": CONFIG["adapters"]["sms"]}})
        await self.cleared()
        self.assertEqual(self.stored, {})

    async def test_an_adapter_that_leaves_while_its_file_arrives_loses_it(self):
        adapter = await self.adapter("messenger")
        self.serving.cancel()
        putting = asyncio.create_task(self.piece(adapter, last=True))
        while not self.owner.shelf.kept:
            await asyncio.sleep(0.01)
        self.configure(CONFIG | {"adapters": {"sms": CONFIG["adapters"]["sms"]}})
        self.phone.close()
        self.refused(await putting, "lost")

    async def test_a_file_does_not_go_on_after_its_adapter_was_away(self):
        without = CONFIG | {"adapters": {"sms": CONFIG["adapters"]["sms"]}}
        moved = json.loads(json.dumps(CONFIG))
        moved["devices"]["tablet"] = moved["devices"]["phone"]
        moved["adapters"]["messenger"]["device"] = "tablet"
        for away in (without, moved):
            with self.subTest(devices=[*away["devices"]]):
                adapter = await self.adapter("messenger")
                await self.piece(adapter)
                await self.put(adapter, "whole.png")
                self.configure(away)
                self.configure(CONFIG)
                self.refused(await self.piece(adapter, last=True), "lost")
                self.refused(await self.piece(adapter, file="whole.png"), "lost")
                self.assertTrue((await self.piece(adapter, file="b.png"))["ok"])
                await adapter.close()

    async def test_a_file_that_moves_with_its_adapter_is_lost(self):
        moved = json.loads(json.dumps(CONFIG))
        moved["devices"]["tablet"] = moved["devices"]["phone"]
        moved["adapters"]["messenger"]["device"] = "tablet"
        adapter = await self.adapter("messenger")
        await self.piece(adapter)
        self.configure(moved)
        self.owner.companions["tablet"].link = self.owner.companions["phone"].link
        self.refused(await self.piece(adapter, last=True), "lost")

    async def test_a_file_outlives_the_lease_that_shared_it(self):
        putting = await self.adapter("messenger")
        await self.put(putting)
        for _ in range(2):
            sharing = await self.leased()
            response = await self.share(sharing)
            self.assertEqual(response["result"], {"outcome": "executed"})
            await sharing.close()
            await self.owner.settle()
        self.assertEqual((self.clears, [*self.stored.values()]), (0, [PNG]))

    async def test_a_connection_without_a_file_clears_nothing(self):
        adapter = await self.leased()
        await adapter.close()
        await self.owner.settle()
        self.assertEqual(self.clears, 0)
