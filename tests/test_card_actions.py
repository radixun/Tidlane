"""Check archive evidence, column assets, and explicit source chat input."""

import sys
import asyncio
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'plugin/webkanban'))
from kanban.service import Service
from kanban.store import Store


class CardActionsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.service = Service(Store(Path(self.directory.name)/'board.sqlite3'),auto_summary=False)
        self.service.store.select('source','','')
        self.rpc = AsyncMock()
        self.rpc.call.return_value = {'data':[], 'nextCursor':None}
        @asynccontextmanager
        async def reader():
            yield self.rpc
        self.patch = patch('kanban.service.reader',reader)
        self.patch.start()
        self.thread = {'id':'source','name':'Source','cwd':'/project','path':'/ignored'}
        self.transcript = {'run':{'status':'completed','turn_id':'turn','started_at':'2026-10-12T12:00:00Z'},
            'summary_input':{'initial_requests':[], 'last_completed_turn':None}}
        self.service.source = AsyncMock(side_effect=lambda *args:(self.thread,{'available':True,'goal':None},self.transcript))
        self.service.projects.resolve = AsyncMock(return_value={'name':'Project','appearance':None})
        for name, result in [('preflight',{'threadId':'board'}),('state','active'),('send',None)]:
            mocked = patch('kanban.service.native.'+name,new_callable=AsyncMock)
            setattr(self,'native_'+name,mocked.start())
            getattr(self,'native_'+name).return_value = result
            self.addCleanup(mocked.stop)

    async def asyncTearDown(self):
        self.patch.stop()
        await self.service.close()
        self.directory.cleanup()

    async def test_archived_catalog_removes_card_without_reading_source(self):
        self.rpc.call.return_value = {'data':[{'id':'source'}], 'nextCursor':None}
        self.assertEqual((await self.service.board())['cards'],[])
        self.assertEqual(self.service.store.cards(),[])
        self.service.source.assert_not_awaited()

    async def test_archive_read_failure_keeps_saved_card_and_summary(self):
        self.rpc.call.side_effect = OSError('Unavailable')
        self.service.source.side_effect = OSError('Unavailable')
        board = await self.service.board()
        self.assertEqual(board['cards'][0]['thread_id'],'source')
        self.assertEqual(len(self.service.store.cards()),1)
        self.assertEqual(board['cards'][0]['run']['status'],'unknown')

    async def test_verified_archive_path_removes_card_even_if_catalog_fails(self):
        self.rpc.call.side_effect = OSError('Unavailable')
        self.thread['path'] = str(Path.home()/'.codex/archived_sessions/source.jsonl')
        self.assertEqual((await self.service.board())['cards'],[])

    async def test_partial_archive_page_failure_is_not_committed(self):
        self.rpc.call.side_effect = [{'data':[{'id':'source'}],'nextCursor':'page'},OSError('Unavailable')]
        self.assertEqual(len((await self.service.board())['cards']),1)
        self.assertEqual(self.service.archived,set())

    async def test_column_svg_is_read_at_runtime_and_not_saved(self):
        self.service.store.update_column('completed','Done',{'type':'icon','value':'function','color':'green'})
        self.service.projects.icons.get = lambda name:'<svg />' if name == 'function' else None
        self.assertEqual(self.service.columns()[2]['appearance']['svg'],'<svg />')
        self.assertNotIn('svg',self.service.store.columns()[2]['appearance'])
        catalog = self.service.column_icons()
        self.assertEqual(catalog['icons'],[{'id':'function','svg':'<svg />'}])
        self.assertTrue({'open','merged','closed','draft','frozen'} <= {i['id'] for i in catalog['git']})

    async def test_concurrent_remove_cannot_return_a_card_or_restore_it(self):
        async def source(*args):
            self.service.store.remove('source')
            return self.thread,{'available':True,'goal':None},self.transcript
        self.service.source.side_effect = source
        self.assertEqual((await self.service.board())['cards'],[])

    async def test_removed_card_stops_own_inference_before_releasing_lease(self):
        self.service.validate_model = AsyncMock()
        started = asyncio.Event()
        stopped = asyncio.Event()
        async def generate(*args):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()
        with patch('kanban.service.generate_summary',generate):
            await self.service.start_summary('source',{'initial_requests':['Build the tool.'], 'last_completed_turn':None},self.service.values())
            await started.wait()
            self.service.store.remove('source')
            self.service.store.select('other','','')
            self.assertFalse(self.service.store.claim_summary('other','other','other'))
            await self.service.board()
            self.assertTrue(stopped.is_set())
            self.assertTrue(self.service.store.claim_summary('other','other','other'))

    async def test_close_before_inference_starts_does_not_leave_an_active_lease(self):
        self.service.validate_model = AsyncMock()
        await self.service.start_summary('source',{'initial_requests':['Build the tool.'], 'last_completed_turn':None},self.service.values())
        await self.service.close()
        self.service.store.select('other','','')
        self.assertTrue(self.service.store.claim_summary('other','other','other'))

    async def test_concurrent_move_and_color_use_current_saved_values(self):
        async def project(*args):
            self.service.store.move('source','closed')
            self.service.store.color('source',19)
            return {'name':'Project','appearance':None}
        self.service.projects.resolve.side_effect = project
        card = (await self.service.board())['cards'][0]
        self.assertEqual((card['column_id'],card['color']),('closed',19))

    async def test_active_native_send_uses_shared_queue_without_resume_or_model_change(self):
        self.thread['status'] = {'type':'notLoaded'}
        self.service.board = AsyncMock(return_value={'cards':[]})
        self.service.archived_chats = AsyncMock(return_value=set())
        self.rpc.call.return_value = {'queuedSubmission':{'id':'queued'}}
        result = await self.service.send_message('source','  Work  ')
        method,params = self.rpc.call.call_args.args
        self.assertEqual(method,'thread/queue/add')
        self.assertEqual(params['threadId'],'source')
        self.assertEqual(params['input'],[{'type':'text','text':'Work'}])
        self.assertNotIn('model',params)
        self.assertEqual(result['sent']['status'],'queued')
        self.assertFalse(result['sent']['needs_open'])
        self.assertEqual(self.rpc.call.await_count,1)

    async def test_unloaded_send_uses_native_app_after_restart(self):
        self.thread['status'] = {'type':'notLoaded'}
        self.native_state.return_value = 'notLoaded'
        self.transcript['source_settings'] = {'permissionProfile':{'id':':read-only'},
            'approvalPolicy':'never','model':'source-model','effort':'high','serviceTier':'default',
            'cwd':'/project','runtimeWorkspaceRoots':['/project']}
        self.service.board = AsyncMock(return_value={'cards':[]})
        self.service.archived_chats = AsyncMock(return_value=set())
        self.rpc.call.return_value = {'thread':{'turns':[]}}
        result = await self.service.send_message('source','Work')
        self.assertEqual([c.args[0] for c in self.rpc.call.call_args_list],['thread/read'])
        self.native_send.assert_awaited_once()
        self.assertEqual(self.native_send.call_args.args[:2],('source','Work'))
        self.assertEqual(self.native_send.call_args.args[-1],{})
        self.assertFalse(result['sent']['needs_open'])

    async def test_old_shared_owner_does_not_receive_more_work(self):
        self.thread['status'] = {'type':'active'}
        self.native_state.return_value = 'notLoaded'
        self.service.archived_chats = AsyncMock(return_value=set())
        with self.assertRaises(ValueError):await self.service.send_message('source','Work')
        self.rpc.call.assert_not_awaited()
        self.native_send.assert_not_awaited()

    async def test_explicit_work_options_do_not_change_summary_settings(self):
        self.service.board = AsyncMock(return_value={'cards':[]})
        self.service.archived_chats = AsyncMock(return_value=set())
        self.service.catalog = AsyncMock(return_value=[{'id':'work-model','defaultReasoningEffort':'low',
            'supportedReasoningEfforts':[{'reasoningEffort':'high'}], 'serviceTiers':[{'id':'priority'}]}])
        settings = self.service.values().copy()
        self.native_state.return_value = 'idle'
        self.rpc.call.return_value = {'thread':{'turns':[]}}
        await self.service.send_message('source','Work','work-model','high',False)
        self.assertEqual(self.native_send.call_args.args[-1],{'model':'work-model','effort':'high'})
        self.assertEqual(self.service.values(),settings)

    async def test_send_rejects_unselected_archived_or_empty_input(self):
        self.service.archived_chats = AsyncMock(return_value=set())
        for thread,text in [('other','Task'),('source',''),('source','x'*32001)]:
            with self.assertRaises(ValueError):await self.service.send_message(thread,text)
        self.service.archived_chats.return_value = {'source'}
        with self.assertRaises(ValueError):await self.service.send_message('source','Task')
        self.rpc.call.assert_not_awaited()

    async def test_queue_failure_does_not_claim_success_or_retry(self):
        self.service.archived_chats = AsyncMock(return_value=set())
        self.rpc.call.side_effect = OSError('Unavailable')
        with self.assertRaises(OSError):await self.service.send_message('source','Task')
        self.assertEqual(self.rpc.call.await_count,1)


if __name__ == '__main__':
    unittest.main()
