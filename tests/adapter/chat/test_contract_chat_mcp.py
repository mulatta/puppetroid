import hashlib
import json
import unittest
from pathlib import Path

from invented import APP, PICTURE, rights
from test_api import CLIENT, OTHER, OTHER_TOKEN, TOKEN
from test_chat_mcp import JPEG, McpCase
from test_contract_chat_api import SHAPES as API_SHAPES
from test_contract_chat_api import fits

from puppetroid.adapter.chat.model import Kept, Missing, NotKept

CONTRACT = json.loads(
    (Path(__file__).resolve().parents[3] / "contract/public/chat-mcp.json").read_text()
)
SHAPES = API_SHAPES | CONTRACT["shapes"]
ANSWERS = {
    tool: [answer["kind"] for answer in answers]
    for tool, answers in CONTRACT["answers"].items()
}
ARGUMENTS = [
    (tool["name"], name, argument)
    for tool in CONTRACT["tools"]
    for name, argument in tool["inputSchema"]["properties"].items()
]


class Contract(McpCase):
    def setUp(self):
        super().setUp()
        self.store.declare(rights(CLIENT, none=[OTHER]))

    def test_each_client_is_offered_the_tools_the_contract_lists(self):
        sending = CONTRACT["tools"]
        reading = [
            tool for tool in sending if tool["name"] not in CONTRACT["needs_send"]
        ]
        for token, tools in ((TOKEN, sending), (OTHER_TOKEN, reading)):
            with self.subTest(token=token):
                listed = self.rpc("tools/list", token)["result"]
                self.assertEqual(listed, {"tools": tools})

    def test_each_client_gets_the_instructions_the_contract_lists(self):
        said = CONTRACT["instructions"]
        read = said["read"].replace("{app}", APP.title)
        for token, expected in ((TOKEN, read + said["send"]), (OTHER_TOKEN, read)):
            with self.subTest(token=token):
                opened = self.rpc("initialize", token)["result"]
                self.assertEqual(opened["instructions"], expected)

    def test_each_answer_has_the_shape_the_contract_lists(self):
        picture = Kept(hashlib.sha256(JPEG).hexdigest(), "image/jpeg", len(JPEG))
        notes = Kept(hashlib.sha256(b"notes").hexdigest(), "text/plain", 5, "notes")
        self.files.write(picture.sha256, (JPEG,))
        self.files.write(notes.sha256, (b"notes",))
        lost = NotKept(Missing.NOT_CARRIED, name="report.pdf")
        stored = self.notify(files=[picture, notes, lost], text=PICTURE)[0]
        image, text, _ = (file.id for file in stored.files)
        answer = {"chat": "2002", "text": "invented answer"}
        asked = [
            ("chats", {}, "chats"),
            ("messages", {}, "messages"),
            ("file", {"id": image}, "file"),
            ("file", {"id": text}, "text_file"),
            ("send", answer | {"after": 0}, "not_sent"),
            ("send", answer | {"after": stored.seq}, "item"),
            ("sent", {"id": 1}, "item"),
        ]
        reached = {}
        for tool, arguments, shape in asked:
            with self.subTest(tool=tool, shape=shape):
                result = self.call(tool, **arguments)
                body = json.loads(result["content"][0]["text"])
                self.assertTrue(fits(body, shape, SHAPES), body)
                self.assertEqual(result["isError"], shape == "not_sent")
                reached.setdefault(tool, set()).add(shape)
        self.assertEqual(
            reached, {tool: set(shapes) for tool, shapes in ANSWERS.items()}
        )

    def test_each_answer_says_what_it_means(self):
        for tool, answers in CONTRACT["answers"].items():
            for answer in answers:
                with self.subTest(tool=tool, shape=answer["kind"]):
                    self.assertTrue(answer.get("description"))

    def test_each_example_has_the_shape_the_contract_lists(self):
        shapes = {shape for named in ANSWERS.values() for shape in named}
        self.assertEqual(CONTRACT["examples"].keys(), shapes)
        for shape, example in CONTRACT["examples"].items():
            with self.subTest(shape=shape):
                self.assertTrue(fits(example, shape, SHAPES))


class Limits(McpCase):
    def setUp(self):
        super().setUp()
        self.store.declare(rights(CLIENT, none=[OTHER]))
        picture = Kept(hashlib.sha256(JPEG).hexdigest(), "image/jpeg", len(JPEG))
        self.files.write(picture.sha256, (JPEG,))
        stored = self.notify(files=[picture], text=PICTURE)[0]
        sent = {"chat": "2002", "text": "invented answer", "after": stored.seq}
        self.given = {
            "messages": {},
            "file": {"id": stored.files[0].id},
            "send": sent,
            "sent": {"id": self.use("send", **sent)["id"]},
        }

    def answered(self, tool, **arguments):
        said = self.call(tool, **self.given[tool] | arguments)["content"][0]["text"]
        try:
            body = json.loads(said)
        except ValueError:
            return False
        return any(fits(body, shape, SHAPES) for shape in ANSWERS[tool])

    def test_an_argument_at_its_limit_is_taken_and_one_beyond_it_is_refused(self):
        limited = [
            (tool, name, argument[word], step)
            for tool, name, argument in ARGUMENTS
            for word, step in (("minimum", -1), ("maximum", 1))
            if word in argument
        ]
        self.assertTrue(limited)
        for tool, name, limit, step in limited:
            with self.subTest(tool=tool, argument=name, limit=limit):
                self.assertTrue(self.answered(tool, **{name: limit}))
                self.assertFalse(self.answered(tool, **{name: limit + step}))

    def test_a_string_of_its_least_length_is_taken_and_a_shorter_one_is_refused(self):
        limited = [found for found in ARGUMENTS if "minLength" in found[2]]
        self.assertTrue(limited)
        for tool, name, argument in limited:
            least = argument["minLength"]
            with self.subTest(tool=tool, argument=name, least=least):
                self.assertTrue(self.answered(tool, **{name: "a" * least}))
                self.assertFalse(self.answered(tool, **{name: "a" * (least - 1)}))

    def test_a_call_without_an_argument_answers_as_with_its_default(self):
        defaulted = [found for found in ARGUMENTS if "default" in found[2]]
        self.assertTrue(defaulted)
        for tool, name, argument in defaulted:
            default = argument["default"]
            for _ in range(default + 1):
                self.notify(text="invented text")
            with self.subTest(tool=tool, argument=name):
                without = self.use(tool, **self.given[tool])
                given = {
                    value: self.use(tool, **self.given[tool] | {name: value})
                    for value in (default - 1, default, default + 1)
                }
                self.assertEqual(given[default], without)
                self.assertNotEqual(given[default - 1], without)
                self.assertNotEqual(given[default + 1], without)


if __name__ == "__main__":
    unittest.main()
