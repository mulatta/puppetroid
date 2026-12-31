import asyncio
import base64
import contextlib
import hashlib
import io
import json
import re
import unittest
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any
from unittest import mock

from fakescreen import (
    DUMP,
    FIELD,
    INFO,
    LONG,
    NOTES,
    PACKAGE,
    SHOP,
    TITLE,
    element,
    hierarchy,
    row,
)
from test_popups import CLOSE, WRITE, cover
from test_seen import DECLARED, Seen

from puppetroid import cli, mcp
from puppetroid import socket as socket_module

TOKEN = "a" * 64
OTHER = "b" * 64
CLIENTS = {
    "alice": hashlib.sha256(TOKEN.encode()).digest(),
    "bob": hashlib.sha256(OTHER.encode()).digest(),
}
LINES = [
    'text "장보기"',
    'text "첫째 줄"',
    'text "우유"',
    'button "지우기" [1]',
    'text "둘째 줄"',
    'text "두부"',
    'button "지우기" [2]',
    "textbox [3] hint=new_item",
]
SHOP_LINES = [
    'text "가게"',
    'button "장바구니" [1]',
    'text "3"',
    "button [2] hint=menu",
    'button "찾기" [3]',
    "textbox [4] hint=query",
    'button "사과 한 상자 12,000원" [5]',
    'button "찜" [6]',
    'checkbox "무료 배송만" [7]',
    'switch "알림" [8] checked',
    'button "홈" [9] selected',
    'button "주문" [10]',
    'button "결제" [11] disabled',
    f'text "{LONG[:79]}…"',
    'image "오늘의 할인"',
]
ROW = {"text": "우유"}
TOOLS = {
    "app_start",
    "press",
    "click",
    "long_click",
    "set_text",
    "wait",
    "wait_idle",
    "nodes",
    "scroll",
    "swipe",
    "info",
    "done",
    "capture",
    "click_at",
}
WRITES = {
    "click",
    "long_click",
    "set_text",
    "scroll",
    "swipe",
    "press",
    "app_start",
    "click_at",
}
WRITTEN = {"click", "setText", "scrollTo", "swipe", "pressKeyCode"}
LIST = {"className": "android.widget.FrameLayout"}
SHOWN = re.compile(r"^(?:.*\. )?Screen (\w+)[: ]", re.MULTILINE)
READ = "Screen NEW:\n"
AT_REST = "Screen NEW after it, at rest:\n" + "\n".join(LINES)
SAME = "Screen NEW after it, at rest, shows the same lines as screen GIVEN."
ADDED = hierarchy(
    element(
        "FrameLayout",
        TITLE,
        row("새 줄", "달걀", 56),
        row("첫째 줄", "우유", 104),
        row("둘째 줄", "두부", 152),
        FIELD,
        bounds="[0,0][320,480]",
    )
)
LEFT = hierarchy(
    element("FrameLayout", TITLE, row("첫째 줄", "우유", 56), bounds="[0,0][320,480]")
)
ADDED_LINES = [
    'text "장보기"',
    'text "새 줄"',
    'text "달걀"',
    'button "지우기" [4]',
    'text "첫째 줄"',
    'text "우유"',
    'button "지우기" [1]',
    'text "둘째 줄"',
    'text "두부"',
    'button "지우기" [2]',
    "textbox [3] hint=new_item",
]
OTHER_SCREEN = hierarchy(
    element("Button", text="다음", clickable="true", bounds="[0,0][320,48]")
)
MODERN = "2026-07-28"
HANDSHAKE = ["2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"]
SERVER_INFO = "io.modelcontextprotocol/serverInfo"


def envelope(version: Any = MODERN, **params: Any) -> dict[str, Any]:
    meta = {
        "io.modelcontextprotocol/protocolVersion": version,
        "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "1"},
        "io.modelcontextprotocol/clientCapabilities": {},
    }
    return {"_meta": meta, **params}


def listed(*rows: str) -> str:
    return hierarchy(element("FrameLayout", *rows, bounds="[0,0][320,480]"))


def item(top: int, *texts: str, **attributes: str) -> str:
    return element(
        "LinearLayout",
        *(
            element(
                "TextView", text=text, bounds=f"[{left},{top}][{left + 160},{top + 48}]"
            )
            for left, text in zip((0, 160), texts, strict=False)
        ),
        clickable="true",
        bounds=f"[0,{top}][320,{top + 48}]",
        **attributes,
    )


def unnumbered(text: str) -> str:
    return re.sub(r" \[\d+\]", "", text)


def twins(count: int) -> str:
    return hierarchy(
        element(
            "FrameLayout",
            *(
                element(
                    "Button",
                    text="더 보기",
                    clickable="true",
                    bounds=f"[0,{48 * n}][320,{48 * n + 48}]",
                )
                for n in range(count)
            ),
            bounds=f"[0,0][320,{48 * count}]",
        )
    )


class Served(Seen):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.phone.answers["waitForWindowUpdate"] = False
        self.users.connect_as("agent")
        self.server = await asyncio.to_thread(
            mcp.serve, "agent", ("127.0.0.1", 0), CLIENTS, self.socket
        )
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.close)
        self.addCleanup(self.server.shutdown)
        self.port = self.server.server_address[1]
        self.ids = 0
        self.screens: dict[str, str] = {}

    async def post(
        self, body: Any, token: str | None = TOKEN, **headers: str
    ) -> tuple[int, Any]:
        sent = {"Content-Type": "application/json", **headers}
        if token is not None:
            sent["Authorization"] = f"Bearer {token}"
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/mcp",
            data=json.dumps(body).encode(),
            headers=sent,
            method="POST",
        )
        return await asyncio.to_thread(self.send, request)

    def send(self, request: urllib.request.Request) -> tuple[int, Any]:
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                self.answered = response.headers
                data = response.read()
                return response.status, json.loads(data) if data else None
        except urllib.error.HTTPError as e:
            self.answered = e.headers
            data = e.read()
            return e.code, json.loads(data) if data else None

    async def modern(
        self, method: str, params: Any = None, **headers: str | None
    ) -> tuple[int, Any]:
        params = envelope() if params is None else params
        self.ids += 1
        version = params.get("_meta", {}).get("io.modelcontextprotocol/protocolVersion")
        sent = {
            "MCP-Protocol-Version": version,
            "Mcp-Method": method,
            "Mcp-Name": params.get("name"),
            **headers,
        }
        request = {"jsonrpc": "2.0", "id": self.ids, "method": method}
        return await self.post(
            {**request, "params": params},
            **{name: value for name, value in sent.items() if value is not None},
        )

    async def rpc(
        self, method: str, token: str = TOKEN, **params: Any
    ) -> dict[str, Any]:
        self.ids += 1
        id = self.ids
        status, answer = await self.post(
            {"jsonrpc": "2.0", "id": id, "method": method, "params": params}, token
        )
        self.assertEqual(status, 200)
        self.assertEqual(answer["id"], id)
        return answer

    async def raw(
        self, name: str, token: str = TOKEN, **arguments: Any
    ) -> tuple[bool, str]:
        answer = await self.rpc("tools/call", token, name=name, arguments=arguments)
        result = answer["result"]
        [content] = result["content"]
        return result["isError"], content["text"]

    async def tool(
        self, name: str, talk: str = "", token: str = TOKEN, **arguments: Any
    ) -> tuple[bool, str]:
        given = self.screens.get(talk)
        if name in WRITES and given is not None:
            arguments = {"screen": given, **arguments}
        error, text = await self.raw(name, token, **arguments)
        found = SHOWN.search(text)
        if given is not None:
            text = text.replace(f"screen {given}", "screen GIVEN")
        if found is not None:
            self.screens[talk] = found[1]
            text = text.replace(f"Screen {found[1]}", "Screen NEW", 1)
        return error, text


