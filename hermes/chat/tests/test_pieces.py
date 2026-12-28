import functools
import itertools
import random
import re
import unittest

from pieces import end, split, units

WORDS = ("a", "bb", "가나", "다", "😀", " ", "  ", "\n", "\n\n", ". ", "! ", "。", "\t")
COMBINED = {
    "family": "👨\u200d👩\u200d👧",
    "skin tone": "👍🏽",
    "flag": "🇰🇷",
    "keycap": "1\ufe0f⃣",
    "tagged flag": "🏴\U000e0067\U000e0062\U000e0073\U000e0063\U000e0074\U000e007f",
    "accent": "e\u0301",
    "two accents": "e\u0301\u0323",
    "decomposed syllable": "\u1112\u1161\u11ab",
}


def between(text, pieces):
    at, gaps = 0, []
    for piece in pieces:
        found = text.index(piece, at)
        gaps.append(text[at:found])
        at = found + len(piece)
    return [*gaps, text[at:]]


def fewest(text, limit):
    text = text.strip()

    @functools.cache
    def after(cut):
        if cut == len(text):
            return 0
        rest = text[len(text[:cut].rstrip()) :]
        line = rest.lstrip()
        _, broken, indent = rest[: -len(line)].rpartition("\n")
        if broken and len(indent) < limit // 2:
            line = indent + line
        start = len(text) - len(line)
        return 1 + min(
            after(end)
            for end in range(start + 1, len(text) + 1)
            if text[start:end].strip() and units(text[start:end]) <= limit
        )

    return after(0)


