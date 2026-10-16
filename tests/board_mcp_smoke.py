"""Check board tools with temporary data and no summary inference."""

import asyncio
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugin/webkanban'))
from kanban.store import Store
from kanban.service import Service


async def main():
    selected = Store().cards()
    assert selected, 'Select a real local chat before this check.'
    thread_id = selected[0]['thread_id']
    with tempfile.TemporaryDirectory() as directory:
        parameters = StdioServerParameters(command='sh',args=[str(ROOT/'plugin/webkanban/start-server')],
            cwd=str(ROOT/'plugin/webkanban'),env={'WEBKANBAN_DATA_DIR':directory,'WEBKANBAN_AUTO_SUMMARY':'0'})
        async with stdio_client(parameters) as (read, write):
            async with ClientSession(read, write) as client:
                await client.initialize()
                async def call(name,args=None):
                    result=await client.call_tool(name,args or {})
                    assert not result.isError, result.content
                    return result.structuredContent
                board=await call('read_board')
                assert not board['cards'] and len(board['columns'])==4
                catalog=await call('list_chats')
                assert any(c['thread_id']==thread_id for c in catalog['chats'])
                assert not (await call('read_board'))['cards']
                board=await call('add_chats',{'thread_ids':[thread_id]})
                assert board['addition']['added']==1
                board=await call('add_chats',{'thread_ids':[thread_id]})
                assert board['addition']['added']==0 and board['addition']['existing']==1
                assert len(board['cards'])==1
                values=(await call('settings.update',{'set':{'auto_move':False,'fast':False}}))['values']
                assert values['fast'] is False
                assert (await call('settings.read'))['values']['fast'] is False
                values=(await call('settings.update',{'set':{'running_column_id':'completed','completed_column_id':'in_progress'}}))['values']
                assert values['running_column_id']=='completed'
                assert (await call('read_run_status'))['board_id']=='default'
                board=await call('update_card_settings',{'thread_id':thread_id,'column_id':'not_started','color':12,'appearance':{'type':'emoji','value':'🎯'}})
                assert board['cards'][0]['color']==12 and board['cards'][0]['appearance']['value']=='🎯'
                icons=await call('list_column_icons')
                assert len(icons['icons'])==30 and len(icons['git'])==8
                board=await call('update_column',{'column_id':'completed','title':'Done','appearance':{'type':'icon','value':'function','color':'green'}})
                column=next(c for c in board['columns'] if c['id']=='completed')
                assert column['title']=='Done' and column['kind']=='completed' and column['appearance']['svg']
                board=await call('set_column_hidden',{'column_id':'completed','hidden':True})
                assert next(c for c in board['columns'] if c['id']=='completed')['hidden']
                await call('set_column_hidden',{'column_id':'completed','hidden':False})
                await call('sort_cards',{'direction':'newest_first'})
                await call('sort_cards',{'direction':'newest_last'})
                board=await call('create_column',{'title':'Review','appearance':{'type':'git','value':'merged'}})
                column_id=board['columns'][-1]['id']
                board=await call('move_card',{'thread_id':thread_id,'column_id':column_id,'before_id':None})
                assert board['cards'][0]['column_id']==column_id
                board=await call('set_card_color',{'thread_id':thread_id,'color':19})
                assert board['cards'][0]['color']==19
                board=await call('rename_column',{'column_id':column_id,'title':'User Review'})
                assert board['columns'][-1]['title']=='User Review'
                board=await call('delete_column',{'column_id':column_id})
                assert board['cards'][0]['column_id']=='not_started' and len(board['columns'])==4
                board=await call('delete_column',{'column_id':'closed','destination_id':'not_started'})
                assert len(board['columns'])==3 and not any(c['id']=='closed' for c in board['columns'])
                assert len((await call('read_board'))['columns'])==3
                ids=[c['id'] for c in board['columns']]
                blocked=await client.call_tool('reorder_columns',{'column_ids':ids[::-1]})
                assert blocked.isError
                await call('set_column_lock',{'locked':False})
                board=await call('reorder_columns',{'column_ids':ids[::-1]})
                assert [c['id'] for c in board['columns']]==ids[::-1]
                board=await call('set_column_lock',{'locked':True})
                assert board['columns_locked']
                blocked=await client.call_tool('reorder_columns',{'column_ids':ids})
                assert blocked.isError
                board=await call('remove_chat',{'thread_id':thread_id})
                assert not board['cards']
                check = Service(Store(Path(directory)/'board.sqlite3'),auto_summary=False)
                try:
                    source = await check.source(thread_id)
                    started = source[2].get('last_run_started_at')
                    stamp = datetime.fromisoformat(started.replace('Z','+00:00')).timestamp() if started else None
                finally:
                    await check.close()
                cutoff = time.time() - 86400
                board=await call('smart_add_chats')
                expected = stamp is not None and cutoff <= stamp <= time.time()
                assert any(c['thread_id']==thread_id for c in board['cards']) == expected, 'Use the saved run start; a saved card can be older than 24 hours.'
                recent=len(board['cards'])
                board=await call('add_all_chats')
                present = {c['thread_id'] for c in board['cards']}
                expected_ids = {c['thread_id'] for c in catalog['chats']}
                assert present <= expected_ids, 'Bulk addition returned a chat outside the catalog.'
                assert len(expected_ids - present) == board['addition']['unavailable'], board['addition']
                board=await call('add_all_chats')
                assert board['addition']['added']==0
                print(f'PASS: recent chats={recent}; all chats={len(board["cards"])}; repeated bulk add has no duplicates.')
    assert any(c['thread_id']==thread_id for c in Store().cards()), 'The real board changed.'
    print('PASS: real MCP chat catalog, explicit add, column lock and order, settings, column actions, card movement, and removal. Temporary data only; no inference.')


if __name__=='__main__':asyncio.run(main())
