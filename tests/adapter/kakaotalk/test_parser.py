import unittest

from puppetroid.adapter.chat.model import (
    FailureReason,
    Message,
    Missing,
    NotKept,
    Offered,
    Parsed,
    ParseFailure,
)
from puppetroid.adapter.kakaotalk.parser import parse_posted

PHOTO = "사진을 보냈습니다."
PHOTOS = "사진 3장을 보냈습니다."
VIDEO = "동영상을 보냈습니다."
EMOTICON = "이모티콘을 보냈습니다."
NOT_CARRIED = NotKept(Missing.NOT_CARRIED)
SHA256 = "ab" * 32


def ready(**more):
    return {
        "state": "ready",
        "id": "m7",
        "uri": "content://invented/7",
        "mime": "image/jpeg",
        "size": 48213,
        "sha256": SHA256,
        **more,
    }


def failed(reason, **more):
    return {
        "state": "failed",
        "uri": "content://invented/7",
        "mime": "image/",
        "reason": reason,
        "detail": "InventedException",
        **more,
    }


def entry(text="invented text", time=1000, sender="Invented Sender", **more):
    return {"sender": sender, "text": text, "time": time, **more}


def own(message_id, **fields):
    return entry(extras={"chatLogId": message_id}, **fields)


def posted(messages, tag="1001_2002", **more):
    return {
        "tag": tag,
        "shortcut_label": "Invented Chat",
        "is_group": False,
        "messages": messages,
        **more,
    }


def parsed(event) -> Parsed:
    result = parse_posted(event)
    assert isinstance(result, Parsed), result
    return result


class Contract(unittest.TestCase):
    def test_event_with_every_field_of_the_contract(self):
        event = {
            "event": "posted",
            "session": "invented-session",
            "seq": 12,
            "package": "invented.messenger",
            "key": "invented-key",
            "tag": "1001_2002",
            "post_time": 1300,
            "title": "Invented Two",
            "text": "second",
            "messages": [
                {
                    "text": "first",
                    "time": 1100,
                    "sender": "Invented One",
                    "sender_key": "key-one",
                    "extras": {"chatLogId": 3001},
                },
                {
                    "text": "second",
                    "time": 1200,
                    "sender": "Invented Two",
                    "sender_key": None,
                    "extras": {"chatLogId": 3002},
                },
            ],
            "truncated": 3,
            "is_group": True,
            "shortcut_id": "1001_2002",
            "shortcut_label": "Invented Group",
            "extras": {"chatLogId": 3002},
            "actions": [
                {"index": 0, "title": "invented read", "inputs": []},
                {"index": 1, "title": "invented reply", "inputs": ["invented_input"]},
            ],
        }
        result = parsed(event)
        self.assertEqual(
            [(m.message_id, m.sender, m.sender_key, m.text) for m in result.messages],
            [
                ("3001", "Invented One", "key-one", "first"),
                ("3002", "Invented Two", None, "second"),
            ],
        )
        self.assertEqual(
            {(m.chat_id, m.account_id, m.chat_name) for m in result.messages},
            {("2002", "1001", "Invented Group")},
        )
        self.assertEqual((result.skipped, result.truncated), ((), 3))

    def test_event_cut_down_to_no_entries_is_a_failure(self):
        event = posted([], truncated=14)
        self.assertEqual(parse_posted(event), ParseFailure(FailureReason.NO_MESSAGES))


class Summary(unittest.TestCase):
    def test_event_without_tag_yields_nothing(self):
        self.assertEqual(parse_posted({"tag": None}), Parsed())


class DirectChat(unittest.TestCase):
    def test_message_of_a_direct_chat(self):
        event = posted(
            [own(3003, text="hello there", time=1234, sender="Invented Friend")]
        )
        self.assertEqual(
            parsed(event).messages,
            (
                Message(
                    chat_id="2002",
                    account_id="1001",
                    message_id="3003",
                    sender="Invented Friend",
                    sender_key=None,
                    text="hello there",
                    time_ms=1234,
                    is_group=False,
                    chat_name="Invented Chat",
                ),
            ),
        )

    def test_tag_with_the_chat_id_alone(self):
        message = parsed(posted([own(3003)], tag="2002")).messages[0]
        self.assertEqual((message.account_id, message.chat_id), (None, "2002"))

    def test_photo_and_emoticon_stay_text(self):
        for text in (PHOTO, EMOTICON):
            message = parsed(posted([own(3003, text=text)])).messages[0]
            self.assertEqual(message.text, text)


