import asyncio
import json
import re
import socket
import unittest
from typing import Any
from unittest import mock

from clientline import Line
from fakescreen import DUMP, INFO
from test_client_screens import page
from test_clients import BACK, CLIENTS, client

from puppetroid.audit import Held
from puppetroid_client import http


def named(printed: str) -> str:
    found = re.match(r"Screen ([b-z]{5})\b", printed)
    assert found is not None, printed
    return found[1]


class Reading(Line):
    async def test_a_read_prints_the_name_the_app_and_a_line_for_each_node(self):
        self.phone.answers[DUMP] = page("Milk", "New")
        code, out, err = await self.line("read")
        self.assertEqual((code, err), (0, ""))
        first, *lines = out.splitlines()
        self.assertRegex(first, r"^Screen [b-z]{5}, \S+:$")
        self.assertEqual(lines, ['button "Milk" [1]', 'button "New" [2]'])

    async def test_text_of_the_phone_cannot_steer_the_terminal(self):
        self.phone.answers[DUMP] = page(f"a{chr(0x202E)}b{chr(0x7F)}")
        _, out, _ = await self.line("read")
        self.assertIn("a\\u202eb\\u007f", out)

    async def test_info_wait_and_done(self):
        self.phone.answers["deviceInfo"] = INFO
        code, out, _ = await self.line("info")
        self.assertEqual(code, 0)
        self.assertRegex(out, r"^\S+, \d+x\d+, rotation \d\n$")
        self.assertEqual(
            (await self.line("wait", "--text", "Milk", "--timeout", "0"))[:2],
            (0, "present\n"),
        )
        self.assertEqual(
            (await self.line("wait", "--text", "nowhere", "--timeout", "0"))[:2],
            (1, "absent\n"),
        )
        self.assertEqual(
            (await self.line("wait", "--text", "nowhere", "--gone", "--timeout", "0")),
            (0, "absent\n", ""),
        )
        self.assertIsNotNone(self.owner.turns["phone"].hold)
        self.assertEqual(await self.line("done"), (0, "", ""))
        self.assertIsNone(self.owner.turns["phone"].hold)


