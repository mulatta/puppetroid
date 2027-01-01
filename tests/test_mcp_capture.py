import json
import unittest
from typing import Any

from fakepicture import BLOCKED, JPEG, front, shot
from fakescreen import PACKAGE
from test_mcp import LINES, OTHER, ROW, TOKEN, Served
from test_seen import DECLARED

ON_PIN = {"x": 51, "y": 102}
TOUCH = [206, 430, 100]
SHOP = "org.example.shop"
WHOLE = {"requires": {"screen": True}, "capture": [PACKAGE]}


def declared(**right: Any) -> dict[str, Any]:
    agent = {"device": "phone", "user": "agent"} | right
    return DECLARED | {"adapters": DECLARED["adapters"] | {"agent": agent}}


class Capturing(Served):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.declare(**WHOLE)
        self.show()

    def declare(self, **right: Any) -> None:
        self.config.write_text(json.dumps(declared(**right)))
        self.assertTrue(self.owner.load(), self.owner.config_error)

    def show(self, **changed: Any) -> None:
        shown = front(**changed)
        self.phone.answers |= {
            "capture": shot(),
            "front": shown,
            "deviceInfo": {"currentPackageName": shown["package"]},
        }

    async def captured(self, token: str = TOKEN) -> str:
        answer = await self.rpc("tools/call", token, name="capture", arguments={})
        self.assertFalse(answer["result"]["isError"], answer)
        said, shown = answer["result"]["content"]
        self.assertEqual(shown["type"], "image")
        return said["text"].split()[1]

    async def refused(self, name: str, **arguments: Any) -> str:
        error, text = await self.raw(name, **arguments)
        self.assertTrue(error, text)
        return text

    def touches(self) -> list[Any]:
        return [params for method, params in self.phone.calls if method == "click"]


class Tools(Capturing):
    async def test_capture_answers_the_picture_and_the_name_of_the_screen(self):
        answer = await self.rpc("tools/call", name="capture", arguments={})
        said, shown = answer["result"]["content"]
        self.assertRegex(
            said["text"],
            r"^Screen [b-z]{5} as a picture of 100x200 pixels, without the status bar"
            r"\.$",
        )
        self.assertEqual(
            shown,
            {"type": "image", "data": shot()["picture"], "mimeType": "image/jpeg"},
        )
        self.assertNotIn(JPEG.hex(), said["text"])

    async def test_no_other_answer_holds_a_picture(self):
        for tool, arguments in (("nodes", {}), ("click", ROW), ("click_at", ON_PIN)):
            name = {} if tool == "nodes" else {"screen": await self.captured()}
            called = {"name": tool, "arguments": name | arguments}
            with self.subTest(tool=tool):
                result = (await self.rpc("tools/call", **called))["result"]
                self.assertFalse(result["isError"], result)
                kinds = [content["type"] for content in result["content"]]
                self.assertEqual(kinds, ["text"])

    async def test_a_tap_by_the_picture_reaches_the_point_and_shows_the_screen(self):
        name = await self.captured()
        error, text = await self.raw("click_at", screen=name, **ON_PIN)
        self.assertFalse(error, text)
        head, *lines = text.splitlines()
        self.assertRegex(head, r"^done\. Screen [b-z]{5} after it, at rest:$")
        self.assertEqual(lines, LINES)
        self.assertEqual(self.touches(), [TOUCH])

    async def test_a_tap_that_is_sent_again_taps_once(self):
        name = await self.captured()
        await self.raw("click_at", screen=name, **ON_PIN)
        said = await self.refused("click_at", screen=name, **ON_PIN)
        self.assertIn("Nothing was tapped", said)
        self.assertEqual(self.touches(), [TOUCH])

    async def test_a_changed_window_says_to_capture_again_and_taps_nothing(self):
        name = await self.captured()
        self.show(windows=["1 20 90 380 700 notice"])
        said = await self.refused("click_at", screen=name, **ON_PIN)
        self.assertIn("Nothing was tapped", said)
        self.assertIn("capture", said)
        self.assertEqual(self.touches(), [])

    async def test_a_write_is_recorded_with_the_screen_that_its_client_named(self):
        _, mine = await self.raw("nodes")
        read = self.recorded.records("op")[-1]["id"]
        await self.captured()
        error, text = await self.raw("press", screen=mine[7:12], key="back")
        self.assertFalse(error, text)
        self.assertEqual(self.recorded.records("op")[-1]["saw"], read)

    async def test_a_screen_that_is_no_picture_takes_no_point(self):
        error, text = await self.raw("nodes")
        self.assertFalse(error)
        said = await self.refused("click_at", screen=text[7:12], **ON_PIN)
        self.assertIn("capture", said)
        self.assertEqual(self.touches(), [])

    async def test_a_point_outside_the_picture_or_of_another_kind_is_refused(self):
        name = await self.captured()
        for x, y, why in (
            (100, 5, "outside the picture of 100x200"),
            (5, -1, "outside the picture of 100x200"),
            (5.5, 5, "x is not a whole number"),
            (5, None, "y is not a whole number"),
        ):
            with self.subTest(x=x, y=y):
                self.assertIn(
                    why, await self.refused("click_at", screen=name, x=x, y=y)
                )
        self.assertEqual(self.touches(), [])

    async def test_each_reason_without_a_picture_says_what_to_do(self):
        self.phone.answers["capture"] = BLOCKED
        self.assertIn("forbids pictures", await self.refused("capture"))
        self.show(package=SHOP)
        self.assertIn("not take pictures", await self.refused("capture"))
        self.declare(requires={"screen": True})
        self.assertIn("may capture no app", await self.refused("capture"))
        self.declare(apps=[PACKAGE], capture=[PACKAGE])
        said = await self.refused("capture")
        self.assertIn("an app is in front that you may not use", said)
        self.assertNotIn(SHOP, said)

    async def test_the_picture_of_one_client_ends_that_of_the_other(self):
        first, second = await self.captured(), await self.captured(OTHER)
        said = await self.refused("click_at", screen=second, **ON_PIN)
        self.assertIn("the argument screen is missing, mistyped or too old", said)
        said = await self.refused("click_at", screen=first, **ON_PIN)
        self.assertIn("a newer picture was taken", said)
        self.assertEqual(self.touches(), [])


if __name__ == "__main__":
    unittest.main()
