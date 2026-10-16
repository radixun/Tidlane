"""Check summary language, attachment admission, and attention evidence."""
import base64
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'plugin/webkanban'))
from kanban.attachments import prepare_attachments
from kanban.pull_requests import PullRequests
from kanban.store import Store
from kanban.service import Service
from kanban.transcript import parse_lines
import test_card_actions as fixtures

class DataTests(unittest.TestCase):
    def test_language_persists_and_invalidates_summary_key(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'board.sqlite3'
            store=Store(path)
            source={'initial_requests':['Task'],'last_completed_turn':None}
            first=Service.summary_key('chat',source,store.settings())
            store.settings({'language':'ru'})
            self.assertEqual(Store(path).settings()['language'],'ru')
            self.assertNotEqual(first,Service.summary_key('chat',source,store.settings()))

    def test_attachment_names_cannot_escape_and_bytes_are_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            data=b'file contents'
            result=prepare_attachments([{'name':'../../note.txt','type':'text/plain','data':base64.b64encode(data).decode()}],Path(directory))
            files=list(Path(directory).glob('attachments/*/*'))
            self.assertEqual(len(files),1)
            self.assertEqual(files[0].read_bytes(),data)
            self.assertEqual(result[0]['type'],'text')
            self.assertIn(str(files[0]),result[0]['text'])

    def test_invalid_batch_writes_no_files(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                prepare_attachments([{'name':'ok','type':'text/plain','data':'YQ=='},{'name':'bad','type':'text/plain','data':'!'}],Path(directory))
            self.assertEqual(list(Path(directory).iterdir()),[])

    def test_pr_check_colors_and_merged_state(self):
        for values, expected in [(['SUCCESS'],'success'),(['SUCCESS','PENDING'],'pending'),(['PENDING','FAILURE'],'failure'),([], 'unknown')]:
            result=PullRequests.normalize({'state':'OPEN','statusCheckRollup':[{'state':value} for value in values]})
            self.assertEqual(result['checks'],expected)
        self.assertEqual(PullRequests.normalize({'state':'MERGED'})['state'],'merged')

    def test_question_attention_requires_a_request_and_clears_on_reply(self):
        rows=[{'type':'session_meta','payload':{'id':'chat'}}, {'type':'event_msg','payload':{'type':'task_started','turn_id':'turn'}}, {'type':'response_item','payload':{'type':'function_call','name':'request_user_input_async','call_id':'q'}}, {'type':'response_item','payload':{'type':'function_call_output','call_id':'q','output':'Shown'}}, {'type':'event_msg','payload':{'type':'task_complete','turn_id':'turn'}}]
        parse=lambda:parse_lines(map(json.dumps,rows),'chat')
        self.assertTrue(parse()['needs_input'])
        rows.extend([{'type':'event_msg','payload':{'type':'task_started','turn_id':'continued'}}, {'type':'response_item','payload':{'type':'message','role':'user','content':[{'type':'input_text','text':'<environment_context>Host data</environment_context>'}]}}])
        self.assertTrue(parse()['needs_input'])
        rows.append({'type':'response_item','payload':{'type':'message','role':'user','content':[{'type':'input_text','text':'Yes'}]}})
        self.assertFalse(parse()['needs_input'])

class SendTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=fixtures.CardActionsTests.asyncSetUp
    asyncTearDown=fixtures.CardActionsTests.asyncTearDown
    async def test_attachment_only_message_uses_one_queue_request(self):
        self.service.archived_chats=AsyncMock(return_value=set())
        self.service.board=AsyncMock(return_value={'cards':[]})
        self.rpc.call.return_value={'queuedSubmission':{'id':'queued'}}
        await self.service.send_message('source','',attachments=[{'name':'screen.png','type':'image/png','data':'aW1hZ2U='}])
        self.assertEqual(self.rpc.call.await_count,1)
        name,args=self.rpc.call.call_args.args
        self.assertEqual(name,'thread/queue/add')
        self.assertEqual(args['input'][0]['type'],'localImage')
        self.assertTrue(Path(args['input'][0]['path']).is_file())

    async def test_invalid_language_keeps_previous_setting(self):
        self.service.validate_model=AsyncMock()
        with self.assertRaises(ValueError):await self.service.settings(language='invalid')
        self.assertEqual(self.service.values()['language'],'en')

class PRTests(unittest.IsolatedAsyncioTestCase):
    async def test_slow_pr_read_does_not_delay_board_and_close_cancels_it(self):
        import asyncio
        from unittest.mock import Mock
        icons=Mock();icons.get.return_value='<svg />'
        adapter=PullRequests(icons)
        url='https://github.com/example/example/pull/938742'
        adapter.cache.pop(url,None)
        rpc=AsyncMock();rpc.call.return_value={'data':[{'attachmentType':'pull_request','payload':{'url':url}}]}
        gate=asyncio.Event()
        async def slow(_):await gate.wait()
        adapter.status=slow
        result=await asyncio.wait_for(adapter.read('chat',rpc),.2)
        self.assertEqual(result[0]['checks'],'unknown')
        await adapter.close()
        self.assertEqual(adapter.jobs,{})