class Transport(Served):
    async def test_a_request_without_a_known_token_is_refused(self):
        request = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
        for token in (None, "c" * 64, ""):
            with self.subTest(token=token):
                self.assertEqual((await self.post(request, token))[0], 401)
        self.assertEqual(
            await self.post(request), (200, {"jsonrpc": "2.0", "id": 1, "result": {}})
        )

    async def test_a_request_from_a_page_is_refused(self):
        request = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
        status, _ = await self.post(request, Origin="http://example.com")
        self.assertEqual(status, 403)

    async def test_initialize_answers_the_version_asked_for_and_the_tools(self):
        answer = await self.rpc(
            "initialize",
            protocolVersion="2025-06-18",
            capabilities={},
            clientInfo={"name": "test", "version": "1"},
        )
        self.assertEqual(answer["result"]["protocolVersion"], "2025-06-18")
        self.assertIn("tools", answer["result"]["capabilities"])
        unknown = await self.rpc("initialize", protocolVersion="1999-01-01")
        self.assertEqual(unknown["result"]["protocolVersion"], "2025-11-25")
        status, _ = await self.post(
            {"jsonrpc": "2.0", "method": "notifications/initialized"}
        )
        self.assertEqual(status, 202)

    async def test_only_a_picture_takes_a_point_and_no_tool_reaches_a_shell(self):
        tools = (await self.rpc("tools/list"))["result"]["tools"]
        self.assertEqual({tool["name"] for tool in tools}, TOOLS)
        for tool in tools:
            with self.subTest(tool=tool["name"]):
                properties = tool["inputSchema"]["properties"]
                points = {"x", "y", "fx", "fy"} & properties.keys()
                by_picture = tool["name"] == "click_at"
                self.assertEqual(points, {"x", "y"} if by_picture else set())
        answer = await self.rpc("tools/call", name="shell", arguments={"argv": ["id"]})
        self.assertEqual(answer["error"]["code"], -32602)
        self.assertEqual(self.phone.calls, [])

    async def test_a_method_it_does_not_know_is_not_found(self):
        answer = await self.rpc("resources/list")
        self.assertEqual(answer["error"]["code"], -32601)

    async def test_a_request_of_another_shape_gets_an_answer(self):
        for name in ({}, ["click"], None):
            with self.subTest(name=name):
                answer = await self.rpc("tools/call", name=name, arguments={})
                self.assertEqual(answer["error"]["code"], -32602)
        status, _ = await self.post(
            {"jsonrpc": "2.0", "id": 1, "method": "ping"}, **{"Content-Length": "x"}
        )
        self.assertEqual(status, 400)

    async def test_a_stopped_adapter_closes_its_event_loop(self):
        server = await asyncio.to_thread(
            mcp.serve, "agent", ("127.0.0.1", 0), CLIENTS, self.socket
        )
        await asyncio.to_thread(server.shutdown)
        await asyncio.to_thread(server.close)
        server.server_close()
        self.assertTrue(server.link.loop.is_closed())


class Stateless(Served):
    async def test_discover_gives_the_versions_the_tools_and_the_instructions(self):
        status, answer = await self.modern("server/discover")
        self.assertEqual(status, 200)
        result = answer["result"]
        self.assertEqual(result["resultType"], "complete")
        self.assertEqual(result["supportedVersions"], [MODERN])
        self.assertIn("tools", result["capabilities"])
        handshake = await self.rpc("initialize", protocolVersion="2025-11-25")
        self.assertEqual(result["instructions"], handshake["result"]["instructions"])
        self.assertEqual(result["_meta"][SERVER_INFO]["name"], "puppetroid")
        self.assertGreaterEqual(result["ttlMs"], 0)
        self.assertIn(result["cacheScope"], ("public", "private"))

    async def test_an_agent_lists_reads_and_writes_without_initialize(self):
        status, listed = await self.modern("tools/list")
        self.assertEqual(status, 200)
        legacy = await self.rpc("tools/list")
        self.assertEqual(listed["result"]["tools"], legacy["result"]["tools"])
        self.assertEqual(listed["result"]["resultType"], "complete")
        self.assertGreaterEqual(listed["result"]["ttlMs"], 0)
        self.assertIn(listed["result"]["cacheScope"], ("public", "private"))
        status, read = await self.modern(
            "tools/call", envelope(name="nodes", arguments={})
        )
        self.assertEqual(status, 200)
        self.assertEqual(read["result"]["resultType"], "complete")
        self.assertEqual(read["result"]["_meta"][SERVER_INFO]["name"], "puppetroid")
        [head, *lines] = read["result"]["content"][0]["text"].splitlines()
        self.assertEqual(lines, LINES)
        screen = head.removeprefix("Screen ").removesuffix(":")
        status, tapped = await self.modern(
            "tools/call", envelope(name="click", arguments={"screen": screen, **ROW})
        )
        self.assertEqual(status, 200)
        self.assertFalse(tapped["result"]["isError"], tapped)
        self.assertEqual(len(self.clicks()), 1)

    async def test_a_request_whose_headers_disagree_with_its_body_runs_nothing(self):
        for headers in (
            {"MCP-Protocol-Version": None},
            {"MCP-Protocol-Version": "2025-11-25"},
            {"Mcp-Method": None},
            {"Mcp-Method": "tools/list"},
            {"Mcp-Name": None},
            {"Mcp-Name": "click"},
            {"Mcp-Name": "=?base64?not base64?="},
        ):
            with self.subTest(headers=headers):
                status, answer = await self.modern(
                    "tools/call", envelope(name="nodes", arguments={}), **headers
                )
                self.assertEqual(status, 400)
                self.assertEqual(answer["error"]["code"], -32020)
        self.assertEqual(self.phone.calls, [])

    async def test_a_name_header_in_base64_is_read_decoded(self):
        name = f"=?base64?{base64.b64encode(b'nodes').decode()}?="
        status, read = await self.modern(
            "tools/call", envelope(name="nodes", arguments={}), **{"Mcp-Name": name}
        )
        self.assertEqual(status, 200)
        self.assertFalse(read["result"]["isError"])

    async def test_an_unsupported_version_names_the_versions_served(self):
        status, answer = await self.modern("tools/list", envelope("1900-01-01"))
        self.assertEqual(status, 400)
        self.assertEqual(answer["error"]["code"], -32022)
        data = answer["error"]["data"]
        self.assertEqual(data["requested"], "1900-01-01")
        self.assertEqual(sorted(data["supported"]), sorted([MODERN, *HANDSHAKE]))

    async def test_a_request_without_its_version_or_capabilities_is_invalid(self):
        meta = envelope()["_meta"]
        del meta["io.modelcontextprotocol/clientCapabilities"]
        for params in ({"_meta": meta}, {}):
            with self.subTest(params=params):
                status, answer = await self.modern(
                    "tools/list", params, **{"MCP-Protocol-Version": MODERN}
                )
                self.assertEqual(status, 400)
                self.assertEqual(answer["error"]["code"], -32602)

    async def test_a_method_of_the_handshake_alone_is_not_found(self):
        for method in ("initialize", "ping", "resources/list"):
            with self.subTest(method=method):
                status, answer = await self.modern(method)
                self.assertEqual(status, 404)
                self.assertEqual(answer["error"]["code"], -32601)

    async def test_a_session_id_is_ignored_and_none_is_given(self):
        status, _ = await self.modern("tools/list", **{"Mcp-Session-Id": "s"})
        self.assertEqual(status, 200)
        self.assertIsNone(self.answered.get("Mcp-Session-Id"))
        await self.rpc("initialize", protocolVersion="2025-11-25")
        self.assertIsNone(self.answered.get("Mcp-Session-Id"))


