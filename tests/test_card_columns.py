"""Check stored card order and changes to status columns."""

import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'plugin/webkanban'))
from kanban.store import Store


class CardColumnTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / 'board.sqlite3'
        self.store = Store(self.path)

    def tearDown(self):
        self.directory.cleanup()

    def ids(self,column='not_started'):
        return [card['thread_id'] for card in self.store.cards() if card['column_id']==column]

    def test_manual_order_persists_and_omitted_target_preserves_old_call(self):
        self.store.select_many(['a','b','c'])
        self.store.move('c','not_started','a')
        self.assertEqual(self.ids(),['c','a','b'])
        self.store.move('c','not_started')
        self.assertEqual(self.ids(),['c','a','b'])
        self.store.move('c','not_started',None)
        self.assertEqual(self.ids(),['a','b','c'])
        self.store = Store(self.path)
        self.assertEqual(self.ids(),['a','b','c'])
        self.store.select_many(['b','d'])
        self.assertEqual(self.ids(),['a','b','c','d'])

    def test_cross_column_insert_and_stale_drop_do_not_lose_cards(self):
        self.store.select_many(['a','b','c'])
        self.store.move('c','completed')
        self.store.move('a','completed','c')
        self.assertEqual(self.ids('completed'),['a','c'])
        before = self.store.cards()
        for tid,column,target in [('b','completed','gone'),('b','gone',None),('gone','completed',None)]:
            with self.assertRaises(ValueError):
                self.store.move(tid,column,target)
            self.assertEqual(self.store.cards(),before)
        self.store.move('c','completed','c')
        self.assertEqual(self.store.cards(),before)

    def test_sort_uses_run_start_with_null_oldest_and_manual_order_after_sort(self):
        self.store.select_many(['never','old','new','equal'])
        for tid,stamp in [('old','2026-10-12T01:00:00Z'),('new','2026-10-12T03:00:00+00:00'),('equal','2026-10-12T03:00:00Z')]:
            self.store.observe_run(tid,{'status':'completed','turn_id':tid,'started_at':stamp},False)
        self.store.sort_cards('newest_first')
        self.assertEqual(self.ids(),['new','equal','old','never'])
        self.store.move('never','not_started','new')
        self.store.observe_run('new',{'status':'completed','turn_id':'new','started_at':'2026-10-12T03:00:00Z'},False)
        self.assertEqual(self.ids(),['never','new','equal','old'])
        self.store.sort_cards('newest_last')
        self.assertEqual(self.ids(),['never','old','new','equal'])
        self.assertEqual(Store(self.path).cards(),self.store.cards())
        with self.assertRaises(ValueError):
            self.store.sort_cards('arbitrary_sql')

    def test_auto_move_appends_and_keeps_same_run_manual_position(self):
        self.store.select_many(['a','b','c'])
        run = {'status':'in_progress','turn_id':'one','started_at':1234}
        self.store.observe_run('a',run,True)
        self.store.observe_run('b',run,True)
        self.assertEqual(self.ids('in_progress'),['a','b'])
        self.store.move('b','in_progress','a')
        self.store.observe_run('a',run,True)
        self.store.observe_run('b',run,True)
        self.assertEqual(self.ids('in_progress'),['b','a'])
        self.store.observe_run('c',run,True)
        self.assertEqual(self.ids('in_progress'),['b','a','c'])

    def test_active_sort_uses_run_state_and_keeps_other_positions(self):
        self.store.select_many(['done','active1','never','active2','failed'])
        for tid,status in [('done','completed'),('active1','in_progress'),('active2','in_progress'),('failed','failed')]:
            self.store.observe_run(tid,{'status':status,'turn_id':tid},False)
        self.store.sort_cards('active_first')
        self.assertEqual(self.ids(),['active1','active2','done','never','failed'])
        self.assertEqual(Store(self.path).cards(),self.store.cards())
        self.store.move('done','not_started','active1')
        self.assertEqual(self.ids(),['done','active1','active2','never','failed'])

    def test_compact_mode_persists_without_summary_setting_changes(self):
        original=self.store.settings()
        self.assertFalse(self.store.get('compact_cards',False))
        self.store.set_compact_mode(True)
        self.assertTrue(Store(self.path).get('compact_cards'))
        self.assertEqual(self.store.settings(),original)
        with self.assertRaises(ValueError):self.store.set_compact_mode('false')
        self.store.set_compact_mode(False)
        self.assertFalse(Store(self.path).get('compact_cards'))

    def test_default_rename_and_appearance_preserve_status_and_refresh_rule(self):
        self.store.select_many(['a','b'])
        self.store.rename_column('in_progress','Active')
        self.store.update_column('in_progress',appearance={'type':'git','value':'open','color':'green'})
        self.assertEqual(self.store.observe_run('a',{'status':'in_progress','turn_id':'one'},True),'in_progress')
        self.store.rename_column('closed','Archive')
        self.store.move('b','closed')
        self.store.request_refresh()
        cards={card['thread_id']:card for card in self.store.cards()}
        self.assertEqual(cards['a']['refresh_pending'],1)
        self.assertEqual(cards['b']['refresh_pending'],0)
        column=next(c for c in Store(self.path).columns() if c['id']=='in_progress')
        self.assertEqual(column['kind'],'in_progress')
        self.assertEqual(column['title'],'Active')
        self.assertEqual(column['appearance'],{'type':'git','value':'open','color':'green'})

    def test_deleted_status_is_not_recreated_and_missing_destination_is_skipped(self):
        self.store.select_many(['a','b'])
        self.store.move('a','in_progress')
        self.store.delete_column('in_progress','not_started')
        self.assertEqual(self.ids(),['b','a'])
        self.store=Store(self.path)
        self.assertNotIn('in_progress',{c['id'] for c in self.store.columns()})
        self.assertEqual(self.store.observe_run('a',{'status':'in_progress','turn_id':'one'},True),'not_started')
        self.assertEqual(self.store.observe_run('a',{'status':'completed','turn_id':'one'},True),'completed')
        self.assertNotIn('in_progress',{card['column_id'] for card in self.store.cards()})

    def test_default_delete_destination_custom_semantics_and_no_last_delete(self):
        custom=self.store.create_column('Review')
        self.store.select_many(['a','b'])
        self.store.move('b',custom)
        self.store.delete_column('not_started',custom)
        self.assertEqual(self.ids(custom),['b','a'])
        self.assertEqual(self.store.observe_run('a',{'status':'in_progress','turn_id':'one'},True),custom)
        for col in ['in_progress','completed','closed']:
            self.store.delete_column(col,custom)
        self.assertEqual(self.store.select_many(['c']),1)
        self.assertEqual(self.ids(custom),['b','a','c'])
        with self.assertRaises(ValueError):
            self.store.delete_column(custom)
        self.assertEqual([c['id'] for c in Store(self.path).columns()],[custom])
        self.assertEqual(len(self.store.cards()),3)

    def test_delete_validation_is_atomic_and_fallback_prefers_not_started(self):
        custom=self.store.create_column('Review')
        self.store.select('a','','')
        self.store.move('a',custom)
        for destination in [custom,'missing']:
            with self.assertRaises(ValueError):
                self.store.delete_column(custom,destination)
            self.assertEqual(self.ids(custom),['a'])
        self.store.set_column_lock(False)
        ids=[c['id'] for c in self.store.columns()]
        self.store.reorder_columns(ids[::-1])
        self.store.delete_column(custom)
        self.assertEqual(self.ids(),['a'])

    def test_hide_column_preserves_order_cards_and_auto_moves(self):
        self.store.select('a','','')
        self.store.set_column_hidden('in_progress',True)
        self.assertEqual(self.store.observe_run('a',{'status':'in_progress','turn_id':'one'},True),'in_progress')
        columns=Store(self.path).columns()
        self.assertTrue(next(c for c in columns if c['id']=='in_progress')['hidden'])
        self.assertEqual([c['id'] for c in columns],['not_started','in_progress','completed','closed'])
        self.store.set_column_hidden('in_progress',False)
        self.assertEqual(self.ids('in_progress'),['a'])
        with self.assertRaises(ValueError):
            self.store.set_column_hidden('in_progress','false')

    def test_appearance_values_are_validated_and_can_be_reset(self):
        for appearance in [{'type':'emoji','value':'🧪'}, {'type':'icon','value':'function','color':'pink'},
                           {'type':'git','value':'frozen'}, {'type':'git','value':'merged','color':'purple'}]:
            self.store.update_column('completed',appearance=appearance)
            self.assertEqual(next(c for c in self.store.columns() if c['id']=='completed')['appearance'],appearance)
        self.store.update_column('completed',title='Done')
        self.assertIsNotNone(next(c for c in self.store.columns() if c['id']=='completed')['appearance'])
        for appearance in [{}, {'type':'icon','value':'missing'}, {'type':'git','value':'missing'},
                           {'type':'emoji','value':'x'*33}, {'type':'emoji','value':'\n'},
                           {'type':'icon','value':'book','color':{}}, {'type':'icon','value':'book','svg':'unsafe'}]:
            with self.assertRaises(ValueError):
                self.store.update_column('completed',appearance=appearance)
        self.store.update_column('completed',appearance=None)
        self.assertIsNone(next(c for c in self.store.columns() if c['id']=='completed')['appearance'])

    def test_old_schema_migration_keeps_summary_colors_settings_and_order(self):
        path=Path(self.directory.name)/'legacy.sqlite3'
        with closing(sqlite3.connect(path)) as db:
            with db:
                db.execute('CREATE TABLE state (key TEXT PRIMARY KEY,value TEXT NOT NULL)')
                db.executemany('INSERT INTO state VALUES (?,?)',[('board_schema','2'),('fast','false'),('model','"custom"')])
                db.execute('CREATE TABLE columns (id TEXT PRIMARY KEY,title TEXT NOT NULL,kind TEXT,position INTEGER NOT NULL)')
                db.execute("INSERT INTO columns VALUES ('not_started','Saved','not_started',0)")
                db.execute("CREATE TABLE cards (thread_id TEXT PRIMARY KEY,column_id TEXT NOT NULL DEFAULT 'not_started',color INTEGER NOT NULL DEFAULT 0,summary TEXT,last_run_key TEXT,summary_key TEXT,attempt_key TEXT,attempts INTEGER NOT NULL DEFAULT 0,retry_after REAL NOT NULL DEFAULT 0,generation_error TEXT,generation_owner TEXT,generation_until REAL NOT NULL DEFAULT 0)")
                db.executemany('INSERT INTO cards (thread_id,color,summary) VALUES (?,?,?)',[('b',4,'{"context":"Keep"}'),('a',3,None)])
        store=Store(path)
        self.assertEqual([card['thread_id'] for card in store.cards()],['b','a'])
        self.assertEqual(store.cards()[0]['color'],4)
        self.assertEqual(json.loads(store.cards()[0]['summary']),{'context':'Keep'})
        self.assertEqual(store.settings()['model'],'custom')
        self.assertFalse(store.settings()['fast'])
        self.assertEqual(store.columns()[0]['title'],'Saved')

    def test_remove_keeps_lease_until_inference_owner_stops(self):
        self.store.select_many(['a','b'])
        self.assertTrue(self.store.claim_summary('a','one','worker'))
        self.store.remove('b')
        self.assertFalse(self.store.claim_summary('a','two','other'))
        self.store.remove('a')
        self.store.select('c','','')
        self.assertFalse(self.store.claim_summary('c','two','other'))
        self.store.finish_summary('a','one','worker',error='Stopped')
        self.assertTrue(self.store.claim_summary('c','two','other'))


if __name__=='__main__':
    unittest.main()
