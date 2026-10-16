"""Check diagnostic reads and errors from the requested summary."""

import importlib.util
import io
import json
import sys
import tempfile
import unittest
from contextlib import asynccontextmanager, redirect_stdout
from pathlib import Path
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'plugin/webkanban'))
from kanban.service import Service
from kanban.store import Store

spec = importlib.util.spec_from_file_location('test_manage',ROOT/'manage.py')
manage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(manage)


class CLITests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.service = Service(Store(Path(self.temp.name)/'board.sqlite3'),auto_summary=False)
        self.store = self.service.store
        self.store.select_many(['first','requested'])
        self.service.source = AsyncMock(side_effect=lambda tid=None,*args:(
            {'id':tid or self.store.get('thread_id'),'cwd':'/fixture','status':{'type':'idle'}},
            {'available':True,'goal':None},
            {'run':{'status':'not_started','turn_id':None},'summary_input':{'initial_requests':['Check the requested task.'],'last_completed_turn':None}}))
        self.service.archived_chats = AsyncMock(return_value=set())
        self.service.projects.resolve = AsyncMock(return_value={'name':'Fixture','appearance':None})
        self.service.pull_requests.read = AsyncMock(return_value=[])
        self.service.validate_model = AsyncMock()
        self.service.close = AsyncMock(wraps=self.service.close)
        @asynccontextmanager
        async def reader():
            yield AsyncMock()
        self.reader_patch = patch('kanban.service.reader',reader)
        self.reader_patch.start()

    async def asyncTearDown(self):
        await self.service.close()
        self.reader_patch.stop()
        self.temp.cleanup()

    async def command(self, *arguments):
        output = io.StringIO()
        with patch.object(manage,'Service',return_value=self.service), patch.object(sys,'argv',['manage.py',*arguments]), redirect_stdout(output):
            await manage.main()
        return json.loads(output.getvalue())

    async def test_inspect_keeps_pending_attempts_and_does_not_start_a_worker(self):
        self.store.request_refresh('requested')
        before = self.store.cards()
        with patch('kanban.service.generate_summary',new_callable=AsyncMock) as generate:
            for _ in range(3):
                await self.command('inspect')
            generate.assert_not_awaited()
        self.assertEqual(self.store.cards(),before)
        self.assertIsNone(self.service.task)
        self.assertIsNone(self.service.monitor)

    async def test_inspect_keeps_pending_work_when_source_is_unavailable(self):
        self.store.request_refresh('requested')
        before = self.store.cards()
        self.service.source.side_effect = OSError('Source unavailable.')
        await self.command('inspect')
        self.assertEqual(self.store.cards(),before)

    async def test_inspect_keeps_a_foreign_summary_lease(self):
        self.store.request_refresh('requested')
        self.assertTrue(self.store.claim_summary('requested','key','other-owner'))
        before = self.store.cards()
        await self.command('inspect')
        self.assertEqual(self.store.cards(),before)
        self.assertFalse(self.store.claim_summary('first','other-key','this-owner'))

    async def test_requested_error_is_reported_and_service_closes(self):
        with patch('kanban.service.generate_summary',AsyncMock(side_effect=ValueError('Requested summary failed.'))):
            with self.assertRaisesRegex(RuntimeError,'Requested summary failed'):
                await self.command('summarize')
        self.service.close.assert_awaited_once()

    async def test_other_card_error_does_not_fail_the_requested_summary(self):
        with self.store.connect() as db:
            db.execute("UPDATE cards SET generation_error='Unrelated failure' WHERE thread_id='first'")
        summary = {'context':'Fixture context.','last_run':'Fixture result.','model':'fixture','effort':'low'}
        with patch('kanban.service.generate_summary',AsyncMock(return_value=summary)) as generate:
            result = await self.command('summarize')
            generate.assert_awaited_once()
        self.assertEqual(result['generation']['error'],'Unrelated failure')
        target = next(card for card in result['cards'] if card['thread_id'] == 'requested')
        self.assertIsNone(target['generation']['error'])
        self.service.close.assert_awaited_once()

    async def test_no_selected_chat_reports_failure_and_closes(self):
        self.store.put('thread_id',None)
        self.service.source.side_effect = None
        self.service.source.return_value = None
        with self.assertRaisesRegex(ValueError,'Select a local chat'):
            await self.command('summarize')
        self.service.close.assert_awaited_once()


if __name__ == '__main__':
    unittest.main()
