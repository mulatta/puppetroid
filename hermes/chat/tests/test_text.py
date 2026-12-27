import random
import time
import unittest

from text import plain

SIGNS = [*"*_#`[]()!~-+>.:\\\"' \0", "**", "__", "- ", "1. ", "가", "a", "0"]
PROSE = (
    "**굵게** 쓴 글",
    "# 제목 **하나**",
    "- **항목**: 설명",
    "[**안내**](https://example.com)",
    "__두 낱말__ 과 *기울임*",
    "그냥 글",
)


def invented_code(chance, number, without=""):
    signs = [sign for sign in SIGNS if not set(sign) & set(without)]
    return f"<{number}>" + "".join(chance.choices(signs, k=chance.randint(1, 12))) + "$"


def invented_reply(chance):
    blocks, codes = [], []

    def code(without=""):
        codes.append(invented_code(chance, len(codes), without))
        return codes[-1]

    for _ in range(chance.randint(1, 6)):
        kind = chance.choice(("inline", "bold", "fence", "tildes", "indented"))
        if kind == "inline":
            ticks = chance.choice(("`", "``"))
            blocks.append(f"{chance.choice(PROSE)} {ticks}{code('`')}{ticks} 입니다")
        elif kind == "bold":
            blocks.append(f"**굵은 `{code('`')}` 글** 과 `{code('`')}`")
        elif kind == "indented":
            lines = [f"    {code()}" for _ in range(chance.randint(1, 3))]
            blocks += ["그냥 글", "\n".join(lines)]
        else:
            mark = "```" if kind == "fence" else "~~~"
            lines = [code("`~") for _ in range(chance.randint(1, 3))]
            codes[-len(lines) :] = ["\n".join(lines)]
            blocks.append("\n".join([f"{mark}python", *lines, mark]))
    return "\n\n".join(blocks), codes


