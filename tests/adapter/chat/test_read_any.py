import tempfile
import unittest
from pathlib import Path

from invented import SCHEMA, rights
from test_store import event, message

from puppetroid.adapter.chat.model import (
    Arrived,
    Client,
    Item,
    Kept,
    NotServed,
    Query,
    Read,
    Rights,
    Send,
    Stored,
)
from puppetroid.adapter.chat.outbox import enqueue
from puppetroid.adapter.chat.payload import Text
from puppetroid.adapter.chat.store import Store

ANY, BOT = "laptop", "bot"
ALL = {ANY: Rights(Send.ANY, Read.ANY), BOT: Rights(Send.LISTED)}


class ReadAny(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "db"
        self.store = self.open()
        self.count = 3000
        self.store.declare(ALL)

    def open(self):
        store = Store(self.path, SCHEMA)
        self.addCleanup(store.close)
        return store

    def say(self, chat_id="2002", files=()):
        self.count += 1
        name = str(self.count)
        recorded = self.store.record(event(message(name, chat_id)), {name: files})
        assert isinstance(recorded, Stored)
        return recorded.new[0]

    def served(self, client=ANY):
        found = self.store.find(Client(client), Query(Arrived(0)))
        return [int(s.message.message_id) - 3000 for s in found.messages]

    def chats(self, client=ANY):
        return [chat.chat_id for chat in self.store.allowed_chats(client)]

    def test_first_message_of_a_new_chat_is_served_to_this_client_alone(self):
        said = self.say(files=[Kept("a" * 64, "image/jpeg", 10)])
        self.assertEqual((self.served(), self.served(BOT)), ([1], []))
        self.assertEqual((self.chats(), self.chats(BOT)), (["2002"], []))
        self.assertTrue(self.store.serves(ANY, "2002"))
        self.assertFalse(self.store.serves(BOT, "2002"))
        self.assertEqual(self.store.latest(ANY)[0], said.seq)
        self.assertIsNotNone(self.store.served_file(ANY, said.files[0].id))
        self.assertIsNone(self.store.served_file(BOT, said.files[0].id))

    def test_picture_of_a_chat_that_nobody_knows_yet_is_worth_a_read(self):
        self.assertTrue(self.store.is_read("2002"))
        self.store.declare(rights(BOT))
        self.assertFalse(self.store.is_read("2002"))

    def test_nothing_from_before_the_right_is_served(self):
        self.store.declare(rights(ANY, BOT))
        self.say()
        self.store.declare(ALL)
        self.say()
        self.assertEqual(self.served(), [2])

    def test_right_goes_on_over_a_start_of_the_service(self):
        self.say()
        self.store.close()
        self.store = self.open()
        self.say()
        self.store.declare(ALL)
        self.say()
        self.assertEqual(self.served(), [1, 2, 3])

    def test_right_that_is_taken_closes_every_chat_and_starts_anew(self):
        self.say()
        self.store.declare(rights(ANY, BOT))
        self.assertEqual((self.served(), self.chats()), ([], []))
        self.say()
        self.store.declare(ALL)
        self.say()
        self.assertEqual(self.served(), [3])

    def test_chat_that_was_allowed_for_the_client_stays_when_the_right_goes(self):
        self.store.allow("2002")
        self.store.add_reader("2002", ANY)
        self.say()
        self.say("2003")
        self.assertEqual(self.served(), [1, 2])
        self.store.declare(rights(ANY, BOT))
        self.assertEqual(self.served(), [1])

    def test_denied_chat_is_not_served_and_gives_nothing_back_later(self):
        self.say()
        self.store.deny("2002")
        self.say()
        self.say("2003")
        self.assertEqual((self.served(), self.chats()), ([3], ["2003"]))
        self.assertFalse(self.store.is_read("2002"))
        self.store.allow("2002")
        self.say()
        self.assertEqual(self.served(), [3, 4])

    def test_chat_is_denied_before_its_first_message(self):
        self.store.deny("2002")
        self.say()
        self.assertEqual(self.served(), [])

    def test_chat_is_denied_to_this_client_alone(self):
        self.store.allow("2002")
        self.store.assign("2002", BOT)
        self.say()
        self.store.unassign("2002", ANY)
        self.say()
        self.assertEqual((self.served(), self.served(BOT)), ([], [1, 2]))
        self.store.add_reader("2002", ANY)
        self.say()
        self.assertEqual((self.served(), self.served(BOT)), ([3], [1, 2, 3]))

    def test_chat_that_is_allowed_for_another_client_hides_nothing(self):
        self.say()
        self.store.allow("2002")
        self.store.assign("2002", BOT)
        self.say()
        self.assertEqual((self.served(), self.served(BOT)), ([1, 2], [2]))

    def test_denial_of_one_client_outlives_the_opening_of_the_chat(self):
        self.say()
        self.store.unassign("2002", ANY)
        self.store.deny("2002")
        self.store.allow("2002")
        self.say()
        self.assertEqual(self.served(), [])

    def test_client_sends_to_the_chats_that_it_reads(self):
        self.say()
        self.say("2003")
        self.store.deny("2003")
        self.assertIsInstance(self.queue("2002"), Item)
        self.assertEqual(self.queue("2003"), NotServed())
        self.assertEqual(self.queue("2004"), NotServed())
        self.assertEqual(self.queue("2002", BOT), NotServed())

    def test_right_to_read_any_chat_is_none_to_send(self):
        self.say()
        for send in (Send.NONE, Send.LISTED):
            self.store.declare({ANY: Rights(send, Read.ANY)})
            self.assertEqual(self.queue("2002"), NotServed())
            self.assertEqual(self.served(), [1])

    def queue(self, chat_id, client=ANY):
        return enqueue(
            self.store, client, chat_id, Text("invented"), f"k{chat_id}", 0, 1
        )

    def test_readers_name_each_chat_that_the_right_opens(self):
        self.say()
        self.say("2003")
        self.store.deny("2003")
        self.assertEqual(self.store.reading_any(), {"2002": {ANY}})

    def test_declared_rights_are_told(self):
        self.assertEqual(self.store.declared(), ALL)


if __name__ == "__main__":
    unittest.main()