def visible_names(dump: str) -> list[str]:
    names = []
    for node in ET.fromstring(dump).iter("node"):
        left, top, right, bottom = map(
            int, re.findall(r"-?\d+", node.get("bounds", ""))
        )
        if right > left and bottom > top:
            names += [
                name for key in ("text", "content-desc") if (name := node.get(key))
            ]
    return names


class Form(Served):
    async def test_nodes_shows_a_role_a_name_a_ref_on_what_acts_and_states(self):
        error, text = await self.tool("nodes")
        self.assertFalse(error)
        self.assertEqual(text.splitlines(), ["Screen NEW:", *LINES])

    async def test_a_node_that_nothing_names_alone_shows_no_ref(self):
        self.phone.answers[DUMP] = SHOP
        error, text = await self.tool("nodes")
        self.assertFalse(error)
        self.assertEqual(text.splitlines(), ["Screen NEW:", *SHOP_LINES])

    async def test_no_visible_name_is_lost(self):
        for dump in (NOTES, SHOP):
            self.phone.answers[DUMP] = dump
            _, text = await self.tool("nodes")
            for name in visible_names(dump):
                with self.subTest(name=name):
                    self.assertIn(name[:79], text)

    async def test_a_screen_over_the_budget_keeps_its_head_and_tail(self):
        lines = [f'text "줄 {n}"' for n in range(1, 401)]
        self.phone.answers[DUMP] = hierarchy(
            *(
                element("TextView", text=f"줄 {n}", bounds=f"[0,{n}][320,{n + 1}]")
                for n in range(1, 401)
            )
        )
        error, text = await self.tool("nodes")
        self.assertFalse(error)
        shown = text.splitlines()[1:]
        [cut] = [at for at, line in enumerate(shown) if "nodes within" in line]
        head, tail = shown[:cut], shown[cut + 1 :]
        self.assertEqual(head, lines[: len(head)])
        self.assertEqual(tail, lines[len(lines) - len(tail) :])
        self.assertIn(f"{len(lines) - len(head) - len(tail)} lines", shown[cut])
        longest = max(map(len, lines)) + 1
        for part, room in ((head, 2400), (tail, 600)):
            self.assertLessEqual(len("\n".join(part)), room)
            self.assertGreater(len("\n".join(part)), room - longest)

    async def test_a_screen_within_the_budget_is_whole(self):
        lines = [f'text "줄 {n}"' for n in range(1, 231)]
        self.phone.answers[DUMP] = hierarchy(
            *(
                element("TextView", text=f"줄 {n}", bounds=f"[0,{n}][320,{n + 1}]")
                for n in range(1, 231)
            )
        )
        self.assertLessEqual(len("\n".join(lines)), 3000)
        self.assertEqual(await self.tool("nodes"), (False, READ + "\n".join(lines)))

    async def test_a_read_within_a_node_numbers_from_the_same_table(self):
        await self.tool("nodes")
        _, text = await self.tool("nodes", within={"description": "둘째 줄"})
        self.assertEqual(
            text.splitlines(), ["Screen NEW:", 'text "두부"', 'button "지우기" [4]']
        )
        self.assertEqual(await self.tool("click", ref=4), (False, f"done. {AT_REST}"))
        self.assertEqual(self.clicks(), [("click", [280, 128, 100])])