class GroupChat(unittest.TestCase):
    def test_each_entry_has_its_own_sender_and_id(self):
        event = posted(
            [
                own(3001, sender="Invented One", sender_key="key-one"),
                own(3002, sender="Invented Two", sender_key=None),
            ],
            is_group=True,
            shortcut_label="Invented Group",
        )
        messages = parsed(event).messages
        self.assertEqual(
            [(m.message_id, m.sender, m.sender_key) for m in messages],
            [("3001", "Invented One", "key-one"), ("3002", "Invented Two", None)],
        )
        self.assertTrue(all(m.is_group for m in messages))
        self.assertEqual({m.chat_name for m in messages}, {"Invented Group"})

    def test_group_named_after_its_sender_is_still_a_group(self):
        event = posted(
            [own(3001, sender="Invented One")],
            is_group=True,
            shortcut_label="Invented One",
        )
        message = parsed(event).messages[0]
        self.assertTrue(message.is_group)
        self.assertEqual(message.chat_name, "Invented One")


class MessageIds(unittest.TestCase):
    def test_entry_without_its_own_id_is_left_out_and_counted(self):
        event = posted(
            [own(3001, time=1000), entry("new", 1100)], extras={"chatLogId": 3002}
        )
        result = parsed(event)
        self.assertEqual([m.message_id for m in result.messages], ["3001"])
        self.assertEqual(result.skipped, (FailureReason.NO_MESSAGE_ID,))

    def test_messages_are_ordered_by_id_as_a_number(self):
        event = posted([own(10, time=1), own(9, time=2)])
        self.assertEqual([m.message_id for m in parsed(event).messages], ["9", "10"])

    def test_id_beyond_double_precision_stays_exact(self):
        event = posted([own(9007199254740993)])
        self.assertEqual(parsed(event).messages[0].message_id, "9007199254740993")

    def test_id_given_as_text(self):
        self.assertEqual(parsed(posted([own("3003")])).messages[0].message_id, "3003")

    def test_truncated_count_is_passed_on(self):
        self.assertEqual(parsed(posted([own(3001)], truncated=4)).truncated, 4)
        self.assertEqual(parsed(posted([own(3001)])).truncated, 0)


class Skipped(unittest.TestCase):
    def test_entry_that_cannot_be_read_does_not_cost_the_others(self):
        broken = {
            FailureReason.NO_SENDER: own(3002, sender=None),
            FailureReason.NO_TEXT: own(3002, text=None),
            FailureReason.NO_TIME: own(3002, time=None),
            FailureReason.NO_MESSAGE_ID: entry(),
        }
        for reason, unreadable in broken.items():
            with self.subTest(reason=reason):
                result = parsed(posted([own(3001), unreadable, own(3003)]))
                self.assertEqual(
                    [m.message_id for m in result.messages], ["3001", "3003"]
                )
                self.assertEqual(result.skipped, (reason,))

    def test_every_skipped_entry_is_counted(self):
        event = posted([own(3001, sender=None), entry(), own(3003), entry()])
        self.assertEqual(
            parsed(event).skipped,
            (
                FailureReason.NO_SENDER,
                FailureReason.NO_MESSAGE_ID,
                FailureReason.NO_MESSAGE_ID,
            ),
        )

    def test_event_without_a_readable_entry_fails_for_its_last_entry_s_reason(self):
        event = posted([own(3001, text=None), own(3002, sender=None)])
        self.assertEqual(parse_posted(event), ParseFailure(FailureReason.NO_SENDER))


