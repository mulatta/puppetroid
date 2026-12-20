import contextlib
import logging
import os
import socket
import tempfile
import threading
import unittest

from puppetroid.adapter.stderr import Stderr


def sockets():
    reading, writing = socket.socketpair()
    return reading.detach(), writing.detach()


class Case(unittest.TestCase):
    def stream(self, opened=sockets):
        reading, writing = opened()
        self.writers = []

        def close():
            os.close(reading)
            for writer in self.writers:
                writer.join(5)
            os.close(writing)

        self.addCleanup(close)
        os.set_blocking(reading, False)
        return reading, Stderr(writing)

    def finishes(self, work):
        writer = threading.Thread(target=work, daemon=True)
        self.writers.append(writer)
        writer.start()
        writer.join(10)
        self.assertFalse(writer.is_alive())

    def read(self, reading):
        data = b""
        with contextlib.suppress(BlockingIOError):
            while chunk := os.read(reading, 1 << 20):
                data += chunk
        return data.decode()


class Lines(Case):
    def test_each_message_reaches_the_reader_as_one_line(self):
        reading, stderr = self.stream()
        stderr.write("first\n")
        stderr.write("no text: \udcff\n")
        self.assertEqual(self.read(reading), "first\nno text: \\udcff\n")

    def test_a_file_keeps_every_line(self):
        with tempfile.TemporaryFile() as file:
            stderr = Stderr(file.fileno())
            stderr.write("first\n")
            stderr.write("second\n")
            file.seek(0)
            self.assertEqual(file.read(), b"first\nsecond\n")


class Logged(Case):
    def logger(self, stderr):
        handler = logging.StreamHandler(stderr)
        handler.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
        logger = logging.getLogger("invented")
        logger.addHandler(handler)
        self.addCleanup(logger.removeHandler, handler)
        return logger

    def test_a_record_is_one_formatted_line(self):
        reading, stderr = self.stream()
        self.logger(stderr).warning("lost %s", "the owner")
        self.assertEqual(self.read(reading), "WARNING: lost the owner\n")


if __name__ == "__main__":
    unittest.main()