class Refs(Served):
    async def test_a_write_by_ref_acts_on_the_node_of_that_ref(self):
        await self.tool("nodes")
        self.assertEqual(await self.tool("click", ref=2), (False, f"done. {SAME}"))
        self.assertEqual(self.clicks(), [("click", [280, 128, 100])])
        self.assertEqual(await self.tool("long_click", ref=1), (False, f"done. {SAME}"))
        self.assertEqual(self.clicks()[1], ("click", [280, 80, 1000]))
        self.assertEqual(
            await self.tool("set_text", ref=3, text="달걀"),
            (False, f"done. {SAME}"),
        )
        [typed] = [params for method, params in self.phone.calls if method == "setText"]
        self.assertEqual(
            (typed[0]["resourceId"], typed[1]), (f"{PACKAGE}:id/new_item", "달걀")
        )

    async def test_a_write_by_ref_sends_the_identity_of_its_node(self):
        await self.tool("nodes")
        self.phone.calls.clear()
        await self.tool("click", ref=2)
        [row] = [p[0] for m, p in self.phone.calls if m == "objInfoOfAllInstances"]
        [button] = row["childOrSiblingSelector"]
        self.assertEqual(
            (row["description"], row["resourceId"], row["className"]),
            ("둘째 줄", f"{PACKAGE}:id/row", "android.widget.LinearLayout"),
        )
        self.assertEqual(
            (button["text"], button["className"]), ("지우기", "android.widget.Button")
        )
        self.assertNotIn("instance", row | button)

    async def test_a_read_within_one_of_several_nodes_by_instance_gives_no_ref(self):
        row = {"resourceId": f"{PACKAGE}:id/row", "instance": 1}
        _, text = await self.tool("nodes", within=row)
        self.assertEqual(
            text.splitlines(), ["Screen NEW:", 'text "두부"', 'button "지우기"']
        )

    async def test_a_node_without_any_field_shows_no_ref(self):
        self.phone.answers[DUMP] = hierarchy(
            element("", clickable="true", bounds="[0,0][320,48]", **{"class": ""})
        )
        self.assertEqual(await self.tool("nodes"), (False, f"{READ}button"))

    async def test_a_screen_without_a_package_shows_no_refs(self):
        self.phone.answers[DUMP] = hierarchy(
            element(
                "Button",
                package="",
                text="다음",
                clickable="true",
                bounds="[0,0][320,48]",
            )
        )
        self.assertEqual(await self.tool("nodes"), (False, f'{READ}button "다음"'))

    async def test_a_ref_names_a_node_without_a_name_by_its_resource_id(self):
        self.phone.answers[DUMP] = SHOP
        await self.tool("nodes")
        error, _ = await self.tool("click", ref=2)
        self.assertFalse(error)
        self.assertEqual(self.clicks(), [("click", [248, 24, 100])])

    async def test_a_tap_never_lands_on_the_twin_of_a_node_without_a_ref(self):
        self.phone.answers[DUMP] = twins(2)
        _, text = await self.tool("nodes")
        self.assertEqual(text.splitlines()[1:], ['button "더 보기"'] * 2)
        self.phone.answers[DUMP] = twins(3)
        for ref in (1, 2):
            with self.subTest(ref=ref):
                error, text = await self.tool("click", ref=ref)
                self.assertTrue(error)
                self.assertIn("nodes", text)
        self.assertEqual(self.clicks(), [])

    async def test_a_row_named_by_its_texts_takes_the_first_text_only_it_holds(self):
        self.phone.answers[DUMP] = listed(
            item(0, "1개", "우유"), item(48, "1개", "두부"), item(96, "2개", "달걀")
        )
        _, text = await self.tool("nodes")
        self.assertEqual(
            text.splitlines()[1:],
            [
                'button "1개 우유" [1]',
                'button "1개 두부" [2]',
                'button "2개 달걀" [3]',
            ],
        )
        for ref, centre in ((2, [240, 72]), (3, [80, 120])):
            with self.subTest(ref=ref):
                await self.tool("nodes")
                error, _ = await self.tool("click", ref=ref)
                self.assertFalse(error)
                self.assertEqual(self.clicks()[-1], ("click", [*centre, 100]))

    async def test_a_row_ref_taps_only_a_text_whose_tap_the_row_receives(self):
        self.phone.answers[DUMP] = listed(
            element(
                "LinearLayout",
                element("TextView", text="숨은 글"),
                element("TextView", text="넘친 글", bounds="[0,0][320,200]"),
                element(
                    "FrameLayout",
                    element("TextView", text="담기", bounds="[240,0][320,48]"),
                    clickable="true",
                    bounds="[240,0][320,48]",
                ),
                element(
                    "TextView",
                    text="바로 사기",
                    clickable="true",
                    bounds="[160,0][240,48]",
                ),
                element("TextView", text="사과", bounds="[0,0][160,48]"),
                clickable="true",
                bounds="[0,0][320,48]",
            ),
            item(48, "배"),
        )
        _, text = await self.tool("nodes")
        self.assertEqual(text.splitlines()[1], 'button "넘친 글 사과" [1]')
        error, _ = await self.tool("click", ref=1)
        self.assertFalse(error)
        self.assertEqual(self.clicks(), [("click", [80, 24, 100])])

    async def test_a_row_without_a_text_only_it_holds_shows_no_ref(self):
        inner = element(
            "FrameLayout",
            element("TextView", text="담기", bounds="[0,48][320,96]"),
            clickable="true",
            bounds="[0,48][320,96]",
        )
        self.phone.answers[DUMP] = listed(
            item(0, "1개", "우유"),
            item(48, "1개", "우유"),
            element("LinearLayout", inner, clickable="true", bounds="[0,48][320,96]"),
        )
        _, text = await self.tool("nodes")
        self.assertEqual(
            text.splitlines()[1:4], ['button "1개 우유"', 'button "1개 우유"', "button"]
        )

    async def test_a_disabled_row_takes_no_ref_from_its_text(self):
        self.phone.answers[DUMP] = listed(
            item(0, "우유", enabled="false"), item(48, "두부", enabled="false")
        )
        _, text = await self.tool("nodes")
        self.assertEqual(
            text.splitlines()[1:], ['button "우유" disabled', 'button "두부" disabled']
        )

    async def test_a_textbox_takes_no_ref_from_a_text_inside_it(self):
        self.phone.answers[DUMP] = listed(
            *(
                element(
                    "EditText",
                    element("TextView", text=hint, bounds=f"[0,{top}][320,{top + 48}]"),
                    clickable="true",
                    bounds=f"[0,{top}][320,{top + 48}]",
                )
                for top, hint in ((0, "이름"), (48, "주소"))
            )
        )
        _, text = await self.tool("nodes")
        self.assertEqual(text.splitlines()[1:], ['textbox "이름"', 'textbox "주소"'])

    async def test_a_row_ref_whose_text_left_or_repeats_taps_nothing(self):
        self.phone.answers[DUMP] = listed(
            item(0, "1개", "우유"), item(48, "1개", "두부")
        )
        for dump, failure in (
            (listed(item(48, "1개", "두부")), "no_match"),
            (listed(item(0, "1개", "우유"), item(48, "1개", "우유")), "ambiguous"),
        ):
            with self.subTest(failure=failure):
                self.phone.answers[DUMP] = listed(
                    item(0, "1개", "우유"), item(48, "1개", "두부")
                )
                await self.tool("nodes")
                self.phone.answers[DUMP] = dump
                error, text = await self.tool("click", ref=1)
                self.assertTrue(error)
                self.assertIn(failure, text)
        self.assertEqual(self.clicks(), [])

    async def test_a_ref_keeps_its_number_while_a_read_shows_its_node(self):
        await self.tool("nodes")
        self.phone.answers[DUMP] = ADDED
        _, text = await self.tool("nodes")
        self.assertEqual(
            [line for line in text.splitlines() if "[" in line],
            [
                'button "지우기" [4]',
                'button "지우기" [1]',
                'button "지우기" [2]',
                "textbox [3] hint=new_item",
            ],
        )
        error, _ = await self.tool("click", ref=2)
        self.assertFalse(error)
        self.assertEqual(self.clicks(), [("click", [280, 176, 100])])

    async def test_a_ref_from_an_earlier_read_acts_on_its_node_by_identity(self):
        await self.tool("nodes")
        await self.tool("click", ref=3)
        self.phone.answers[DUMP] = ADDED
        error, _ = await self.tool("click", ref=2)
        self.assertFalse(error)
        self.assertEqual(self.clicks()[1:], [("click", [280, 176, 100])])

    async def test_a_ref_whose_node_left_the_screen_taps_nothing(self):
        await self.tool("nodes")
        self.phone.answers[DUMP] = LEFT
        error, text = await self.tool("click", ref=2)
        self.assertTrue(error)
        self.assertIn("no_match", text)
        self.assertEqual(self.clicks(), [])

    async def test_a_ref_taps_nothing_in_another_app_with_the_same_nodes(self):
        await self.tool("nodes")
        self.phone.answers[DUMP] = OTHER_APP
        error, text = await self.tool("click", ref=2)
        self.assertTrue(error)
        self.assertIn("no_match", text)
        self.assertEqual(self.clicks(), [])

    async def test_a_dropped_ref_says_to_read_again_and_its_number_stays_unused(self):
        self.enterContext(mock.patch.object(mcp, "REFS", 3))
        await self.tool("nodes")
        self.phone.answers[DUMP] = OTHER_SCREEN
        _, text = await self.tool("nodes")
        self.assertEqual(text, f'{READ}button "다음" [4]')
        error, text = await self.tool("click", ref=1)
        self.assertTrue(error)
        self.assertIn("nodes", text)
        self.assertEqual(self.clicks(), [])
        self.phone.answers[DUMP] = NOTES
        _, text = await self.tool("nodes")
        self.assertEqual(
            [line for line in text.splitlines() if "[" in line],
            ['button "지우기" [5]', 'button "지우기" [2]', "textbox [3] hint=new_item"],
        )

    async def test_a_ref_never_shown_acts_on_nothing(self):
        await self.tool("nodes", within={"description": "둘째 줄"})
        refs: list[dict[str, Any]] = [
            {"ref": 2},
            {"ref": 0},
            {"ref": "1"},
            {"ref": 1, **ROW},
        ]
        for arguments in refs:
            with self.subTest(arguments=arguments):
                error, text = await self.tool("click", **arguments)
                self.assertTrue(error)
        error, text = await self.tool("click", ref=2)
        self.assertIn("nodes", text)
        self.assertEqual(self.clicks(), [])
        error, _ = await self.tool("click", ref=1)
        self.assertFalse(error)
        self.assertEqual(self.clicks(), [("click", [280, 128, 100])])

    async def test_a_ref_needs_a_read_after_the_last_write(self):
        await self.tool("nodes")
        self.phone.fails.add("click")
        error, _ = await self.tool("click", ref=1)
        self.assertTrue(error)
        self.phone.fails.discard("click")
        error, text = await self.tool("click", ref=1)
        self.assertTrue(error)
        self.assertIn("nodes", text)
        self.assertEqual(len(self.clicks()), 1)


CHANGED = (
    "Screen NEW after it, at rest, as changes since screen GIVEN (- gone,"
    " + new; {} other lines unchanged):"
)
UNCHECKED = SHOP.replace('checked="true"', 'checked="false"')
OTHER_APP = NOTES.replace(f'package="{PACKAGE}"', 'package="org.example.other"')
WRITTEN = {"click", "setText", "pressKeyCode", "scrollTo", "am start"}


def texts(names: list[str]) -> str:
    return hierarchy(
        *(
            element("TextView", text=name, bounds=f"[0,{n}][320,{n + 1}]")
            for n, name in enumerate(names, 1)
        )
    )


def numbered(count: int, renamed: int) -> list[str]:
    return [f"{'칸' if n <= renamed else '줄'} {n}" for n in range(1, count + 1)]


