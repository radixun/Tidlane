"""Check message receipts with temporary data and no source work."""

import asyncio
import base64
import sys
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'plugin/webkanban'))
from kanban.attachments import prepare_attachments
from kanban.codex import RPCError
from kanban.service import Service
from kanban.store import Store


class MessageRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name)/'board.sqlite3'
        self.services = []
        self.service = self.make_service()
        self.service.store.select_many(['source'])
        self.rpc = AsyncMock()
        self.rpc.call.return_value = {'queuedSubmission':{'id':'queue-1'}}
        @asynccontextmanager
        async def reader():
            yield self.rpc
        self.reader_patch = patch('kanban.service.reader',reader)
        self.reader_patch.start()
        for name, result in [('preflight',{'threadId':'board'}),('state','active'),('send',None)]:
            mocked = patch('kanban.service.native.'+name,new_callable=AsyncMock)
            setattr(self,'native_'+name,mocked.start())
            getattr(self,'native_'+name).return_value = result
            self.addCleanup(mocked.stop)
        self.files = [{'name':'image.png','type':'image/png','data':base64.b64encode(b'fixture image').decode()}]

    def make_service(self):
        service = Service(Store(self.path),auto_summary=False)
        service.source = AsyncMock(return_value=(
            {'id':'source','status':{'type':'idle'}}, {'available':True,'goal':None},
            {'run':{'status':'not_started'},'summary_input':{'initial_requests':[],'last_completed_turn':None}}))
        service.archived_chats = AsyncMock(return_value=set())
        service.board = AsyncMock(return_value={'board_id':'default','cards':[]})
        self.services.append(service)
        return service

    async def asyncTearDown(self):
        for service in self.services:
            await service.close()
        self.reader_patch.stop()
        self.directory.cleanup()

    async def test_lost_response_check_and_new_identical_message(self):
        accepted = []
        async def rpc(method, args):
            if method == 'thread/queue/add':
                accepted.append(args)
                if len(accepted) == 1:
                    raise TimeoutError('Lost reply after admission.')
                return {'queuedSubmission':{'id':'queue-2'}}
            if method == 'thread/queue/list':
                return {'data':[{'id':'queue-1','clientUserMessageId':accepted[0]['clientUserMessageId']}]}
            self.fail(method)
        self.rpc.call.side_effect = rpc
        with self.assertRaises(TimeoutError):
            await self.service.send_message('source','Work',submission_id='send-1')
        with self.assertRaises(ValueError):
            await self.service.send_message('source','Work',submission_id='send-1')
        with self.assertRaises(ValueError):
            await self.service.send_message('source','Work',submission_id='send-2')
        recovered = await self.make_service().check_message('source','send-1')
        self.assertEqual(recovered['submission']['state'],'queued')
        self.assertEqual(len(accepted),1)
        self.service.store.acknowledge_message('source','send-1')
        await self.service.send_message('source','Work',submission_id='send-2')
        self.assertEqual([row['clientUserMessageId'] for row in accepted],['send-1','send-2'])

    async def test_queued_receipt_survives_board_failure_and_restart(self):
        self.service.board.side_effect = OSError('Cannot read the board.')
        with self.assertRaises(OSError):
            await self.service.send_message('source','Work',submission_id='send-1')
        other = self.make_service()
        self.assertEqual(other.store.pending_messages()['source']['state'],'queued')
        result = await other.check_message('source','send-1')
        self.assertEqual(result['submission']['queue_id'],'queue-1')
        await other.send_message('source','Work',submission_id='send-1')
        self.assertEqual(self.rpc.call.await_count,1)
        other.store.acknowledge_message('source','send-1')
        self.assertEqual(other.store.pending_messages(),{})
        await other.send_message('source','Work',submission_id='send-1')
        self.assertEqual(self.rpc.call.await_count,1)

    async def test_prepare_and_reload_do_not_admit_work(self):
        result = self.service.prepare_message('source','Work',attachments=self.files,submission_id='send-1')
        self.assertEqual(result['submission']['state'],'prepared')
        self.assertEqual(list(Path(self.directory.name).rglob('*.png')),[])
        other = self.make_service()
        self.assertEqual(other.store.pending_messages()['source']['id'],'send-1')
        checked = await other.check_message('source','send-1')
        self.assertEqual(checked['submission']['state'],'cancelled')
        with self.assertRaises(ValueError):
            await self.service.send_message('source','Work',attachments=self.files,submission_id='send-1')
        self.rpc.call.assert_not_awaited()

    async def test_check_before_prepare_stops_a_late_request(self):
        checked = await self.service.check_message('source','send-late')
        self.assertEqual(checked['submission']['state'],'cancelled')
        with self.assertRaises(ValueError):
            await self.service.send_message('source','Work',submission_id='send-late')
        self.rpc.call.assert_not_awaited()

    async def test_duplicate_id_and_changed_payload_cannot_start_another_worker(self):
        entered, release = asyncio.Event(), asyncio.Event()
        source = self.service.source.return_value
        async def wait_source(*args):
            entered.set()
            await release.wait()
            return source
        self.service.source.side_effect = wait_source
        task = asyncio.create_task(self.service.send_message('source','Work',submission_id='send-1'))
        try:
            await asyncio.wait_for(entered.wait(),2)
            other = self.make_service()
            for text in ('Work','Changed work'):
                with self.assertRaises(ValueError):
                    await other.send_message('source',text,submission_id='send-1')
        finally:
            release.set()
            await task
        self.assertEqual(self.rpc.call.await_count,1)

    async def test_check_cancels_validation_before_queue_admission(self):
        async def source(*args):
            checked = await self.make_service().check_message('source','send-1')
            self.assertEqual(checked['submission']['state'],'cancelled')
            return self.service.source.return_value
        self.service.source.side_effect = source
        with self.assertRaises(ValueError):
            await self.service.send_message('source','Work',attachments=self.files,submission_id='send-1')
        self.rpc.call.assert_not_awaited()
        self.assertEqual(list(Path(self.directory.name).rglob('*.png')),[])

    async def test_consumed_queue_uses_message_identity_not_matching_text(self):
        self.rpc.call.side_effect = TimeoutError('Lost reply.')
        with self.assertRaises(TimeoutError):
            await self.service.send_message('source','Same text',submission_id='send-1')
        user_message = {'type':'userMessage','id':'another-message','content':[{'type':'text','text':'Same text'}]}
        self.rpc.call.side_effect = [{'data':[]},{'thread':{'turns':[{'items':[user_message]}]}}]
        self.assertEqual((await self.service.check_message('source','send-1'))['submission']['state'],'uncertain')
        user_message['clientUserMessageId'] = 'send-1'
        self.rpc.call.side_effect = [{'data':[]},{'thread':{'turns':[{'items':[user_message]}]}}]
        self.assertEqual((await self.service.check_message('source','send-1'))['submission']['state'],'queued')

    async def test_receipts_stay_on_their_board_and_thread(self):
        self.service.prepare_message('source','Work',submission_id='send-1')
        self.service.store.select_many(['other'])
        with self.assertRaises(ValueError):
            await self.service.check_message('other','send-1')
        board_id = self.service.store.create_board('Other')
        store = Store(self.path,board_id)
        store.select_many(['source'])
        with self.assertRaises(ValueError):
            store.claim_message('source','send-1','key','Work','files')
        self.assertEqual(self.service.store.message('source','send-1')['state'],'prepared')

    async def test_definite_failures_keep_no_attachment_files(self):
        for index in range(2):
            self.service.source.side_effect = OSError('Source unavailable.')
            with self.assertRaises(OSError):
                await self.service.send_message('source','Work',attachments=self.files,submission_id=f'validation-{index}')
        self.service.source.side_effect = None
        self.rpc.call.side_effect = RPCError('Queue rejected the request.')
        with self.assertRaises(RPCError):
            await self.service.send_message('source','Work',attachments=self.files,submission_id='rejected')
        self.assertEqual(list(Path(self.directory.name).rglob('*.png')),[])
        self.assertEqual(self.service.store.pending_messages(),{})

    async def test_uncertain_attachment_only_send_keeps_one_copy(self):
        self.rpc.call.side_effect = TimeoutError('Lost reply.')
        with self.assertRaises(TimeoutError):
            await self.service.send_message('source','',attachments=self.files,submission_id='send-1')
        with self.assertRaises(ValueError):
            await self.service.send_message('source','',attachments=self.files,submission_id='send-1')
        paths = list(Path(self.directory.name).rglob('*.png'))
        self.assertEqual(len(paths),1)
        self.assertEqual(paths[0].read_bytes(),b'fixture image')
        self.assertEqual(self.rpc.call.await_count,1)

    async def test_partial_attachment_write_removes_only_its_directory(self):
        original_open = Path.open
        def fail_second(path, *args, **kwargs):
            if path.name.startswith('2-'):
                raise OSError('Cannot write the second file.')
            return original_open(path,*args,**kwargs)
        keep = Path(self.directory.name)/'keep.txt'
        keep.write_text('Keep this file.')
        with patch.object(Path,'open',fail_second), self.assertRaises(OSError):
            prepare_attachments(self.files*2,Path(self.directory.name))
        self.assertEqual(list(Path(self.directory.name).rglob('*.png')),[])
        self.assertTrue(keep.exists())

    async def test_native_restart_uses_saved_receipt_without_repeating_text(self):
        self.native_state.return_value = 'notLoaded'
        thread, goal, transcript = self.service.source.return_value
        thread['status'] = {'type':'notLoaded'}
        item = {'type':'functionCallOutput','id':'old','namespace':'codex_app','name':'send_message_to_thread',
                'output':'<codex_delegation>\n  <source_thread_id>board</source_thread_id>\n  <input>Work</input>\n</codex_delegation>'}
        history = {'turns':[{'id':'old-turn','items':[item]}]}
        self.rpc.call.return_value = {'thread':history}
        self.native_send.side_effect = TimeoutError('Lost native reply.')
        with self.assertRaises(TimeoutError):
            await self.service.send_message('source','Work',submission_id='native-send')
        self.assertEqual([c.args[0] for c in self.rpc.call.call_args_list],['thread/read'])
        self.rpc.call.side_effect = [{'data':[]},{'thread':history}]
        self.assertEqual((await self.make_service().check_message('source','native-send'))['submission']['state'],'uncertain')
        history['turns'].append({'id':'new-turn','items':[dict(item,id='new')]})
        self.rpc.call.side_effect = [{'data':[]},{'thread':history}]
        self.assertEqual((await self.make_service().check_message('source','native-send'))['submission']['state'],'queued')
        await self.service.send_message('source','Work',submission_id='native-send')
        self.native_send.assert_awaited_once()

    async def test_native_storage_failure_after_admission_cannot_repeat_work(self):
        self.native_state.return_value = 'idle'
        self.rpc.call.return_value = {'thread':{'turns':[]}}
        with patch.object(self.service.store,'finish_message',side_effect=OSError('Storage error.')):
            with self.assertRaises(OSError):
                await self.service.send_message('source','Work',submission_id='native-send')
        self.assertEqual(self.service.store.message('source','native-send')['state'],'uncertain')
        with self.assertRaises(ValueError):
            await self.service.send_message('source','Work',submission_id='native-send')
        self.native_send.assert_awaited_once()

    async def test_native_attachment_only_send_keeps_files_after_lost_reply(self):
        self.native_state.return_value = 'idle'
        self.rpc.call.return_value = {'thread':{'turns':[]}}
        self.native_send.side_effect = TimeoutError('Lost native reply.')
        with self.assertRaises(TimeoutError):
            await self.service.send_message('source','',attachments=self.files,submission_id='native-file')
        path = next(Path(self.directory.name).rglob('*.png'))
        self.assertIn(str(path),self.native_send.call_args.args[1])
        self.assertEqual(path.read_bytes(),b'fixture image')
        self.assertIsNotNone(self.service.store.message('source','native-file')['native_receipt'])

    async def test_missing_native_control_does_not_resume_or_queue(self):
        self.native_preflight.side_effect = ValueError('Native control is unavailable.')
        with self.assertRaises(ValueError):
            await self.service.send_message('source','Work',attachments=self.files,submission_id='native-offline')
        self.rpc.call.assert_not_awaited()
        self.native_send.assert_not_awaited()
        self.assertEqual(list(Path(self.directory.name).rglob('*.png')),[])

    async def test_other_board_cannot_make_an_uncertain_native_receipt_ambiguous(self):
        first,_=self.service.store.claim_message('source','first','key','Work','files')
        self.assertTrue(self.service.store.acquire_message(first))
        other=Store(self.path,self.service.store.create_board('Other'))
        other.select_many(['source'])
        second,_=other.claim_message('source','second','key','Work','files')
        with self.assertRaises(ValueError):other.acquire_message(second)
        self.assertTrue(self.service.store.start_native_message(first,'board','Work',[]))
        self.service.store.fail_message('first','Lost reply.',uncertain=True)
        with self.assertRaises(ValueError):other.acquire_message(second)
        self.service.store.finish_message('first')
        self.assertTrue(other.acquire_message(second))


if __name__ == '__main__':
    unittest.main()
