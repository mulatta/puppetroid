import base64
import json
from urllib.parse import urlencode

from test_api import (
    CLIENT,
    OTHER,
    OTHER_TOKEN,
    TOKEN,
    ApiCase,
    read_event,
)


def sealed(place):
    return base64.urlsafe_b64encode(json.dumps(place).encode()).decode().rstrip("=")


class LookupCase(ApiCase):
    def lookup(self, token=TOKEN, **filters):
        connection = self.connect()
        connection.request(
            "GET",
            f"/v1/messages?{urlencode(filters)}",
            headers={"Authorization": f"Bearer {token}"},
        )
        response = connection.getresponse()
        return response, json.loads(response.read())

    def texts(self, token=TOKEN, **filters):
        response, found = self.lookup(token, **filters)
        self.assertEqual(response.status, 200)
        return [message["text"] for message in found["messages"]]

    def refused(self, **filters):
        response, answer = self.lookup(**filters)
        return response.status, answer

    def walk(self, limit, **filters):
        pages, cursor = [], None
        while True:
            more = filters if cursor is None else filters | {"cursor": cursor}
            response, found = self.lookup(limit=limit, **more)
            self.assertEqual(response.status, 200)
            pages.append((response, found["messages"]))
            cursor = found["next"]
            if cursor is None:
                return pages


class Lookups(LookupCase):
    def test_lookup_holds_the_newest_message_first(self):
        for text in ("invented first", "invented second", "invented third"):
            self.notify(text=text)
        self.assertEqual(
            self.texts(), ["invented third", "invented second", "invented first"]
        )

    def test_lookup_and_stream_carry_the_same_message(self):
        self.notify(text="invented first")
        self.notify("2003", text="invented second", is_group=True)
        stream = self.stream(0)
        streamed = [read_event(stream)[1] for _ in range(2)]
        _, found = self.lookup()
        self.assertEqual(found["messages"], streamed[::-1])

    def test_store_without_messages_answers_an_empty_page(self):
        response, found = self.lookup()
        self.assertEqual(
            (response.status, found, response.getheader("Feed-Position")),
            (200, {"messages": [], "next": None}, "0"),
        )

    def test_lookup_names_the_generation_of_the_store(self):
        response, _ = self.lookup()
        self.assertEqual(
            response.getheader("Store-Generation"), self.store.generation()
        )

    def test_chat_filter_takes_an_id_or_an_alias(self):
        self.notify("2002", text="invented first")
        self.notify("2003", text="invented second")
        self.store.set_alias("2003", "invented-alias")
        for chat in ("2003", "invented-alias"):
            with self.subTest(chat=chat):
                self.assertEqual(self.texts(chat=chat), ["invented second"])
        self.assertEqual(self.texts(chat="invented-nothing"), [])

    def test_sender_filter_takes_a_whole_sender_key(self):
        self.notify(text="invented first", sender_key="key-a")
        self.notify(text="invented second", sender_key="key-ab")
        self.notify(text="invented keyless", sender_key=None)
        self.assertEqual(self.texts(sender="key-a"), ["invented first"])
        self.assertEqual(self.texts(sender="key"), [])

    def test_since_is_the_first_time_and_until_the_first_one_left_out(self):
        for time in (1000, 2000, 3000, 4000):
            self.notify(text=f"invented {time}", time=time)
        self.assertEqual(
            self.texts(since=2000, until=4000), ["invented 3000", "invented 2000"]
        )
        self.assertEqual(self.texts(since=4000), ["invented 4000"])
        self.assertEqual(self.texts(until=1000), [])

    def test_limit_cuts_the_page_and_names_the_next_one(self):
        for number in range(3):
            self.notify(text=f"invented {number}")
        _, found = self.lookup(limit=2)
        self.assertEqual(
            [message["text"] for message in found["messages"]],
            ["invented 2", "invented 1"],
        )
        _, rest = self.lookup(limit=2, cursor=found["next"])
        self.assertEqual(
            ([message["text"] for message in rest["messages"]], rest["next"]),
            (["invented 0"], None),
        )

    def test_page_that_ends_with_the_last_message_names_no_next_one(self):
        self.notify()
        self.notify()
        self.assertIsNone(self.lookup(limit=2)[1]["next"])

    def test_filter_that_cannot_be_read_is_refused(self):
        self.notify()
        for filters in (
            {"limit": "0"},
            {"limit": "501"},
            {"limit": "many"},
            {"since": "yesterday"},
            {"until": "-1"},
            {"chat": "Invented Chat"},
            {"cursor": "invented"},
            {"cursor": sealed([])},
            {"cursor": sealed([1, 1])},
            {"cursor": sealed([1, 1, "1"])},
            {"cursor": sealed([1, 1, 2**63])},
            {"cursor": sealed({"seq": 1})},
        ):
            with self.subTest(filters=filters):
                self.assertEqual(
                    self.refused(**filters), (400, {"error": "invalid_request"})
                )

    def test_filter_without_a_value_filters_nothing(self):
        self.notify(text="invented first")
        response, found = self.lookup(chat="", sender="", since="", q="", cursor="")
        self.assertEqual(
            (response.status, [message["text"] for message in found["messages"]]),
            (200, ["invented first"]),
        )


