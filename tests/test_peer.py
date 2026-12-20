import unittest

from puppetroid.config import Adapter, ConfigError, parse_config
from puppetroid.model import Desired
from puppetroid.peer import AdapterUser, Cli, Peers, resolve

OWN = 990
UIDS = {
    "root": 0,
    "puppetroid": OWN,
    "messenger": 2001,
    "sms": 2002,
    "bot": 2001,
    "alice": 3001,
    "bob": 3002,
}


def adapters(**users: str) -> dict[str, Adapter]:
    return {name: Adapter("phone", user, Desired()) for name, user in users.items()}


class Resolve(unittest.TestCase):
    def test_each_adapter_is_known_by_the_uid_of_its_user(self):
        peers = resolve(adapters(a="messenger", b="sms"), OWN, UIDS.__getitem__)
        self.assertEqual(peers, Peers(OWN, {2001: "a", 2002: "b"}))

    def test_a_user_that_the_host_does_not_have_is_a_config_error(self):
        with self.assertRaises(ConfigError) as refused:
            resolve(adapters(a="ghost"), OWN, UIDS.__getitem__)
        self.assertIn("adapters.a.user", str(refused.exception))
        self.assertIn("'ghost'", str(refused.exception))

    def test_root_and_the_owner_are_no_adapter(self):
        for user in ("root", "puppetroid"):
            with self.subTest(user=user), self.assertRaises(ConfigError):
                resolve(adapters(a=user), OWN, UIDS.__getitem__)

    def test_two_adapters_do_not_share_a_uid(self):
        with self.assertRaises(ConfigError):
            resolve(adapters(a="messenger", b="bot"), OWN, UIDS.__getitem__)


class Operators(unittest.TestCase):
    def test_each_operator_is_known_by_the_uid_of_their_user(self):
        peers = resolve(
            adapters(a="messenger"), OWN, UIDS.__getitem__, ["alice", "bob"]
        )
        self.assertEqual(peers, Peers(OWN, {2001: "a"}, frozenset({3001, 3002})))

    def test_an_operator_that_the_host_does_not_have_is_a_config_error(self):
        with self.assertRaises(ConfigError) as refused:
            resolve({}, OWN, UIDS.__getitem__, ["ghost"])
        self.assertIn("operators", str(refused.exception))
        self.assertIn("'ghost'", str(refused.exception))

    def test_the_user_of_an_adapter_is_no_operator(self):
        with self.assertRaises(ConfigError) as refused:
            resolve(adapters(a="messenger"), OWN, UIDS.__getitem__, ["messenger"])
        self.assertIn("adapter 'a'", str(refused.exception))

    def test_the_config_names_the_operators(self):
        config = parse_config({"version": 1, "operators": ["alice", "bob"]})
        self.assertEqual(config.operators, ("alice", "bob"))
        self.assertEqual(parse_config({"version": 1}).operators, ())

    def test_operators_are_a_list_of_user_names(self):
        for value in ("alice", [3001], [""], {"alice": True}):
            with self.subTest(value=value), self.assertRaises(ConfigError):
                parse_config({"version": 1, "operators": value})


class Identify(unittest.TestCase):
    def setUp(self):
        self.peers = Peers(OWN, {2001: "a", 2002: "b"}, frozenset({3001}))

    def test_root_and_the_owner_are_the_cli(self):
        self.assertEqual(self.peers.identify(0), Cli(0))
        self.assertEqual(self.peers.identify(OWN), Cli(OWN))

    def test_the_user_of_an_adapter_is_that_adapter(self):
        self.assertEqual(self.peers.identify(2001), AdapterUser("a"))
        self.assertEqual(self.peers.identify(2002), AdapterUser("b"))

    def test_an_operator_is_the_cli(self):
        self.assertEqual(self.peers.identify(3001), Cli(3001))

    def test_anyone_else_is_nobody(self):
        self.assertIsNone(self.peers.identify(2003))


if __name__ == "__main__":
    unittest.main()
