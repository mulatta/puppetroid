import contextlib
import io
import unittest
from pathlib import Path

from puppetroid.adapter.chat.channel import FileAdapter
from puppetroid.adapter.chat.cli import parser
from puppetroid.adapter.chat.status import Down, Status
from puppetroid.adapter.kakaotalk.app import KAKAOTALK, main, refuses, truncated
from puppetroid.adapter.kakaotalk.phrases import Kind, kind

PHOTO = "사진을 보냈습니다."
EMOTICON = "이모티콘을 보냈습니다."
PHOTOS = "사진 3장을 보냈습니다."
VIDEO = "동영상을 보냈습니다."


class Kinds(unittest.TestCase):
    def test_fixed_phrase_names_the_kind(self):
        self.assertEqual(kind(PHOTO), Kind.PHOTO.value)
        self.assertEqual(kind(EMOTICON), Kind.EMOTICON.value)
        self.assertEqual(kind(VIDEO), Kind.VIDEO.value)

    def test_phrase_with_any_count_of_photos_names_one_kind(self):
        for count in (2, 3, 30):
            with self.subTest(count=count):
                text = f"사진 {count}장을 보냈습니다."
                self.assertEqual(kind(text), Kind.PHOTOS.value)

    def test_everything_else_is_text(self):
        for text in (
            "invented text",
            "",
            PHOTO + " invented",
            PHOTO.removesuffix("."),
            "사진 장을 보냈습니다.",
            "사진 여러장을 보냈습니다.",
            PHOTOS + " invented",
            "invented " + VIDEO,
            "invented phrase of a kind that the table lacks",
        ):
            with self.subTest(text=text):
                self.assertEqual(kind(text), Kind.TEXT.value)


class Truncated(unittest.TestCase):
    def test_text_as_long_as_the_cut_is_truncated(self):
        self.assertFalse(truncated("가" * 499))
        self.assertTrue(truncated("가" * 500))
        self.assertTrue(truncated("가" * 501))

    def test_length_counts_utf16_units(self):
        self.assertFalse(truncated("\N{GRINNING FACE}" * 249))
        self.assertTrue(truncated("\N{GRINNING FACE}" * 250))

    def test_mixed_text_at_the_utf16_cut(self):
        for units, expected in ((499, False), (500, True), (501, True)):
            with self.subTest(units=units):
                text = "가" * (units - 2) + "\N{GRINNING FACE}"
                self.assertEqual(truncated(text), expected)

    def test_short_text_and_a_fixed_phrase_are_whole(self):
        for text in ("invented text", "", PHOTO, EMOTICON, PHOTOS, VIDEO):
            with self.subTest(text=text):
                self.assertFalse(truncated(text))


class Wiring(unittest.TestCase):
    def test_cli_keeps_its_name_its_state_directory_and_its_adapter(self):
        root = parser(KAKAOTALK)
        client = "first=sha256:" + "0" * 64
        args = root.parse_args(["serve", "--listen", "127.0.0.1:1", "--client", client])
        self.assertEqual(root.prog, "puppetroid-kakaotalk")
        self.assertEqual(args.state_dir, Path("/var/lib/puppetroid-kakaotalk"))
        self.assertEqual(args.adapter, "kakaotalk")

    def test_another_account_is_named_after_the_app(self):
        (finding,) = Status(Down(0)).findings(True, KAKAOTALK.title)
        self.assertIn("another KakaoTalk account", finding["detail"])

    def test_app_names_the_kind_and_marks_a_cut_text(self):
        self.assertEqual(KAKAOTALK.kind(PHOTO), Kind.PHOTO.value)
        self.assertTrue(KAKAOTALK.truncated("가" * 500))
        self.assertFalse(KAKAOTALK.truncated("invented text"))

    def test_app_takes_no_files_until_the_host_says_how_a_sent_one_shows(self):
        self.assertNotIsInstance(KAKAOTALK, FileAdapter)
        err = io.StringIO()
        serve = ["serve", "--listen", "127.0.0.1:1", "--sent-file-shown", "{}"]
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
            main(serve)
        self.assertIn("names no field", err.getvalue())

    def test_app_never_takes_a_program(self):
        for name in ("a.exe", "a.apk", "A.EXE", "invented.pdf.apk"):
            with self.subTest(name=name):
                self.assertTrue(refuses(name))
        for name in ("a.png", "a.pdf", "apk", "a.apk.zip"):
            with self.subTest(name=name):
                self.assertFalse(refuses(name))


if __name__ == "__main__":
    unittest.main()
