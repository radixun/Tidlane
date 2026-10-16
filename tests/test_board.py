"""Check board migration, manual moves, and automatic summary admission."""

import asyncio
import json
import sqlite3
import sys
import tempfile
import time
import unittest
from contextlib import closing, asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'plugin/webkanban'))
from kanban.service import Service
from kanban.store import Store


class BoardStoreTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / 'board.sqlite3'

    def tearDown(self):
        self.directory.cleanup()

    def test_migration_preserves_card_and_summary_and_sets_light_defaults_once(self):
        summary = {'context':'Saved context', 'last_run':'Saved result'}
        with closing(sqlite3.connect(self.path)) as db:
            with db:
                db.execute('CREATE TABLE state (key TEXT PRIMARY KEY,value TEXT NOT NULL)')
                for key, value in {'thread_id':'source','model':'gpt-6.1-sol','effort':'high','summary':summary}.items():
                    db.execute('INSERT INTO state VALUES (?,?)', (key,json.dumps(value)))
        store = Store(self.path)
        self.assertEqual(json.loads(store.cards()[0]['summary']), summary)
        self.assertEqual(store.settings(), {'draft_model':'','draft_effort':'','model':'gpt-6-luna','effort':'low','auto_move':True,'fast':True,'language':'en','idea_column_id':'not_started','running_column_id':'in_progress','completed_column_id':'completed'})
        store.settings({'model':'custom','effort':'medium'})
        self.assertEqual(Store(self.path).settings()['model'], 'custom')

    def test_explicit_add_and_remove_preserve_other_cards(self):
        store = Store(self.path)
        for tid in ('first','second','first'):
            store.select(tid,'unused','unused')
        self.assertEqual(len(store.cards()),2)
        store.remove('second')
        self.assertEqual(store.cards()[0]['thread_id'],'first')

    def test_manual_move_survives_poll_and_custom_closed_survive_new_runs(self):
        store = Store(self.path)
        store.select('source','','')
        run = {'turn_id':'one','status':'in_progress'}
        self.assertEqual(store.observe_run('source',run,True),'in_progress')
        store.move('source','completed')
        self.assertEqual(store.observe_run('source',run,True),'completed')
        store.create_column('Review')
        custom = store.columns()[-1]['id']
        store.move('source',custom)
        self.assertEqual(store.observe_run('source',{'turn_id':'two','status':'completed'},True),custom)
        store.move('source','closed')
        self.assertEqual(store.observe_run('source',{'turn_id':'three','status':'in_progress'},True),'closed')

    def test_automatic_movement_can_be_disabled_and_errors_do_not_mean_done(self):
        store = Store(self.path)
        store.select('source','','')
        self.assertEqual(store.observe_run('source',{'turn_id':'one','status':'in_progress'},False),'not_started')
        self.assertEqual(store.observe_run('source',{'turn_id':'two','status':'interrupted'},True),'not_started')

    def test_deleting_custom_column_preserves_cards_and_default_columns(self):
        store = Store(self.path)
        store.select('source','','')
        store.create_column('Review')
        custom=store.columns()[-1]['id']
        store.move('source',custom)
        store.delete_column(custom)
        self.assertEqual(store.cards()[0]['column_id'],'not_started')
        store.delete_column('closed')
        self.assertNotIn('closed',{column['id'] for column in store.columns()})
        with self.assertRaises(ValueError):store.move('source','missing')
        with self.assertRaises(ValueError):store.color('source',True)
        with self.assertRaises(ValueError):store.color('source',20)

    def test_cross_instance_lease_deduplicates_and_preserves_saved_settings(self):
        first,second=Store(self.path),Store(self.path)
        first.select('source','','')
        first.select('another','','')
        self.assertTrue(first.claim_summary('source','key','owner'))
        self.assertFalse(second.claim_summary('source','key','other'))
        self.assertFalse(second.claim_summary('another','key','other'))
        second.settings({'effort':'medium'})
        first.finish_summary('source','key','owner',{'context':'Context','last_run':'Result'})
        self.assertFalse(second.claim_summary('source','key','other'))
        self.assertEqual(second.settings()['effort'],'medium')
        self.assertTrue(second.claim_summary('source','new-turn','other'))

    def test_failure_backoff_and_crash_lease_recovery(self):
        store=Store(self.path)
        store.select('source','','')
        with patch('kanban.store.time.time',return_value=1000):
            self.assertTrue(store.claim_summary('source','key','owner'))
            self.assertFalse(store.claim_summary('source','key','other'))
        with patch('kanban.store.time.time',return_value=1301):
            self.assertTrue(store.claim_summary('source','key','other'))
            store.finish_summary('source','key','other',error='Unavailable')
            self.assertFalse(store.claim_summary('source','key','third'))
        self.assertEqual(store.cards()[0]['generation_error'],'Unavailable')


