"""Check idea tools and persistence with temporary data. Do not start work."""
import asyncio
import os
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def request(client,name,**arguments):
    result = await client.call_tool(name,{'board_id':'default',**arguments})
    assert not result.isError, result.content
    return result.structuredContent


async def main():
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as directory:
        params = StdioServerParameters(command=str(root/'.venv/bin/python'),args=['-B',str(root/'plugin/webkanban/server.py')],
            env={**os.environ,'WEBKANBAN_DATA_DIR':directory,'WEBKANBAN_AUTO_SUMMARY':'0'})
        async with stdio_client(params) as (read,write), ClientSession(read,write) as client:
            await client.initialize()
            projects = (await request(client,'list_projects'))['projects']
            assert projects and all(p['roots'] for p in projects)
            board = await request(client,'create_idea',column_id='not_started')
            idea_id = board['created_idea_id']
            assert board['cards'][0]['idea']['text'] == ''
            board = await request(client,'update_idea',thread_id=idea_id,text='A saved idea.\nИдея для проекта.',project_id=projects[0]['id'],revision=0)
            saved = board['cards'][0]['idea']
            assert saved['state'] == 'draft' and saved['source_thread_id'] is None
            board = await request(client,'create_idea',column_id='not_started',text='An idea for Recents.',project_id=None)
            projectless_id = board['created_idea_id']
            projectless = next(c['idea'] for c in board['cards'] if c['thread_id'] == projectless_id)
            assert projectless['text'] == 'An idea for Recents.' and projectless['project_id'] is None
            board = await request(client,'refresh_all')
            assert not board['cards'][0]['generation']['queued']
        async with stdio_client(params) as (read,write), ClientSession(read,write) as client:
            await client.initialize()
            board = await request(client,'read_board')
            assert board['cards'][0]['idea'] == saved
            assert next(c['idea'] for c in board['cards'] if c['thread_id'] == projectless_id) == projectless
            board = await request(client,'remove_chat',thread_id=idea_id)
            board = await request(client,'remove_chat',thread_id=projectless_id)
            assert board['cards'] == []
    print('PASS: idea creation, project list, saved text, summary exclusion, process restart, and removal. No work started.')


if __name__ == '__main__': asyncio.run(main())