class Deltas(Served):
    def after_write(self, dump: str) -> None:
        calls, start = self.phone.calls, len(self.phone.calls)

        class Answers(dict[str, Any]):
            def get(self, key: object, default: Any = None, /) -> Any:
                written = any(method in WRITTEN for method, _ in calls[start:])
                if key == DUMP and written:
                    return dump
                return super().get(key, default)

        self.phone.answers = Answers(self.phone.answers)

    async def test_a_write_that_changes_a_few_lines_shows_only_those(self):
        [switch] = [line for line in SHOP_LINES if line.startswith("switch")]
        ref = int(switch.split("[")[1].split("]")[0])
        self.phone.answers[DUMP] = SHOP
        await self.tool("nodes")
        self.after_write(UNCHECKED)
        self.assertEqual(
            await self.tool("click", ref=ref),
            (
                False,
                "\n".join(
                    (
                        f"done. {CHANGED.format(len(SHOP_LINES) - 1)}",
                        f"- {switch}",
                        f"+ {switch.removesuffix(' checked')}",
                    )
                ),
            ),
        )

    async def test_lines_that_a_write_adds_show_in_their_order(self):
        names = numbered(30, 0)
        self.phone.answers[DUMP] = texts(names)
        await self.tool("nodes")
        self.after_write(texts([*names[:10], "새 줄", "달걀", *names[10:]]))
        self.assertEqual(
            await self.tool("click", text="줄 1"),
            (
                False,
                "\n".join(
                    (
                        f"done. {CHANGED.format(30)}",
                        '+ text "새 줄"',
                        '+ text "달걀"',
                    )
                ),
            ),
        )

    async def test_changes_over_half_of_a_small_screen_with_their_head_show_it_whole(
        self,
    ):
        await self.tool("nodes")
        self.after_write(ADDED)
        self.assertEqual(
            await self.tool("click", ref=2),
            (False, "\n".join(("done. Screen NEW after it, at rest:", *ADDED_LINES))),
        )

    async def test_a_write_that_changes_nothing_says_so(self):
        await self.tool("nodes")
        self.assertEqual(await self.tool("click", ref=2), (False, f"done. {SAME}"))

    async def test_a_write_that_changes_over_half_shows_the_whole_screen(self):
        self.phone.answers[DUMP] = SHOP
        await self.tool("nodes")
        self.after_write(NOTES)
        error, text = await self.tool("click", ref=1)
        self.assertFalse(error)
        self.assertEqual(unnumbered(text), f"done. {unnumbered(AT_REST)}")

    async def test_a_write_that_brings_another_app_shows_the_whole_screen(self):
        await self.tool("nodes")
        self.after_write(OTHER_APP)
        error, text = await self.tool("click", ref=2)
        self.assertFalse(error)
        self.assertEqual(unnumbered(text), f"done. {unnumbered(AT_REST)}")
        self.assertEqual(re.findall(r"\[(\d+)\]", text), ["4", "5", "6"])

    async def test_a_write_after_a_read_within_a_node_shows_the_whole_screen(self):
        await self.tool("nodes", within={"description": "둘째 줄"})
        error, text = await self.tool("click", ref=1)
        self.assertFalse(error)
        self.assertEqual(unnumbered(text), f"done. {unnumbered(AT_REST)}")
        self.assertEqual(await self.tool("click", ref=1), (False, f"done. {SAME}"))

    async def test_a_write_after_a_wait_compares_with_the_screen_before_it(self):
        self.phone.answers[DUMP] = texts(numbered(30, 0))
        await self.tool("nodes")
        self.phone.answers[DUMP] = texts(numbered(30, 1))
        self.assertEqual(await self.tool("wait", text="칸 1"), (False, "present"))
        error, text = await self.tool("click", text="줄 2")
        self.assertFalse(error)
        self.assertTrue(text.startswith(f"done. {CHANGED.format(29)}"), text)

    async def test_a_write_compares_with_the_screen_it_names(self):
        self.phone.answers[DUMP] = texts(numbered(30, 0))
        await self.tool("nodes", talk="one")
        self.phone.answers[DUMP] = texts(numbered(30, 1))
        await self.tool("nodes", talk="other")
        await self.tool("nodes", talk="part", within={"text": "줄 2"})
        self.after_write(texts(numbered(30, 2)))
        error, text = await self.tool("click", talk="one", text="줄 3")
        self.assertFalse(error)
        self.assertEqual(
            text.splitlines(),
            [
                f"done. {CHANGED.format(28)}",
                '- text "줄 1"',
                '- text "줄 2"',
                '+ text "칸 1"',
                '+ text "칸 2"',
            ],
        )

    async def test_full_shows_the_whole_screen_after_a_write(self):
        self.phone.answers[DUMP] = SHOP
        await self.tool("nodes")
        self.after_write(UNCHECKED)
        error, text = await self.tool("click", text="알림", full=True)
        self.assertFalse(error)
        self.assertEqual(
            text.splitlines(),
            [
                "done. Screen NEW after it, at rest:",
                *(line.removesuffix(" checked") for line in SHOP_LINES),
            ],
        )
        self.assertEqual(await self.tool("press", key="back"), (False, f"done. {SAME}"))
        for arguments in ({"key": "back", "full": "yes"},):
            error, text = await self.tool("press", **arguments)
            self.assertTrue(error)
            self.assertIn("full", text)

    async def test_only_the_writes_take_full(self):
        tools = (await self.rpc("tools/list"))["result"]["tools"]
        self.assertEqual(
            {
                tool["name"]
                for tool in tools
                if "full" in tool["inputSchema"]["properties"]
            },
            WRITES,
        )

    async def test_a_write_after_a_read_cut_by_the_budget_shows_the_whole_screen(
        self,
    ):
        self.phone.answers[DUMP] = texts(numbered(1000, 0))
        _, read = await self.tool("nodes")
        self.assertIn("nodes within", read)
        self.after_write(texts(numbered(1000, 1)))
        error, text = await self.tool("click", text="줄 500")
        self.assertFalse(error)
        head, *shown = text.splitlines()
        self.assertEqual(head, "done. Screen NEW after it, at rest:")
        self.assertEqual(shown[0], 'text "칸 1"')
        self.assertTrue(any("nodes within" in line for line in shown), text)

    async def test_a_write_after_a_write_cut_by_the_budget_shows_the_whole_screen(
        self,
    ):
        self.phone.answers[DUMP] = texts(numbered(10, 0))
        await self.tool("nodes")
        self.after_write(texts(numbered(1000, 0)))
        _, cut = await self.tool("click", text="줄 5")
        self.assertIn("nodes within", cut)
        error, text = await self.tool("click", text="줄 5")
        self.assertFalse(error)
        self.assertEqual(text, cut)