class Split(unittest.TestCase):
    def test_text_within_the_length_is_one_piece_as_it_is(self):
        for text in ("  invented text\n", "a" * 20, "가" * 20, "😀" * 10, " " * 20):
            with self.subTest(text=text):
                self.assertEqual(split(text, 20), [text])

    def test_empty_text_has_no_piece(self):
        self.assertEqual(split("", 20), [])

    def test_whitespace_alone_is_one_piece_within_the_length(self):
        self.assertEqual(split(" " * 30, 20), [" " * 20])

    def test_whitespace_around_a_text_costs_no_piece(self):
        self.assertEqual(split(f"\n\n{'a' * 20}\n", 20), ["a" * 20])

    def test_blank_line_is_preferred_to_a_later_line_break(self):
        self.assertEqual(
            split("aaaa bbbb.\n\ncccc dddd.\neeee ffff.", 25),
            ["aaaa bbbb.", "cccc dddd.\neeee ffff."],
        )

    def test_blank_line_right_behind_a_full_piece_is_seen(self):
        self.assertEqual(
            split("aaaa\n\nbbbb cccc\n\ndddd", 15), ["aaaa\n\nbbbb cccc", "dddd"]
        )

    def test_paragraph_that_fits_is_never_cut(self):
        for sizes, pieces in (
            ((300, 300, 300, 300), [300, 300, 300, 300]),
            ((200, 200, 200, 200, 200), [402, 402, 200]),
            ((100, 700, 300), [100, 499, 200, 300]),
            ((100, 700, 200), [100, 499, 402]),
        ):
            with self.subTest(sizes=sizes):
                text = "\n\n".join(("aaaa " * size)[: size - 1] + "." for size in sizes)
                self.assertEqual([units(piece) for piece in split(text, 500)], pieces)

    def test_whitespace_at_the_end_of_a_line_takes_no_room(self):
        for text, limit, pieces in (
            ("ab\r\ncd\r\n\r\n끝", 6, ["ab\r\ncd", "끝"]),
            ("aa bb  \n\ncc", 5, ["aa bb", "cc"]),
            ("a. bbb\r\nccc", 6, ["a. bbb", "ccc"]),
        ):
            with self.subTest(text=text):
                self.assertEqual(split(text, limit), pieces)

    def test_every_paragraph_that_fits_is_whole_in_one_piece(self):
        chosen = random.Random(2)
        for _ in range(500):
            limit = chosen.randrange(5, 40)
            paragraphs = [
                " ".join(chosen.choices(("a", "bb.", "가나", "😀"), k=size))
                for size in chosen.choices(range(1, 25), k=chosen.randrange(2, 8))
            ]
            blank = chosen.choice(("\n\n", "\r\n\r\n", " \n \n"))
            text = blank.join(paragraphs)
            with self.subTest(text=text, limit=limit):
                said = [
                    part for piece in split(text, limit) for part in piece.split(blank)
                ]
                for paragraph in paragraphs:
                    if units(paragraph) <= limit:
                        self.assertIn(paragraph, said)

    def test_line_break_is_preferred_to_a_later_sentence_end(self):
        self.assertEqual(
            split("aaaa bbbb\ncccc. dddd eeee", 20), ["aaaa bbbb", "cccc. dddd eeee"]
        )

    def test_sentence_end_is_preferred_to_a_later_space(self):
        for text, pieces in (
            ("Aaaa bbbb. Cccc dddd eeee", ["Aaaa bbbb.", "Cccc dddd eeee"]),
            ("Aaaa bbbb? Cccc dddd eeee", ["Aaaa bbbb?", "Cccc dddd eeee"]),
            ('"Aaa bbbb!" Cccc dddd eeee', ['"Aaa bbbb!"', "Cccc dddd eeee"]),
            (
                "가나다 라마바다. 사아자 차카타파 하거너더러",
                ["가나다 라마바다.", "사아자 차카타파 하거너더러"],
            ),
        ):
            with self.subTest(text=text):
                self.assertEqual(split(text, 20), pieces)

    def test_full_width_mark_of_a_text_without_spaces_is_a_sentence_end(self):
        for mark in "。！？":
            with self.subTest(mark=mark):
                self.assertEqual(
                    split(f"가나{mark}다라마바", 5), [f"가나{mark}", "다라마바"]
                )

    def test_dot_inside_a_number_is_no_sentence_end(self):
        self.assertEqual(
            split("aaaa bbbb 3.14 cccc dddd", 20), ["aaaa bbbb 3.14 cccc", "dddd"]
        )

    def test_space_is_preferred_to_a_cut_inside_a_word(self):
        self.assertEqual(split("two monkey", 6), ["two", "monkey"])

    def test_text_without_a_space_is_cut_at_the_length(self):
        self.assertEqual(split("a" * 45, 20), ["a" * 20, "a" * 20, "a" * 5])

    def test_cut_that_would_cost_another_piece_is_not_taken(self):
        for text, limit, pieces in (
            (
                "aaaa\nbbbb cccc dddd eeee ffff gggg",
                20,
                ["aaaa\nbbbb cccc dddd", "eeee ffff gggg"],
            ),
            ("a\na aaa", 3, ["a\na", "aaa"]),
            ("a aa😀😀", 3, ["a a", "a😀", "😀"]),
        ):
            with self.subTest(text=text):
                self.assertEqual(split(text, limit), pieces)

    def test_code_put_together_from_its_pieces_is_the_code(self):
        code = "def total(values):\n    amount = sum(values)\n    return amount"
        pieces = split(f"{'한' * 465}\n{code}\n끝입니다.", 486)
        self.assertEqual([units(piece) for piece in pieces], [484, 48])
        self.assertIn(code, "\n".join(pieces))

    def test_cut_keeps_the_indentation_of_the_next_line(self):
        for text, pieces in (
            ("aaaa aaaa:\n    bbbb", ["aaaa aaaa:", "    bbbb"]),
            ("aaaa aaaa:\n\n  \n    bbbb", ["aaaa aaaa:", "    bbbb"]),
            ("aaaa aaaa:    bbbb", ["aaaa aaaa:", "bbbb"]),
            ("aaaa aaaa:\n    bbbbbbb bbbb", ["aaaa aaaa:", "    bbbbbbb", "bbbb"]),
        ):
            with self.subTest(text=text):
                self.assertEqual(split(text, 12), pieces)

    def test_indentation_that_leaves_no_room_for_the_line_goes(self):
        self.assertEqual(split(f"aaaa\n{' ' * 9}bbbb", 8), ["aaaa", "bbbb"])

    def test_indentation_that_leaves_no_room_for_a_combined_character_goes(self):
        for name in ("family", "tagged flag"):
            character = COMBINED[name]
            before = "a" * (units(character) + 1)
            with self.subTest(name):
                self.assertEqual(
                    split(f"{before}\n  {character}", len(before)),
                    [before, character],
                )

    def test_length_counts_utf_16_units(self):
        self.assertEqual(units("a가😀"), 4)
        self.assertEqual(split("😀" * 12, 10), ["😀" * 5, "😀" * 5, "😀" * 2])
        self.assertEqual(split("😀" * 12, 9), ["😀" * 4] * 3)

    def test_character_longer_than_the_length_goes_out_alone(self):
        self.assertEqual(split("a😀b", 1), ["a", "😀", "b"])

    def test_pair_of_surrogates_is_one_character(self):
        self.assertEqual(split("a\ud83d\ude00b", 2), ["a", "😀", "b"])

    def test_combined_character_that_fits_is_not_cut(self):
        for name, character in COMBINED.items():
            size = units(character)
            with self.subTest(name):
                self.assertEqual(split(character * 3, size), [character] * 3)
                self.assertEqual(split(character * 3, 2 * size - 1), [character] * 3)
                self.assertEqual(split(f"a{character}", size), ["a", character])

    def test_combined_character_that_does_not_fit_is_cut_at_the_length(self):
        self.assertEqual(split("👨\u200d👩\u200d👧", 5), ["👨\u200d👩", "\u200d👧"])
        self.assertEqual(
            split("e" + "\u0301" * 9, 4),
            ["e" + "\u0301" * 3, "\u0301" * 4, "\u0301" * 2],
        )

    def test_pieces_hold_the_text_but_for_whitespace_at_the_cuts(self):
        chosen = random.Random(1)
        for _ in range(500):
            text = "".join(chosen.choices(WORDS, k=chosen.randrange(1, 120)))
            limit = chosen.randrange(2, 40)
            with self.subTest(text=text, limit=limit):
                pieces = split(text, limit)
                gaps = between(text, pieces)
                self.assertEqual([gap for gap in gaps if gap.strip()], [])
                self.assertNotIn("", pieces)
                self.assertLessEqual(max(map(units, pieces)), limit)

    def test_paragraph_takes_the_fewest_pieces_that_can_hold_it(self):
        for size in range(2, 7):
            for chars in itertools.product("a😀 \n", repeat=size):
                text = "".join(chars)
                if re.search(r"\n\s*\n", text.strip()):
                    continue
                for limit in range(2, 6):
                    if units(text) > limit and text.strip():
                        with self.subTest(text=text, limit=limit):
                            self.assertEqual(
                                len(split(text, limit)), fewest(text, limit)
                            )


