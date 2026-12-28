import unittest

from puppetroid_voice.aside import aside
from puppetroid_voice.trace import Point, Stage, Trace


class Stages(unittest.TestCase):
    def setUp(self) -> None:
        self._told: list[dict[Stage, float]] = []
        self.trace = Trace(self._told.append)

    @property
    def told(self) -> list[dict[Stage, float]]:
        self.assertTrue(aside.settle(5))
        return self._told

    def notes(self, *points: tuple[Point, int] | tuple[Point, int, str]) -> None:
        for point, ms, *text in points:
            self.trace.note(point, ms * 1_000_000, *text)

    def test_an_answer_is_told_by_stage_when_its_first_sound_has_left(self):
        self.notes(
            (Point.FINAL, 100),
            (Point.ASKED, 101),
            (Point.THOUGHT, 351, "Glad"),
            (Point.THOUGHT, 411, "ly. "),
            (Point.THOUGHT, 412, "For"),
            (Point.TOLD, 413, "Gladly."),
            (Point.READ, 523),
            (Point.SPOKE, 524),
        )
        self.assertEqual(self.told, [])
        self.notes((Point.LEFT, 540), (Point.LEFT, 580))
        self.assertEqual(
            self.told,
            [
                {
                    Stage.DECIDE: 1,
                    Stage.THINK: 250,
                    Stage.MORE: 60,
                    Stage.GATHER: 2,
                    Stage.READ: 110,
                    Stage.SPEAK: 1,
                    Stage.LEAVE: 16,
                }
            ],
        )

    def test_the_text_and_sound_after_the_first_change_nothing(self):
        self.notes(
            (Point.FINAL, 0),
            (Point.ASKED, 1),
            (Point.THOUGHT, 2, "Yes. "),
            (Point.TOLD, 3, "Yes."),
            (Point.THOUGHT, 4, "No."),
            (Point.TOLD, 5, "No."),
            (Point.READ, 6),
            (Point.SPOKE, 7),
            (Point.READ, 8),
            (Point.SPOKE, 9),
            (Point.LEFT, 10),
        )
        (stages,) = self.told
        self.assertEqual([stages[stage] for stage in Stage], [1, 1, 0, 1, 3, 1, 3])

    def test_the_spaces_that_an_agent_sends_are_no_part_of_a_sentence(self):
        self.notes(
            (Point.FINAL, 0),
            (Point.ASKED, 1),
            (Point.THOUGHT, 2, "\n\n\n\n\nHi"),
            (Point.THOUGHT, 9, " you."),
            (Point.TOLD, 10, "Hi you."),
            (Point.LEFT, 11),
        )
        (stages,) = self.told
        self.assertEqual((stages[Stage.MORE], stages[Stage.GATHER]), (7, 1))

    def test_the_last_final_text_before_the_question_begins_the_answer(self):
        self.notes(
            (Point.FINAL, 0),
            (Point.ASKED, 5),
            (Point.THOUGHT, 6, "Yes."),
            (Point.FINAL, 100),
            (Point.ASKED, 102),
            (Point.SPOKE, 103),
            (Point.LEFT, 104),
        )
        self.assertEqual(self.told, [{Stage.DECIDE: 2, Stage.LEAVE: 1}])

    def test_a_sentence_that_nobody_asked_for_has_no_stages_before_it(self):
        self.notes(
            (Point.TOLD, 3, "Hello."),
            (Point.READ, 4),
            (Point.SPOKE, 5),
            (Point.LEFT, 12),
        )
        self.assertEqual(self.told, [{Stage.READ: 1, Stage.SPEAK: 1, Stage.LEAVE: 7}])


if __name__ == "__main__":
    unittest.main()
