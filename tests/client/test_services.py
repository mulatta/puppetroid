import json
import shutil

from support import TOKEN, ClientCase, ServedCase, free_port

URL = "http://127.0.0.1:1"


class Configuration(ClientCase):
    def refused(self, config):
        self.write(config)
        out, err = self.run_client("talk", "chats", code=2)
        self.assertEqual(out, "")
        self.assertIn("services.json", err)
        return err

    def test_token_written_into_the_configuration_is_refused(self):
        for token in (
            TOKEN,
            {"value": TOKEN},
            {TOKEN: ""},
            {"file": TOKEN},
            {"command": TOKEN},
            {"command": ["cat"], "value": TOKEN},
        ):
            with self.subTest(token=token):
                err = self.refused(
                    {"services": {"talk": self.chat_service(URL, token)}}
                )
                self.assertIn("token", err)

    def test_command_that_holds_the_token_is_refused(self):
        self.configure(talk=self.chat_service(URL, {"command": ["echo", TOKEN]}))
        _, err = self.run_client("talk", "chats", code=1)
        self.assertIn("written into the configuration", err)
        self.assertIn("could read it", err)
        self.assertIn("new token", err)

    def test_help_needs_no_configuration(self):
        for words in (("--help",), ("services", "--help")):
            with self.subTest(words=words):
                out, _ = self.run_client(*words)
                self.assertIn("~/.config/puppetroid/services.json", out)

    def test_help_lists_the_commands_of_a_chat_without_a_configuration(self):
        out, _ = self.run_client("--help")
        self.assertRegex(out, r"(?m)^  messages  +\S")

    def test_help_says_who_can_read_the_token_command(self):
        out, _ = self.run_client("services", "--help")
        self.assertIn("other programs on this machine can read", " ".join(out.split()))

    def test_url_that_holds_a_token_is_refused_and_not_repeated(self):
        for url in (
            f"http://me:{TOKEN}@127.0.0.1",
            f"http://127.0.0.1/?token={TOKEN}",
            f"http://127.0.0.1/#{TOKEN}",
            f"ftp://{TOKEN}",
            f"http://127.0.0.1:{TOKEN}",
            TOKEN,
            7,
        ):
            with self.subTest(url=url):
                err = self.refused({"services": {"talk": self.chat_service(url)}})
                self.assertIn("url", err)

    def test_configuration_of_another_shape_is_refused(self):
        entry = self.chat_service(URL)
        for config in (
            "{",
            [],
            {"service": {}},
            {"services": []},
            {"services": {"talk": []}},
            {"services": {"talk": entry | {"kind": "invented"}}},
            {"services": {"talk": entry | {"password": TOKEN}}},
            {"services": {"talk": {"kind": "chat", "url": URL}}},
            {"services": {"services": entry}},
            {"services": {"Talk": entry}},
            {"services": {"talk": entry | {"token": {"file": "/a\0b"}}}},
            {"services": {"talk": entry | {"token": {"file": "/a\ud800"}}}},
            {"services": {"talk": entry | {"token": {"command": ["cat", "\0"]}}}},
        ):
            with self.subTest(config=config):
                self.refused(config)

    def test_missing_configuration_names_the_file_to_write(self):
        _, err = self.run_client("talk", "chats", code=2)
        self.assertIn(str(self.home / ".config/puppetroid/services.json"), err)

    def test_unknown_service_is_answered_with_the_known_ones(self):
        self.configure(talk=self.chat_service(URL), letters=self.chat_service(URL))
        _, err = self.run_client("invented", "chats", code=2)
        self.assertIn("letters, talk", err)

    def test_service_is_always_named(self):
        self.configure(talk=self.chat_service(URL))
        self.run_client("chats", code=2)
        self.run_client(code=2)

    def test_kind_without_commands_is_refused(self):
        self.configure(phone=self.chat_service(URL) | {"kind": "calls"})
        _, err = self.run_client("phone", "list", code=2)
        self.assertIn("calls", err)
        self.assertIn("not built", err)

    def test_service_that_was_not_checked_has_a_problem(self):
        entry = self.chat_service(URL)
        self.configure(phone=entry | {"kind": "calls"}, view=entry | {"kind": "calls"})
        out, _ = self.run_client("services", "--json", code=1)
        for found in map(json.loads, out.splitlines()):
            self.assertEqual((found["ok"], found["health"]), (None, None))
            self.assertIn("not built", found["problem"])
        self.run_client("services", code=1)

    def test_another_configuration_is_named_with_an_option(self):
        path = self.write({"services": {"talk": self.chat_service(URL)}})
        moved = shutil.move(path, self.home / "other.json")
        _, err = self.run_client("--config", str(moved), "talk", "chats", code=1)
        self.assertIn("cannot reach", err)


class Token(ClientCase):
    def problem(self, token):
        self.configure(talk=self.chat_service(URL, token))
        return self.run_client("talk", "chats", code=1)[1]

    def test_token_that_cannot_be_read_says_what_to_check(self):
        self.assertIn("missing", self.problem({"file": str(self.home / "missing")}))
        self.assertIn("ended with 3", self.problem({"command": ["sh", "-c", "exit 3"]}))
        self.assertIn("cannot run", self.problem({"command": ["invented-program"]}))

    def test_what_a_failing_token_command_says_is_not_repeated(self):
        script = self.home / "script"
        script.write_text(f"echo {TOKEN}; echo {TOKEN} >&2; exit 1")
        self.assertIn("by hand", self.problem({"command": ["sh", str(script)]}))

    def test_what_is_no_token_is_refused_and_not_repeated(self):
        for content in ("", "\n", f"{TOKEN} {TOKEN}", f"{TOKEN}\n{TOKEN}", "\u202e"):
            with self.subTest(content=content):
                self.token_file.write_text(content)
                self.assertIn("one word", self.problem({"file": str(self.token_file)}))