if __name__ == "__main__":
    unittest.main()


class End(unittest.TestCase):
    def test_short_text_is_its_own_end(self):
        self.assertEqual(end("the whole text.", 40), "the whole text.")

    def test_end_of_a_long_text_starts_at_a_word(self):
        text = "The first sentence is long. The second one ends the piece here."
        self.assertEqual(end(text, 40), "The second one ends the piece here.")
        said = "회의는 내일 오후 세 시에 본관 이 층에서 합니다."
        self.assertEqual(end(said, 12), "이 층에서 합니다.")

    def test_end_keeps_to_the_length_in_utf_16_units(self):
        self.assertEqual(end("가 " + "😀" * 30, 40), "😀" * 20)

    def test_text_without_a_space_is_cut_between_two_characters(self):
        for name, combined in COMBINED.items():
            with self.subTest(name=name):
                text = "가" * 50 + combined + "나다"
                self.assertEqual(end(text, 2 + units(combined)), combined + "나다")
                self.assertEqual(end(text, 1 + units(combined)), "나다")

    def test_word_that_leaves_less_than_half_the_length_is_cut_inside(self):
        self.assertEqual(end("a" * 60 + " b", 40), "a" * 38 + " b")

    def test_end_stands_on_one_line(self):
        self.assertEqual(
            end("first line\n\n  second\tline \n", 40), "first line second line"
        )

    def test_text_of_spaces_has_no_end(self):
        self.assertEqual(end(" \n ", 40), "")
