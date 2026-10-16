"""Check installed plugin discovery through the Codex App Server."""

import asyncio
import hashlib
import json
import os
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugin/webkanban"))
from kanban.codex import RPC, inference_command


async def main():
    command = inference_command()
    command[command.index("features.plugins=false")] = "features.plugins=true"
    config_path = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))) / "config.toml"
    config = tomllib.loads(config_path.read_text())
    for name in config.get("plugins", {}):
        if name != "webkanban@webkanban-local":
            command.extend(["-c", "plugins." + json.dumps(name) + ".enabled=false"])
    process = await asyncio.create_subprocess_exec(
        *command, cwd=ROOT, stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, limit=16 * 1024 * 1024,
        env={**os.environ, 'WEBKANBAN_AUTO_SUMMARY':'0'},
    )

    async def send(text):
        process.stdin.write((text + "\n").encode())
        await process.stdin.drain()

    async def receive():
        line = await process.stdout.readline()
        if not line:
            raise RuntimeError("The test App Server stopped.")
        return line.decode()

    try:
        async with asyncio.timeout(90):
            rpc = RPC(send, receive)
            await rpc.initialize()
            plugin = (await rpc.call("plugin/read", {
                "marketplacePath": str(ROOT / ".agents/plugins/marketplace.json"),
                "pluginName": "webkanban",
            }))["plugin"]
            assert plugin["summary"]["installed"] and plugin["summary"]["enabled"]
            assert plugin['summary']['localVersion'] == json.loads((ROOT/'plugin/webkanban/plugin.json').read_text())['version']
            assert "webkanban" in plugin["mcpServers"], "The plugin loader did not find its MCP server."
            started = await rpc.call("thread/start", {
                "cwd": str(ROOT), "ephemeral": True, "approvalPolicy": "never", "sandbox": "read-only",
            })
            thread_id = started["thread"]["id"]
            status = await rpc.call("mcpServerStatus/list", {
                "threadId": thread_id, "serverName": "webkanban", "detail": "full",
            }, timeout=45)
            server = next(s for s in status["data"] if s["name"] == "webkanban")
            assert not server["toolsError"], server["toolsError"]
            assert {'create_board','update_board','select_board','add_chat','add_chats','add_all_chats','smart_add_chats','remove_chat','remove_cards','move_cards','create_column','rename_column','delete_column','move_card','set_card_color','set_cards_color','set_card_icon','update_card_settings','read_run_status','refresh_all','refresh_card','set_compact_mode','list_chats','set_column_lock','reorder_columns','update_column','set_column_hidden','sort_cards','list_column_icons','send_chat_message'} <= set(server['tools'])
            assert all('board_id' in tool['inputSchema']['properties'] for tool in server['tools'].values())
            assert {'list_projects','create_idea','update_idea','check_idea'} <= set(server['tools'])
            assert 'add_active_chats' in server['tools']
            assert 'prepare_chat' in server['tools']
            assert set(server['tools']['set_auto_add']['inputSchema']['required']) == {'mode','project_id'}
            assert server['tools']['prepare_chat']['annotations']['readOnlyHint']
            move_schema = server['tools']['move_card']['inputSchema']
            assert 'idea' in move_schema['properties'] and 'idea' not in move_schema['required']
            assert set(server['tools']['update_idea']['inputSchema']['required']) == {'thread_id','text','project_id','revision'}
            assert set(server['tools']['create_idea']['inputSchema']['required']) == {'column_id'}
            assert {'text','project_id'} <= set(server['tools']['create_idea']['inputSchema']['properties'])
            tool = server["tools"]["open_board"]
            assert tool["_meta"]["openai/ui"]["entrypoints"][0]["type"] == "global"
            assert tool["_meta"]["openai/ui"]["entrypoints"][0]["header"]["enabled"] is False
            resource_uri = tool["_meta"]["ui"]["resourceUri"]
            assert resource_uri != "ui://webkanban/board", "The UI resource must identify its content."
            for entry in server['tools'].values():
                reference = entry.get('_meta', {}).get('ui', {}).get('resourceUri')
                assert reference is None or reference == resource_uri
            assert {'idea_column_id','running_column_id','completed_column_id'} <= set(server['tools']['settings.update']['inputSchema']['properties']['set']['properties'])
            assert 'auto_add' in server['tools']['settings.update']['inputSchema']['properties']
            card_schema = server['tools']['update_card_settings']['inputSchema']
            assert 'title' in card_schema['properties'] and 'title' not in card_schema['required']
            send_schema = server['tools']['send_chat_message']['inputSchema']
            assert set(send_schema['required']) == {'thread_id','text','submission_id'}
            assert {'prepare_chat_message','check_chat_message','acknowledge_chat_message'} <= set(server['tools'])
            assert {'model','effort','fast'} <= set(send_schema['properties'])
            resource = await rpc.call("mcpServer/resource/read", {
                "threadId": thread_id, "server": "webkanban", "uri": resource_uri,
            })
            assert resource["contents"][0]["mimeType"] == "text/html;profile=mcp-app"
            html = resource["contents"][0]["text"]
            version = json.loads((ROOT / 'plugin/webkanban/plugin.json').read_text())['version']
            assert json.dumps(version) in html, "Build the UI after you set the plugin version."
            assert resource_uri == f"ui://webkanban/board/{hashlib.sha256(html.encode()).hexdigest()}.html"
            icons = await rpc.call("mcpServer/tool/call", {
                "threadId": thread_id, "server": "webkanban", "tool": "list_column_icons", "arguments": {},
            })
            assert not icons.get("isError"), icons
            assert icons["structuredContent"]["icons"]
            assert any(icon["id"] == "merged" for icon in icons["structuredContent"]["git"])
            print("PASS: installed plugin loader, MCP startup, board tools, explicit board scope, global entrypoint, HTML resource, and icon tool call. No card reads or mutations.")
    finally:
        if process.returncode is None:
            process.terminate()
        try:
            await asyncio.wait_for(process.wait(), 5)
        except TimeoutError:
            process.kill()
            await process.wait()


if __name__ == "__main__":
    asyncio.run(main())
