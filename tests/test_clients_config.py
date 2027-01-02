import hashlib
import unittest
from typing import Any

from puppetroid.adapter.access import Apps, Client, Power, Whole
from puppetroid.config import Config, ConfigError, parse_config, parse_rights

SHOP = "com.example.shop"
MAP = "com.example.map"


def hashed(token: str) -> str:
    return "sha256:" + hashlib.sha256(token.encode()).hexdigest()


def config(**clients: dict[str, Any]) -> dict[str, Any]:
    return {
        "version": 1,
        "devices": {"phone": {}, "tablet": {}},
        "gateway": "gateway",
        "clients": {
            name: {"tokenHash": hashed(name), "device": "phone", "apps": []} | client
            for name, client in clients.items()
        },
    }


def parse(**clients: dict[str, Any]) -> Config:
    return parse_config(config(**clients))


class Clients(unittest.TestCase):
    def test_reads_what_each_client_may_do(self):
        alice = {
            "apps": "all",
            "capture": "all",
            **{power.value: True for power in Power},
        }
        agent = {"device": "tablet", "apps": [SHOP, MAP], "capture": [MAP]}
        parsed = parse(
            alice=alice,
            agent=agent | {"readOnly": True},
            shopper={"apps": [SHOP], "capture": "all"},
            auditor={"audit": True, "capture": "all"},
        )
        self.assertEqual(
            parsed.clients,
            {
                "alice": Client(
                    "alice", "phone", Whole("all"), False, frozenset(Power)
                ),
                "agent": Client(
                    "agent",
                    "tablet",
                    Apps(frozenset({SHOP, MAP}), frozenset({MAP})),
                    True,
                ),
                "shopper": Client(
                    "shopper", "phone", Apps(frozenset({SHOP}), frozenset({SHOP}))
                ),
                "auditor": Client("auditor", "phone", powers=frozenset({Power.AUDIT})),
            },
        )
        self.assertEqual(parsed.tokens["agent"], hashlib.sha256(b"agent").digest())
        self.assertEqual(parsed.gateway, "gateway")

    def test_a_config_without_clients_has_none(self):
        bare = parse_config({"version": 1})
        self.assertEqual((bare.clients, bare.tokens, bare.gateway), ({}, {}, None))

    def test_refuses_a_client_that_it_cannot_hold_to_its_rights(self):
        unset = config(agent={})
        del unset["clients"]["agent"]["apps"]
        for where, given in {
            "clients.agent.apps": unset,
            "clients.Agent": config(Agent={}),
            "clients.agent.device": config(agent={"device": "laptop"}),
            "clients.agent.tokenHash": config(agent={"tokenHash": "sha256:12"}),
            "clients.agent.capture": config(agent={"apps": [SHOP], "capture": [MAP]}),
            "clients.agent.shell": config(agent={"shell": "yes"}),
            "clients.agent": config(agent={"handoff": True}),
            "clients.other.tokenHash": config(
                agent={}, other={"tokenHash": hashed("agent")}
            ),
        }.items():
            with self.subTest(where=where), self.assertRaises(ConfigError) as refused:
                parse_config(given)
            self.assertIn(f"{where}:", str(refused.exception))

    def test_the_rights_of_a_config_hold_its_clients(self):
        parsed = parse_rights(config(agent={"apps": [SHOP]}))
        self.assertEqual(list(parsed.clients), ["agent"])


if __name__ == "__main__":
    unittest.main()
