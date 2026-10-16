"""Check chat names and board settings without source work."""
import json
import sys
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'plugin/webkanban'))
from kanban.service import Service
from kanban.store import Store


class CardSettingsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / 'board.sqlite3')
        self.store.select_many(['chat'])
        self.service = Service(self.store, auto_summary=False)
        self.service.board = AsyncMock(return_value={'board_id':'default'})
        self.name = 'Original Name'
        self.calls = []
        self.failure = None

        async def call(method, args):
            self.calls.append((method, args))
            if method == 'thread/read':
                return {'thread':{'id':'chat', 'name':self.name}}
            if method == 'thread/name/set':
                if self.failure == 'reject':
                    raise ValueError('The rename was rejected.')
                self.name = args['name']
                if self.failure == 'lost':
                    raise TimeoutError('The rename reply was lost.')
                return {}
            raise AssertionError('Unexpected source request: ' + method)

        @asynccontextmanager
        async def reader():
            class RPC:
                pass
            rpc = RPC()
            rpc.call = call
            yield rpc

        self.reader = patch('kanban.service.reader', reader)
        self.reader.start()

    async def asyncTearDown(self):
        self.reader.stop()
        await self.service.close()
        self.temp.cleanup()

    async def save(self, **changes):
        args = {'thread_id':'chat', 'column_id':'completed', 'color':12, 'appearance':{'type':'emoji','value':'🎯'}, 'title':'Manual Name'}
        args.update(changes)
        return await self.service.update_card_settings(**args)

    async def test_rename_changes_source_name_without_start_resume_or_queue(self):
        await self.save()
        self.assertEqual(self.name, 'Manual Name')
        self.assertEqual([method for method, _ in self.calls], ['thread/read','thread/name/set','thread/read'])
        saved = Store(self.store.path).cards()[0]
        self.assertEqual((saved['column_id'],saved['color'],json.loads(saved['appearance'])['value']), ('completed',12,'🎯'))

    async def test_rejected_rename_keeps_all_card_settings(self):
        self.failure = 'reject'
        before = self.store.cards()
        with self.assertRaises(ValueError):
            await self.save()
        self.assertEqual(self.name, 'Original Name')
        self.assertEqual(self.store.cards(), before)

    async def test_lost_rename_reply_can_be_checked_by_an_idempotent_save(self):
        self.failure = 'lost'
        before = self.store.cards()
        with self.assertRaises(TimeoutError):
            await self.save()
        self.assertEqual(self.store.cards(), before)
        self.failure = None
        await self.save()
        self.assertEqual(sum(method == 'thread/name/set' for method, _ in self.calls), 1)
        self.assertEqual(self.store.cards()[0]['color'], 12)

    async def test_invalid_card_settings_cannot_rename_a_chat(self):
        for changes in [{'thread_id':'missing'}, {'column_id':'missing'}, {'color':50}, {'title':'   '}, {'title':'x'*201}, {'appearance':{'type':'icon','value':'bad'}}]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                await self.save(**changes)
        self.assertEqual(self.calls, [])

    async def test_draft_card_settings_preserve_text_and_start_state(self):
        idea = self.store.create_idea('not_started', 'Prepare the project.')
        before = self.store.idea(idea)
        await self.save(thread_id=idea, title=None)
        self.assertEqual(self.store.idea(idea), before)
        self.assertEqual(self.calls, [])
        saved = next(c for c in self.store.cards() if c['thread_id'] == idea)
        self.assertEqual(saved['color'], 12)
        with self.assertRaises(ValueError):
            await self.save(thread_id=idea)


class BoardSettingsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / 'board.sqlite3')
        self.service = Service(self.store, auto_summary=False)
        self.service.validate_model = AsyncMock()
        self.service.list_chats = AsyncMock(return_value={'chats':[{'thread_id':'old'}]})

    async def asyncTearDown(self):
        await self.service.close()
        self.temp.cleanup()

    async def test_save_keeps_scope_and_records_catalog_before_activation(self):
        other = Store(self.store.path, self.store.create_board('Other'))
        await self.service.settings(fast=False, completed_column_id='closed', auto_add={'mode':'all','project_id':None})
        config = self.store.auto_add()
        self.assertEqual(config['mode'], 'all')
        self.assertEqual(other.auto_add()['mode'], 'off')
        self.assertEqual(self.store.settings()['completed_column_id'], 'closed')
        self.assertFalse(other.settings()['fast'])
        self.assertEqual(self.store.apply_auto_add(config,[{'thread_id':'old','created_at':config['enabled_at']+1}]), 0)
        await self.service.settings(auto_add={'mode':'all','project_id':None})
        self.assertEqual(self.store.auto_add()['revision'], config['revision'])
        self.service.list_chats.assert_awaited_once()

    async def test_catalog_failure_changes_neither_setting(self):
        before = self.store.settings()
        self.service.list_chats.side_effect = ValueError('Catalog unavailable.')
        with self.assertRaises(ValueError):
            await self.service.settings(fast=False, auto_add={'mode':'all','project_id':None})
        self.assertEqual(self.store.settings(), before)
        self.assertEqual(self.store.auto_add()['mode'], 'off')

    async def test_invalid_destination_rolls_back_settings_and_activation(self):
        before = self.store.settings()
        with self.assertRaises(ValueError):
            await self.service.settings(fast=False, completed_column_id='missing', auto_add={'mode':'all','project_id':None})
        self.assertEqual(self.store.settings(), before)
        self.assertEqual(self.store.auto_add()['mode'], 'off')


if __name__ == '__main__':
    unittest.main()
