import base64
import hashlib
import json
from typing import Any
from unittest import mock

from fakecompanion import MAX_LINE, URI, Adapter, Phone, entry, ready
from test_companion import CONFIG, MSG, SMS, OwnerSocket

from puppetroid import companion

JPEG = b"\xff\xd8\xff\xe0" + bytes(range(256)) * 4
PNG = b"\x89PNG\r\n\x1a\n" + bytes(64)
GIF = b"GIF89a" + bytes(64)
WEBP = b"RIFF\x40\x00\x00\x00WEBPVP8 " + bytes(64)
LARGE = JPEG * 400


def failed(reason: str, mime: str | None = "image/jpeg") -> dict[str, Any]:
    return {"state": "failed", "uri": URI, "mime": mime, "reason": reason}


def media(event: dict[str, Any]) -> list[dict[str, Any] | None]:
    return [message["media"] for message in event["messages"]]


class Media(OwnerSocket):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.sms: Adapter | None = None

    def limit(self, **limits: int) -> None:
        limited = json.loads(json.dumps(CONFIG))
        limited["devices"]["phone"]["media"] = limits
        self.config.write_text(json.dumps(limited))
        self.assertTrue(self.owner.load())

    async def arrived(self, phone: Phone) -> None:
        if self.sms is None:
            self.sms = await self.subscribed("sms")
        phone.post(SMS)
        await self.sms.event()

    async def later(self, count: int) -> list[list[dict[str, Any] | None]]:
        late = await self.subscribed()
        return [media(await late.event()) for _ in range(count)]


class Described(Media):
    async def test_an_entry_says_whether_it_has_a_picture_and_which(self):
        messenger = await self.subscribed()
        phone = await self.up()
        phone.stream("m1", JPEG)
        phone.post(MSG, messages=[entry(None, "안녕"), entry(ready("m1", JPEG))])
        self.assertEqual(
            media(await messenger.event()),
            [
                None,
                {
                    "state": "ready",
                    "id": "m1",
                    "uri": URI,
                    "mime": "image/jpeg",
                    "size": 1028,
                    "sha256": hashlib.sha256(JPEG).hexdigest(),
                },
            ],
        )

    async def test_the_event_stays_small_whatever_the_picture_weighs(self):
        messenger = await self.subscribed()
        phone = await self.up()
        phone.picture(MSG, "m1", LARGE)
        self.assertLess(len(json.dumps(await messenger.event())), 1024)

    async def test_a_type_given_as_a_prefix_is_completed_from_the_bytes(self):
        messenger = await self.subscribed()
        phone = await self.up()
        cases = [
            ("image/", JPEG, "image/jpeg"),
            ("image/", PNG, "image/png"),
            ("image/*", GIF, "image/gif"),
            (None, WEBP, "image/webp"),
            ("image/", b"plain bytes", "image/"),
            ("image/png", JPEG, "image/png"),
            ("video/", JPEG, "video/"),
            (None, b"plain bytes", None),
        ]
        for n, (given, data, _) in enumerate(cases):
            phone.picture(MSG, f"m{n}", data, mime=given)
        for given, data, completed in cases:
            with self.subTest(given=given, data=data[:8]):
                (described,) = media(await messenger.event())
                assert described is not None
                self.assertEqual(
                    (described["state"], described["mime"]), ("ready", completed)
                )

    async def test_a_read_that_failed_on_the_phone_stays_on_the_entry(self):
        messenger = await self.subscribed()
        phone = await self.up()
        unreadable = failed("unreadable") | {"detail": "SecurityException"}
        seq = phone.post(MSG, messages=[entry(unreadable), entry(None, "다음")])
        event = await messenger.event()
        self.assertEqual((event["seq"], media(event)), (seq, [unreadable, None]))

    async def test_an_adapter_that_subscribes_later_still_learns_of_the_picture(self):
        phone = await self.up()
        phone.picture(MSG, "m1", JPEG)
        await self.arrived(phone)
        self.assertEqual(await self.later(1), [[ready("m1", JPEG)]])


