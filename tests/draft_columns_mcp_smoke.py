"""Check draft column settings with temporary data. Do not start work."""
import asyncio
import os
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def request(client, name, board_id='default', **arguments):
    result = await client.call_tool(name, {'board_id':board_id, **arguments})
    assert not result.isError, result.content
    return result.structuredContent


async def main():
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as directory:
        params = StdioServerParameters(command=str(root / '.venv/bin/python'),
            args=['-B', str(root / 'plugin/webkanban/server.py')],
            env={**os.environ, 'WEBKANBAN_DATA_DIR':directory, 'WEBKANBAN_AUTO_SUMMARY':'0'})
        async with stdio_client(params) as (read, write), ClientSession(read, write) as client:
            await client.initialize()
            tools = {tool.name:tool for tool in (await client.list_tools()).tools}
            assert 'idea_column_id' in tools['settings.update'].inputSchema['properties']['set']['properties']
            board = await request(client, 'create_column', title='Plans')
            plans = next(column['id'] for column in board['columns'] if column['title'] == 'Plans')
            result = await request(client, 'settings.update', set={'idea_column_id':plans, 'auto_move':False})
            assert result['values']['idea_column_id'] == plans
            board = await request(client, 'delete_column', column_id='not_started', destination_id=plans)
            board = await request(client, 'create_idea', column_id=plans, text='Keep this plan.', project_id=None)
            idea = board['created_idea_id']
            assert board['cards'][0]['idea']['state'] == 'draft'
            assert board['cards'][0]['idea']['source_thread_id'] is None
            assert not board['cards'][0]['generation']['queued']
            other = await request(client, 'create_board', title='Other')
            assert other['settings']['idea_column_id'] == other['columns'][0]['id']
            invalid = await client.call_tool('settings.update', {'board_id':other['board_id'], 'set':{'idea_column_id':plans}})
            assert invalid.isError
            schema = await request(client, 'settings.read')
            assert plans in schema['schema']['properties']['idea_column_id']['enum']
        async with stdio_client(params) as (read, write), ClientSession(read, write) as client:
            await client.initialize()
            board = await request(client, 'read_board')
            assert board['settings']['idea_column_id'] == plans
            assert board['cards'][0]['thread_id'] == idea
            assert board['cards'][0]['idea']['text'] == 'Keep this plan.'
            assert board['cards'][0]['column_id'] == plans
            board = await request(client, 'delete_column', column_id=plans, destination_id='completed')
            assert board['settings']['idea_column_id'] is None
            assert board['cards'][0]['thread_id'] == idea
            rejected = await client.call_tool('create_idea', {'board_id':'default', 'column_id':'completed'})
            assert rejected.isError
            await request(client, 'settings.update', set={'idea_column_id':'completed'})
            board = await request(client, 'create_idea', column_id='completed')
            assert len(board['cards']) == 2
            assert all(card['idea']['source_thread_id'] is None for card in board['cards'])
    print('PASS: draft column schema, custom column, board isolation, restart, deletion, and new drafts. No work started.')


if __name__ == '__main__':
    asyncio.run(main())
