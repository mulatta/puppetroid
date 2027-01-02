import unittest

from puppetroid.config import Adapter, ConfigError
from puppetroid.model import Desired
from puppetroid.peer import AdapterUser, Peers, resolve

OWN = 990
UIDS = {
    "root": 0,
    "puppetroid": OWN,
    "messenger": 2001,
    "sms": 2002,
    "bot": 2001,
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


class Identify(unittest.TestCase):
    def setUp(self):
        self.peers = Peers(OWN, {2001: "a", 2002: "b"})

    def test_root_and_the_owner_are_nobody(self):
        self.assertIsNone(self.peers.identify(0))
        self.assertIsNone(self.peers.identify(OWN))

    def test_the_user_of_an_adapter_is_that_adapter(self):
        self.assertEqual(self.peers.identify(2001), AdapterUser("a"))
        self.assertEqual(self.peers.identify(2002), AdapterUser("b"))

    def test_anyone_else_is_nobody(self):
        self.assertIsNone(self.peers.identify(2003))


if __name__ == "__main__":
    unittest.main()
