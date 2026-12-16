import unittest

from fakephone import FakePhone

from puppetroid.model import Desired, Finding, Reason
from puppetroid.owner import LIMIT, Reverts
from puppetroid.reconcile import Outcome, reconcile_run

K = "settings.global.k"


def outcome(differed: set[str], fixed: set[str]) -> Outcome:
    return Outcome([], frozenset(differed), frozenset(fixed))


class ReconcileRun(unittest.TestCase):
    def setUp(self):
        self.desired = Desired(settings={("global", "k"): "1"})

    def test_a_fixed_item_differed_and_is_fixed(self):
        phone = FakePhone(settings={"global": {"k": "0"}})
        self.assertEqual(reconcile_run(phone, self.desired), outcome({K}, {K}))

    def test_an_item_that_stays_wrong_is_not_fixed(self):
        phone = FakePhone(settings={"global": {"k": "0"}}, stuck={"k"})
        result = reconcile_run(phone, self.desired)
        self.assertEqual((result.differed, result.fixed), ({K}, frozenset()))

    def test_a_held_item_is_reported_and_not_written(self):
        phone = FakePhone(settings={"global": {"k": "0"}})
        result = reconcile_run(phone, self.desired, hold=frozenset({K}))
        self.assertEqual(phone.writes, [])
        self.assertEqual(result.findings, [Finding(K, Reason.REVERTED, "0", "1")])
        self.assertEqual((result.differed, result.fixed), ({K}, frozenset()))

    def test_a_panel_that_was_set_differed_and_is_fixed(self):
        phone = FakePhone(panel="on")
        self.assertEqual(
            reconcile_run(phone, Desired(panel="off")), outcome({"panel"}, {"panel"})
        )

    def test_a_panel_set_next_to_a_setting_is_fixed_with_it(self):
        phone = FakePhone(settings={"global": {"k": "0"}}, panel="on")
        desired = Desired(settings=self.desired.settings, panel="off")
        self.assertEqual(
            reconcile_run(phone, desired), outcome({K, "panel"}, {K, "panel"})
        )

    def test_a_panel_that_stays_on_is_not_fixed(self):
        phone = FakePhone(panel="on", stuck={"panel"})
        result = reconcile_run(phone, Desired(panel="off"))
        self.assertEqual((result.differed, result.fixed), ({"panel"}, frozenset()))

    def test_a_held_panel_is_reported_and_not_written(self):
        phone = FakePhone(settings={"global": {"k": "0"}}, panel="on")
        result = reconcile_run(
            phone,
            Desired(settings=self.desired.settings, panel="off"),
            hold=frozenset({"panel"}),
        )
        self.assertEqual([w[0] for w in phone.writes], ["settings"])
        self.assertEqual(
            result.findings, [Finding("panel", Reason.REVERTED, "on", "off")]
        )
        self.assertEqual((result.differed, result.fixed), ({K, "panel"}, {K}))


class Counting(unittest.TestCase):
    def test_an_item_fixed_and_found_wrong_again_counts_up_to_held(self):
        reverts = Reverts()
        reverts.update(outcome({K}, {K}))
        self.assertEqual(reverts.counts, {})
        for count in range(1, LIMIT + 1):
            self.assertEqual(reverts.held(), frozenset())
            reverts.update(outcome({K}, {K}))
            self.assertEqual(reverts.counts, {K: count})
        self.assertEqual(reverts.held(), {K})

    def test_an_item_that_holds_resets(self):
        reverts = Reverts()
        reverts.update(outcome({K}, {K}))
        reverts.update(outcome({K}, {K}))
        reverts.update(outcome(set(), set()))
        self.assertEqual(reverts.counts, {})

    def test_a_held_item_keeps_its_count_while_it_is_not_applied(self):
        reverts = Reverts(counts={K: LIMIT})
        reverts.update(outcome({K}, set()))
        self.assertEqual(reverts.counts, {K: LIMIT})

    def test_the_panel_is_never_counted(self):
        reverts = Reverts()
        for _ in range(LIMIT + 2):
            reverts.update(outcome({"panel"}, {"panel"}))
        self.assertEqual(reverts.counts, {})

    def test_a_run_that_saw_nothing_changes_nothing(self):
        reverts = Reverts()
        reverts.update(outcome({K}, {K}))
        reverts.update(Outcome([Finding("", Reason.DEVICE_GONE)], observed=False))
        reverts.update(outcome({K}, {K}))
        self.assertEqual(reverts.counts, {K: 1})


if __name__ == "__main__":
    unittest.main()