class Transfer(Media):
    async def test_bytes_that_do_not_match_the_hash_of_the_entry_are_lost(self):
        messenger = await self.subscribed()
        phone = await self.up()
        phone.stream("m1", JPEG)
        phone.post(MSG, messages=[entry(ready("m1", JPEG[:-1] + b"\x00"))])
        self.assertEqual(media(await messenger.event()), [failed("lost")])

    async def test_a_picture_whose_pieces_never_came_is_lost(self):
        messenger = await self.subscribed()
        phone = await self.up()
        phone.post(MSG, messages=[entry(ready("m1", JPEG))])
        self.assertEqual(media(await messenger.event()), [failed("lost")])

    async def test_a_picture_whose_last_piece_never_came_is_lost(self):
        messenger = await self.subscribed()
        phone = await self.up()
        phone.stream("m1", LARGE, whole=False)
        phone.post(MSG, messages=[entry(ready("m1", LARGE))])
        self.assertEqual(media(await messenger.event()), [failed("lost")])

    async def test_a_link_lost_midway_keeps_nothing_of_the_half(self):
        messenger = await self.subscribed()
        phone = await self.up()
        phone.stream("m1", JPEG, whole=False)
        phone.close()
        phone = await self.up()
        phone.post(MSG, messages=[entry(ready("m1", JPEG))])
        self.assertEqual(media(await messenger.event()), [failed("lost")])

    async def test_after_a_link_lost_midway_the_picture_is_sent_again(self):
        messenger = await self.subscribed()
        phone = await self.up()
        phone.stream("m1", LARGE, whole=False)
        phone.close()
        phone = await self.up()
        seq = phone.picture(MSG, "m1", LARGE)
        later = phone.post(MSG)
        event = await messenger.event()
        self.assertEqual((event["seq"], media(event)), (seq, [ready("m1", LARGE)]))
        self.assertEqual((await messenger.event())["seq"], later)

    async def test_a_picture_sent_again_arrives_once(self):
        messenger = await self.subscribed()
        phone = await self.up()
        seq = phone.picture(MSG, "m1", JPEG)
        self.assertEqual((await messenger.event())["seq"], seq)
        phone.close()
        phone = await self.up()
        phone.stream("m1", JPEG)
        phone.post(MSG, seq=seq, messages=[entry(ready("m1", JPEG))])
        later = phone.post(MSG, seq=seq + 1)
        self.assertEqual((await messenger.event())["seq"], later)

    async def test_a_piece_after_the_last_closes_the_link(self):
        phone = await self.up()
        phone.stream("m1", JPEG)
        phone.stream("m1", JPEG)
        self.assertTrue(await phone.closed())
        self.assertIn("'m1' has ended", self.log.getvalue())

    async def test_a_picture_that_names_no_stream_closes_the_link(self):
        phone = await self.up()
        phone.post(MSG, messages=[entry(ready("m1", JPEG) | {"id": 1})])
        self.assertTrue(await phone.closed())