class Screens(Served):
    async def lose(self, name: str, **arguments: Any) -> None:
        params = {"name": name, "arguments": arguments}
        body = json.dumps(
            {"jsonrpc": "2.0", "id": 0, "method": "tools/call", "params": params}
        ).encode()
        started = len(self.phone.log)
        _, writer = await asyncio.open_connection("127.0.0.1", self.port)
        writer.write(
            f"POST /mcp HTTP/1.1\r\nHost: test\r\nAuthorization: Bearer {TOKEN}\r\n"
            f"Content-Length: {len(body)}\r\n\r\n".encode()
            + body
        )
        await writer.drain()
        await self.until(lambda: "click" in self.phone.log[started:])
        writer.close()
        await writer.wait_closed()

    async def ended(self, tap: str) -> None:
        def recorded() -> bool:
            records = self.recorded.records("op")
            return any(r.get("ref") == tap for r in records)

        await self.until(recorded)

    async def test_a_retry_after_a_lost_answer_taps_nothing(self):
        await self.tool("nodes")
        self.phone.hold("click")
        await self.lose("click", screen=self.screens[""], **ROW)
        self.phone.release()
        await self.ended("alice:0")
        error, text = await self.tool("click", **ROW)
        self.assertTrue(error)
        self.assertIn("nodes", text)
        self.assertEqual(len(self.clicks()), 1)
        await self.tool("nodes")
        self.assertEqual(await self.tool("click", **ROW), (False, f"done. {SAME}"))
        self.assertEqual(len(self.clicks()), 2)

    async def test_a_retry_while_the_first_call_still_runs_taps_nothing(self):
        await self.tool("nodes")
        self.phone.hold("click")
        await self.lose("click", screen=self.screens[""], **ROW)
        retry = asyncio.create_task(self.tool("click", **ROW))
        await self.until(lambda: bool(self.owner.turns["phone"].waiting))
        self.phone.release()
        error, text = await retry
        self.assertTrue(error)
        self.assertIn("nodes", text)
        self.assertEqual(len(self.clicks()), 1)

    async def test_two_writes_on_one_screen_run_once(self):
        await self.tool("nodes")
        answers = await asyncio.gather(
            *(self.raw("click", screen=self.screens[""], **ROW) for _ in range(2))
        )
        self.assertEqual(sorted(error for error, _ in answers), [False, True])
        self.assertEqual(len(self.clicks()), 1)

    async def test_a_conversation_that_read_no_screen_writes_nothing(self):
        await self.tool("nodes", talk="one")
        writes: list[tuple[str, dict[str, Any]]] = [
            ("click", ROW),
            ("click", {"ref": 1}),
            ("long_click", ROW),
            ("set_text", {"ref": 3, "text": "달걀"}),
            ("scroll", {"container": LIST, **ROW}),
            ("swipe", {**LIST, "direction": "left"}),
            ("press", {"key": "back"}),
            ("app_start", {"package_name": PACKAGE}),
        ]
        for name, arguments in writes:
            with self.subTest(name=name):
                self.phone.calls.clear()
                error, text = await self.tool(name, talk="other", **arguments)
                self.assertTrue(error)
                self.assertIn("nodes", text)
                self.assertEqual(self.phone.calls, [])

    async def test_a_conversation_whose_screen_another_wrote_after_reads_again(self):
        await self.tool("nodes", talk="one")
        await self.tool("nodes", talk="other")
        error, _ = await self.tool("click", talk="one", **ROW)
        self.assertFalse(error)
        error, text = await self.tool("click", talk="other", **ROW)
        self.assertTrue(error)
        self.assertIn("changed", text)
        self.assertEqual(len(self.clicks()), 1)
        error, _ = await self.tool("click", talk="one", **ROW)
        self.assertFalse(error)

    async def test_a_wait_opens_no_way_to_write(self):
        self.assertEqual(await self.tool("wait", **ROW), (False, "present"))
        error, text = await self.tool("click", **ROW)
        self.assertTrue(error)
        self.assertIn("nodes", text)
        await self.tool("nodes")
        self.phone.fails.add("click")
        await self.tool("click", **ROW)
        self.phone.fails.discard("click")
        self.assertEqual(await self.tool("wait", **ROW), (False, "present"))
        error, text = await self.tool("click", **ROW)
        self.assertTrue(error)
        self.assertIn("nodes", text)
        self.assertEqual(len(self.clicks()), 1)

    async def test_a_name_that_is_not_of_a_shown_screen_writes_nothing(self):
        await self.tool("nodes")
        self.phone.calls.clear()
        for screen in ("", "zzzzzz", None, 1, ["x"], {"x": 1}):
            with self.subTest(screen=screen):
                error, text = await self.raw("click", screen=screen, **ROW)
                self.assertTrue(error)
                self.assertIn("nodes", text)
        self.assertEqual(self.phone.calls, [])

    async def test_a_screen_shown_to_another_client_writes_nothing(self):
        await self.tool("nodes")
        await self.tool("nodes", talk="bob", token=OTHER)
        screen = self.screens[""]
        error, text = await self.raw("click", token=OTHER, screen=screen, **ROW)
        self.assertTrue(error)
        self.assertIn("nodes", text)
        self.assertEqual(self.clicks(), [])
        error, _ = await self.tool("click", talk="bob", token=OTHER, **ROW)
        self.assertFalse(error)

    async def test_a_screen_from_before_a_restart_of_the_adapter_writes_nothing(self):
        await self.tool("nodes")
        server = await asyncio.to_thread(
            mcp.serve, "agent", ("127.0.0.1", 0), CLIENTS, self.socket
        )
        self.addCleanup(server.server_close)
        self.addCleanup(server.close)
        self.addCleanup(server.shutdown)
        self.port = server.server_address[1]
        await self.tool("nodes", talk="new")
        error, text = await self.tool("click", **ROW)
        self.assertTrue(error)
        self.assertIn("nodes", text)
        self.assertEqual(self.clicks(), [])
        self.assertNotEqual(self.screens[""], self.screens["new"])

    async def test_a_screen_dropped_from_the_table_writes_nothing(self):
        self.enterContext(mock.patch.object(mcp, "SCREENS", 2))
        for talk in ("first", "second", "third"):
            await self.tool("nodes", talk=talk)
        error, text = await self.tool("click", talk="first", **ROW)
        self.assertTrue(error)
        self.assertIn("nodes", text)
        self.assertEqual(self.clicks(), [])
        error, _ = await self.tool("click", talk="second", **ROW)
        self.assertFalse(error)

    async def test_every_write_requires_a_screen_and_no_other_tool_takes_one(self):
        for tool in (await self.rpc("tools/list"))["result"]["tools"]:
            with self.subTest(tool=tool["name"]):
                schema = tool["inputSchema"]
                writes = tool["name"] in WRITES
                self.assertEqual("screen" in schema["properties"], writes)
                self.assertEqual("screen" in schema.get("required", ()), writes)


