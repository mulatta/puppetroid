import unittest

from puppetroid.adapter.notifications import (
    Action,
    Dropped,
    Media,
    Posted,
    Removed,
    ReplyTarget,
    Unavailable,
    actions,
    offered_file,
    read_event,
    reply_target,
)

SHA256 = "ab" * 32


def event(**fields):
    return {
        "event": "posted",
        "session": "invented-session",
        "seq": 7,
        "key": "invented-key",
        "actions": [
            {"index": 0, "title": "invented read", "inputs": []},
            {"index": 1, "title": "invented reply", "inputs": ["invented_input"]},
        ],
    } | fields


class Readers(unittest.TestCase):
    def test_reply_target_is_the_first_action_that_takes_text(self):
        self.assertEqual(
            reply_target(event()), ReplyTarget("invented-session", "invented-key", 1)
        )

    def test_event_without_an_action_that_takes_text_has_no_reply_target(self):
        self.assertIsNone(reply_target(event(actions=[{"index": 0, "inputs": []}])))
        self.assertIsNone(
            reply_target(event(actions=[{"index": True, "inputs": ["a"]}]))
        )
        self.assertIsNone(reply_target(event(key=None)))

    def test_actions_are_read_with_their_inputs(self):
        self.assertEqual(
            actions(event()),
            (
                Action(0, "invented read", ()),
                Action(1, "invented reply", ("invented_input",)),
            ),
        )
        self.assertEqual(actions(event(actions=[{"title": "no index"}, 3])), ())

    def test_ready_media_is_an_offered_file(self):
        media = {
            "state": "ready",
            "id": "m1",
            "sha256": SHA256,
            "size": 9,
            "mime": "image/png",
        }
        self.assertEqual(offered_file(media), Media("m1", SHA256, 9, "image/png"))

    def test_failed_media_keeps_its_reason_and_type(self):
        media = {"state": "failed", "reason": "lost", "mime": "image/"}
        self.assertEqual(offered_file(media), Unavailable("lost", "image/"))

    def test_malformed_media_is_unavailable_without_a_reason(self):
        for media in (
            {"state": "ready", "id": "m1", "sha256": "short", "size": 9},
            {"state": "ready", "id": "m1", "sha256": SHA256, "size": -1},
            {"state": "ready", "id": "m1", "sha256": SHA256, "size": True},
            {"state": "unknown", "mime": 4},
        ):
            self.assertEqual(offered_file(media), Unavailable(None, None))

    def test_entry_without_media_offers_nothing(self):
        self.assertIsNone(offered_file(None))


class Events(unittest.TestCase):
    def test_posted_event_keeps_its_place_and_its_fields(self):
        raw = event()
        self.assertEqual(read_event(raw), Posted("invented-session", 7, raw))

    def test_posted_event_without_a_place_is_refused(self):
        with self.assertRaises(TypeError):
            read_event(event(seq=None))

    def test_removal_and_loss_are_typed(self):
        removed = {"event": "removed", "session": "s", "key": "k", "reason": "app"}
        dropped = {"event": "dropped", "where": "owner", "session": "s", "count": 3}
        self.assertEqual(read_event(removed), Removed("s", "k", "app"))
        self.assertEqual(read_event(dropped), Dropped("owner", "s", 3))

    def test_event_of_another_kind_is_none(self):
        self.assertIsNone(read_event({"event": "invented"}))


if __name__ == "__main__":
    unittest.main()
