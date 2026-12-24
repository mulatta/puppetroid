import hashlib
import json
import unittest
from pathlib import Path

from invented import APP, PICTURE
from test_api import CLIENT, OTHER, OTHER_TOKEN, TOKEN
from test_chat_mcp import JPEG, McpCase
from test_contract_chat_api import SHAPES as API_SHAPES
from test_contract_chat_api import fits

from puppetroid.adapter.chat.model import Kept, Missing, NotKept

CONTRACT = json.loads(
    (Path(__file__).resolve().parents[3] / "contract/public/chat-mcp.json").read_text()
)
SHAPES = API_SHAPES | CONTRACT["shapes"]


class Contract(McpCase):
    def setUp(self):
        super().setUp()
        self.store.declare([CLIENT], [OTHER])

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
        self.files.write(picture.sha256, JPEG)
        self.files.write(notes.sha256, b"notes")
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
            reached,
            {tool: set(shapes) for tool, shapes in CONTRACT["answers"].items()},
        )

    def test_each_example_has_the_shape_the_contract_lists(self):
        shapes = {shape for named in CONTRACT["answers"].values() for shape in named}
        self.assertEqual(CONTRACT["examples"].keys(), shapes)
        for shape, example in CONTRACT["examples"].items():
            with self.subTest(shape=shape):
                self.assertTrue(fits(example, shape, SHAPES))


if __name__ == "__main__":
    unittest.main()
