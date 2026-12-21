import json
from pathlib import Path

from test_mcp import Served

CONTRACT = json.loads(
    (Path(__file__).resolve().parents[1] / "contract" / "mcp.json").read_text()
)


class Tools(Served):
    async def test_the_adapter_lists_the_tools_the_contract_lists(self):
        listed = (await self.rpc("tools/list"))["result"]
        self.assertEqual(listed, CONTRACT)
