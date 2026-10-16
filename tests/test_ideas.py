"""Check saved ideas and one-time chat starts."""
import asyncio
import sys
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'plugin/webkanban'))
from kanban.codex import RPCError
from kanban.service import Service
from kanban.store import Store


class IdeaTests(unittest.IsolatedAsyncioTestCase):
    async def test_saved_screenshot_reaches_native_start(self):
        import base64
        files = [{'name':'screen.png','type':'image/png','data':base64.b64encode(b'screenshot bytes').decode()}]
        self.store.update_idea(self.id,'Read the image.',None,0,files)
        reopened = Store(self.path)
        self.assertEqual(__import__('json').loads(reopened.idea(self.id)['attachments']),files)
        await self.service.move_card(self.id,'in_progress')
        text = self.native_admit.call_args.args[1]
        path = text.split('Attached image: ')[1].split('\n')[0]
        self.assertEqual(Path(path).read_bytes(),b'screenshot bytes')
        await self.service.move_card(self.id,'in_progress')
        self.assertEqual(self.native_admit.call_count,1)

    async def test_invalid_screenshot_keeps_saved_draft(self):
        with self.assertRaises(ValueError):
            self.store.update_idea(self.id,'Changed',None,0,[{'name':'bad.png','type':'image/png','data':'!'}])
        self.assertEqual(self.store.idea(self.id)['text'],'')
        self.assertEqual(self.store.idea(self.id)['revision'],0)

    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)/'board.sqlite3'
        self.service = Service(Store(self.path),auto_summary=False)
        self.store = self.service.store
        self.id = self.store.create_idea('not_started')
        self.project = {'id':'project','name':'Project','roots':[{'path':self.temp.name}],'metadata':{}}
        self.calls = []
        self.queue_error = None
        self.start_error = None
        self.release_status = 'notLoaded'
        self.queued = []
        self.thread = {'id':'new-chat','projectId':'project','cwd':self.temp.name,'name':'Idea Work','status':{'type':'idle'}}
        async def call(method, params):
            self.calls.append((method,params))
            if method == 'project/list': return {'data':[self.project],'nextCursor':None}
            if method == 'thread/start':
                if self.start_error: raise self.start_error
                if params.get('projectId') is None:
                    self.thread.update(projectId=None,cwd=params['cwd'])
                return {'thread':self.thread,'cwd':self.thread['cwd']}
            if method == 'thread/name/set':
                self.thread['name'] = params['name']
                return {}
            if method == 'thread/unsubscribe':
                self.thread['status'] = {'type':self.release_status}
                return {'status':'unsubscribed'}
            if method == 'thread/queue/add':
                if self.queue_error: raise self.queue_error
                return {'queuedSubmission':{'id':'queue'}}
            if method == 'thread/queue/list': return {'data':self.queued,'nextCursor':None}
            if method == 'thread/read': return {'thread':self.thread}
            if method == 'thread/list': return {'data':[],'nextCursor':None}
            if method == 'thread/goal/get': return {'goal':None}
            raise AssertionError(method)
        self.rpc = AsyncMock()
        self.rpc.call.side_effect = call
        native_check = patch('kanban.service.native.preflight',new_callable=AsyncMock)
        self.native_preflight = native_check.start()
        self.addCleanup(native_check.stop)
        self.native_preflight.return_value = {'threadId':'board-host','turnId':None}
        async def admit(thread_id,text,message_id,source,changes=None):
            return await self.rpc.call('thread/queue/add',{'threadId':thread_id,
                'clientUserMessageId':message_id,'input':[{'type':'text','text':text}]})
        native_send = patch('kanban.service.native.admit',side_effect=admit)
        self.native_admit = native_send.start()
        self.addCleanup(native_send.stop)
        @asynccontextmanager
        async def reader(): yield self.rpc
        self.patch = patch('kanban.service.reader',reader)
        self.patch.start()
        self.service.read_transcript = lambda *args: {'run':{'status':'not_started','turn_id':None},'summary_input':{'initial_requests':[],'last_completed_turn':None}}
        self.service.pull_requests.read = AsyncMock(return_value=[])

    async def asyncTearDown(self):
        self.patch.stop()
        await self.service.close()
        self.temp.cleanup()

    def save(self,text='Build the tool.\nKeep this exact text.'):
        self.store.update_idea(self.id,text,'project',0)

    async def test_context_and_origin_survive_link_and_restart(self):
        self.save()
        board = await self.service.move_card(self.id,'in_progress')
        card = board['cards'][0]
        self.assertEqual(card['origin_idea_id'],self.id)
        self.assertEqual(card['initial_context'],'Build the tool.\nKeep this exact text.')
        self.assertIsNone(card['summary'])
        self.service.store = Store(self.path)
        self.assertEqual((await self.service.board())['cards'][0]['initial_context'],card['initial_context'])
        other = self.store.create_board('Other')
        self.assertEqual(Store(self.path,other).linked_ideas(),{})

    async def test_saved_plan_stays_visible_after_admission(self):
        self.save()
        self.service.read_transcript = lambda *args: {'run':{'status':'in_progress','turn_id':'first'},
            'summary_input':{'initial_requests':['Read the chat context.'],'last_completed_turn':None}}
        card = (await self.service.move_card(self.id,'in_progress'))['cards'][0]
        self.assertEqual(card['initial_context'],'Build the tool.\nKeep this exact text.')
        source = self.service.summary_source(await self.service.source(card['thread_id']), card['initial_context'])
        self.assertEqual(source['initial_requests'], ['Read the chat context.'])

    async def test_board_model_reaches_native_start(self):
        self.save()
        self.store.settings({'draft_model':'chosen-model','draft_effort':'high'})
        self.service.validate_model = AsyncMock()
        await self.service.move_card(self.id,'in_progress')
        self.service.validate_model.assert_awaited_once_with('chosen-model','high')
        start = next(params for method, params in self.calls if method == 'thread/start')
        self.assertEqual(start['model'],'chosen-model')
        self.assertEqual(self.native_admit.call_args.kwargs['changes'], {'model':'chosen-model','effort':'high'})
        reopened = Store(self.path)
        self.assertEqual(reopened.settings()['draft_model'],'chosen-model')
        other = reopened.create_board('Other',None)
        self.assertEqual(Store(self.path, other).settings()['draft_model'],'')

    async def test_invalid_board_model_keeps_draft(self):
        self.save()
        self.store.settings({'draft_model':'missing','draft_effort':'high'})
        self.service.validate_model = AsyncMock(side_effect=ValueError('Unavailable'))
        with self.assertRaises(ValueError):
            await self.service.move_card(self.id,'in_progress')
        self.assertEqual(self.store.idea(self.id)['state'],'draft')
        self.native_admit.assert_not_called()
        self.assertFalse(any(method == 'thread/start' for method, _ in self.calls))

    async def test_blank_idea_survives_restart_without_codex_or_summary_reads(self):
        restarted = Service(Store(self.path),auto_summary=True)
        try:
            board = await restarted.board()
            self.assertEqual(board['cards'][0]['idea']['text'],'')
            self.assertFalse(board['cards'][0]['generation']['queued'])
            self.assertIsNone(restarted.task)
            self.rpc.call.assert_not_awaited()
            restarted.store.request_refresh()
            self.assertEqual(restarted.store.cards()[0]['refresh_pending'],0)
        finally: await restarted.close()

    async def test_start_requires_text_and_keeps_the_card(self):
        for text,project in [('',None),('  ',None),('','project')]:
            current=self.store.idea(self.id)
            self.store.update_idea(self.id,text,project,current['revision'])
            with self.assertRaises(ValueError): await self.service.move_card(self.id,'in_progress')
            self.assertEqual(self.store.cards()[0]['column_id'],'not_started')
        self.rpc.call.assert_not_awaited()

    async def test_filled_idea_is_created_in_one_transaction(self):
        idea=self.store.create_idea('not_started','A new idea.\nИдея.','project')
        record=self.store.idea(idea)
        self.assertEqual(record['text'],'A new idea.\nИдея.')
        self.assertEqual(record['project_id'],'project')
        self.assertEqual(record['revision'],0)
        count=len(self.store.cards())
        with self.assertRaises(ValueError): self.store.create_idea('not_started','x'*32001)
        self.assertEqual(len(self.store.cards()),count)
        self.rpc.call.assert_not_awaited()

    async def test_projectless_idea_starts_one_recents_chat(self):
        self.store.update_idea(self.id,'Work without a project.',None,0)
        await self.service.move_card(self.id,'in_progress')
        params=next(params for method,params in self.calls if method=='thread/start')
        self.assertIsNone(params['projectId'])
        self.assertEqual(params['cwd'],str(Path.home()))
        self.assertEqual(params['runtimeWorkspaceRoots'],[str(Path.home())])
        self.assertFalse(any(method=='project/list' for method,params in self.calls))
        await self.service.move_card(self.id,'in_progress')
        self.assertEqual(sum(method=='thread/queue/add' for method,params in self.calls),1)

    async def test_removing_selected_project_uses_recents(self):
        self.save()
        self.store.update_idea(self.id,self.store.idea(self.id)['text'],None,1)
        await self.service.move_card(self.id,'in_progress')
        params=next(params for method,params in self.calls if method=='thread/start')
        self.assertIsNone(params['projectId'])

    async def test_drop_saves_latest_text_and_starts_one_project_chat(self):
        self.store.color(self.id,8)
        text='  Task with Unicode: идея.\nSecond line.  '
        board = await self.service.move_card(self.id,'in_progress',idea={'text':text,'project_id':'project','revision':0})
        starts = [p for m,p in self.calls if m=='thread/start']
        messages = [p for m,p in self.calls if m=='thread/queue/add']
        self.assertEqual(starts,[{'projectId':'project','cwd':self.temp.name,'runtimeWorkspaceRoots':[self.temp.name],'ephemeral':False}])
        self.assertEqual(messages[0]['input'],[{'type':'text','text':text}])
        self.assertEqual(board['cards'][0]['thread_id'],'new-chat')
        self.assertEqual(board['cards'][0]['color'],8)
        await self.service.move_card(self.id,'in_progress')
        await self.service.move_card('new-chat','not_started')
        await self.service.move_card('new-chat','in_progress')
        self.assertEqual(sum(m=='thread/start' for m,p in self.calls),1)
        self.assertEqual(sum(m=='thread/queue/add' for m,p in self.calls),1)

    async def test_new_chat_is_saved_and_released_before_queue_admission(self):
        self.save()
        board = await self.service.move_card(self.id,'in_progress')
        methods = [method for method,params in self.calls]
        self.assertLess(methods.index('thread/name/set'),methods.index('thread/unsubscribe'))
        self.assertLess(methods.index('thread/unsubscribe'),methods.index('thread/queue/add'))
        self.assertNotIn('needs_open',board['started_idea'])
        self.assertNotIn('thread/resume',methods)
        self.assertNotIn('turn/start',methods)

    async def test_native_control_failure_keeps_the_draft_without_creating_a_chat(self):
        self.save()
        self.native_preflight.side_effect = ValueError('Native chat control is unavailable.')
        with self.assertRaisesRegex(ValueError,'Native chat control'):
            await self.service.move_card(self.id,'in_progress')
        self.assertEqual(self.store.idea(self.id)['state'],'draft')
        self.assertFalse(any(method == 'thread/start' for method,params in self.calls))

    async def test_unreleased_chat_cannot_start_work(self):
        self.save()
        self.release_status = 'idle'
        with patch('kanban.service.asyncio.sleep',new_callable=AsyncMock):
            with self.assertRaisesRegex(ValueError,'Cannot release'):
                await self.service.move_card(self.id,'in_progress')
        self.assertFalse(any(method == 'thread/queue/add' for method,params in self.calls))
        self.assertEqual(self.store.idea(self.id)['state'],'ready')
        self.assertEqual(self.store.cards()[0]['thread_id'],self.id)

    async def test_custom_and_renamed_columns_use_status_roles(self):
        self.save()
        custom=self.store.create_column('Work')
        await self.service.move_card(self.id,custom)
        self.assertFalse(any(m=='thread/start' for m,p in self.calls))
        self.store.rename_column('in_progress','Build')
        await self.service.move_card(self.id,'in_progress')
        self.assertEqual(self.store.cards()[0]['thread_id'],'new-chat')

    async def test_concurrent_start_claim_prevents_another_process_start(self):
        self.save()
        other=Store(self.path)
        other.claim_idea(self.id,1)
        with self.assertRaises(ValueError): await self.service.move_card(self.id,'in_progress')
        self.assertFalse(any(m=='thread/start' for m,p in self.calls))

    async def test_lost_queue_response_preserves_text_and_never_resends(self):
        self.save()
        self.queue_error=TimeoutError('Lost response')
        with self.assertRaises(TimeoutError): await self.service.move_card(self.id,'in_progress')
        idea=self.store.idea(self.id)
        self.assertEqual(idea['state'],'uncertain')
        self.assertEqual(idea['source_thread_id'],'new-chat')
        with self.assertRaises(ValueError): await self.service.move_card(self.id,'in_progress')
        self.queued=[{'clientUserMessageId':idea['message_id']}]
        await self.service.check_idea(self.id)
        self.assertEqual(self.store.cards()[0]['thread_id'],'new-chat')
        self.assertEqual(sum(m=='thread/queue/add' for m,p in self.calls),1)

    async def test_lost_create_response_never_creates_another_chat(self):
        self.save()
        self.start_error=TimeoutError('Lost response')
        with self.assertRaises(TimeoutError): await self.service.move_card(self.id,'in_progress')
        with self.assertRaises(ValueError): await self.service.move_card(self.id,'in_progress')
        self.assertEqual(sum(m=='thread/start' for m,p in self.calls),1)
        self.assertEqual(self.store.idea(self.id)['state'],'uncertain')

    async def test_check_keeps_existing_source_card_and_finishes_idea_once(self):
        self.save()
        self.queue_error = TimeoutError('Lost response')
        with self.assertRaises(TimeoutError):
            await self.service.move_card(self.id,'in_progress')
        saved = self.store.idea(self.id)
        self.store.select_many(['new-chat'])
        appearance = {'type':'emoji','value':'📚','color':None}
        self.store.update_card('new-chat','closed',7,appearance)
        before = next(card for card in self.store.cards() if card['thread_id'] == 'new-chat')
        self.queued = [{'clientUserMessageId':saved['message_id']}]
        self.store.delete_column('in_progress','not_started')
        await self.service.check_idea(self.id)
        await self.service.check_idea(self.id)
        self.assertEqual(self.store.idea(self.id)['state'],'linked')
        self.assertEqual([card['thread_id'] for card in self.store.cards()],['new-chat'])
        after = self.store.cards()[0]
        for key in ('column_id','position','color','appearance','summary'):
            self.assertEqual(after[key],before[key])
        await self.service.move_card(self.id,'closed')
        self.assertEqual(sum(method == 'thread/queue/add' for method,params in self.calls),1)

    async def test_existing_source_on_another_board_does_not_consume_idea_card(self):
        self.save()
        other = Store(self.path,self.store.create_board('Other'))
        other.select_many(['new-chat'])
        await self.service.move_card(self.id,'in_progress')
        self.assertEqual([card['thread_id'] for card in self.store.cards()],['new-chat'])
        self.assertEqual(self.store.idea(self.id)['state'],'linked')
        self.assertEqual(len(other.cards()),1)

    async def test_consumed_queue_is_confirmed_from_native_user_message(self):
        self.save()
        self.queue_error=TimeoutError('Lost response')
        with self.assertRaises(TimeoutError): await self.service.move_card(self.id,'in_progress')
        self.thread['turns']=[{'id':'turn','items':[{'type':'userMessage','id':'native-item',
            'content':[{'type':'text','text':self.store.idea(self.id)['text']}]}]}]
        await self.service.check_idea(self.id)
        self.assertEqual(self.store.cards()[0]['thread_id'],'new-chat')
        self.assertEqual(sum(m=='thread/queue/add' for m,p in self.calls),1)

    async def test_unconfirmed_queue_check_does_not_resend(self):
        self.save()
        self.queue_error=TimeoutError('Lost response')
        with self.assertRaises(TimeoutError): await self.service.move_card(self.id,'in_progress')
        with self.assertRaises(ValueError): await self.service.check_idea(self.id)
        self.assertEqual(self.store.idea(self.id)['state'],'uncertain')
        self.assertEqual(sum(m=='thread/queue/add' for m,p in self.calls),1)

    async def test_source_data_survives_idea_schema_creation(self):
        self.store.select_many(['old-chat'])
        self.store.move('old-chat','closed')
        self.store.color('old-chat',12)
        before=next(r for r in self.store.cards() if r['thread_id']=='old-chat')
        with self.store.connect() as db:
            db.execute('DROP TABLE ideas')
        restarted=Store(self.path)
        after=next(r for r in restarted.cards() if r['thread_id']=='old-chat')
        self.assertEqual(after,before)

    async def test_native_send_error_does_not_allow_another_send(self):
        self.save()
        self.queue_error=RPCError('Queue unavailable')
        with self.assertRaises(RPCError): await self.service.move_card(self.id,'in_progress')
        self.assertEqual(self.store.idea(self.id)['state'],'uncertain')
        self.queue_error=None
        with self.assertRaises(ValueError): await self.service.move_card(self.id,'in_progress')
        self.assertEqual(sum(m=='thread/start' for m,p in self.calls),1)
        self.assertEqual(self.native_admit.call_count,1)

    async def test_invalid_send_receipt_and_card_save_failure_cannot_repeat_work(self):
        for failure in ('receipt','card'):
            with self.subTest(failure=failure):
                idea_id=self.store.create_idea('not_started','Run this once.','project')
                if failure == 'receipt':
                    self.native_admit.side_effect=ValueError('Invalid JSON response')
                    with self.assertRaises(ValueError): await self.service.move_card(idea_id,'in_progress')
                else:
                    self.native_admit.side_effect=None
                    with patch.object(self.store,'finish_idea',side_effect=ValueError('Card save failed')):
                        with self.assertRaises(ValueError): await self.service.move_card(idea_id,'in_progress')
                self.assertEqual(self.store.idea(idea_id)['state'],'uncertain')
                calls=self.native_admit.call_count
                with self.assertRaises(ValueError): await self.service.move_card(idea_id,'in_progress')
                self.assertEqual(self.native_admit.call_count,calls)

    async def test_native_tool_output_confirms_lost_response_after_restart(self):
        self.save('Use <one> & keep this text.\nSecond line.')
        self.queue_error=TimeoutError('Lost response')
        with self.assertRaises(TimeoutError): await self.service.move_card(self.id,'in_progress')
        self.service.store=Store(self.path)
        output='<codex_delegation>\n  <source_thread_id>board-host</source_thread_id>\n  <input>Use &lt;one&gt; &amp; keep this text.\nSecond line.</input>\n</codex_delegation>'
        item={'type':'functionCallOutput','id':'native-tool-output','name':'send_message_to_thread','namespace':'codex_app','output':output}
        self.thread['turns']=[{'id':'turn','items':[dict(item,output=output.replace('board-host','another-chat'))]}]
        with self.assertRaises(ValueError): await self.service.check_idea(self.id)
        self.thread['turns'][0]['items']=[dict(item,name='unrelated_tool')]
        with self.assertRaises(ValueError): await self.service.check_idea(self.id)
        self.thread['turns'][0]['items']=[item]
        await self.service.check_idea(self.id)
        self.assertEqual(self.store.idea(self.id)['state'],'linked')
        self.assertEqual(self.native_admit.call_count,1)

    async def test_project_mismatch_blocks_work_and_retry(self):
        self.save()
        self.thread['projectId']='other'
        for _ in range(2):
            with self.assertRaises(ValueError): await self.service.move_card(self.id,'in_progress')
        self.assertFalse(any(m=='thread/queue/add' for m,p in self.calls))

    async def test_revision_conflict_preserves_text_and_other_board(self):
        self.save()
        with self.assertRaises(ValueError): self.store.update_idea(self.id,'Overwrite','project',0)
        board_id=self.store.create_board('Other')
        other=Store(self.path,board_id)
        with self.assertRaises(ValueError): other.update_idea(self.id,'Overwrite','project',1)
        self.assertEqual(other.cards(),[])
        self.assertEqual(self.store.idea(self.id)['text'],'Build the tool.\nKeep this exact text.')

    async def test_unavailable_project_and_invalid_drop_do_not_create_chat(self):
        self.save()
        self.project['roots']=[]
        with self.assertRaises(ValueError): await self.service.move_card(self.id,'in_progress')
        self.project['roots']=[{'path':self.temp.name}]
        with self.assertRaises(ValueError): await self.service.move_card(self.id,'in_progress','missing')
        self.assertFalse(any(m=='thread/start' for m,p in self.calls))

    async def test_unconfirmed_work_is_not_deleted_or_submitted_by_composer(self):
        self.save()
        self.store.claim_idea(self.id,1)
        with self.assertRaises(ValueError): self.store.remove(self.id)
        with self.assertRaises(ValueError): await self.service.send_message(self.id,'Task')
        self.rpc.call.assert_not_awaited()


if __name__ == '__main__': unittest.main()