class Acting(Line):
    def taps(self) -> int:
        return self.phone.log.count("click")

    async def test_a_tap_lands_on_the_last_screen_that_this_terminal_printed(self):
        self.phone.answers[DUMP] = page("Milk", "New", "a", "b", "c", "d")
        _, read, _ = await self.line("read", at=1)
        code, out, err = await self.line("tap", "1", at=1)
        self.assertEqual((code, err), (0, ""))
        self.assertIn(f"no change since {named(read)}", out)
        self.assertEqual(self.taps(), 1)
        code, _, _ = await self.line("tap", "2", at=1)
        self.assertEqual((code, self.taps()), (0, 2))

    async def test_a_tap_shows_only_the_lines_that_changed_or_all_with_full(self):
        many = ("Milk", "New", "a", "b", "c", "d", "e", "f")
        self.phone.answers[DUMP] = page(*many)
        await self.line("read", at=1)
        call = self.phone.call

        def changing(method: str, params: list[Any], timeout: float) -> Any:
            if method == "click":
                self.phone.answers[DUMP] = page(*many[:-1], "z")
            return call(method, params, timeout)

        self.phone.call = changing
        _, out, _ = await self.line("tap", "1", at=1)
        self.assertEqual(
            [line for line in out.splitlines() if line[0] in "+-"],
            ['- button "f" [8]', '+ button "z" [9]'],
        )
        _, out, _ = await self.line("tap", "1", "--full", at=1)
        self.assertEqual(len(out.splitlines()), 1 + len(many))

    async def test_a_tap_after_somebody_else_wrote_runs_nothing(self):
        await self.line("read", at=1)
        seen = await self.get("alice", "screen.read")
        await self.get("alice", "input.key", **BACK, screen=seen["name"])
        code, out, err = await self.line("tap", "1", at=1)
        self.assertEqual((code, out, self.taps()), (1, "", 0))
        self.assertIn("nothing was done: something else wrote", err)

    async def test_what_another_terminal_read_is_not_what_this_one_saw(self):
        await self.line("read", at=1)
        seen = await self.get("alice", "screen.read")
        await self.get("alice", "input.key", **BACK, screen=seen["name"])
        await self.line("read", at=2)
        self.assertEqual((await self.line("tap", "1", at=1))[0], 1)
        self.assertEqual(self.taps(), 0)
        self.assertEqual((await self.line("tap", "1", at=2))[0], 0)

    async def test_a_read_that_the_terminal_did_not_print_is_not_kept(self):
        await self.line("read", at=1)
        seen = await self.get("alice", "screen.read")
        await self.get("alice", "input.key", **BACK, screen=seen["name"])
        _, out, _ = await self.line("read", at=1, piped=True)
        self.assertEqual((await self.line("tap", "1", at=1))[0], 1)
        self.assertEqual(self.taps(), 0)
        code, _, _ = await self.line("tap", "1", "--screen", named(out), at=1)
        self.assertEqual((code, self.taps()), (0, 1))

    async def test_without_a_terminal_each_write_names_its_screen(self):
        _, out, _ = await self.line("read")
        for argv in (
            ("tap", "1"),
            ("type", "1", "a"),
            ("press", "back"),
            ("swipe", "1", "left"),
            ("open", "org.example.notes"),
        ):
            with self.subTest(argv=argv):
                code, _, err = await self.line(*argv)
                self.assertEqual(code, 2)
                self.assertIn("--screen", err)
        self.assertEqual(self.taps(), 0)
        code, _, _ = await self.line("tap", "1", "--screen", named(out))
        self.assertEqual((code, self.taps()), (0, 1))

    async def test_a_point_is_of_the_picture_and_an_element_of_the_read(self):
        picture = self.home / "a.jpg"
        await self.line("read", at=1)
        code, out, _ = await self.line("capture", str(picture), at=1)
        self.assertEqual(code, 0, out)
        self.assertEqual(picture.read_bytes()[:2], b"\xff\xd8")
        self.assertEqual((await self.line("tap", "--at", "51,102", at=1))[0], 0)
        code, _, err = await self.line("tap", "--at", "51,102", at=1)
        self.assertEqual((code, self.taps()), (1, 1), err)
        code, _, err = await self.line("tap", "--at", "5,5", at=3)
        self.assertEqual(code, 2)
        self.assertIn("last picture", err)

    async def test_an_element_is_not_taken_from_a_picture(self):
        await self.line("read", at=1)
        seen = await self.get("alice", "screen.read")
        await self.get("alice", "input.key", **BACK, screen=seen["name"])
        await self.line("capture", str(self.home / "a.jpg"), at=1)
        self.assertEqual((await self.line("tap", "1", at=1))[0], 1)
        self.assertEqual(self.taps(), 0)

    async def test_a_selector_that_matches_twice_lists_the_nodes(self):
        self.phone.answers[DUMP] = page("Milk", "Milk")
        await self.line("read", at=1)
        code, out, err = await self.line("tap", "--text", "Milk", at=1)
        self.assertEqual(code, 1)
        self.assertIn("2 nodes match", err)
        self.assertIn('1: button "Milk"', err)
        self.assertRegex(out, "^Screen ")
        again = await self.line("tap", "--text", "Milk", "--instance", "1", at=1)
        self.assertEqual((again[0], self.taps()), (0, 1))

    async def test_one_node_is_named_in_one_way(self):
        await self.line("read", at=1)
        for argv in (
            ("tap",),
            ("tap", "1", "--text", "a"),
            ("tap", "1", "--at", "1,2"),
            ("type", "a"),
            ("wait",),
            ("wait", "--idle", "--text", "a"),
        ):
            with self.subTest(argv=argv):
                self.assertEqual((await self.line(*argv, at=1))[0], 2)
        self.assertEqual(self.touched().count("click"), 0)

    async def test_a_tap_that_may_have_happened_says_that_nobody_knows(self):
        await self.line("read", at=1)
        self.phone.fails = {"click"}
        code, out, err = await self.line("tap", "1", at=1)
        self.assertEqual((code, out), (3, ""))
        self.assertIn("nobody knows whether the phone did it", err)

    async def test_an_app_that_the_client_may_not_use_shows_nothing(self):
        self.configure("agent")
        self.phone.answers["deviceInfo"] = {"currentPackageName": "com.example.bank"}
        self.phone.answers[DUMP] = page("secret balance").replace(
            'package="', 'package="com.example.bank'
        )
        code, out, _ = await self.line("read", at=1)
        self.assertEqual(code, 1)
        self.assertNotIn("secret balance", out)
        self.assertIn("may not use", out)

    async def test_a_changed_right_makes_the_kept_name_unknown(self):
        await self.line("read", at=1)
        self.declare(**CLIENTS | {"alice": client("alice", apps="all")})
        code, _, err = await self.line("tap", "1", at=1)
        self.assertEqual((code, self.taps()), (1, 0))
        self.assertIn("read again", err)