class Plain(unittest.TestCase):
    def test_inside_of_code_arrives_byte_for_byte(self):
        chance = random.Random(212)
        for _ in range(2000):
            reply, codes = invented_reply(chance)
            sent = plain(reply)
            for code in codes:
                self.assertIn(code, sent, reply)

    def test_marks_of_bold_text_are_removed(self):
        for marked, bare in (
            ("**bold** and __굵은 글__", "bold and 굵은 글"),
            ("***both***", "both"),
            ("이것은**중요**합니다", "이것은중요합니다"),
            ("**삼성**(005930)과 **5%**할인", "삼성(005930)과 5%할인"),
            ("- **Item**: text", "- Item: text"),
            ("* **Item**: text", "* Item: text"),
            ("**[1]** and __two words__.", "[1] and two words."),
            ("**bold __and nested__ text**", "bold and nested text"),
        ):
            with self.subTest(marked=marked):
                self.assertEqual(plain(marked), bare)

    def test_emphasis_with_one_mark_stays_as_the_model_wrote_it(self):
        for text in (
            "*in italics* and _two words_",
            "*중요*를 읽어요. _중요_를 보고 *결론*입니다!",
            'ls *초안* and *"quoted"*',
            "__결과__는 저장",
        ):
            with self.subTest(text=text):
                self.assertEqual(plain(text), text)
        for marked, bare in (
            ("**bold *and nested* text**", "bold *and nested* text"),
            ("*italic **nested** text*", "*italic nested text*"),
            ("**굵게와 *기울임***", "굵게와 *기울임*"),
            ("**_둘 다_**", "_둘 다_"),
        ):
            with self.subTest(marked=marked):
                self.assertEqual(plain(marked), bare)

    def test_heading_marks_at_the_start_of_a_line_are_removed(self):
        self.assertEqual(
            plain("# Title\n\n### **Part** one\n  ## Indented\ntext"),
            "Title\n\nPart one\nIndented\ntext",
        )

    def test_marks_that_close_a_heading_are_removed(self):
        self.assertEqual(plain("## Heading ##\n# **One** #"), "Heading\nOne")
        self.assertEqual(plain("# Learn C ##"), "Learn C ##")

    def test_lines_of_a_code_fence_are_removed_and_the_code_stays(self):
        code = "def __init__(self):\n    # note\n    return a * b * c"
        self.assertEqual(
            plain(f"before\n```python\n{code}\n```\nafter **bold**"),
            f"before\n{code}\nafter bold",
        )
        self.assertEqual(plain(f"```\n{code}\n```"), code)
        self.assertEqual(plain("````\n```\n**kept**\n```\n````"), "```\n**kept**\n```")

    def test_fence_keeps_its_code_whatever_follows_its_first_marks(self):
        code = "# h\n**keep** `x`"
        for opens, closes in (
            ("```python linenums", "```"),
            ('```{.py title="a b"}', "```"),
            ("~~~", "~~~"),
            ("~~~python", "~~~~"),
            ("  ```sh", "  ```"),
            ("```console ~user", "```"),
            ("```js {title=~test}", "```"),
            ("~~~a`b", "~~~"),
            ("~~~~sh ~/src", "~~~~"),
        ):
            with self.subTest(opens=opens):
                self.assertEqual(
                    plain(f"{opens}\n{code}\n{closes}\n**after**"), f"{code}\nafter"
                )

    def test_fence_ends_only_at_its_own_mark(self):
        self.assertEqual(plain("```\n~~~\n**kept**\n```"), "~~~\n**kept**")
        self.assertEqual(plain("~~~\n```\n**kept**\n~~~"), "```\n**kept**")

    def test_words_beside_a_fence_that_name_no_language_stay(self):
        self.assertEqual(plain("``` 결과\na*b*c\n```"), "결과\na*b*c")

    def test_row_of_tildes_that_opens_no_fence_stays(self):
        for text in ("~~~\n공지", "~~~ 공지 ~~~\n내용", "좋아요\n~~~~~"):
            with self.subTest(text=text):
                self.assertEqual(plain(text), text)

    def test_fence_that_never_closes_keeps_the_rest_as_code(self):
        self.assertEqual(
            plain("**bold**\n```sh\n# not **bold**"), "bold\n# not **bold**"
        )

    def test_inline_code_stays_with_its_ticks(self):
        for text in (
            "call `f(*args, **kwargs)` now",
            "`__init__` and `snake_case` and `# no heading`",
            "``a ` b`` and ```c```",
            "`first\n**keep**`",
            "see http://example.com/`a **b** c`",
            "don`t **a** it`s",
            "[x `a](https://example.com) **b** c`",
        ):
            with self.subTest(text=text):
                self.assertEqual(plain(text), text)
        for marked, bare in (
            ("**bold `a*b*c` text**", "bold `a*b*c` text"),
            ('**코드 `print("**원문**")`입니다**', '코드 `print("**원문**")`입니다'),
            ("**Note:** see **`code`**", "Note: see `code`"),
            ("# `__init__` **now**", "`__init__` now"),
            ("[`**a**` **b**](https://example.com)", "`**a**` b (https://example.com)"),
            ("\x000\x00 **a** `**b**`", "\x000\x00 a `**b**`"),
        ):
            with self.subTest(marked=marked):
                self.assertEqual(plain(marked), bare)

    def test_link_becomes_its_title_and_its_address(self):
        for marked, bare in (
            (
                "see [the guide](https://example.com/a_b_c) now",
                "see the guide (https://example.com/a_b_c) now",
            ),
            (
                "[**bold** title](https://example.com/wiki/A_(b))",
                "bold title (https://example.com/wiki/A_(b))",
            ),
            (
                "![picture](https://example.com/p.png)",
                "picture (https://example.com/p.png)",
            ),
            ("[https://example.com](https://example.com)", "https://example.com"),
            ("[mail](mailto:a_b@example.com)", "mail (mailto:a_b@example.com)"),
            (
                "[설명](./guide_a.md)과 [둘](../b.md)",
                "설명 (./guide_a.md)과 둘 (../b.md)",
            ),
        ):
            with self.subTest(marked=marked):
                self.assertEqual(plain(marked), bare)

    def test_indented_line_of_a_list_is_no_code(self):
        self.assertEqual(
            plain("1. **One**\n\n    **Note:** a\n    - **b**\n\nend\n    **code**"),
            "1. One\n\n    Note: a\n    - b\n\nend\n    **code**",
        )

    def test_indented_block_outside_a_list_is_code_also_with_list_marks(self):
        for text in (
            '설명\n\n    - name: "**원문**"\n      value: __둘__\n    - **끝**',
            "- a\n\nend\n\n    1. **code**\n\n    * **code**",
            "설명\n\n\t- **code**\n\nend",
        ):
            with self.subTest(text=text):
                self.assertEqual(plain(text), text)
        self.assertEqual(plain("설명\n    - **a**"), "설명\n    - a")

    def test_code_inside_a_list_stays(self):
        code = 'print("**원문**")'
        for text in (
            f"1. 하나\n\n        {code}",
            f"- 하나\n\n      {code}",
            f"1. 하나\n\n\t\t{code}",
            f"10. 하나\n\n        {code}\n\n        {code}\n        - {code}",
            f"- a\n    - b\n\n          {code}",
            f"- a\n    - b\n\n  c\n\n      {code}",
        ):
            with self.subTest(text=text):
                self.assertEqual(plain(text), text)

    def test_text_and_items_inside_a_list_are_no_code(self):
        for marked, bare in (
            ("1. a\n\n        - **b**", "1. a\n\n        - b"),
            ("- a\n    - b\n\n        - **c**", "- a\n    - b\n\n        - c"),
            ("- a\n    - b\n\n      **c**", "- a\n    - b\n\n      c"),
            ("1. a\n        **b**", "1. a\n        b"),
            ("1. a\n\n        x*y*z\n\n   **b**", "1. a\n\n        x*y*z\n\n   b"),
            ("1. a\n\n        x*y*z\n2. **b**", "1. a\n\n        x*y*z\n2. b"),
        ):
            with self.subTest(marked=marked):
                self.assertEqual(plain(marked), bare)

    def test_marks_inside_each_other_a_thousand_times_lose_no_text(self):
        for opens, closes in (
            ("# ", ""),
            ("#\t", ""),
            ("*_", "_*"),
            ("**_", "_**"),
            ("*", "*"),
            ("[", "](https://example.com)"),
        ):
            with self.subTest(opens=opens):
                started = time.perf_counter()
                self.assertIn("end", plain(f"{opens * 1200}end{closes * 1200}"))
                self.assertLess(time.perf_counter() - started, 2)

    def test_text_that_only_looks_like_markdown_stays(self):
        for text in (
            "*****",
            "* * * * *",
            "별점: ***** 과 ***",
            "*** 주의 ***",
            "2 * 3 * 4",
            "2*3*4 and a*b + c*d",
            "2**10 and 3**2",
            "*args and **kwargs",
            "*.txt and *.md",
            "ls *cache* and rm *old-cache.d*",
            "_half-done_ and _a.b_",
            "```a`b",
            "* one\n* two\n* three",
            "snake_case_name and other_name",
            "__init__ and __main__",
            "a # b",
            "#hashtag and C# and F#",
            "#1 is first",
            "https://example.com/a_b_c/_d_/*e*/**f**",
            "www.example.com/_a_/b",
            "a_b@example.com and c_d@example.com",
            "^_^ and ^_^",
            "-_- 그리고 -_-",
            "*^^* 감사합니다 *^^*",
            "arr[i](x) and f[0](y)",
            "그래요~~ 좋아요~~",
            "\\*not emphasis\\* and \\_not this\\_",
            "a `lone tick and 5 * 3",
            "5` 3` left, and don`t or it`s",
            "Open _draft_.txt and __main__.py and _초안_최종.hwp",
            "_초안_.hwp and *초안*.hwp and *초안*최종.hwp",
            "__FILE__ and __Name__ and _id_",
            "cp **/*.py **/*.md",
            "ignore **/build/** and **/dist/**",
            "^.*foo.*$",
            "^(a*)b*c$ and [a-z]*b [c]*",
            "(a)*x + (b)*(-z)",
            "$|x|**2 + |y|**2$",
            "(a)**2 + (b)**2",
            "부피 = 가로*세로*높이",
            "여기*강조*입니다",
            "char *a, *b; (*p)->x + (*q)->y",
            "f(*args, **kwargs) and {**a, **b}",
            "a *b = c* d",
            "std[0](ns::name) and x[1](https://example.com)",
            'def f():\n    return "**keep**"',
            "  indented\n\ttabbed\n\ntrailing  \n",
        ):
            with self.subTest(text=text):
                self.assertEqual(plain(text), text)

    def test_marks_with_nothing_inside_go_out_as_they_are(self):
        for text in ("```\n```", "```", "# "):
            with self.subTest(text=text):
                self.assertEqual(plain(text), text)

    def test_long_reply_of_unclosed_marks_is_read_in_a_moment(self):
        ticks = "".join("`" * length + "a" for length in range(1, 360))
        for mark in ("**a ", "*a ", "__a ", "`a ", "[a", "~~~\n", "# *a\n", ticks):
            with self.subTest(mark=mark[:8]):
                started = time.perf_counter()
                plain(mark * (65_000 // len(mark)))
                self.assertLess(time.perf_counter() - started, 2)


if __name__ == "__main__":
    unittest.main()
