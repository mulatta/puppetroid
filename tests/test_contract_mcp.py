import json
import re
from collections import defaultdict
from itertools import chain, zip_longest
from pathlib import Path
from typing import Any
from unittest import mock

from fakepicture import front, shot
from fakescreen import DUMP, INFO, PACKAGE, SHOP
from test_mcp import LINES, UNCHECKED, WRITES, Served, envelope
from test_seen import DECLARED

from puppetroid import socket as socket_module

CONTRACT = json.loads(
    (Path(__file__).resolve().parents[1] / "contract/public/mcp.json").read_text()
)
PARTS = CONTRACT["parts"]


class Tools(Served):
    async def test_the_adapter_lists_the_tools_the_contract_lists(self):
        listed = (await self.rpc("tools/list"))["result"]
        self.assertEqual(listed, {"tools": CONTRACT["tools"]})
        _, modern = await self.modern("tools/list")
        self.assertEqual(modern["result"]["tools"], CONTRACT["tools"])


class Versions(Served):
    async def test_discover_names_the_modern_versions_and_the_instructions(self):
        for version in CONTRACT["versions"]["modern"]:
            with self.subTest(version=version):
                _, answer = await self.modern("server/discover", envelope(version))
                result = answer["result"]
                self.assertEqual(
                    result["supportedVersions"], CONTRACT["versions"]["modern"]
                )
                self.assertEqual(result["instructions"], CONTRACT["instructions"])

    async def test_initialize_answers_each_handshake_version_and_the_instructions(
        self,
    ):
        for version in CONTRACT["versions"]["handshake"]:
            with self.subTest(version=version):
                result = (await self.rpc("initialize", protocolVersion=version))[
                    "result"
                ]
                self.assertEqual(result["protocolVersion"], version)
                self.assertEqual(result["instructions"], CONTRACT["instructions"])


PLACE = re.compile(r"\{(\w+)\}")
LEAVES = {"string": r"[^\n]+", "integer": r"\d+", "lines": r"[^\n]+(?:\n[^\n]+)*"}


class Form:
    def __init__(self, text: str) -> None:
        self.parts: dict[str, str] = {}
        self.pattern = re.compile(self.of_text(text))

    def of_text(self, text: str) -> str:
        fixed = map(re.escape, PLACE.split(text)[::2])
        named = (self.of_part(name) for name in PLACE.findall(text))
        return "".join(chain.from_iterable(zip_longest(fixed, named, fillvalue="")))

    def of_part(self, name: str) -> str:
        group = f"part{len(self.parts)}"
        self.parts[group] = name
        match PARTS[name]:
            case {"text": text}:
                inner = self.of_text(text)
            case {"kind": {"one_of": names}}:
                inner = "|".join(map(self.of_part, names))
            case {"enum": values}:
                inner = "|".join(re.escape(value) for value in values)
            case {"kind": kind}:
                inner = LEAVES[kind]
        return f"(?P<{group}>{inner})"

    def read(self, said: str) -> list[tuple[str, str]] | None:
        found = self.pattern.fullmatch(said)
        if found is None:
            return None
        return [
            (self.parts[group], value)
            for group, value in found.groupdict().items()
            if value is not None
        ]


class Answers(Served):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        capturing = json.loads(json.dumps(DECLARED))
        capturing["adapters"]["agent"]["capture"] = [PACKAGE]
        self.config.write_text(json.dumps(capturing))
        self.assertTrue(self.owner.load(), self.owner.config_error)
        self.phone.answers |= {"scrollTo": True, "swipe": True, "deviceInfo": INFO}
        self.phone.answers |= {"front": front(), "capture": shot()}
        self.forms = {
            tool: Form(answer["text"]) for tool, answer in CONTRACT["answers"].items()
        }
        self.reached: dict[str, set[str]] = defaultdict(set)
        self.screen = None

    async def answer(self, tool: str, **arguments: Any) -> dict[str, str]:
        if tool in WRITES:
            arguments = {"screen": self.screen, **arguments}
        called = await self.rpc("tools/call", name=tool, arguments=arguments)
        first, *more = called["result"]["content"]
        said = first["text"]
        self.assertFalse(called["result"]["isError"], said)
        pictured = [content["mimeType"] for content in more]
        self.assertEqual(pictured, ["image/jpeg"] if tool == "capture" else [])
        read = self.forms[tool].read(said)
        assert read is not None, said
        for part, value in read:
            self.reached[part].add(value)
        parts = dict(reversed(read))
        self.screen = parts.get("screen")
        return parts

    async def test_each_tool_has_an_answer_and_each_part_says_what_it_means(self):
        named = [tool["name"] for tool in CONTRACT["tools"]]
        self.assertEqual(list(CONTRACT["answers"]), named)
        for name, part in PARTS.items():
            with self.subTest(part=name):
                self.assertTrue(part.get("description"))

    async def test_each_tool_answers_the_text_the_contract_lists(self):
        row = {"text": "우유"}
        field = {"className": "android.widget.EditText"}
        within = {"className": "android.widget.FrameLayout"}
        await self.answer("nodes")
        await self.answer("click", **row)
        await self.answer("long_click", **row, full=True)
        await self.answer("set_text", **field, text="달걀")
        await self.answer("swipe", **within, direction="left")
        await self.answer("press", key="back")
        await self.answer("app_start", package_name=PACKAGE)
        await self.answer("scroll", container=within, **row)
        self.phone.answers["scrollTo"] = False
        await self.answer("scroll", container=within, text="없는 줄")
        await self.answer("wait", **row, timeout=0)
        await self.answer("wait", text="없는 줄", timeout=0)
        await self.answer("wait_idle", timeout=1)
        await self.answer("info")
        await self.answer("capture")
        await self.answer("click_at", x=1, y=2)
        await self.answer("done")

        self.phone.answers[DUMP] = SHOP
        await self.answer("nodes")
        self.phone.answers[DUMP] = UNCHECKED
        await self.answer("click", text="알림")
        with mock.patch.object(socket_module, "MAX_RESPONSE", 1000):
            await self.answer("press", key="back")
        await self.answer("nodes")
        self.phone.errors[DUMP] = "invented failure"
        await self.answer("press", key="back")
        del self.phone.errors[DUMP]

        self.phone.answers["waitForWindowUpdate"] = True
        await self.answer("wait_idle", timeout=1)
        self.phone.answers["waitForWindowUpdate"] = False
        await self.answer("nodes")

        limited = json.loads(json.dumps(DECLARED))
        limited["adapters"]["agent"] = {
            "device": "phone",
            "user": "agent",
            "apps": ["org.example.shop"],
        }
        self.config.write_text(json.dumps(limited))
        self.assertTrue(self.owner.load(), self.owner.config_error)
        await self.answer("press", key="home")

        self.assertEqual(self.reached.keys(), PARTS.keys())
        for name, part in PARTS.items():
            if "enum" in part:
                with self.subTest(part=name):
                    self.assertEqual(self.reached[name], set(part["enum"]))

    async def test_a_part_of_an_answer_is_what_the_phone_shows(self):
        shown = await self.answer("info")
        self.assertEqual(
            {name: shown[name] for name in ("width", "height", "rotation", "package")},
            {"width": "320", "height": "640", "rotation": "1", "package": PACKAGE},
        )
        read = await self.answer("nodes")
        self.assertEqual(read["lines"], "\n".join(LINES))
        tapped = await self.answer("click", text="우유")
        self.assertEqual(tapped["given"], read["screen"])
        self.assertNotEqual(tapped["screen"], read["screen"])
        await self.answer("press", key="back")
