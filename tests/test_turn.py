import unittest

from puppetroid.turn import RECONCILE, DeviceTurn, Lease, LeaseError, State


def lease() -> Lease:
    return Lease("phone", "test", 60)


class Order(unittest.TestCase):
    def test_requests_during_a_run_coalesce_into_one_more_run(self):
        turn = DeviceTurn()
        turn.ask(RECONCILE)
        self.assertEqual(turn.grant(), RECONCILE)
        turn.ask(RECONCILE)
        turn.ask(RECONCILE)
        self.assertIsNone(turn.grant())
        turn.finish()
        self.assertEqual(turn.grant(), RECONCILE)
        turn.finish()
        self.assertIsNone(turn.grant())

    def test_requests_during_a_lease_coalesce_into_one_run(self):
        turn = DeviceTurn()
        first = lease()
        turn.ask(first)
        turn.grant()
        turn.ask(RECONCILE)
        turn.ask(RECONCILE)
        self.assertIsNone(turn.grant())
        turn.end(first, "closed", restore=False)
        self.assertIsNone(turn.grant())
        turn.finish()
        self.assertEqual(turn.grant(), RECONCILE)
        turn.finish()
        self.assertIsNone(turn.grant())

    def test_an_adapter_that_leases_again_at_once_waits_behind_reconcile(self):
        turn = DeviceTurn()
        first, second = lease(), lease()
        turn.ask(first)
        turn.grant()
        turn.ask(RECONCILE)
        turn.ask(second)
        turn.end(first, "closed", restore=False)
        turn.finish()
        self.assertEqual(turn.grant(), RECONCILE)
        turn.finish()
        self.assertIs(turn.grant(), second)

    def test_a_lease_that_waits_goes_before_the_run_asked_for_after_it(self):
        turn = DeviceTurn()
        waiting = lease()
        turn.ask(RECONCILE)
        turn.grant()
        turn.ask(waiting)
        turn.ask(RECONCILE)
        turn.finish()
        self.assertIs(turn.grant(), waiting)

    def test_a_lease_that_ends_while_it_waits_never_gets_the_turn(self):
        turn = DeviceTurn()
        gone = lease()
        turn.ask(RECONCILE)
        turn.grant()
        turn.ask(gone)
        self.assertFalse(turn.end(gone, "the connection closed", restore=True))
        turn.finish()
        self.assertIsNone(turn.grant())
        self.assertEqual(turn.state, State.IDLE)
        self.assertFalse(turn.owes_restore)


class Leases(unittest.TestCase):
    def test_only_the_lease_that_holds_the_turn_may_run_an_op(self):
        turn = DeviceTurn()
        first, second = lease(), lease()
        turn.ask(first)
        with self.assertRaises(LeaseError):
            turn.require(first)
        turn.grant()
        turn.require(first)
        turn.ask(second)
        with self.assertRaises(LeaseError):
            turn.require(second)
        turn.end(first, "the lease timed out", restore=False)
        with self.assertRaisesRegex(LeaseError, "timed out"):
            turn.require(first)

    def test_a_lease_ends_once_and_drains_until_the_turn_is_finished(self):
        turn = DeviceTurn()
        first = lease()
        turn.ask(first)
        turn.grant()
        self.assertTrue(turn.end(first, "the lease timed out", restore=True))
        self.assertEqual(turn.state, State.DRAINING)
        self.assertTrue(turn.owes_restore)
        self.assertFalse(turn.end(first, "the connection closed", restore=True))
        self.assertEqual(first.ended, "the lease timed out")
        turn.finish()
        self.assertEqual(turn.state, State.IDLE)
        self.assertFalse(turn.owes_restore)


class Server(unittest.TestCase):
    def test_a_device_is_unconfirmed_until_its_server_is_known_to_be_gone(self):
        turn = DeviceTurn()
        self.assertTrue(turn.unconfirmed)
        turn.server_stopped()
        self.assertFalse(turn.unconfirmed)
        turn.server_may_run()
        self.assertTrue(turn.unconfirmed)
        turn.server_started()
        self.assertTrue(turn.unconfirmed)
        turn.server_stopped()
        self.assertFalse(turn.unconfirmed)

    def test_only_a_started_server_takes_ops(self):
        turn = DeviceTurn()
        self.assertFalse(turn.serving)
        turn.server_stopped()
        turn.server_may_run()
        self.assertFalse(turn.serving)
        turn.server_started()
        self.assertTrue(turn.serving)
        turn.server_may_run()
        self.assertFalse(turn.serving)


if __name__ == "__main__":
    unittest.main()
