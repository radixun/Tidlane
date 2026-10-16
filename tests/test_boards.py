"""Check board migration, data isolation, and shared summary limits."""

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from contextlib import closing

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'plugin/webkanban'))
from kanban.store import Store
from kanban.service import Service


class BoardTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / 'board.sqlite3'
        self.default = Store(self.path)
        self.board_id = self.default.create_board('Разработка', {'type':'emoji','value':'🛠️'})
        self.custom = Store(self.path, self.board_id)

    def tearDown(self):
        self.directory.cleanup()

    def column(self, kind):
        return next(c['id'] for c in self.custom.columns() if c['kind'] == kind)

    def test_empty_board_and_metadata_survive_restart(self):
        self.assertEqual(self.custom.cards(), [])
        self.assertEqual(len(self.custom.columns()), 4)
        self.assertTrue(set(c['id'] for c in self.default.columns()).isdisjoint(c['id'] for c in self.custom.columns()))
        self.custom.update_board('Менеджмент', {'type':'icon','value':'book','color':'blue'})
        boards = Store(self.path).boards()
        self.assertEqual(boards[0], {'id':'default','title':'Standard','appearance':None})
        self.assertEqual(boards[1]['title'], 'Менеджмент')
        self.assertEqual(boards[1]['appearance']['value'], 'book')
        with self.assertRaises(ValueError): Store(self.path, 'missing')
        for title,appearance in [('',None), ('x'*61,None), ('Board',{'type':'icon','value':'missing'})]:
            with self.assertRaises(ValueError): self.default.create_board(title,appearance)
        self.assertEqual(len(self.default.boards()), 2)

    def test_same_chat_has_independent_position_color_and_removal(self):
        self.default.select_many(['same','other'])
        self.custom.select_many(['same','other'])
        self.custom.color('same', 19)
        self.custom.move('other', self.column('not_started'), 'same')
        self.assertEqual([c['thread_id'] for c in self.custom.cards()], ['other','same'])
        self.assertEqual([c['thread_id'] for c in self.default.cards()], ['same','other'])
        self.assertEqual(self.default.cards()[0]['color'], 0)
        self.custom.remove('same')
        self.assertEqual(len(self.default.cards()), 2)
        self.assertEqual(len(self.custom.cards()), 1)
        self.assertEqual(Store(self.path,self.board_id).cards(),self.custom.cards())

    def test_status_movement_and_column_changes_stay_on_board(self):
        self.default.select_many(['same'])
        self.custom.select_many(['same'])
        run = {'status':'in_progress','turn_id':'one'}
        self.custom.observe_run('same',run,True)
        self.assertEqual(self.custom.cards()[0]['column_id'],self.column('in_progress'))
        self.assertEqual(self.default.cards()[0]['column_id'],'not_started')
        self.custom.set_column_hidden(self.column('in_progress'),True)
        self.custom.delete_column(self.column('completed'))
        self.custom.create_column('Review')
        self.assertEqual(len(self.default.columns()),4)
        self.assertFalse(any(c['hidden'] for c in self.default.columns()))
        self.assertNotIn('completed', [c['kind'] for c in Store(self.path,self.board_id).columns()])
        self.custom.sort_cards('active_first')
        self.custom.sort_cards('newest_first')

    def test_foreign_column_ids_are_rejected_without_data_changes(self):
        self.custom.select_many(['same'])
        before = self.custom.cards()
        actions = [lambda: self.custom.move('same','completed'),
                   lambda: self.custom.update_column('completed','Changed'),
                   lambda: self.custom.delete_column('completed'),
                   lambda: self.custom.set_column_hidden('completed',True),
                   lambda: self.custom.delete_column(self.column('completed'),'not_started')]
        for action in actions:
            with self.assertRaises(ValueError): action()
            self.assertEqual(self.custom.cards(),before)
        self.assertEqual(self.default.columns()[2]['title'],'Done')

    def test_board_preferences_and_column_order_are_independent(self):
        self.custom.set_compact_mode(True)
        self.custom.set_column_lock(False)
        ids = [c['id'] for c in self.custom.columns()]
        self.custom.reorder_columns(ids[::-1])
        self.assertEqual([c['id'] for c in Store(self.path,self.board_id).columns()], ids[::-1])
        self.assertTrue(self.custom.get('compact_cards'))
        self.assertFalse(self.default.get('compact_cards',False))
        self.assertTrue(self.default.get('columns_locked',True))
        with self.assertRaises(ValueError): self.custom.reorder_columns([c['id'] for c in self.default.columns()])
        self.custom.settings({'fast':False})
        self.assertFalse(self.default.settings()['fast'])
        self.custom.select_many(['custom'])
        self.default.select_many(['default'])
        self.assertEqual(self.custom.get('thread_id'),'custom')
        self.assertEqual(self.default.get('thread_id'),'default')
        self.custom.remove('custom')
        self.assertEqual(self.default.get('thread_id'),'default')

    def test_refresh_and_lease_are_scoped_but_inference_limit_is_shared(self):
        self.default.select_many(['same'])
        self.custom.select_many(['same','closed'])
        self.custom.move('closed',self.column('closed'))
        self.custom.request_refresh()
        self.assertEqual([c['refresh_pending'] for c in self.custom.cards()], [1,0])
        self.assertEqual(self.default.cards()[0]['refresh_pending'],0)
        self.assertTrue(self.custom.claim_summary('same','key','worker'))
        self.assertFalse(self.default.claim_summary('same','key','other'))
        self.default.finish_summary('same','key','other',{'context':'Wrong'})
        self.assertIsNone(self.custom.cards()[0]['summary'])
        self.custom.finish_summary('same','key','worker',{'context':'Saved'},revision=1)
        self.assertEqual(json.loads(self.custom.cards()[0]['summary'])['context'],'Saved')
        self.assertIsNone(self.default.cards()[0]['summary'])
        self.assertTrue(self.default.claim_summary('same','key','other'))
        self.default.remove('same')
        self.assertFalse(self.custom.claim_summary('same','next','worker'))
        self.default.finish_summary('same','key','other',error='Stopped')
        self.assertTrue(self.custom.claim_summary('same','next','worker'))

    def test_previous_schema_preserves_all_saved_fields_and_deleted_defaults(self):
        path = Path(self.directory.name) / 'previous.sqlite3'
        with closing(sqlite3.connect(path)) as db, db:
            db.execute('CREATE TABLE state (key TEXT PRIMARY KEY,value TEXT NOT NULL)')
            db.executemany('INSERT INTO state VALUES (?,?)', [('board_schema','2'),('columns_initialized','true'),('compact_cards','true'),('columns_locked','false'),('model','"saved-model"')])
            db.execute('CREATE TABLE columns (id TEXT PRIMARY KEY,title TEXT NOT NULL,kind TEXT,position INTEGER NOT NULL,appearance TEXT,hidden INTEGER NOT NULL DEFAULT 0)')
            db.execute("INSERT INTO columns VALUES ('not_started','Saved','not_started',0,NULL,1)")
            db.execute('''CREATE TABLE cards (thread_id TEXT PRIMARY KEY,column_id TEXT NOT NULL,color INTEGER NOT NULL,summary TEXT,last_run_key TEXT,summary_key TEXT,attempt_key TEXT,attempts INTEGER NOT NULL DEFAULT 0,retry_after REAL NOT NULL DEFAULT 0,generation_error TEXT,generation_owner TEXT,generation_until REAL NOT NULL DEFAULT 0,refresh_revision INTEGER NOT NULL DEFAULT 0,refresh_pending INTEGER NOT NULL DEFAULT 0,position INTEGER NOT NULL DEFAULT 0,last_run_started_at REAL)''')
            db.execute("INSERT INTO cards (thread_id,column_id,color,summary,summary_key,position,refresh_pending) VALUES ('chat','not_started',7,'{\"context\":\"Keep\"}','saved-key',3,1)")
            expected = dict(zip([d[0] for d in db.execute('SELECT * FROM cards').description],db.execute('SELECT * FROM cards').fetchone()))
        store = Store(path)
        actual = store.cards()[0]
        self.assertEqual(actual.pop('board_id'),'default')
        self.assertIsNone(actual.pop('appearance'))
        self.assertEqual(actual,expected)
        self.assertEqual(len(store.columns()),1)
        self.assertTrue(store.columns()[0]['hidden'])
        self.assertTrue(store.get('compact_cards'))
        self.assertFalse(store.get('columns_locked'))
        self.assertEqual(store.settings()['model'],'saved-model')
        self.assertEqual(Store(path).cards()[0]['summary_key'],'saved-key')


class BoardServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_board_reply_contains_current_board_and_catalog(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory)/'board.sqlite3')
            board_id = store.create_board('Development',{'type':'emoji','value':'🧪'})
            service = Service(Store(store.path,board_id),auto_summary=False)
            try:
                result = await service.board()
                self.assertEqual(result['board_id'],board_id)
                self.assertEqual(len(result['boards']),2)
                self.assertEqual(result['cards'],[])
                self.assertEqual(result['boards'][1]['appearance']['value'],'🧪')
            finally:
                await service.close()


if __name__ == '__main__':
    unittest.main()