class AutomaticSummaryTests(unittest.IsolatedAsyncioTestCase):
    async def test_board_poll_schedules_first_summary_and_new_completion_only(self):
        with tempfile.TemporaryDirectory() as directory:
            service=Service(Store(Path(directory)/'board.sqlite3'),auto_summary=True)
            service.store.select('source','','')
            transcript={'run':{'status':'in_progress','turn_id':'active'}, 'summary_input':{'initial_requests':['Task'],'last_completed_turn':{'id':'first','messages':[]}}}
            service.source=AsyncMock(side_effect=lambda *args: ({'id':'source','name':'Source','cwd':'/project'}, {'available':True,'goal':None}, transcript))
            service.validate_model=AsyncMock()
            @asynccontextmanager
            async def fake_reader():yield None
            generate=AsyncMock(return_value={'context':'Context','last_run':'Result'})
            try:
                with patch('kanban.service.reader',fake_reader),patch('kanban.service.generate_summary',generate):
                    board=await service.board()
                    self.assertTrue(board['cards'][0]['generation']['running'])
                    await service.task
                    await service.board()
                    self.assertEqual(generate.await_count,1)
                    transcript['summary_input']['last_completed_turn']={'id':'active','messages':[]}
                    transcript['run']['status']='completed'
                    board=await service.board()
                    self.assertEqual(board['cards'][0]['column_id'],'completed')
                    await service.task
                    self.assertEqual(generate.await_count,2)
            finally:await service.close()

    async def test_completed_turn_updates_once_and_does_not_use_active_turn(self):
        with tempfile.TemporaryDirectory() as directory:
            service=Service(Store(Path(directory)/'board.sqlite3'),auto_summary=False)
            service.store.select('source','','')
            service.validate_model=AsyncMock()
            source={'initial_requests':['Task'],'last_completed_turn':{'id':'first','messages':[]}}
            generate=AsyncMock(return_value={'context':'Context','last_run':'Result','model':'gpt-6-luna','effort':'low'})
            with patch('kanban.service.generate_summary',generate):
                self.assertTrue(await service.start_summary('source',source,service.values()))
                await service.task
                self.assertFalse(await service.start_summary('source',source,service.values()))
                source={**source,'last_completed_turn':{'id':'second','messages':[]}}
                self.assertTrue(await service.start_summary('source',source,service.values()))
                await service.task
            self.assertEqual(generate.await_count,2)
            self.assertEqual(json.loads(service.store.cards()[0]['summary'])['source_turn_id'],'second')

    async def test_model_change_during_generation_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            service=Service(Store(Path(directory)/'board.sqlite3'),auto_summary=False)
            service.store.select('source','','')
            service.validate_model=AsyncMock()
            gate=asyncio.Event()
            async def generate(*args):
                await gate.wait()
                return {'context':'Context','last_run':'Result'}
            with patch('kanban.service.generate_summary',generate):
                await service.start_summary('source',{'initial_requests':['Build the tool.'],'last_completed_turn':None},service.values())
                service.store.settings({'model':'changed','effort':'medium'})
                gate.set()
                await service.task
            self.assertEqual(service.values()['model'],'changed')


if __name__=='__main__':unittest.main()
