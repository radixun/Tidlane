"""Check native command framing and process cleanup on macOS."""
import asyncio
import json
import os
import shutil
import struct
import tempfile
import unittest
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'plugin/webkanban'))
from kanban import native
from kanban.transcript import parse_lines


class NativeBridgeTests(unittest.IsolatedAsyncioTestCase):
    def test_native_work_is_present_in_card_summary_input(self):
        output='<codex_delegation>\n  <source_thread_id>board-host</source_thread_id>\n  <input>Use &lt;one&gt; &amp; keep this text.</input>\n</codex_delegation>'
        item={'type':'function_call_output','name':'send_message_to_thread','namespace':'codex_app','output':output}
        rows=[{'type':'session_meta','payload':{'id':'chat'}},
              {'type':'event_msg','payload':{'type':'task_started','turn_id':'turn'}},
              {'type':'response_item','payload':dict(item,name='unrelated_tool')},
              {'type':'response_item','payload':item},
              {'type':'event_msg','payload':{'type':'task_complete','turn_id':'turn'}}]
        summary=parse_lines(map(json.dumps,rows),'chat')['summary_input']
        self.assertEqual(summary['initial_requests'],['Use <one> & keep this text.'])
        self.assertEqual(summary['last_completed_turn']['messages'],[{'role':'user','text':'Use <one> & keep this text.'}])

    def test_late_response_cannot_break_the_next_command(self):
        buffered=b'{"id":"old","result":{"available":false}}\n{"id":"new","result":{"available":true}}\n'
        with patch('kanban.native._buffer',buffered), patch('kanban.native.os.write',side_effect=lambda fd,data:len(data)):
            self.assertEqual(native.exchange({'id':'new'}),{'available':True})

    async def test_metadata_alias_and_malformed_optional_turn_metadata(self):
        token=native.caller.set({'openai/thread_id':'board','x-codex-turn-metadata':'not-json'})
        try:
            with patch('kanban.native.request',return_value={'available':True}):
                self.assertEqual(await native.preflight(),{'threadId':'board','turnId':None})
        finally:
            native.caller.reset(token)

    async def test_cancelled_command_keeps_the_pipe_until_its_response_finishes(self):
        first_started=asyncio.Event();release=asyncio.Event();calls=[]
        async def exchange(request):
            calls.append(request['method'])
            if request['method']=='first':
                first_started.set();await release.wait()
            return {}
        async def to_thread(function, request):
            return await exchange(request)
        with patch.dict(os.environ,{'WEBKANBAN_NATIVE_BRIDGE':'1'}), patch('kanban.native.asyncio.to_thread',side_effect=to_thread), patch('kanban.native._lock',asyncio.Lock()):
            first=asyncio.create_task(native.request('first',{}))
            await asyncio.wait_for(first_started.wait(),2);first.cancel()
            second=asyncio.create_task(native.request('second',{}))
            await asyncio.sleep(.01)
            self.assertEqual(calls,['first'])
            release.set()
            with self.assertRaises(asyncio.CancelledError):await first
            await second
            self.assertEqual(calls,['first','second'])

    async def run_bridge(self, reject=False, state=False):
        with tempfile.TemporaryDirectory(prefix='tid-') as directory:
            root = Path(directory)
            shutil.copyfile(ROOT/'plugin/webkanban/native-bridge.cjs',root/'native-bridge.cjs')
            (root/'server.py').write_text('''import json,os
out=os.fdopen(3,'w'); source=os.fdopen(4)
results=[]
for request in [
 {'id':'check','method':'check','params':{}},
 {'id':'send','method':'send','params':{'threadId':'target','text':'Exact text: идея.','messageId':'saved-id','source':{'threadId':'board','turnId':'turn'}}}]:
 out.write(json.dumps(request)+'\\n');out.flush();results.append(json.loads(source.readline()))
print(json.dumps(results),flush=True)
''')
            if state:
                script=(root/'server.py').read_text().replace("'method':'send'", "'method':'state'")
                script=script.replace("'messageId':'saved-id',", "").replace(", 'turnId':'turn'", "").replace(",'turnId':'turn'", "")
                (root/'server.py').write_text(script)
            calls=[]
            async def handle(reader,writer):
                try:
                    size=struct.unpack('<I',await reader.readexactly(4))[0]
                    request=json.loads(await reader.readexactly(size));calls.append(request)
                    if request['method']=='tools/list':
                        result={'tools':[{'namespace':'codex_app','name':'send_message_to_thread'}]}
                    else:
                        receipt={'thread':{'id':'target','hostId':'local','status':{'type':'notLoaded'}}} if state else {'threadId':'target'}
                        result={'success':not reject,'contentItems':[{'type':'inputText','text':json.dumps(receipt)}]}
                    body=json.dumps({'jsonrpc':'2.0','id':request['id'],'result':result}).encode()
                    # Send fragmented frames to check buffering.
                    packet=struct.pack('<I',len(body))+body
                    writer.write(packet[:2]);await writer.drain()
                    await asyncio.sleep(.01)
                    writer.write(packet[2:]);await writer.drain()
                finally:
                    writer.close();await writer.wait_closed()
            socket=root/'socket'
            server=await asyncio.start_unix_server(handle,path=socket)
            process=None
            try:
                node=os.environ.get('CODEX_MCP_NODE_PATH') or shutil.which('node')
                process=await asyncio.create_subprocess_exec(node,str(root/'native-bridge.cjs'),os.sys.executable,
                    env={**os.environ,'CODEX_APP_TOOLS_PIPE_PATH':str(socket)},stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
                output,error=await asyncio.wait_for(process.communicate(),10)
                self.assertEqual(process.returncode,0,error.decode())
                return json.loads(output),calls
            finally:
                if process and process.returncode is None:
                    process.terminate();await asyncio.wait_for(process.wait(),5)
                server.close();await server.wait_closed()

    async def test_native_send_uses_one_saved_call_id_and_keeps_the_text(self):
        result,calls=await self.run_bridge()
        self.assertEqual(result,[{'id':'check','result':{'available':True}}, {'id':'send','result':{'threadId':'target'}}])
        self.assertEqual([call['method'] for call in calls],['tools/list','tools/list','tools/call'])
        params=next(call['params'] for call in calls if call['method']=='tools/call')
        self.assertEqual(params['arguments'],{'threadId':'target','hostId':'local','prompt':'Exact text: идея.'})
        self.assertEqual((params['threadId'],params['turnId'],params['callId']),('board','turn','saved-id'))
        self.assertEqual(params['tool'],'send_message_to_thread')

    async def test_failed_native_send_is_unconfirmed_and_is_not_repeated(self):
        result,calls=await self.run_bridge(reject=True)
        self.assertIn('unconfirmed',result[1]['error'])
        self.assertEqual(sum(call['method']=='tools/call' for call in calls),1)

    async def test_native_state_read_does_not_start_or_open_the_chat(self):
        result,calls=await self.run_bridge(state=True)
        self.assertEqual(result[-1]['result'],{'threadId':'target','status':'notLoaded'})
        request=next(call['params'] for call in calls if call['method']=='tools/call')
        self.assertEqual(request['tool'],'read_thread')
        self.assertNotIn('prompt',request['arguments'])
        self.assertEqual((request['callId'],request['turnId']),('send','mcp-turn-send'))
