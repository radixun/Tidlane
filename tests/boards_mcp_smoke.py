"""Check board tools through MCP with temporary data."""
import asyncio
import tempfile
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT/'plugin/webkanban'

async def run(directory, expected=None):
    parameters = StdioServerParameters(command='sh',args=[str(PLUGIN/'start-server')],
        cwd=str(PLUGIN),env={'WEBKANBAN_DATA_DIR':directory,'WEBKANBAN_AUTO_SUMMARY':'0'})
    async with stdio_client(parameters) as (read,write), ClientSession(read,write) as client:
        await client.initialize()
        async def call(name,args=None):
            result=await client.call_tool(name,args or {})
            assert not result.isError,result.content
            return result.structuredContent
        tools={tool.name:tool for tool in (await client.list_tools()).tools}
        assert {'create_board','update_board','select_board'} <= set(tools)
        assert all('board_id' in tool.inputSchema['properties'] for tool in tools.values())
        board=await call('open_board')
        if expected:
            assert board['board_id']==expected
            assert board['boards'][1]['title']=='Management'
            assert board['compact_cards']
            print('PASS: selected board, name, icon, columns, and view survive an MCP process restart.')
            return
        assert board['board_id']=='default' and len(board['boards'])==1
        original=board['columns']
        board=await call('create_board',{'title':'Development','appearance':{'type':'emoji','value':'🛠️'}})
        custom=board['board_id']
        assert custom!='default' and not board['cards'] and len(board['columns'])==4
        assert set(c['id'] for c in original).isdisjoint(c['id'] for c in board['columns'])
        await call('set_compact_mode',{'board_id':custom,'enabled':True})
        board=await call('update_board',{'board_id':custom,'title':'Management','appearance':{'type':'icon','value':'book','color':'purple'}})
        assert board['boards'][1]['appearance']['svg']
        await call('select_board',{'board_id':'default'})
        custom_read=await call('read_board',{'board_id':custom})
        assert custom_read['board_id']==custom and custom_read['compact_cards']
        default_read=await call('read_board',{'board_id':'default'})
        assert default_read['columns']==original and not default_read['compact_cards']
        assert not (await call('read_board'))['compact_cards']
        for name,args in [('read_board',{'board_id':'missing'}),('update_column',{'board_id':custom,'column_id':'completed','title':'Wrong'}),('create_board',{'title':'','appearance':None})]:
            assert (await client.call_tool(name,args)).isError
        board=await call('select_board',{'board_id':custom})
        assert len(board['boards'])==2
        print('PASS: MCP board creation, native icon, selection, view isolation, explicit scope, and invalid input checks.')
        return custom

async def main():
    with tempfile.TemporaryDirectory() as directory:
        selected=await run(directory)
        await run(directory,selected)

if __name__=='__main__': asyncio.run(main())