class Limits(Media):
    async def test_the_phone_is_told_the_limits_of_its_device(self):
        phone = await self.up()
        self.assertEqual(
            phone.limits, {"type": "limits", "file": 16 << 20, "total": 64 << 20}
        )

    async def test_the_phone_is_told_when_a_reload_changes_them(self):
        phone = await self.up()
        self.limit(maxFileBytes=100, maxTotalBytes=1000)
        told = {"type": "limits", "file": 100, "total": 1000}
        self.assertEqual(await phone.receive(), told)
        phone.close()
        self.assertEqual((await self.up()).limits, told)

    async def test_a_file_over_the_limit_is_not_kept(self):
        self.limit(maxFileBytes=len(JPEG) - 1)
        messenger = await self.subscribed()
        phone = await self.up()
        phone.picture(MSG, "m1", JPEG)
        phone.picture(MSG, "m2", JPEG[:-1])
        self.assertEqual(media(await messenger.event()), [failed("too_large")])
        self.assertEqual(media(await messenger.event()), [ready("m2", JPEG[:-1])])

    async def test_a_file_that_the_phone_found_too_large_stays_on_the_entry(self):
        messenger = await self.subscribed()
        phone = await self.up()
        phone.post(MSG, messages=[entry(failed("too_large"))])
        self.assertEqual(media(await messenger.event()), [failed("too_large")])

    async def test_past_the_total_the_oldest_picture_goes(self):
        self.limit(maxFileBytes=len(JPEG), maxTotalBytes=2 * len(JPEG))
        phone = await self.up()
        for stream in ("m1", "m2", "m3"):
            phone.picture(MSG, stream, JPEG)
        await self.arrived(phone)
        self.assertEqual(
            await self.later(3),
            [[failed("dropped")], [ready("m2", JPEG)], [ready("m3", JPEG)]],
        )

    async def test_a_dropped_picture_sends_no_event(self):
        self.limit(maxFileBytes=len(JPEG), maxTotalBytes=len(JPEG))
        messenger = await self.subscribed()
        phone = await self.up()
        phone.picture(MSG, "m1", JPEG)
        self.assertEqual(media(await messenger.event()), [ready("m1", JPEG)])
        phone.picture(MSG, "m2", JPEG)
        self.assertEqual(media(await messenger.event()), [ready("m2", JPEG)])
        await self.arrived(phone)
        self.assertEqual(messenger.pending(), 0)

    async def test_a_lower_total_at_a_reload_drops_the_oldest(self):
        phone = await self.up()
        phone.picture(MSG, "m1", JPEG)
        phone.picture(MSG, "m2", JPEG)
        await self.arrived(phone)
        self.limit(maxFileBytes=len(JPEG), maxTotalBytes=len(JPEG))
        self.assertEqual(
            await self.later(2), [[failed("dropped")], [ready("m2", JPEG)]]
        )

    async def test_a_picture_older_than_the_age_expires(self):
        self.limit(maxAge=60)
        now = self.enterContext(mock.patch.object(companion, "monotonic"))
        now.return_value = 1000.0
        phone = await self.up()
        phone.picture(MSG, "m1", JPEG)
        await self.arrived(phone)
        now.return_value = 1059.0
        phone.picture(MSG, "m2", JPEG)
        await self.arrived(phone)
        now.return_value = 1061.0
        self.assertEqual(
            await self.later(2), [[failed("expired")], [ready("m2", JPEG)]]
        )


