import hashlib
import tempfile
import unittest
from pathlib import Path

from puppetroid.adapter.chat.files import Files, picture_type

JPEG = b"\xff\xd8\xff\xe0 invented picture"
ONE, TWO = "a" * 64, "b" * 64


class Types(unittest.TestCase):
    def test_picture_is_known_by_its_first_bytes(self):
        for data, mime in (
            (JPEG, "image/jpeg"),
            (b"\x89PNG\r\n\x1a\n invented", "image/png"),
            (b"GIF87a invented", "image/gif"),
            (b"GIF89a invented", "image/gif"),
            (b"RIFF\x10\x00\x00\x00WEBPVP8 invented", "image/webp"),
        ):
            self.assertEqual(picture_type(data), mime)

    def test_other_bytes_are_no_picture(self):
        for data in (
            b"",
            b"\xff\xd8",
            b"invented text",
            b"RIFF\x10\x00\x00\x00WAVEfmt ",
            b"\x00\x00\x00\x18ftypmp42",
        ):
            self.assertIsNone(picture_type(data))


class Kept(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory())) / "f"
        self.files = Files(self.directory)

    def names(self):
        return sorted(path.name for path in self.directory.iterdir())

    def read(self, sha256):
        with self.files.open(sha256) as file:
            return file.read()

    def test_written_file_is_read_back_under_its_hash(self):
        self.files.write(ONE, (JPEG,))
        self.assertEqual(self.read(ONE), JPEG)
        self.assertEqual(self.names(), [ONE])

    def test_file_written_again_is_the_same_one(self):
        self.files.write(ONE, (JPEG,))
        self.files.write(ONE, (JPEG,))
        self.assertEqual((self.names(), self.read(ONE)), ([ONE], JPEG))

    def test_file_is_written_in_pieces_and_tells_its_hash(self):
        told = self.files.write(ONE, iter((JPEG[:5], JPEG[5:])))
        self.assertEqual(told, hashlib.sha256(JPEG).hexdigest())
        self.assertEqual(self.read(ONE), JPEG)

    def test_file_whose_pieces_break_off_leaves_nothing(self):
        def pieces():
            yield JPEG
            self.assertEqual(self.names(), [f"{ONE}.partial"])
            raise ConnectionResetError

        with self.assertRaises(ConnectionResetError):
            self.files.write(ONE, pieces())
        self.assertEqual(self.names(), [])

    def test_file_that_was_never_written_is_not_found(self):
        with self.assertRaises(FileNotFoundError):
            self.files.open(ONE)

    def test_removed_file_is_gone_and_removing_it_again_is_no_error(self):
        self.files.write(ONE, (JPEG,))
        self.files.write(TWO, (JPEG,))
        self.files.remove([ONE])
        self.files.remove([ONE])
        self.assertEqual(self.names(), [TWO])

    def test_only_the_named_files_stay(self):
        self.files.write(ONE, (JPEG,))
        self.files.write(TWO, (JPEG,))
        (self.directory / f"{ONE}.partial").write_bytes(JPEG[:5])
        self.files.keep_only({TWO})
        self.assertEqual(self.names(), [TWO])
        self.files.keep_only(set())
        self.assertEqual(self.names(), [])

    def test_directory_that_does_not_exist_holds_nothing_to_remove(self):
        self.files.keep_only(set())
        self.files.remove([ONE])
        self.assertFalse(self.directory.exists())


if __name__ == "__main__":
    unittest.main()