class Scope(LookupCase):
    def test_client_finds_only_the_chats_that_it_is_served(self):
        self.store.assign("2003", OTHER)
        self.store.unassign("2004")
        self.notify("2002", text="invented mine")
        self.notify("2003", text="invented other's")
        self.notify("2004", text="invented nobody's")
        self.notify("2005", allow=False, text="invented denied")
        self.assertEqual(self.texts(), ["invented mine"])
        self.assertEqual(self.texts(OTHER_TOKEN), ["invented other's"])
        for chat in ("2003", "2004", "2005", "2009"):
            with self.subTest(chat=chat):
                self.assertEqual(self.texts(chat=chat), [])
                self.assertEqual(self.texts(q="invented"), ["invented mine"])

    def test_client_finds_only_the_allowed_senders_of_a_restricted_chat(self):
        self.notify(allow=False, sender_key="key-a")
        self.store.allow_senders("2002", ["key-a"])
        self.notify(allow=False, sender_key="key-b", text="invented hidden")
        self.notify(allow=False, sender_key="key-a", text="invented shown")
        self.notify(allow=False, sender_key=None, text="invented keyless")
        self.assertEqual(self.texts(), ["invented shown"])
        self.assertEqual(self.texts(sender="key-b"), [])
        self.assertEqual(self.texts(q="hidden"), [])

    def test_client_finds_nothing_from_before_the_chat_was_its_own(self):
        self.store.unassign("2002")
        self.notify(text="invented before")
        self.store.assign("2002", CLIENT)
        self.notify(text="invented after")
        self.assertEqual(self.texts(), ["invented after"])
        self.assertEqual(self.texts(q="before"), [])

    def test_client_finds_nothing_from_before_the_chat_was_allowed(self):
        self.notify(allow=False, text="invented before")
        self.notify(text="invented after")
        self.assertEqual(self.texts(), ["invented after"])

    def test_position_of_a_client_does_not_move_with_another_clients_chat(self):
        self.store.assign("2003", OTHER)
        mine = self.notify("2002")[0]
        self.notify("2003")
        response, _ = self.lookup()
        self.assertEqual(response.getheader("Feed-Position"), str(mine.seq))


