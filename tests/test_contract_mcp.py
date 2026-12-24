import json
from pathlib import Path

from test_mcp import Served, envelope

CONTRACT = json.loads(
    (Path(__file__).resolve().parents[1] / "contract/public/mcp.json").read_text()
)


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
