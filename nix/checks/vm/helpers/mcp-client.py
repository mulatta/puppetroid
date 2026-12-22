import asyncio
import json
import sys
import time

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import MCPError


def show(step, **answer):
    print(
        json.dumps({"step": step, "time": time.time(), **answer}, ensure_ascii=False),
        flush=True,
    )


async def main():
    url, token, steps = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
    mode = sys.argv[4] if len(sys.argv) > 4 else "auto"
    headers = {"Authorization": f"Bearer {token}"}
    timeout = httpx2.Timeout(30.0, read=300.0)
    async with (
        httpx2.AsyncClient(headers=headers, timeout=timeout) as http,
        Client(streamable_http_client(url, http_client=http), mode=mode) as client,
    ):
        show("connected", version=client.protocol_version)
        for name, arguments in steps:
            if name == "sleep":
                await asyncio.sleep(arguments)
                continue
            if name == "list":
                listed = (await client.list_tools()).tools
                tools = {t.name: sorted(t.input_schema["properties"]) for t in listed}
                show("list", tools=tools)
                continue
            started = time.monotonic()
            try:
                result = await client.call_tool(name, arguments)
            except MCPError as e:
                show(name, error=str(e))
                continue
            show(
                name,
                isError=result.is_error,
                text=result.content[0].text,
                took=time.monotonic() - started,
            )


asyncio.run(main())