class Upkeep(Line):
    async def test_shell_gives_the_output_and_the_status(self):
        self.assertEqual(
            await self.line("shell", "--", "ls", "--help"), (0, "said by phone\n", "")
        )
        held = self.recorded.audit.content(self.ops("device.shell")[-1]["id"])
        assert isinstance(held, Held)
        self.assertEqual(held.content["args"]["argv"], ["ls", "--help"])
        await self.line("shell", typed="id\n")
        held = self.recorded.audit.content(self.ops("device.shell")[-1]["id"])
        assert isinstance(held, Held)
        self.assertEqual(held.content["args"], {"argv": ["sh"], "stdin": "id\n"})
        self.assertEqual((await self.line("shell"))[0], 2)

    async def test_the_rights_and_the_audit_are_printed_as_on_the_host(self):
        code, out, _ = await self.line("access")
        self.assertEqual(code, 0)
        self.assertIn("client alice on phone: the whole screen\n", out)
        self.assertNotIn("tablet", out)
        code, out, _ = await self.line("audit", "verify")
        self.assertEqual(code, 0)
        self.assertRegex(out, r"^audit: ids 1 to \d+ are intact\n$")
        self.assertTrue(
            json.loads((await self.line("audit", "verify", "--json"))[1])["intact"]
        )
        await self.line("shell", "--", "id")
        id = self.ops("device.shell")[-1]["id"]
        _, out, _ = await self.line("audit", "show", str(id))
        self.assertEqual(json.loads(out)["output"]["stdout"], "said by phone\n")
        code, _, err = await self.line("audit", "find", typed="+15550100123\n")
        self.assertEqual(code, 0)
        self.assertRegex(err, r"^audit: records that name h:[0-9a-f]+: 0\n$")

    async def test_plan_and_apply_end_with_2_when_something_differs(self):
        left = {"path": "apps.a", "current": "x", "desired": "y"}
        with mock.patch.object(
            self.owner,
            "plan",
            mock.AsyncMock(
                return_value={"actions": [left | {"action": "set"}], "findings": []}
            ),
        ):
            self.assertEqual(
                await self.line("plan"), (2, "phone: set apps.a 'x' -> 'y'\n", "")
            )
        self.assertEqual(await self.line("apply"), (0, "phone: converged\n", ""))

    async def test_a_phone_is_taken_and_given_back(self):
        self.owner.stop_shells = lambda name: True
        code, out, err = await self.line("take")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(
            out,
            "the phone is yours\n"
            "it goes back after 300 s without an action, or with give-back\n",
        )
        hold = self.owner.turns["phone"].hold
        assert hold is not None
        self.assertTrue(hold.taken)
        await self.line("done")
        self.assertIsNotNone(self.owner.turns["phone"].hold)
        self.assertEqual(await self.line("give-back"), (0, "", ""))
        self.assertIsNone(self.owner.turns["phone"].hold)

    async def test_a_right_that_is_missing_is_named(self):
        self.configure("idler")
        code, out, err = await self.line("shell", "--", "id")
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err, "idler: client 'idler' has no right to device.shell\n")


