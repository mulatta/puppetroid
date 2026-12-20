import contextlib
import logging
import os
import socket
import sys
import tempfile
import threading
import unittest

from puppetroid.adapter.stderr import Stderr

LINES = 2000
DROPPED = "{} log line(s) were dropped, since stderr had no room for them\n"
LINUX = unittest.skipUnless(
    sys.platform == "linux",
    "a line waits for its reader where the system has no RWF_NOWAIT",
)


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

    @LINUX
    def test_a_reader_that_reads_nothing_does_not_stop_the_writer(self):
        reading, stderr = self.stream()

        def write():
            for number in range(LINES):
                stderr.write(f"line {number}\n")

        self.finishes(write)
        kept = self.read(reading)
        lines = kept.count("\n")
        self.assertEqual(kept, "".join(f"line {n}\n" for n in range(lines)))
        self.assertLess(lines, LINES)
        stderr.write("after\n")
        stderr.write("later\n")
        self.assertEqual(
            self.read(reading), DROPPED.format(LINES - lines) + "after\nlater\n"
        )

    @LINUX
    def test_a_line_written_in_part_is_finished_before_the_next(self):
        reading, stderr = self.stream(os.pipe)
        long = "x" * 100000 + "\n"

        def write():
            stderr.write(long)
            stderr.write("no room\n")

        self.finishes(write)
        part = self.read(reading)
        self.assertLess(len(part), len(long))
        stderr.write("next\n")
        self.assertEqual(part + self.read(reading), long + DROPPED.format(1) + "next\n")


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

    @LINUX
    def test_a_reader_that_reads_nothing_does_not_stop_the_logger(self):
        reading, stderr = self.stream()
        logger = self.logger(stderr)

        def write():
            for number in range(LINES):
                logger.warning("line %d", number)

        self.finishes(write)
        lines = self.read(reading).count("\n")
        self.assertLess(lines, LINES)
        logger.warning("after")
        self.assertEqual(
            self.read(reading), DROPPED.format(LINES - lines) + "WARNING: after\n"
        )


if __name__ == "__main__":
    unittest.main()
