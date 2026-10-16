"""Check draft attachments through MCP validation. Do not start source work."""
import asyncio
import base64
import os
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main():
    root = Path(__file__).resolve().parents[1]
    plugin = Path(os.environ.get('WEBKANBAN_TEST_PLUGIN', root / 'plugin/webkanban'))
    # Stop before native admission. Use temporary board data for all writes.
    wrapper = f'''import sys, asyncio
sys.path.insert(0, {str(plugin)!r})
import server
async def blocked():
    raise ValueError("Native start blocked by this test.")
from kanban import native
native.preflight = blocked
asyncio.run(server.main())
'''
    with tempfile.TemporaryDirectory() as directory:
        params = StdioServerParameters(command=sys.executable,args=['-c',wrapper],env={**os.environ,'WEBKANBAN_DATA_DIR':directory,'WEBKANBAN_AUTO_SUMMARY':'0'})
        async with stdio_client(params) as (read,write), ClientSession(read,write) as client:
            await client.initialize()
            tools = {tool.name:tool for tool in (await client.list_tools()).tools}
            assert 'attachments' not in tools['set_auto_add'].inputSchema['properties']
            for files in [[],[{'name':'screen.png','type':'image/png','data':base64.b64encode(b'image data').decode()}]]:
                result = await client.call_tool('create_idea',{'board_id':'default','column_id':'not_started','text':'Read this image.','attachments':files})
                assert not result.isError, result.content
                idea_id = result.structuredContent['created_idea_id']
                args = {'board_id':'default','thread_id':idea_id,'column_id':'completed','idea':{'text':'Read this image.','project_id':None,'revision':0,'attachments':files}}
                result = await client.call_tool('move_card',args)
                assert not result.isError, result.content
                saved = next(c for c in result.structuredContent['cards'] if c['thread_id'] == idea_id)
                assert saved['idea']['attachments'] == files
                args['column_id'] = 'in_progress'
                result = await client.call_tool('move_card',args)
                assert result.isError and 'Native start blocked by this test.' in str(result.content), result.content
                bad = {**args,'idea':{**args['idea'],'attachments':[{'name':'missing data'}]}}
                result = await client.call_tool('move_card',bad)
                assert result.isError and 'validation error' in str(result.content).lower(), result.content
            result = await client.call_tool('set_auto_add',{'board_id':'default','mode':'off','project_id':None})
            assert not result.isError, result.content
    print('PASS: MCP draft drops with empty and saved attachments, invalid attachment rejection, and automatic additions. No source work started.')


if __name__ == '__main__':
    asyncio.run(main())