class Admin(Line):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.owner.commands = self.home
        self.given: list[list[str]] = []
        server = await asyncio.start_unix_server(self.relay, self.home / "test.sock")
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)

    async def relay(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        self.given.append(json.loads(await reader.readline()))
        if self.given[-1] == ["lost"]:
            writer.close()
            return
        said = {"status": 4, "stdout": "3\tZo\u00eb\n", "stderr": "careful\n"}
        writer.write(json.dumps(said).encode())
        writer.close()

    async def test_a_service_that_gave_no_answer_leaves_it_unknown(self):
        code, out, err = await self.line("admin", "test", "lost")
        self.assertEqual((code, out), (3, ""))
        self.assertIn("look before you repeat", err)

    async def test_a_command_of_a_service_passes_as_it_was_typed(self):
        for words in (
            ["chats", "allow", "3"],
            ["--help"],
            ["chats", "alias", "3", "--", "--json"],
            [],
        ):
            with self.subTest(words=words):
                said = await self.line("admin", "test", *words)
                self.assertEqual(said, (4, "3\tZo\u00eb\n", "careful\n"))
                self.assertEqual(self.given.pop(), words)

    async def test_a_service_that_the_phone_lacks_is_named(self):
        code, _, err = await self.line("admin", "missing", "chats")
        self.assertEqual(code, 1)
        self.assertIn("no service 'missing' works on this phone", err)


class Choosing(Line):
    async def test_one_phone_needs_no_name_and_several_do(self):
        self.configure("alice", "agent")
        code, _, err = await self.line("read")
        self.assertEqual(code, 2)
        self.assertIn("names agent, alice", err)
        self.assertIn("puppetroid NAME read", err)
        self.assertEqual((await self.line("agent", "read"))[0], 0)
        self.assertEqual(self.ops("screen.read")[-1]["peer"], "client:agent")

    async def test_each_phone_has_its_own_last_screen(self):
        self.configure("alice", "agent")
        await self.line("alice", "read", at=1)
        await self.line("alice", "done")
        code, _, err = await self.line("agent", "tap", "1", at=1)
        self.assertEqual(code, 2)
        self.assertIn("--screen", err)

    async def test_a_service_is_not_named_like_a_command(self):
        self.services["read"] = self.services["alice"]
        self.configure("read")
        code, _, err = await self.line("read")
        self.assertEqual(code, 2)
        self.assertIn("is no command of puppetroid", err)

    async def test_a_wait_notices_a_network_that_went_away(self):
        given: list[int] = []
        notice = http._notice_silence

        def noticed(connection: socket.socket) -> None:
            notice(connection)
            for level, option in (
                (socket.SOL_SOCKET, socket.SO_KEEPALIVE),
                (socket.IPPROTO_TCP, socket.TCP_KEEPCNT),
            ):
                given.append(connection.getsockopt(level, option))

        with mock.patch.object(http, "_notice_silence", noticed):
            await self.line("read")
        self.assertEqual(given, [1, 3])

    async def test_the_list_of_services_says_whether_the_gateway_knows_the_token(self):
        code, out, _ = await self.line("services")
        self.assertEqual(code, 0)
        self.assertRegex(out, r"^alice\tscreen\thttp://\S+\tok\t-\n$")
        self.declare(agent=CLIENTS["agent"])
        code, out, _ = await self.line("services")
        self.assertEqual(code, 1)
        self.assertIn("refused the token", out)


if __name__ == "__main__":
    unittest.main()
