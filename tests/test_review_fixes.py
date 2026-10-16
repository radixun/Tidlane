"""Check draft start locks, creation receipts, and local transcript paths."""
import asyncio
import base64
import importlib.util
import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import AsyncMock, patch

import test_ideas as fixtures
from kanban.service import Service
from kanban.store import Store
from kanban.transcript import read_transcript


class DraftStartTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.IdeaTests.asyncSetUp
    asyncTearDown = fixtures.IdeaTests.asyncTearDown
    save = fixtures.IdeaTests.save

    async def hold_start(self):
        self.save()
        entered, release = asyncio.Event(), asyncio.Event()
        original = self.rpc.call.side_effect
        async def call(method, params):
            if method == 'thread/name/set':
                entered.set()
                await release.wait()
            elif method == 'thread/read' and entered.is_set():
                release.set()
            return await original(method, params)
        self.rpc.call.side_effect = call
        task = asyncio.create_task(self.service.move_card(self.id, 'in_progress'))
        await asyncio.wait_for(entered.wait(), 2)
        return task, release

    async def test_second_window_cannot_claim_a_chat_during_preparation(self):
        task, release = await self.hold_start()
        try:
            with self.assertRaises(ValueError):
                await self.service.move_card(self.id, 'in_progress')
        finally:
            release.set()
            await asyncio.gather(task, return_exceptions=True)
        self.assertEqual(self.native_admit.call_count, 1)
        self.assertEqual(self.store.idea(self.id)['state'], 'linked')

    async def test_removal_stays_blocked_after_the_chat_id_is_saved(self):
        task, release = await self.hold_start()
        try:
            other = Store(self.path)
            self.assertEqual(other.idea(self.id)['source_thread_id'], 'new-chat')
            for remove in (lambda: other.remove(self.id), lambda: other.remove_many([self.id]), lambda: other.clear_column('not_started')):
                with self.assertRaises(ValueError):
                    remove()
        finally:
            release.set()
            await asyncio.gather(task, return_exceptions=True)
        self.assertEqual(self.native_admit.call_count, 1)
        self.assertEqual(self.store.cards()[0]['thread_id'], 'new-chat')

    async def test_image_only_draft_starts_once_and_keeps_its_file(self):
        files = [{'name':'screen.png', 'type':'image/png', 'data':base64.b64encode(b'image fixture').decode()}]
        self.store.update_idea(self.id, '', None, 0, files)
        await self.service.move_card(self.id, 'in_progress')
        text = self.native_admit.call_args.args[1]
        path = Path(text.split('Attached image: ')[1].split('\n')[0])
        self.assertEqual(path.read_bytes(), b'image fixture')
        await self.service.move_card(self.id, 'in_progress')
        self.assertEqual(self.native_admit.call_count, 1)


class CreationReceiptTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'board.sqlite3'
        self.store = Store(self.path)

    def test_retry_after_restart_keeps_one_card_and_later_edits(self):
        idea = self.store.create_idea('not_started', 'Check the task.', creation_id='create-1')
        self.store.update_idea(idea, 'Keep the later text.', None, 0)
        restarted = Store(self.path)
        self.assertEqual(restarted.create_idea('not_started', 'Check the task.', creation_id='create-1'), idea)
        self.assertEqual(len(restarted.cards()), 1)
        self.assertEqual(restarted.idea(idea)['text'], 'Keep the later text.')
        with self.assertRaises(ValueError):
            restarted.create_idea('not_started', 'Different task.', creation_id='create-1')

    def test_retry_does_not_restore_a_removed_card_or_require_its_old_column(self):
        idea = self.store.create_idea('not_started', 'Check the task.', creation_id='create-1')
        self.store.remove(idea)
        self.store.delete_column('not_started', 'completed')
        self.assertEqual(Store(self.path).create_idea('not_started', 'Check the task.', creation_id='create-1'), idea)
        self.assertEqual(self.store.cards(), [])

    def test_receipts_stay_on_their_board_and_new_requests_create_new_cards(self):
        first = self.store.create_idea('not_started', 'Check.', creation_id='create-1')
        second = self.store.create_idea('not_started', 'Check.', creation_id='create-2')
        other = Store(self.path, self.store.create_board('Other'))
        third = other.create_idea(other.columns()[0]['id'], 'Check.', creation_id='create-1')
        self.assertEqual(len({first, second, third}), 3)

    def test_concurrent_creations_keep_one_receipt_and_one_card(self):
        def create(_):
            return Store(self.path).create_idea('not_started', 'Check.', creation_id='create-1')
        with ThreadPoolExecutor(max_workers=3) as workers:
            ids = list(workers.map(create, range(6)))
        self.assertEqual(len(set(ids)), 1)
        self.assertEqual(len(self.store.cards()), 1)

    def test_rejected_creation_does_not_reserve_its_id(self):
        with self.assertRaises(ValueError):
            self.store.create_idea('missing', 'Check.', creation_id='create-1')
        idea = self.store.create_idea('not_started', 'Check.', creation_id='create-1')
        self.assertEqual(self.store.cards()[0]['thread_id'], idea)


class CreateToolTests(unittest.IsolatedAsyncioTestCase):
    async def test_lost_board_response_can_be_retried_without_another_card(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {'WEBKANBAN_DATA_DIR':directory, 'WEBKANBAN_AUTO_SUMMARY':'0'}):
                path = Path(__file__).resolve().parents[1] / 'plugin/webkanban/server.py'
                spec = importlib.util.spec_from_file_location('review_fixture_server', path)
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                service = module.root_service
                try:
                    service.board = AsyncMock(side_effect=OSError('Board response lost.'))
                    args = {'board_id':'default', 'column_id':'not_started', 'text':'Check.', 'creation_id':'create-1'}
                    with self.assertRaises(OSError):
                        await module.call_tool('create_idea', args)
                    service.board = AsyncMock(return_value={'board_id':'default', 'cards':service.store.cards()})
                    result = await module.call_tool('create_idea', args)
                    self.assertEqual(len(service.store.cards()), 1)
                    self.assertEqual(result['created_idea_id'], service.store.cards()[0]['thread_id'])
                    tool = next(t for t in await module.list_tools() if t.name == 'create_idea')
                    self.assertIn('creation_id', tool.inputSchema['properties'])
                    self.assertNotIn('creation_id', tool.inputSchema['required'])
                finally:
                    await service.close()


class TranscriptHomeTests(unittest.TestCase):
    def test_custom_home_accepts_sessions_and_archives_and_rejects_other_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory) / 'codex'
            with patch.dict(os.environ, {'CODEX_HOME':str(home)}):
                for name in ('sessions', 'archived_sessions', 'outside'):
                    path = home / name / 'rollout.jsonl'
                    path.parent.mkdir(parents=True)
                    path.write_text(json.dumps({'type':'session_meta', 'payload':{'id':'fixture'}}) + '\n')
                    if name == 'outside':
                        with self.assertRaises(ValueError):
                            read_transcript(path, 'fixture')
                    else:
                        self.assertEqual(read_transcript(path, 'fixture')['run']['status'], 'not_started')
                    self.assertEqual(Service.archived_path({'path':str(path)}), name == 'archived_sessions')


if __name__ == '__main__':
    unittest.main()
