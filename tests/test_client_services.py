import asyncio
import io
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

from fakecompanion import Adapter
from test_clients import CONFIG, Gatewayed

from puppetroid import cli
from puppetroid.audit import Held

ADAPTERS = {
    "chats": {"device": "phone", "user": "chats"},
    "other": {"device": "tablet", "user": "other"},
    "silent": {"device": "phone", "user": "silent"},
}


class Services(Gatewayed):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.owner.commands = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.users.uids |= {"chats": 2001, "other": 2002, "silent": 2003}
        config = CONFIG | {"adapters": ADAPTERS, "operators": []}
        self.config.write_text(json.dumps(config))
        self.assertTrue(self.owner.load(), self.owner.config_error)
        self.given: list[Any] = []
        self.answer: dict[str, Any] | None = {
            "status": 3,
            "stdout": "3\tZo\u00eb\n",
            "stderr": "careful\n",
        }
        for name in ("chats", "other"):
            await self.relayed(name)

    async def relayed(self, name: str) -> None:
        async def relay(
            reader: asyncio.StreamReader, writer: asyncio.StreamWriter
        ) -> None:
            self.given.append((name, json.loads(await reader.readline())))
            if self.answer is not None:
                writer.write(json.dumps(self.answer).encode() + b"\n")
            writer.close()

        path = self.owner.commands / f"{name}.sock"
        server = await asyncio.start_unix_server(relay, path)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)

    async def run_as(self, name: str, service: str, *argv: str) -> dict[str, Any]:
        return await self.ask(name, "service.run", service=service, argv=list(argv))

    async def test_a_command_reaches_the_service_without_any_operator(self):
        response = await self.run_as("alice", "chats", "chats", "allow", "3")
        self.assertEqual(response["result"], self.answer)
        self.assertEqual(self.given, [("chats", ["chats", "allow", "3"])])

    async def test_the_record_hides_the_words_and_the_content_keeps_them(self):
        await self.run_as("alice", "chats", "numbers", "allow", "+15550100123")
        [kept] = self.ops("service.run")
        self.assertEqual(kept["kind"], "maintenance")
        self.assertEqual((kept["peer"], kept["device"]), ("client:alice", "phone"))
        self.assertEqual(kept["args"]["service"], "chats")
        self.assertEqual(kept["result"], "exit 3")
        self.assertNotIn("15550100123", json.dumps(kept))
        held = self.recorded.audit.content(kept["id"])
        assert isinstance(held, Held) and held.output is not None
        self.assertEqual(
            held.content["args"]["argv"], ["numbers", "allow", "+15550100123"]
        )
        self.assertEqual(held.output.stdout, "3\tZo\u00eb\n")

    async def test_only_a_client_with_services_runs_one(self):
        for name in ("agent", "looker", "idler"):
            with self.subTest(client=name):
                response = await self.run_as(name, "chats", "chats", "list")
                self.assertIn("has no right to service.run", response["error"])
        self.assertEqual(self.given, [])

    async def test_a_service_of_another_phone_is_none(self):
        for name in ("other", "missing", "../chats"):
            with self.subTest(service=name):
                response = await self.run_as("alice", name, "chats", "list")
                self.assertEqual(
                    response["error"], f"no service {name!r} works on this phone"
                )
        self.assertEqual(self.given, [])

    async def test_a_service_without_a_socket_takes_no_commands(self):
        response = await self.run_as("alice", "silent", "chats")
        self.assertEqual(response["error"], "service 'silent' takes no commands")

    async def test_a_service_that_ends_without_an_answer_says_so(self):
        self.answer = None
        response = await self.run_as("alice", "chats", "chats", "allow", "3")
        self.assertFalse(response["ok"])
        self.assertIn("ended without an answer", response["error"])
        self.assertEqual(response["reason"], "unknown")

    async def test_words_that_are_no_text_reach_no_service(self):
        for argv in (None, "chats", ["chats", 3]):
            with self.subTest(argv=argv):
                response = await self.ask(
                    "alice", "service.run", service="chats", argv=argv
                )
                self.assertEqual(response["error"], "argv is not a list of strings")
        self.assertEqual(self.given, [])

    async def test_an_audit_that_cannot_write_runs_nothing(self):
        self.recorded.audit.unavailable = lambda: "no room"
        response = await self.run_as("alice", "chats", "chats", "allow", "3")
        self.assertIn("audit unavailable: no room", response["error"])
        self.assertEqual(self.given, [])

    async def test_an_output_that_was_not_kept_is_not_given(self):
        ledger = self.recorded.audit.ledger
        assert ledger is not None
        ledger.directory.chmod(stat.S_IRUSR | stat.S_IXUSR)
        self.addCleanup(ledger.directory.chmod, 0o700)
        response = await self.run_as("alice", "chats", "chats", "list")
        self.assertEqual(response["result"], {"status": 3, "unread": "not_recorded"})

    async def test_an_adapter_runs_none(self):
        connection = await self.adapter_of("chats")
        response = await connection.request("service.run", service="chats", argv=["a"])
        self.assertFalse(response["ok"])
        self.assertEqual(self.given, [])

    async def adapter_of(self, name: str) -> Adapter:
        self.users.connect_as(name)
        connection = await Adapter.connect(self.service)
        self.addAsyncCleanup(connection.close)
        await connection.call("hello", adapter=name, protocol=2)
        return connection

    async def test_the_relay_of_the_host_answers_the_owner(self):
        program = [sys.executable, "-c", "import sys; print(sys.argv[1:])"]

        def relayed(line: bytes) -> bytes:
            asked, answers = io.StringIO(line.decode()), io.StringIO()
            cli.relay(program, asked, answers, os.getuid(), io.StringIO())
            return answers.getvalue().encode()

        async def serve(
            reader: asyncio.StreamReader, writer: asyncio.StreamWriter
        ) -> None:
            line = await reader.readline()
            writer.write(await asyncio.to_thread(relayed, line))
            writer.close()

        path = self.owner.commands / "silent.sock"
        server = await asyncio.start_unix_server(serve, path)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        response = await self.run_as("alice", "silent", "one", "two")
        said = {"status": 0, "stdout": "['one', 'two']\n", "stderr": ""}
        self.assertEqual(response["result"], said)


if __name__ == "__main__":
    unittest.main()
