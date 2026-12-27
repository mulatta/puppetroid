import json
import os
import subprocess

from support import (
    COMMAND,
    NOW_MS,
    WAIT,
    ClientCase,
    ServedCase,
    picture,
    ready,
    unready,
    until,
)

PICTURE = picture(200_000)


class Files(ServedCase):
    @classmethod
    def fill(cls, service):
        service.let_read("2002")
        service.let_read("9002", client="second")

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        media = ready("invented-media", PICTURE)
        cls.service.post("one", media=media, data=PICTURE)
        cls.service.post("hidden", "9002", media=media, data=PICTURE)
        cls.service.post("two", media=unready("unreadable"))
        until(lambda: cls.service.kept() == 2, "the messages")

    def listed(self):
        out, _ = self.run_client("talk", "messages", "2002", "--json")
        return [json.loads(line)["files"][0] for line in out.splitlines()]

    def test_messages_name_the_files_to_fetch(self):
        kept, missing = self.listed()
        lines = self.run_client("talk", "messages", "2002")[0].splitlines()
        self.assertEqual(
            [line.split("\t")[4] for line in lines],
            [
                f"file {kept['id']} image/jpeg {len(PICTURE)} bytes",
                f"no file {missing['id']}: unreadable",
            ],
        )


WELL = {
    "owner": {"connected": True, "device_ready": True},
    "halted": False,
    "store": {"last_message_ms": None},
    "outbox": {"queued": 2},
}


class Health(ClientCase):
    def listed(self, code, body):
        service = self.canned({"/v1/health": (200, {}, body)})
        self.configure(talk=self.chat_service(service.url))
        lines, _ = self.run_client("services", code=code)
        whole, _ = self.run_client("services", "--json", code=code)
        return lines, json.loads(whole)

    def test_services_tells_the_health_of_a_service(self):
        lines, whole = self.listed(0, WELL)
        self.assertIn("\tok\t-\n", lines)
        self.assertEqual((whole["ok"], whole["problem"]), (True, None))
        self.assertEqual(whole["health"], WELL)
        lines, _ = self.listed(0, WELL | {"store": {"last_message_ms": NOW_MS}})
        self.assertRegex(lines, r"\tok\t2027-01-1\d.*\n")

    def test_services_ends_with_1_when_a_service_takes_no_messages(self):
        for fields, problem in (
            ({"owner": {"connected": False, "device_ready": False}}, "phone"),
            ({"owner": {"connected": True, "device_ready": False}}, "phone"),
            ({"halted": True}, "another account"),
        ):
            with self.subTest(fields=fields):
                lines, whole = self.listed(1, WELL | fields)
                self.assertIn(problem, lines)
                self.assertEqual(whole["ok"], False)
                self.assertIn(problem, whole["problem"])
                self.assertEqual(whole["health"], WELL | fields)

    def test_answer_of_another_program_is_not_taken_for_health(self):
        for body in (
            {},
            {"status": "ok"},
            WELL | {"owner": {}},
            WELL | {"halted": "no"},
            WELL | {"store": None},
        ):
            with self.subTest(body=body):
                _, whole = self.listed(1, body)
                self.assertIn("not as a chat service", whole["problem"])
                self.assertIsNone(whole["health"])

    def test_services_that_nobody_reads_keeps_its_code(self):
        self.listed(1, WELL | {"halted": True})
        reader, writer = os.pipe()
        os.close(reader)
        self.addCleanup(os.close, writer)
        done = subprocess.run(
            [*COMMAND, "services"],
            check=False,
            env=self.environment,
            stdin=subprocess.DEVNULL,
            stdout=writer,
            timeout=WAIT,
        )
        self.assertEqual(done.returncode, 1)
