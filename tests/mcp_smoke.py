"""Check the installed server without starting a summary run."""

import asyncio
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main():
    root = Path(__file__).resolve().parents[1]
    plugin = Path(sys.argv[1]) if len(sys.argv) > 1 else root / "plugin/webkanban"
    parameters = StdioServerParameters(command=str(root / ".venv/bin/python"), args=[str(plugin / "server.py")], cwd=str(plugin))
    async with stdio_client(parameters) as (read, write):
        async with ClientSession(read, write) as client:
            initialization = await client.initialize()
            assert "openai/settings" in initialization.capabilities.experimental
            tools = await client.list_tools()
            board_tool = next(t for t in tools.tools if t.name == "open_board")
            assert board_tool.meta["openai/ui"]["entrypoints"][0]["type"] == "global"
            resource = await client.read_resource(board_tool.meta["ui"]["resourceUri"])
            assert resource.contents[0].mimeType == "text/html;profile=mcp-app"
            assert resource.contents[0].meta["openai/ui"]["preferredDisplayMode"] == "fullscreen"
            board = await client.call_tool("open_board", {})
            assert not board.isError, board.content
            card = board.structuredContent["card"]
            assert card and card["url"] == "codex://threads/" + card["thread_id"]
            assert card["run"]["source"] == "local_transcript"
            assert card["goal"]["available"], "Goal read is unavailable."
            settings = await client.call_tool("settings.read", {})
            assert not settings.isError
            assert card["summary"] and card["summary"]["model"] in settings.structuredContent["schema"]["properties"]["model"]["enum"]
            print("PASS: MCP startup, global entrypoint, HTML resource, card, goal read, model settings, and saved summary.")


if __name__ == "__main__":
    asyncio.run(main())
