"""Check automatic additions with temporary boards and owned test chats."""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT/'plugin/webkanban'
sys.path.insert(0,str(ROOT/'plugin/webkanban'))
from kanban.codex import reader


async def call(client,name,board='default',**arguments):
    result = await client.call_tool(name,{'board_id':board,**arguments})
    assert not result.isError,result.content
    return result.structuredContent


async def wait_card(client,board,tid):
    async with asyncio.timeout(20):
        while True:
            result = await call(client,'read_board',board)
            if any(card['thread_id'] == tid for card in result['cards']):
                return result
            await asyncio.sleep(1)


async def start_chat(rpc,project=None):
    thread = (await rpc.call('thread/start',{'cwd':str(Path.home()),'projectId':project,
        'ephemeral':False,'historyMode':'legacy','model':'gpt-6-luna','serviceTier':'default','sandbox':'read-only',
        'approvalPolicy':'never','baseInstructions':'Use no tools. Reply only to the test request.',
        'config':{'model_reasoning_effort':'low'}}))['thread']
    return thread['id']


async def run_chat(rpc,tid):
    await rpc.call('turn/start',{'threadId':tid,'model':'gpt-6-luna','effort':'low','serviceTier':'default',
        'input':[{'type':'text','text':'Use no tools. Do not change files. Do not create agents. Reply only: AUTO_ADD_OK'}]})
    async with asyncio.timeout(45):
        while True:
            thread = (await rpc.call('thread/read',{'threadId':tid,'includeTurns':True}))['thread']
            if thread['turns'] and thread['turns'][-1]['status'] == 'completed':
                return
            await asyncio.sleep(1)


async def main():
    owned = []
    with tempfile.TemporaryDirectory() as directory:
        params = StdioServerParameters(command='sh',args=[str(PLUGIN/'start-server')],
            env={**os.environ,'WEBKANBAN_DATA_DIR':directory,'WEBKANBAN_AUTO_SUMMARY':'0'})
        async with reader() as rpc:
            try:
                async with stdio_client(params) as (read,write), ClientSession(read,write) as client:
                    await client.initialize()
                    tools = {t.name:t for t in (await client.list_tools()).tools}
                    assert set(tools['set_auto_add'].inputSchema['required']) == {'mode','project_id'}
                    projects = (await call(client,'list_projects'))['projects']
                    project = next(p for p in projects if str(ROOT) in p['roots'])
                    board = await call(client,'set_auto_add',mode='all',project_id=None)
                    assert not board['cards'] and board['auto_add']['mode'] == 'all'
                    other = (await call(client,'create_board',title='Auto Add Test'))['board_id']
                    await call(client,'set_auto_add',other,mode='project',project_id=project['id'])
                    tid = await start_chat(rpc,project['id']); owned.append(tid)
                    await run_chat(rpc,tid)
                    await wait_card(client,'default',tid)
                    await wait_card(client,other,tid)
                    # The custom board is active; the default board must still receive the chat.
                    await call(client,'remove_chat',thread_id=tid)
                    print('PASS: native catalog, project filter, inactive board, and background additions.',flush=True)
                async with stdio_client(params) as (read,write), ClientSession(read,write) as client:
                    await client.initialize()
                    board = await call(client,'read_board')
                    assert board['auto_add']['mode'] == 'all'
                    assert not any(c['thread_id'] == tid for c in board['cards'])
                    projectless = await start_chat(rpc)
                    owned.append(projectless)
                    await run_chat(rpc,projectless)
                    board = await wait_card(client,'default',projectless)
                    assert len(board['cards']) == 1
                    other_read = await call(client,'read_board',other)
                    assert {c['thread_id'] for c in other_read['cards']} == {tid}
                    assert other_read['auto_add']['project_id'] == project['id']
                    await call(client,'set_auto_add',mode='off',project_id=None)
                    print('PASS: restart persistence, removed-card exclusion, all-chat mode, and project separation.',flush=True)
                for tid in owned:
                    thread = (await rpc.call('thread/read',{'threadId':tid,'includeTurns':True}))['thread']
                    assert len(thread['turns']) == 1,'Automatic additions must not start another turn.'
            finally:
                for tid in owned:
                    thread = (await rpc.call('thread/read',{'threadId':tid,'includeTurns':True}))['thread']
                    for turn in thread['turns']:
                        if turn['status'] == 'inProgress':
                            await rpc.call('turn/interrupt',{'threadId':tid,'turnId':turn['id']})
                    await rpc.call('thread/delete',{'threadId':tid})
                    rpc.subscriptions.discard(tid)
                print('Owned test chats deleted.',flush=True)


if __name__ == '__main__':
    asyncio.run(main())