class Tools(Served):
    async def test_each_tool_call_is_one_record_of_the_adapter_with_its_id(self):
        done = (False, f"done. {SAME}")
        await self.tool("nodes")
        self.assertEqual(await self.tool("click", **ROW), done)
        await self.tool("nodes")
        self.assertEqual(
            await self.tool(
                "set_text", className="android.widget.EditText", text="달걀"
            ),
            done,
        )
        await self.tool("nodes")
        self.assertEqual(await self.tool("press", key="back"), done)
        await self.tool("nodes")
        self.assertEqual(await self.tool("app_start", package_name=PACKAGE), done)
        error, text = await self.tool("wait", text="두부", timeout=0)
        self.assertEqual((error, text), (False, "present"))
        ops = [
            (record["op"], record["peer"], record.get("ref"))
            for record in self.recorded.records()
            if record.get("op")
        ]
        self.assertEqual(
            [op for op, _, _ in ops],
            [
                "hello",
                "screen.read",
                "input.tap",
                "screen.read",
                "input.text",
                "screen.read",
                "input.key",
                "screen.read",
                "app.start",
                "screen.wait",
            ],
        )
        self.assertEqual({peer for _, peer, _ in ops}, {"adapter:agent"})
        self.assertEqual(
            [ref for _, _, ref in ops[1:]], [f"alice:{n}" for n in range(1, 10)]
        )

    async def test_wait_idle_says_whether_the_screen_came_to_rest_and_is_no_read(self):
        for changing, said in ((False, "at rest"), (True, "still changing")):
            with self.subTest(changing=changing):
                self.phone.answers["waitForWindowUpdate"] = changing
                self.assertEqual(await self.tool("wait_idle", timeout=1), (False, said))
        error, text = await self.tool("click", **ROW)
        self.assertTrue(error)
        self.assertIn("nodes", text)
        waits = [r for r in self.recorded.records() if r.get("op") == "screen.wait"]
        self.assertEqual(
            [(r["args"], r["result"]) for r in waits],
            [
                ({"until": "idle", "timeout": 1}, "met"),
                ({"until": "idle", "timeout": 1}, "not met"),
            ],
        )

    async def test_a_write_shows_the_screen_after_it_and_counts_as_a_read(self):
        await self.tool("nodes")
        self.assertEqual(await self.tool("click", **ROW), (False, f"done. {SAME}"))
        self.assertEqual(await self.tool("press", key="back"), (False, f"done. {SAME}"))
        ops = [r for r in self.recorded.records("op") if r["op"] != "hello"]
        self.assertEqual(
            [r["op"] for r in ops], ["screen.read", "input.tap", "input.key"]
        )
        self.assertEqual([r["args"]["then"] for r in ops[1:]], ["read", "read"])
        self.assertEqual(ops[2]["args"]["seen"], ops[1]["args"]["seen"] + 1)

    async def test_a_screen_still_changing_after_a_write_says_so(self):
        self.enterContext(mock.patch("puppetroid.adapter.request.REST", 1))
        self.phone.answers["waitForWindowUpdate"] = True
        await self.tool("nodes")
        error, text = await self.tool("click", **ROW, full=True)
        self.assertFalse(error)
        self.assertEqual(
            text.splitlines()[0], "done. Screen NEW after it, still changing:"
        )
        self.assertEqual(text.splitlines()[1:], LINES)
        self.assertEqual(
            await self.tool("click", **ROW),
            (False, f"done. {SAME.replace('at rest', 'still changing')}"),
        )

    async def test_a_failed_write_shows_the_screen_and_counts_as_a_read(self):
        await self.tool("nodes")
        error, text = await self.tool("click", text="없는 줄")
        self.assertTrue(error)
        self.assertIn("no_match", text)
        self.assertTrue(text.endswith(AT_REST), text)
        self.assertEqual(await self.tool("click", **ROW), (False, f"done. {SAME}"))

    async def test_a_write_of_unknown_outcome_asks_for_a_read(self):
        await self.tool("nodes")
        self.phone.fails.add("click")
        error, text = await self.tool("click", **ROW)
        self.assertTrue(error)
        self.assertIn("unknown", text)
        self.phone.fails.discard("click")
        error, text = await self.tool("click", **ROW)
        self.assertTrue(error)
        self.assertIn("nodes", text)

    async def test_a_write_before_any_read_asks_for_one(self):
        error, text = await self.tool("click", **ROW)
        self.assertTrue(error)
        self.assertIn("nodes", text)
        self.assertEqual(self.clicks(), [])

    async def test_a_write_after_another_writer_says_to_read_again(self):
        await self.tool("nodes")
        holder = await self.leased()
        await holder.call("input.key", key="back")
        await holder.call("lease.close")
        self.phone.calls.clear()
        error, text = await self.tool("click", **ROW)
        self.assertTrue(error)
        self.assertIn("changed", text)
        self.assertIn("nodes", text)
        self.assertEqual(self.clicks(), [])
        await self.tool("nodes")
        self.assertEqual(await self.tool("click", **ROW), (False, f"done. {SAME}"))

    async def test_nobody_comes_between_two_calls_until_the_agent_is_done(self):
        held = {"devices": {"phone": {"holdIdle": 30}}}
        self.config.write_text(json.dumps(DECLARED | held))
        self.assertTrue(self.owner.load(), self.owner.config_error)
        await self.tool("nodes")
        other = await self.adapter()
        opens = self.start(other, "lease.open")
        self.assertEqual(await self.tool("click", **ROW), (False, f"done. {SAME}"))
        self.assertFalse(opens.done())
        for _ in range(2):
            self.assertEqual(
                await self.tool("done"), (False, "Others may use the phone now.")
            )
        self.assertTrue((await opens)["ok"])
        ops = [r for r in self.recorded.records() if r.get("op") == "screen.done"]
        self.assertEqual([r["result"] for r in ops], ["ok", "ok"])
        self.assertTrue(all(r["ref"].startswith("alice:") for r in ops))

    async def test_a_write_behind_a_known_popup_names_it_and_shows_the_screen(self):
        cover(self)
        await self.tool("nodes")
        error, text = await self.tool("click", **ROW)
        self.assertTrue(error)
        self.assertIn("notice", text)
        self.assertNotIn("another writer", text)
        self.assertTrue(unnumbered(text).endswith(unnumbered("\n".join(LINES))), text)
        self.assertEqual(self.clicks(), [CLOSE])
        error, text = await self.tool("click", **ROW)
        self.assertEqual((error, unnumbered(text)), (False, f"done. {SAME}"))
        self.assertEqual(self.clicks(), [CLOSE, WRITE])

    async def test_a_screen_too_large_for_the_answer_says_to_read_a_part(self):
        await self.tool("nodes")
        with mock.patch.object(socket_module, "MAX_RESPONSE", 1000):
            error, text = await self.tool("press", key="back")
        self.assertFalse(error)
        self.assertTrue(text.startswith("done."), text)
        self.assertIn("within", text)
        error, text = await self.tool("press", key="back")
        self.assertTrue(error)
        self.assertIn("nodes", text)

    async def test_a_selector_that_names_two_nodes_fails_and_taps_nothing(self):
        await self.tool("nodes")
        error, text = await self.tool("click", text="지우기")
        self.assertTrue(error)
        self.assertIn("ambiguous", text)
        self.assertEqual(self.clicks(), [])

    async def test_an_ambiguous_selector_lists_its_candidates_by_instance(self):
        await self.tool("nodes")
        _, text = await self.tool("click", text="지우기")
        candidates = [c for c in text.splitlines() if c.startswith("instance=")]
        self.assertEqual(len(candidates), 2)
        self.assertTrue(text.endswith(AT_REST), text)
        self.assertEqual(
            candidates,
            ['instance=0: button "지우기"', 'instance=1: button "지우기"'],
        )
        self.assertEqual(
            await self.tool("click", text="지우기", instance=1),
            (False, f"done. {SAME}"),
        )

    async def test_scroll_says_whether_the_node_came_into_view(self):
        self.phone.answers["scrollTo"] = True
        await self.tool("nodes")
        self.assertEqual(
            await self.tool("scroll", container=LIST, text="두부"),
            (False, f"in view. {SAME}"),
        )
        self.phone.answers["scrollTo"] = False
        self.assertEqual(
            await self.tool("scroll", container=LIST, text="없는 줄"),
            (False, f"not in view. {SAME}"),
        )
        scrolls = [r for r in self.recorded.records("op") if r["op"] == "screen.scroll"]
        self.assertEqual(len(scrolls), 2)
        self.assertTrue(all("seen" in r["args"] for r in scrolls))

    async def test_a_scroll_sideways_tells_the_server_so(self):
        self.phone.answers["scrollTo"] = True
        await self.tool("nodes")
        self.assertEqual(
            await self.tool(
                "scroll", container=LIST, text="두부", direction="horizontal"
            ),
            (False, f"in view. {SAME}"),
        )
        [vertical] = [p[2] for method, p in self.phone.calls if method == "scrollTo"]
        self.assertIs(vertical, False)
        [scroll] = [
            r for r in self.recorded.records("op") if r["op"] == "screen.scroll"
        ]
        self.assertEqual(scroll["args"]["direction"], "horizontal")

    async def test_swipe_goes_across_the_node_of_a_ref_or_a_selector(self):
        self.phone.answers["swipe"] = True
        await self.tool("nodes")
        self.assertEqual(
            await self.tool("swipe", ref=1, direction="left"),
            (False, f"done. {SAME}"),
        )
        self.assertEqual(
            await self.tool("swipe", **LIST, direction="up"),
            (False, f"done. {SAME}"),
        )
        swipes = [p for method, p in self.phone.calls if method == "swipe"]
        self.assertEqual(swipes, [[304, 80, 256, 80, 60], [160, 384, 160, 96, 60]])
        records = [r for r in self.recorded.records("op") if r["op"] == "input.swipe"]
        self.assertEqual([r["args"]["direction"] for r in records], ["left", "up"])
        self.assertTrue(all("seen" in r["args"] for r in records))

    async def test_a_swipe_needs_a_read_and_a_direction(self):
        self.phone.answers["swipe"] = True
        error, text = await self.tool("swipe", **LIST, direction="left")
        self.assertTrue(error)
        self.assertIn("nodes", text)
        await self.tool("nodes")
        error, text = await self.tool("swipe", **LIST)
        self.assertTrue(error)
        self.assertIn("direction", text)
        self.assertEqual([c for c in self.phone.calls if c[0] == "swipe"], [])

    async def test_a_scroll_is_a_write_that_asks_for_a_read_and_shows_one(self):
        self.phone.answers["scrollTo"] = True
        error, text = await self.tool("scroll", container=LIST, text="두부")
        self.assertTrue(error)
        self.assertIn("nodes", text)
        await self.tool("nodes")
        await self.tool("scroll", container=LIST, text="두부")
        self.assertEqual(await self.tool("click", **ROW), (False, f"done. {SAME}"))

    async def test_app_start_opens_a_link_in_the_app_named_or_alone(self):
        link = "puppetroid-test://open?a=1&b=2"
        for arguments, opened in (
            ({"url": link}, [link, None]),
            ({"url": link, "package_name": PACKAGE}, [link, PACKAGE]),
        ):
            with self.subTest(arguments=arguments):
                await self.tool("nodes")
                self.phone.calls.clear()
                self.assertEqual(
                    await self.tool("app_start", **arguments),
                    (False, f"done. {SAME}"),
                )
                self.assertEqual(self.phone.calls[1], ("am start", opened))

    async def test_app_start_without_a_package_or_a_link_starts_nothing(self):
        await self.tool("nodes")
        self.phone.calls.clear()
        for arguments in ({}, {"url": "file:///sdcard/a"}, {"url": 5}):
            with self.subTest(arguments=arguments):
                answer = await self.rpc(
                    "tools/call", name="app_start", arguments=arguments
                )
                self.assertTrue("error" in answer or answer["result"]["isError"])
        self.assertEqual(self.phone.calls, [])

    async def test_info_names_the_window_and_the_app_but_is_no_read(self):
        self.phone.answers["deviceInfo"] = INFO
        self.assertEqual(
            await self.tool("info"), (False, f"320x640, rotation 1, {PACKAGE} in front")
        )
        error, text = await self.tool("click", **ROW)
        self.assertTrue(error)
        self.assertIn("nodes", text)
        self.assertEqual(self.clicks(), [])

    async def test_a_selector_key_the_ops_lack_is_refused_before_any_op(self):
        await self.tool("nodes")
        answer = await self.rpc("tools/call", name="click", arguments={"label": "x"})
        self.assertTrue("error" in answer or answer["result"]["isError"])
        self.assertEqual(self.clicks(), [])


