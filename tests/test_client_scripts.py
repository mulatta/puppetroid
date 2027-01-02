import json
import unittest
from typing import Any

from fakescreen import DUMP, NOTES, PACKAGE
from test_client_screens import Named
from test_clients import BACK, CONFIG
from test_popups import NOTICE, RULE

from puppetroid.audit import Held

NAMED = {"then": "name"}
SCRIPT = 'd(text="New").click()  # a password'


class Chain(Named):
    async def press(self, screen: str, **args: Any) -> dict[str, Any]:
        given = BACK | {"screen": screen} | args
        return await self.get("alice", "input.key", **given)

    async def test_a_write_answers_the_name_of_the_state_after_it(self):
        read = await self.read()
        first = await self.press(read["name"], **NAMED)
        self.assertEqual(set(first), {"outcome", "name"})
        second = await self.press(first["name"], **NAMED)
        self.assertNotEqual(first["name"], second["name"])
        self.assertEqual(self.touched().count("pressKeyCode"), 2)

    async def test_a_failed_write_answers_one_too(self):
        read = await self.read()
        missing = {"selector": {"text": "nowhere"}, "screen": read["name"]}
        failed = await self.get("alice", "input.tap", **missing, **NAMED)
        self.assertEqual(failed["reason"], "no_match")
        self.assertEqual((await self.press(failed["name"]))["outcome"], "done")

    async def test_the_chain_breaks_when_anybody_else_writes(self):
        first = await self.press((await self.read())["name"], **NAMED)
        await self.press((await self.read())["name"])
        late = await self.press(first["name"], **NAMED)
        self.assertEqual(late, {"outcome": "failed", "reason": "stale"})
        self.assertEqual(self.touched().count("pressKeyCode"), 2)

    async def test_it_shows_nothing_of_the_screen(self):
        first = await self.press((await self.read())["name"], **NAMED)
        after = await self.press(first["name"], then="read", rest=0)
        self.assertNotIn("before", after["screen"])

    async def test_rest_goes_with_a_read_alone(self):
        name = (await self.read())["name"]
        given = BACK | NAMED | {"rest": 0, "screen": name}
        self.assertEqual(
            await self.refused("alice", "input.key", **given), "rest goes with then"
        )

    async def test_a_popup_that_the_owner_closed_leaves_a_name_to_go_on_from(self):
        devices = {
            "phone": {"popups": {PACKAGE: {"notice": RULE}}, "holdIdle": 30},
            "tablet": {},
        }
        self.config.write_text(json.dumps(CONFIG | {"devices": devices}))
        self.assertTrue(self.owner.load(), self.owner.config_error)
        name = (await self.read())["name"]
        self.phone.answers[DUMP] = NOTICE
        call = self.phone.call

        def closing(method: str, params: list[Any], timeout: float) -> Any:
            if method == "click":
                self.phone.answers[DUMP] = NOTES
            return call(method, params, timeout)

        self.phone.call = closing
        closed = await self.press(name, **NAMED)
        self.assertEqual((closed["reason"], closed["popup"]), ("stale", "notice"))
        again = await self.press(closed["name"])
        self.assertEqual(again, {"outcome": "done"})

    async def test_an_adapter_gets_no_name(self):
        connection = await self.adapter()
        seen = (await connection.call("screen.read"))["version"]
        response = await connection.request("input.key", **BACK, **NAMED, seen=seen)
        self.assertEqual(response["error"], "then is not one of read")


class Script(Named):
    async def opened(self, name: str = "alice") -> dict[str, Any]:
        return await self.ask(name, "script.open", script=SCRIPT)

    async def test_the_owner_keeps_the_text_and_gives_its_id(self):
        response = await self.opened()
        self.assertEqual(response["ok"], True, response)
        record = response["result"]["record"]
        self.assertEqual(response["result"], {"record": record})
        [kept] = self.ops("script.open")
        self.assertEqual((kept["id"], kept["kind"]), (record, "maintenance"))
        self.assertEqual(kept["device"], "phone")
        self.assertEqual(kept["args"]["script"], self.recorded.audit.hash(SCRIPT))
        self.assertNotIn("password", json.dumps(kept))
        held = self.recorded.audit.content(record)
        assert isinstance(held, Held)
        self.assertEqual(held.content["args"]["script"], SCRIPT)

    async def test_it_takes_no_turn_and_touches_no_phone(self):
        await self.busy()
        self.assertTrue((await self.opened())["ok"])
        await self.free()
        self.assertEqual(self.touched(), [])

    async def test_a_text_that_cannot_be_kept_gives_no_id(self):
        await self.opened()
        ledger = self.recorded.audit.ledger
        assert ledger is not None
        [path] = ledger.directory.glob("content-*")
        ledger.contents.close()
        path.unlink()
        path.mkdir()
        response = await self.opened()
        self.assertFalse(response["ok"])
        self.assertIn("audit unavailable", response["error"])
        self.assertNotIn("result", response)

    async def test_a_script_is_a_text_of_a_limited_size(self):
        for given in ({}, {"script": 7}, {"script": "x" * 16385}):
            with self.subTest(given=str(given)[:20]):
                response = await self.ask("alice", "script.open", **given)
                self.assertIn("script is not", response["error"])

    async def test_a_client_without_a_screen_opens_none(self):
        response = await self.opened("idler")
        self.assertIn("has no right to script.open", response["error"])


if __name__ == "__main__":
    unittest.main()
