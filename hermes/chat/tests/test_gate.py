import unittest

from gate import read_gate, read_length

GROUP = "2002"


def gate(require_mention=None, mention_patterns=None, free_response_chats=None):
    return read_gate(require_mention, mention_patterns, free_response_chats)


class Answers(unittest.TestCase):
    def test_group_is_answered_only_when_a_pattern_matches(self):
        patterns = gate(mention_patterns=["invented bot", "^봇아"])
        for text, answered in (
            ("hello Invented Bot, a question", True),
            ("봇아 질문", True),
            ("a question for nobody", False),
            ("질문이야 봇아", False),
            ("", False),
        ):
            with self.subTest(text=text):
                self.assertEqual(patterns.answers(GROUP, True, text), answered)

    def test_direct_chat_is_always_answered(self):
        for settings in (gate(), gate(mention_patterns=["invented bot"])):
            self.assertTrue(settings.answers(GROUP, False, "a question for nobody"))

    def test_group_without_a_pattern_is_not_answered_by_default(self):
        self.assertFalse(gate().answers(GROUP, True, "a question"))
        self.assertTrue(gate().mute)
        self.assertFalse(gate(mention_patterns=["invented bot"]).mute)

    def test_group_is_answered_when_no_mention_is_required(self):
        for off in (False, "false", "False", " no ", "0", 0, "off"):
            with self.subTest(off=off):
                settings = gate(require_mention=off)
                self.assertTrue(settings.answers(GROUP, True, "a question"))
                self.assertFalse(settings.mute)

    def test_anything_but_a_plain_no_requires_a_mention(self):
        for on in (None, True, "true", "1", "yes", "invented word", ""):
            with self.subTest(on=on):
                self.assertFalse(gate(require_mention=on).answers(GROUP, True, "x"))

    def test_listed_group_is_answered_without_a_pattern(self):
        for listed in ([2002], ["2002"], "2002", 2002, "2001, 2002", '["2002"]'):
            with self.subTest(listed=listed):
                settings = gate(free_response_chats=listed)
                self.assertTrue(settings.answers(GROUP, True, "a question"))
                self.assertFalse(settings.answers("2003", True, "a question"))


class Patterns(unittest.TestCase):
    def matches(self, raw, text):
        return gate(mention_patterns=raw).answers(GROUP, True, text)

    def test_one_string_is_one_pattern(self):
        self.assertTrue(self.matches("bot{1,2}y", "hello botty"))
        self.assertFalse(self.matches("bot{1,2}y", "hello bot"))

    def test_string_with_a_json_list_holds_its_patterns(self):
        raw = '["invented bot", "^봇아"]'
        self.assertTrue(self.matches(raw, "봇아 질문"))
        self.assertTrue(self.matches(raw, "an invented bot"))
        self.assertFalse(self.matches(raw, "a question"))

    def test_string_with_several_lines_holds_one_pattern_a_line(self):
        raw = "invented bot\n\n ^봇아 \n"
        self.assertTrue(self.matches(raw, "봇아 질문"))
        self.assertTrue(self.matches(raw, "an invented bot"))

    def test_pattern_that_is_no_regular_expression_is_left_out(self):
        with self.assertLogs("gate", "WARNING") as logs:
            settings = gate(mention_patterns=["(", "invented bot", 7, " "])
        self.assertEqual(len(logs.records), 1)
        self.assertNotIn("(", logs.output[0].split(":", 2)[2])
        self.assertTrue(settings.answers(GROUP, True, "invented bot"))
        self.assertFalse(settings.answers(GROUP, True, "7"))

    def test_only_broken_patterns_leave_a_group_unanswered(self):
        with self.assertLogs("gate", "WARNING"):
            self.assertTrue(gate(mention_patterns=["("]).mute)


class Length(unittest.TestCase):
    def test_number_wins_over_the_default_of_the_channel(self):
        for setting in (300, "300", " 300 "):
            for default in (500, None):
                with self.subTest(setting=setting, default=default):
                    self.assertEqual(read_length(setting, default), 300)

    def test_without_a_setting_the_channel_decides(self):
        for default in (500, None):
            self.assertEqual(read_length(None, default), default)

    def test_setting_can_turn_it_off(self):
        for off in (False, "false", "off", " No ", "0", 0):
            with self.subTest(off=off):
                self.assertIsNone(read_length(off, 500))

    def test_setting_that_is_no_length_is_logged_and_left_out(self):
        for wrong in ("long", 1, -5, True, 2.5, [300]):
            with self.subTest(wrong=wrong), self.assertLogs("gate", "WARNING"):
                self.assertEqual(read_length(wrong, 500), 500)


if __name__ == "__main__":
    unittest.main()
