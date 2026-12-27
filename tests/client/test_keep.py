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

    def setUp(self):
        super().setUp()
        self.to = self.home / "to"
        self.to.mkdir()

    def listed(self):
        out, _ = self.run_client("talk", "messages", "2002", "--json")
        return [json.loads(line)["files"][0] for line in out.splitlines()]

    def names(self):
        return [path.name for path in self.to.iterdir()]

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

    def test_file_is_written_where_the_caller_says(self):
        file_id, to = str(self.listed()[0]["id"]), self.to / "picture.jpg"
        out, _ = self.run_client("talk", "file", file_id, "--output", str(to), "--json")
        self.assertEqual(to.read_bytes(), PICTURE)
        self.assertEqual(self.names(), ["picture.jpg"])
        self.assertEqual(
            json.loads(out),
            {"path": str(to), "mime": "image/jpeg", "size": len(PICTURE)},
        )

    def test_file_without_a_place_is_refused(self):
        self.run_client("talk", "file", "1", code=2)
        for words in (("one",), ("0",), ("../1",)):
            self.run_client("talk", "file", *words, "-o", str(self.to / "x"), code=2)

    def test_file_that_exists_stays_unless_the_caller_says_so(self):
        file_id, to = str(self.listed()[0]["id"]), self.to / "picture.jpg"
        to.write_text("invented before")
        words = "talk", "file", file_id, "-o", str(to)
        _, err = self.run_client(*words, code=1)
        self.assertIn("--force", err)
        self.assertEqual(to.read_text(), "invented before")
        self.assertEqual(self.names(), ["picture.jpg"])
        self.run_client(*words, "--force")
        self.assertEqual(to.read_bytes(), PICTURE)
        self.assertEqual(self.names(), ["picture.jpg"])

    def test_link_is_no_way_past_the_question(self):
        file_id, to = str(self.listed()[0]["id"]), self.to / "link"
        to.symlink_to(self.home / "nowhere")
        self.run_client("talk", "file", file_id, "-o", str(to), code=1)
        self.assertTrue(to.is_symlink())
        self.assertFalse((self.home / "nowhere").exists())

    def test_place_that_cannot_take_a_file_is_told(self):
        file_id = str(self.listed()[0]["id"])
        for place in (self.to, self.to / "missing" / "x"):
            for force in ((), ("--force",)):
                with self.subTest(place=place, force=force):
                    words = "talk", "file", file_id, "-o", str(place), *force
                    self.run_client(*words, code=1)
        self.assertEqual(self.names(), [])

    def test_every_file_that_the_token_does_not_read_answers_the_same(self):
        kept, missing = (file["id"] for file in self.listed())
        [hidden] = {1, 2, 3} - {kept, missing}
        said = {
            self.run_client(
                *("talk", "file", str(file_id), "-o", str(self.to / "x")), code=1
            )
            for file_id in (hidden, missing, 999)
        }
        self.assertEqual(len(said), 1, said)
        self.assertEqual(self.names(), [])


class CutFile(ClientCase):
    def fetch(self, headers, body, *words):
        headers = {"Content-Type": "image/jpeg"} | headers
        self.server = self.canned({"/v1/files/4": (200, headers, body)})
        self.configure(talk=self.chat_service(self.server.url))
        to = self.home / "to"
        to.mkdir(exist_ok=True)
        words = "talk", "file", "4", "-o", str(to / "picture"), *words
        return words, to

    def test_cut_download_leaves_nothing(self):
        words, to = self.fetch({"Content-Length": 100_000}, b"x" * 70_000)
        _, err = self.run_client(*words, code=1)
        self.assertIn("cut", err)
        self.assertEqual(list(to.iterdir()), [])

    def test_cut_download_keeps_the_file_from_before(self):
        words, to = self.fetch({"Content-Length": 100}, b"x", "--force")
        (to / "picture").write_text("invented before")
        self.run_client(*words, code=1)
        self.assertEqual((to / "picture").read_text(), "invented before")
        self.assertEqual(len(list(to.iterdir())), 1)

    def test_file_that_exists_is_told_before_the_download(self):
        words, to = self.fetch({}, b"x")
        (to / "picture").write_text("invented before")
        self.run_client(*words, code=1)
        self.assertEqual(self.server.seen, [])

    def test_file_that_appears_during_the_download_stays(self):
        words, to = self.fetch({}, b"x")
        answer = self.server.answers["/v1/files/4"]

        def appear():
            (to / "picture").write_text("invented meanwhile")
            return answer

        self.server.answers["/v1/files/4"] = appear
        _, err = self.run_client(*words, code=1)
        self.assertIn("--force", err)
        self.assertEqual((to / "picture").read_text(), "invented meanwhile")
        self.assertEqual(len(list(to.iterdir())), 1)

    def test_disk_that_fails_at_the_last_step_leaves_no_file(self):
        words, to = self.fetch({}, b"x")
        self.patch_python(
            "import errno, os\n"
            "def fail(*args, **options):\n"
            "    raise OSError(errno.ENOSPC, 'invented full disk')\n"
            "os.link = os.replace = fail\n"
        )
        for force in ((), ("--force",)):
            with self.subTest(force=force):
                _, err = self.run_client(*words, *force, code=1)
                self.assertIn("invented full disk", err)
                self.assertEqual(list(to.iterdir()), [])

    def test_type_of_a_file_cannot_steer_the_terminal(self):
        words, _ = self.fetch({"Content-Type": "image/\x9b31m"}, b"x")
        out, _ = self.run_client(*words)
        self.assertNotIn("\x9b", out)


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