class Walk(LookupCase):
    def test_cursor_walks_a_chat_whose_messages_arrived_out_of_order(self):
        for time in (5000, 1000, 3000, 3000, 2000, 4000):
            self.notify(text=f"invented {time}", time=time)
        pages = self.walk(2, chat="2002")
        found = [message for _, messages in pages for message in messages]
        self.assertEqual([len(messages) for _, messages in pages], [2, 2, 2])
        self.assertEqual(
            [(message["time_ms"], message["message_id"]) for message in found],
            [
                (5000, "3001"),
                (4000, "3006"),
                (3000, "3004"),
                (3000, "3003"),
                (2000, "3005"),
                (1000, "3002"),
            ],
        )

    def test_history_then_stream_from_its_position_gives_every_message_once(self):
        for time in (5000, 1000, 3000, 2000):
            self.notify(time=time)
        response, found = self.lookup(limit=2)
        position = response.getheader("Feed-Position")
        late = self.notify(time=1500)[0]
        self.notify(time=9000)
        history = found["messages"]
        cursor = found["next"]
        while cursor is not None:
            response, found = self.lookup(limit=2, cursor=cursor)
            self.assertEqual(response.getheader("Feed-Position"), position)
            history += found["messages"]
            cursor = found["next"]
        stream = self.stream(position)
        streamed = [read_event(stream)[1] for _ in range(2)]
        ids = [message["message_id"] for message in history + streamed]
        self.assertEqual(sorted(ids), [str(3001 + number) for number in range(6)])
        self.assertIn(late.seq, [message["seq"] for message in streamed])

    def test_cursor_of_a_store_that_was_reset_finds_nothing(self):
        self.notify(text="invented before")
        self.notify(text="invented before too")
        _, found = self.lookup(limit=1)
        self.store.reset()
        self.store.assign("2002", CLIENT)
        self.notify(text="invented after", time=0)
        self.assertEqual(self.texts(), ["invented after"])
        _, rest = self.lookup(limit=1, cursor=found["next"])
        self.assertEqual(rest, {"messages": [], "next": None})


class Text(LookupCase):
    def setUp(self):
        super().setUp()
        for text in (
            "내일 회의 일정 확인 부탁드립니다",
            "점심 먹었어요",
            "Invented MIXED case",
            'invented a"b quote',
            "invented 100% sure",
            "invented under_score",
        ):
            self.notify(text=text)

    def found(self, q, **filters):
        return self.texts(q=q, **filters)

    def test_q_finds_a_two_character_korean_word(self):
        self.assertEqual(self.found("회의"), ["내일 회의 일정 확인 부탁드립니다"])
        self.assertEqual(self.found("점심"), ["점심 먹었어요"])

    def test_q_finds_a_three_character_korean_word(self):
        self.assertEqual(self.found("먹었어"), ["점심 먹었어요"])
        self.assertEqual(
            self.found("부탁드립니다"), ["내일 회의 일정 확인 부탁드립니다"]
        )

    def test_q_finds_words_with_the_space_between_them(self):
        self.assertEqual(self.found("회의 일정"), ["내일 회의 일정 확인 부탁드립니다"])
        self.assertEqual(self.found("일정 회의"), [])

    def test_q_that_no_message_holds_finds_nothing(self):
        for q in ("없는말", "없음", "z"):
            with self.subTest(q=q):
                self.assertEqual(self.found(q), [])

    def test_q_does_not_tell_upper_case_from_lower_case(self):
        for q in ("mixed", "MIXED", "mi", "MI"):
            with self.subTest(q=q):
                self.assertEqual(self.found(q), ["Invented MIXED case"])

    def test_q_takes_its_characters_as_they_are_written(self):
        self.assertEqual(self.found('a"b'), ['invented a"b quote'])
        self.assertEqual(self.found("%"), ["invented 100% sure"])
        self.assertEqual(self.found("_s"), ["invented under_score"])
        self.assertEqual(self.found("0% s"), ["invented 100% sure"])
        self.assertEqual(self.found("NOT invented"), [])
        self.assertEqual(self.found("inv*"), [])

    def test_q_stays_inside_the_other_filters(self):
        self.notify("2003", text="회의 장소 변경", time=50)
        self.assertEqual(self.found("회의", chat="2003"), ["회의 장소 변경"])
        self.assertEqual(self.found("회의 장", chat="2002"), [])
        self.assertEqual(
            self.found("회의", until=50), ["내일 회의 일정 확인 부탁드립니다"]
        )


class Journal(LookupCase):
    def test_lookup_writes_who_asked_for_which_chat_and_how_many_came(self):
        self.notify(text="invented secret text")
        self.notify("2003", text="invented other")
        with self.assertLogs("puppetroid.adapter.chat", "INFO") as logged:
            self.lookup(chat="2002", q="secret", sender="invented-sender")
            self.lookup()
        self.assertEqual(
            [record.getMessage() for record in logged.records],
            [
                "lookup by client first: chat 2002, 1 message(s)",
                "lookup by client first: every chat, 2 message(s)",
            ],
        )

    def test_stream_writes_no_line(self):
        self.notify()
        with self.assertNoLogs("puppetroid.adapter.chat", "INFO"):
            read_event(self.stream(0))
