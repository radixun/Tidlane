"""Check card icons, label migration, and messages to an existing writer."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'plugin/webkanban'))
from kanban.store import Store
from kanban.codex import RPCError
import test_card_actions as fixtures

class InterfaceStoreTests(unittest.TestCase):
    def test_card_icon_is_local_to_board_and_can_be_reset(self):
        with tempfile.TemporaryDirectory() as directory:
            store=Store(Path(directory)/'board.sqlite3');store.select_many(['chat'])
            other=Store(store.path,store.create_board('Other'));other.select_many(['chat'])
            icon={'type':'icon','value':'brain','color':'blue'}
            store.card_appearance('chat',icon)
            self.assertEqual(json.loads(Store(store.path).cards()[0]['appearance']),icon)
            self.assertIsNone(other.cards()[0]['appearance'])
            with self.assertRaises(ValueError):store.card_appearance('missing',icon)
            with self.assertRaises(ValueError):store.card_appearance('chat',{'type':'icon','value':'bad'})
            store.card_appearance('chat',None)
            self.assertIsNone(store.cards()[0]['appearance'])

    def test_english_migration_keeps_custom_names_and_is_applied_once(self):
        with tempfile.TemporaryDirectory() as directory:
            store=Store(Path(directory)/'board.sqlite3')
            with store.connect() as db:
                db.execute("DELETE FROM state WHERE key='english_labels'")
                db.execute("UPDATE boards SET title='Стандартная' WHERE id='default'")
                db.execute("UPDATE columns SET title='Не начат' WHERE id='not_started'")
                db.execute("UPDATE columns SET title='Мой статус' WHERE id='completed'")
            store=Store(store.path)
            self.assertEqual(store.boards()[0]['title'],'Standard')
            self.assertEqual(store.columns()[0]['title'],'Inbox')
            self.assertEqual(store.columns()[2]['title'],'Мой статус')
            store.rename_column('not_started','Не начат')
            self.assertEqual(Store(store.path).columns()[0]['title'],'Не начат')

class ExistingWriterTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.CardActionsTests.asyncSetUp
    asyncTearDown = fixtures.CardActionsTests.asyncTearDown
    async def test_existing_writer_accepts_one_queue_message_without_settings_or_takeover(self):
        self.thread['status']={'type':'notLoaded'}
        self.transcript['source_settings']={'permissionProfile':{'id':':read-only'}}
        self.service.board=AsyncMock(return_value={'cards':[]})
        self.service.archived_chats=AsyncMock(return_value=set())
        self.rpc.call.return_value={'queuedSubmission':{'id':'queued'}}
        result=await self.service.send_message('source','Work')
        self.assertEqual([c.args[0] for c in self.rpc.call.call_args_list],['thread/queue/add'])
        self.assertEqual(result['sent']['status'],'queued')

    async def test_existing_writer_does_not_silently_ignore_changed_settings(self):
        self.thread['status']={'type':'notLoaded'}
        self.transcript['source_settings']={'permissionProfile':{'id':':read-only'},'model':'old','effort':'low'}
        self.service.archived_chats=AsyncMock(return_value=set())
        self.service.catalog=AsyncMock(return_value=[{'id':'new','defaultReasoningEffort':'low','supportedReasoningEfforts':[{'reasoningEffort':'low'}]}])
        self.rpc.call.side_effect=RPCError('already has a live local writer')
        with self.assertRaisesRegex(ValueError,'Select Reset'):
            await self.service.send_message('source','Work',model='new')
        self.assertEqual(self.rpc.call.await_count,0)

    async def test_running_source_accepts_queue_without_resume(self):
        self.thread['status']={'type':'notLoaded'}
        self.transcript['run']['status']='in_progress'
        self.service.archived_chats=AsyncMock(return_value=set())
        self.service.board=AsyncMock(return_value={'cards':[]})
        self.rpc.call.return_value={'queuedSubmission':{'id':'queued'}}
        await self.service.send_message('source','Work')
        self.assertEqual(self.rpc.call.call_args.args[0],'thread/queue/add')
        self.assertEqual(self.rpc.call.await_count,1)