class Reached(ServedCase):
    @classmethod
    def fill(cls, service):
        service.let_read("2002")

    def test_services_tells_which_ones_answer(self):
        port = free_port()
        another = self.home / "another"
        another.write_text("another-token")
        another.chmod(0o600)
        self.configure(
            talk=self.chat_service(self.service.url),
            command=self.chat_service(
                self.service.url, {"command": ["cat", str(self.token_file)]}
            ),
            gone=self.chat_service(f"http://127.0.0.1:{port}"),
            stranger=self.chat_service(self.service.url, {"file": str(another)}),
            phone=self.chat_service(self.service.url) | {"kind": "calls"},
        )
        out, _ = self.run_client("services", "--json", code=1)
        found = {
            entry["name"]: (entry["ok"], entry["problem"] or "")
            for entry in map(json.loads, out.splitlines())
        }
        self.assertEqual(found["talk"], (True, ""))
        self.assertEqual(found["command"], (True, ""))
        self.assertEqual(found["gone"][0], False)
        self.assertIn("Connection refused", found["gone"][1])
        self.assertEqual(found["stranger"][0], False)
        self.assertIn("refused the token", found["stranger"][1])
        self.assertEqual(found["phone"][0], None)

    def test_services_ends_with_0_when_every_one_answers(self):
        out, _ = self.run_client("services")
        self.assertEqual(out, f"talk\tchat\t{self.service.url}\tok\t-\n")

    def test_refused_token_says_what_to_check(self):
        self.token_file.write_text("another-token")
        _, err = self.run_client("talk", "chats", code=1)
        self.assertIn("refused the token", err)


class Origin(ClientCase):
    def test_redirect_is_not_followed_and_the_token_stays(self):
        other = self.canned({"/v1/chats": (200, {}, {"chats": []})})
        for status in (301, 302, 303, 307, 308):
            with self.subTest(status=status):
                moved = {"Location": other.url + "/v1/chats"}
                first = self.canned({"/v1/chats": (status, moved, b"")})
                self.configure(talk=self.chat_service(first.url))
                _, err = self.run_client("talk", "chats", code=1)
                self.assertIn("redirect", err)
        self.assertEqual(other.seen, [])

    def test_proxy_of_the_environment_never_sees_the_token(self):
        proxy = self.canned({})
        service = self.canned({"/v1/chats": (200, {}, {"chats": []})})
        self.environment |= {"http_proxy": proxy.url, "ALL_PROXY": proxy.url}
        self.configure(talk=self.chat_service(service.url))
        self.run_client("talk", "chats")
        self.assertEqual((proxy.seen, len(service.seen)), ([], 1))

    def test_token_that_a_service_sends_back_is_not_shown(self):
        token = "inventedtoken"
        self.token_file.write_text(token)
        echo = self.canned({"/v1/chats": (400, {}, {"error": token})})
        self.configure(talk=self.chat_service(echo.url))
        _, err = self.run_client("talk", "chats", code=1)
        self.assertIn("400", err)
        self.assertNotIn(token, err)

    def test_token_inside_an_answer_is_not_shown(self):
        for token in (TOKEN, 'invented"token\\4711'):
            self.token_file.write_text(token)
            chat = {"chat_id": "1", "name": f"<{token}>", token: [token]}
            echo = self.canned(
                {
                    "/v1/chats": (200, {}, {"chats": [chat]}),
                    "/v1/files/4": (200, {"Content-Type": f"image/{token}"}, b"x"),
                }
            )
            self.configure(talk=self.chat_service(echo.url))
            to = str(self.home / f"to-{len(token)}")
            for words in (("chats",), ("file", "4", "-o", to, "--force")):
                for form in ((), ("--json",)):
                    with self.subTest(token=token, words=words, form=form):
                        out, _ = self.run_client("talk", *words, *form)
                        self.assertIn("[token]", out)
                        for shown in (token, *map(json.dumps, (token,))):
                            self.assertNotIn(shown.strip('"'), out)

    def test_url_may_have_a_path(self):
        service = self.canned({"/talk/v1/chats": (200, {}, {"chats": []})})
        self.configure(talk=self.chat_service(service.url + "/talk/"))
        self.run_client("talk", "chats")
        self.assertEqual(service.seen[0][0], "/talk/v1/chats")

    def test_program_that_is_no_chat_service_is_named_as_such(self):
        for body in (
            b"<html>",
            b"[]",
            b"{}",
            b'{"chats": 7}',
            b'{"chats": [{"chat_id": "1"}, {}]}',
            b"\xff",
        ):
            for words in ((), ("--json",)):
                with self.subTest(body=body, words=words):
                    other = self.canned({"/v1/chats": (200, {}, body)})
                    self.configure(talk=self.chat_service(other.url))
                    out, err = self.run_client("talk", "chats", *words, code=1)
                    self.assertEqual(out, "")
                    self.assertIn("not as a service of this kind", err)
