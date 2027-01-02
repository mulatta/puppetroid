import json
import resource
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from voice_scene import BRIEF, VoiceScene

from puppetroid_voice import desk
from puppetroid_voice.note import NAME, Note, Noted

GREETS = BRIEF | {"first": "Good evening.", "goodbye": "Goodbye."}
CALLER = "+821000000001"
RANG_AT = 1700000000


def ring(id: str) -> Noted:
    return Noted(id=id, number=CALLER, time=RANG_AT)


class Notes(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_rings_that_could_not_be_noted_are_noted_at_the_next_try(self):
        folder = self.folder / "later"
        note = Note(folder)
        with self.assertLogs("puppetroid_voice.note", "ERROR"):
            note.write([ring("c7")])
        folder.mkdir()
        note.write([ring("c7")])
        self.assertEqual(Note(folder).read(), [ring("c7")])

    def test_a_longer_note_that_was_left_half_written_does_not_spoil_the_next(self):
        (self.folder / NAME).with_suffix(".new").write_text("[" + "0, " * 200)
        Note(self.folder).write([ring("c7")])
        with self.assertNoLogs("puppetroid_voice.note", "ERROR"):
            self.assertEqual(Note(self.folder).read(), [ring("c7")])

    def test_a_note_that_fails_half_way_leaves_the_one_before(self):
        note = Note(self.folder)
        note.write([ring("c7")])
        soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
        self.addCleanup(resource.setrlimit, resource.RLIMIT_FSIZE, (soft, hard))
        with self.assertLogs("puppetroid_voice.note", "ERROR"):
            resource.setrlimit(resource.RLIMIT_FSIZE, (80, hard))
            note.write([ring(f"c{number}") for number in range(40)])
            resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))
        self.assertEqual(Note(self.folder).read(), [ring("c7")])


class Missed(VoiceScene):
    def were_noted(self, *ids: str) -> None:
        rings = [{"id": id, "number": CALLER, "time": RANG_AT} for id in ids]
        (self.socket_path.parent / NAME).write_text(json.dumps(rings))

    async def missed(self, count: int) -> list[dict[str, Any]]:
        await self.connected(GREETS)
        await self.until(lambda: len(self.small.told("call")) == count)
        told = self.small.told("call")
        self.assertEqual([one["why"] for one in told], ["missed"] * count)
        return told

    async def test_a_missed_ring_is_a_call_that_the_agent_can_ask_about(self):
        self.were_noted("c5")
        [told] = await self.missed(1)
        self.assertEqual(await self.small.ends(told["id"]), (200, told))

    async def test_the_oldest_call_is_forgotten_once_more_are_kept_than_may_be(self):
        self.were_noted("c5", "c6")
        with mock.patch.object(desk, "KEPT_CALLS", 1):
            first, last = await self.missed(2)
            status, no = await self.small.ends(first["id"])
            self.assertEqual((status, no["error"]), (404, "not_found"))
            self.assertEqual(await self.small.ends(last["id"]), (200, last))


if __name__ == "__main__":
    unittest.main()