HIDDEN = (
    "an app is in front that you may not use, so nothing of it is shown. Go on"
    " from this screen with press and home, or with app_start and an app that you"
    " may use."
)
ELSEWHERE = "org.example.settings"
SECRET = "비밀 설정"


class Limited(Served):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        declared = json.loads(json.dumps(DECLARED))
        declared["adapters"]["agent"] = {
            "device": "phone",
            "user": "agent",
            "apps": [PACKAGE],
        }
        self.config.write_text(json.dumps(declared))
        self.assertTrue(self.owner.load(), self.owner.config_error)
        self.listed()

    def show(self, dump: str, package: str) -> None:
        self.phone.answers |= {
            DUMP: dump,
            "deviceInfo": INFO | {"currentPackageName": package},
        }

    def listed(self) -> None:
        self.show(NOTES, PACKAGE)

    def behind(self) -> None:
        button = element("Button", text=SECRET, package=ELSEWHERE, clickable="true")
        self.show(hierarchy(button), ELSEWHERE)

    async def test_an_agent_behind_another_app_goes_home_or_opens_one_of_its_own(self):
        self.behind()
        self.assertEqual(await self.tool("nodes"), (True, f"Screen NEW: {HIDDEN}"))
        self.assertEqual(
            await self.tool("press", key="home"),
            (False, f"done. Screen NEW after it: {HIDDEN}"),
        )
        launch = self.phone.launch

        def launched(package: str) -> Any:
            self.listed()
            return launch(package)

        self.owner.launch = lambda name, package: launched(package)
        self.assertEqual(
            await self.tool("app_start", package_name=PACKAGE),
            (False, f"done. {AT_REST}"),
        )

    async def test_no_tool_tells_of_another_app_or_touches_it(self):
        for name, arguments in (
            ("nodes", {}),
            ("nodes", {"within": ROW}),
            ("wait", {**ROW, "timeout": 0}),
            ("wait", {**ROW, "exists": False, "timeout": 0}),
            ("wait_idle", {"timeout": 1}),
            ("info", {}),
        ):
            self.behind()
            with self.subTest(tool=name, arguments=arguments):
                self.assertEqual(
                    await self.tool(name, **arguments), (True, f"Screen NEW: {HIDDEN}")
                )
        for name, arguments, op in (
            ("click", ROW, "input.tap"),
            ("set_text", {"className": "x", "text": "달걀"}, "input.text"),
            ("scroll", {"container": LIST, **ROW}, "screen.scroll"),
            ("swipe", {**LIST, "direction": "up"}, "input.swipe"),
            ("press", {"key": "back"}, "input.key"),
        ):
            with self.subTest(tool=name):
                self.assertEqual(
                    await self.tool(name, **arguments),
                    (
                        True,
                        f"{op} failed: outside_grant\nScreen NEW after it: {HIDDEN}",
                    ),
                )
        self.assertFalse(WRITTEN & {method for method, _ in self.phone.calls})

    async def test_a_refused_write_whose_screen_was_not_read_says_so(self):
        await self.tool("nodes")
        self.behind()
        self.phone.fails = {"waitForWindowUpdate"}
        error, text = await self.tool("press", key="back")
        self.assertTrue(error)
        self.assertEqual(
            text,
            "input.key failed: outside_grant\nThe screen after it was not read."
            " Read it with nodes before the next write.",
        )

    async def test_an_app_that_is_not_allowed_is_refused_with_those_that_are(self):
        await self.tool("nodes")
        for arguments in (
            {"package_name": ELSEWHERE},
            {"url": "https://example.org/a"},
        ):
            with self.subTest(arguments=arguments):
                error, text = await self.tool("app_start", **arguments)
                self.assertTrue(error)
                self.assertIn(f"may use only {PACKAGE}", text)

    async def test_the_screen_after_another_app_is_shown_whole(self):
        await self.tool("nodes")
        self.behind()
        await self.tool("press", key="home")
        self.listed()
        self.assertEqual(
            await self.tool("press", key="home"), (False, f"done. {AT_REST}")
        )


class Command(unittest.TestCase):
    def test_the_command_reads_its_address_and_its_clients(self):
        parser, _, shown = cli._parser()
        digest = "sha256:" + CLIENTS["alice"].hex()
        args = parser.parse_args(
            [
                "adapter-mcp",
                "agent",
                "--listen",
                "[::1]:7442",
                "--client",
                f"alice={digest}",
            ]
        )
        self.assertEqual(
            (args.adapter, args.listen, args.clients),
            ("agent", ("::1", 7442), [("alice", CLIENTS["alice"])]),
        )
        self.assertNotIn("adapter-mcp", shown)

    def test_a_client_without_a_hash_is_refused(self):
        parser, _, _ = cli._parser()
        for client in ("alice", "alice=sha256:00", "=sha256:" + "0" * 64):
            with (
                self.subTest(client=client),
                self.assertRaises(SystemExit),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                parser.parse_args(
                    [
                        "adapter-mcp",
                        "agent",
                        "--listen",
                        "127.0.0.1:1",
                        "--client",
                        client,
                    ]
                )