class Files(unittest.TestCase):
    def files(self, *media):
        entries = [own(3001 + at, media=one) for at, one in enumerate(media)]
        return parsed(posted(entries)).files

    def test_entry_without_media_offers_no_file(self):
        self.assertEqual(self.files(None), {})
        self.assertEqual(parsed(posted([own(3001)])).files, {})

    def test_ready_media_is_offered_under_its_message(self):
        self.assertEqual(
            self.files(None, ready()),
            {"3002": [Offered("m7", SHA256, 48213, "image/jpeg")]},
        )

    def test_type_of_a_ready_file_can_be_missing_or_incomplete(self):
        for mime in (None, "image/"):
            [offered] = self.files(ready(mime=mime))["3001"]
            self.assertEqual(offered, Offered("m7", SHA256, 48213, mime))

    def test_failed_media_keeps_the_owner_s_reason_and_type(self):
        for reason in ("unreadable", "too_large", "dropped", "lost", "expired"):
            self.assertEqual(
                self.files(failed(reason)),
                {"3001": [NotKept(Missing(reason), "image/")]},
            )

    def test_reason_that_the_adapter_does_not_know_is_another_one(self):
        self.assertEqual(
            self.files(failed("invented"))["3001"], [NotKept(Missing.OTHER, "image/")]
        )

    def test_ready_media_that_cannot_be_fetched_is_not_offered(self):
        for broken in (
            {"id": None},
            {"size": None},
            {"size": -1},
            {"sha256": None},
            {"sha256": "../" + "a" * 61},
            {"sha256": "AB" * 32},
            {"state": "invented"},
        ):
            self.assertEqual(
                self.files(ready(**broken))["3001"],
                [NotKept(Missing.OTHER, "image/jpeg")],
                broken,
            )
        self.assertEqual(self.files("invented")["3001"], [NotKept(Missing.OTHER)])

    def test_entry_that_is_left_out_offers_no_file(self):
        entries = [own(3001), entry(media=ready())]
        self.assertEqual(parsed(posted(entries)).files, {})

    def test_message_is_the_same_with_and_without_media(self):
        self.assertEqual(
            parsed(posted([own(3001, media=ready())])).messages,
            parsed(posted([own(3001)])).messages,
        )


class ToldFiles(unittest.TestCase):
    def told(self, text, media=None):
        result = parsed(posted([own(3001, text=text, media=media)]))
        [message] = result.messages
        self.assertEqual(message.message_id, "3001")
        self.assertEqual(message.text, text)
        return list(result.files.get("3001", ()))

    def name(self, name):
        [file] = self.told(f"파일: {name}")
        self.assertEqual(file, NotKept(Missing.NOT_CARRIED, name=file.name))
        return file.name

    def test_photo_and_video_without_a_file_are_one_that_was_not_carried(self):
        for text in (PHOTO, VIDEO):
            with self.subTest(text=text):
                self.assertEqual(self.told(text), [NOT_CARRIED])

    def test_each_of_several_photos_is_a_file_that_was_not_carried(self):
        for count in (1, 2, 9, 10, 30):
            with self.subTest(count=count):
                self.assertEqual(
                    self.told(f"사진 {count}장을 보냈습니다."), [NOT_CARRIED] * count
                )

    def test_count_that_is_no_number_from_1_to_30_tells_of_no_file(self):
        for count in ("0", "31", "03", "-1", "３", "9" * 5000):
            with self.subTest(count=count[:9]):
                self.assertEqual(self.told(f"사진 {count}장을 보냈습니다."), [])

    def test_offered_file_is_the_photo_that_the_text_tells_of(self):
        offered = Offered("m7", SHA256, 48213, "image/jpeg")
        self.assertEqual(self.told(PHOTO, ready()), [offered])
        self.assertEqual(
            self.told(PHOTO, failed("too_large")),
            [NotKept(Missing.TOO_LARGE, "image/")],
        )

    def test_photos_beside_an_offered_one_were_not_carried(self):
        offered = Offered("m7", SHA256, 48213, "image/jpeg")
        self.assertEqual(
            self.told(PHOTOS, ready()), [offered, NOT_CARRIED, NOT_CARRIED]
        )

    def test_unrecognized_photo_phrase_keeps_only_the_offered_file(self):
        invented = "Sent 3 photos."
        self.assertEqual(self.told(invented), [])
        self.assertEqual(
            self.told(invented, ready()), [Offered("m7", SHA256, 48213, "image/jpeg")]
        )

    def test_text_that_only_contains_a_phrase_tells_of_no_file(self):
        for text in (
            "invented text",
            "",
            EMOTICON,
            f"{PHOTO} invented",
            f"invented {VIDEO}",
            f"{PHOTOS}\n",
            PHOTOS.removesuffix("."),
            "invented 파일: a.pdf",
            "\n파일: a.pdf",
            "파일:a.pdf",
            "파일: ",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.told(text), [])

    def test_plain_file_has_its_name(self):
        for name in ("report.pdf", "보고서 1.pdf", "a/../b.pdf", "a\nb.pdf"):
            with self.subTest(name=name):
                self.assertEqual(self.name(name), name)

    def test_percent_encoded_name_is_decoded(self):
        for encoded, name in (
            ("%EB%B3%B4%EA%B3%A0%EC%84%9C.pdf", "보고서.pdf"),
            ("%eb%b3%b4%ea%b3%a0%20(1)+a.pdf", "보고 (1)+a.pdf"),
            ("a%2Fb%0Ac.pdf", "a/b\nc.pdf"),
            ("100%25.pdf", "100%.pdf"),
        ):
            with self.subTest(encoded=encoded):
                self.assertEqual(self.name(encoded), name)

    def test_name_whose_percent_code_is_broken_stays_as_it_came(self):
        for name in ("%EB%B3%B.pdf", "%EB%B3.pdf", "%EB%B3%B4%", "%FF.pdf", "%ZZ"):
            with self.subTest(name=name):
                self.assertEqual(self.name(name), name)

    def test_name_with_a_percent_sign_of_its_own_stays_as_it_came(self):
        for name in (
            "100%.pdf",
            "100% done.pdf",
            "보고서%20.pdf",
            "20%25 off.pdf",
            "50%50.pdf",
            "5%30.pdf",
        ):
            with self.subTest(name=name):
                self.assertEqual(self.name(name), name)