class Read(Media):
    async def pieces(self, adapter: Adapter, seq: int, name: str = "m1") -> list[bytes]:
        pieces: list[bytes] = []
        last = False
        while not last:
            result = await adapter.call(
                "notifications.media",
                session="s1",
                seq=seq,
                media=name,
                offset=sum(map(len, pieces)),
            )
            self.assertLess(len(json.dumps(result)), MAX_LINE - 64)
            pieces.append(base64.b64decode(result["data"], validate=True))
            last = result["last"]
        return pieces

    async def refused(self, adapter: Adapter, **args: Any) -> str:
        asked = {"session": "s1", "media": "m1", "offset": 0} | args
        response = await adapter.request("notifications.media", **asked)
        self.assertFalse(response["ok"], response)
        return response["error"]

    async def test_a_picture_comes_back_in_pieces_that_fit_a_line(self):
        messenger = await self.subscribed()
        phone = await self.up()
        seq = phone.picture(MSG, "m1", LARGE)
        await messenger.event()
        pieces = await self.pieces(messenger, seq)
        self.assertEqual([len(piece) for piece in pieces], [180000, 180000, 51200])
        self.assertEqual(b"".join(pieces), LARGE)

    async def test_a_small_picture_is_one_piece(self):
        messenger = await self.subscribed()
        phone = await self.up()
        seq = phone.picture(MSG, "m1", JPEG)
        await messenger.event()
        self.assertEqual(await self.pieces(messenger, seq), [JPEG])

    async def test_an_empty_file_is_one_empty_piece(self):
        messenger = await self.subscribed()
        phone = await self.up()
        seq = phone.picture(MSG, "m1", b"")
        await messenger.event()
        self.assertEqual(await self.pieces(messenger, seq), [b""])

    async def test_an_offset_names_where_a_piece_starts(self):
        messenger = await self.subscribed()
        phone = await self.up()
        seq = phone.picture(MSG, "m1", JPEG)
        await messenger.event()
        at = {"session": "s1", "seq": seq, "media": "m1"}
        self.assertEqual(
            await messenger.call("notifications.media", **at, offset=1000),
            {"data": base64.b64encode(JPEG[1000:]).decode(), "last": True},
        )
        self.assertEqual(
            await messenger.call("notifications.media", **at, offset=len(JPEG)),
            {"data": "", "last": True},
        )
        for offset in (-1, len(JPEG) + 1, "0", None, True):
            with self.subTest(offset=offset):
                await self.refused(messenger, seq=seq, offset=offset)

    async def test_an_adapter_that_subscribes_later_reads_the_same_bytes(self):
        phone = await self.up()
        seq = phone.picture(MSG, "m1", LARGE)
        await self.arrived(phone)
        late = await self.subscribed()
        self.assertEqual(media(await late.event()), [ready("m1", LARGE)])
        self.assertEqual(b"".join(await self.pieces(late, seq)), LARGE)

    async def test_a_picture_sent_again_after_a_lost_link_reads_whole(self):
        messenger = await self.subscribed()
        phone = await self.up()
        phone.stream("m1", LARGE, whole=False)
        phone.close()
        phone = await self.up()
        seq = phone.picture(MSG, "m1", LARGE)
        await messenger.event()
        self.assertEqual(b"".join(await self.pieces(messenger, seq)), LARGE)

    async def test_no_bytes_stand_behind_an_entry_that_failed(self):
        messenger = await self.subscribed()
        phone = await self.up()
        unread = phone.post(MSG, messages=[entry(failed("unreadable"))])
        phone.stream("m2", JPEG)
        lost = phone.post(MSG, messages=[entry(ready("m2", JPEG[:-1]))])
        plain = phone.post(MSG, messages=[entry(None)])
        for seq, name in ((unread, "m1"), (lost, "m2"), (plain, "m1")):
            await messenger.event()
            with self.subTest(seq=seq):
                await self.refused(messenger, seq=seq, media=name)

    async def test_a_picture_is_named_by_its_session_notification_and_id(self):
        messenger = await self.subscribed()
        phone = await self.up()
        seq = phone.picture(MSG, "m1", JPEG)
        later = phone.picture(MSG, "m2", JPEG)
        await messenger.event()
        await messenger.event()
        for wrong in (
            {"session": "s2", "seq": seq},
            {"seq": later},
            {"seq": seq, "media": "m2"},
            {"seq": seq + 10},
            {"seq": str(seq)},
            {"seq": seq, "media": 1},
            {"seq": seq, "session": None},
        ):
            with self.subTest(wrong=wrong):
                await self.refused(messenger, **wrong)
        self.assertEqual(await self.pieces(messenger, later, "m2"), [JPEG])

    async def test_an_acknowledged_notification_gives_up_its_picture(self):
        messenger = await self.subscribed()
        phone = await self.up()
        seq = phone.picture(MSG, "m1", JPEG)
        later = phone.picture(MSG, "m2", JPEG)
        await messenger.event()
        await messenger.event()
        await messenger.call("notifications.ack", session="s1", seq=seq)
        await self.refused(messenger, seq=seq)
        self.assertEqual(await self.pieces(messenger, later, "m2"), [JPEG])

    async def test_an_adapter_reads_the_pictures_of_its_own_packages_only(self):
        sms = await self.subscribed("sms")
        phone = await self.up()
        seq = phone.picture(MSG, "m1", JPEG)
        phone.post(SMS)
        await sms.event()
        await self.refused(sms, seq=seq)
        self.assertEqual(await self.pieces(await self.adapter(), seq), [JPEG])

    async def test_a_dropped_picture_cannot_be_read(self):
        self.limit(maxFileBytes=len(JPEG), maxTotalBytes=len(JPEG))
        messenger = await self.subscribed()
        phone = await self.up()
        seq = phone.picture(MSG, "m1", JPEG)
        later = phone.picture(MSG, "m2", JPEG)
        await messenger.event()
        await messenger.event()
        await self.refused(messenger, seq=seq)
        self.assertEqual(await self.pieces(messenger, later, "m2"), [JPEG])

    async def test_an_expired_picture_cannot_be_read(self):
        self.limit(maxAge=60)
        now = self.enterContext(mock.patch.object(companion, "monotonic"))
        now.return_value = 1000.0
        messenger = await self.subscribed()
        phone = await self.up()
        seq = phone.picture(MSG, "m1", JPEG)
        await messenger.event()
        now.return_value = 1060.0
        self.assertEqual(await self.pieces(messenger, seq), [JPEG])
        now.return_value = 1061.0
        await self.refused(messenger, seq=seq)