class Failures(unittest.TestCase):
    def assert_fails(self, event, reason):
        self.assertEqual(parse_posted(event), ParseFailure(reason))

    def test_tag_without_a_chat_id(self):
        for tag in ("", "1001_", "_2002", "one_two", "1001_2002_3003", 2002):
            with self.subTest(tag=tag):
                self.assert_fails(
                    posted([own(3003)], tag=tag), FailureReason.NO_CHAT_ID
                )

    def test_no_message_id_in_any_entry(self):
        self.assert_fails(posted([entry()]), FailureReason.NO_MESSAGE_ID)
        self.assert_fails(
            posted([entry()], extras={"chatLogId": 3003}), FailureReason.NO_MESSAGE_ID
        )

    def test_message_id_that_is_no_whole_number(self):
        for value in (True, 3003.5, "", "abc", -3):
            with self.subTest(value=value):
                self.assert_fails(posted([own(value)]), FailureReason.NO_MESSAGE_ID)

    def test_no_chat_name(self):
        self.assert_fails(
            posted([own(3001)], shortcut_label=None), FailureReason.NO_CHAT_NAME
        )

    def test_no_group_flag(self):
        event = posted([own(3001)])
        del event["is_group"]
        self.assert_fails(event, FailureReason.NO_GROUP_FLAG)

    def test_no_messages(self):
        self.assert_fails(posted([]), FailureReason.NO_MESSAGES)
        self.assert_fails(posted(None), FailureReason.NO_MESSAGES)

    def test_no_sender(self):
        self.assert_fails(posted([own(3001, sender=None)]), FailureReason.NO_SENDER)
        self.assert_fails(posted([own(3001, sender="")]), FailureReason.NO_SENDER)

    def test_no_text(self):
        self.assert_fails(posted([own(3001, text=None)]), FailureReason.NO_TEXT)

    def test_no_time(self):
        self.assert_fails(posted([own(3001, time=None)]), FailureReason.NO_TIME)

    def test_failure_carries_no_text_and_no_id(self):
        event = posted([own(3003, text="invented secret", sender=None)])
        shown = repr(parse_posted(event))
        for private in ("invented secret", "1001", "2002", "3003", "Invented Chat"):
            self.assertNotIn(private, shown)


if __name__ == "__main__":
    unittest.main()
