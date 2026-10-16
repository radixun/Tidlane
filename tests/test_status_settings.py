"""Check board destinations, atomic card settings, and fast status reads."""
import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'plugin/webkanban'))
from kanban.store import Store
from kanban.service import Service
from kanban.transcript import parse_lines


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / 'board.sqlite3')
        self.store.select_many(['chat'])

    def tearDown(self):
        self.temp.cleanup()

    def test_destinations_follow_initial_order_and_remain_board_local(self):
        self.store.set_column_lock(False)
        self.store.reorder_columns(['closed','completed','in_progress','not_started'])
        values = self.store.settings()
        self.assertEqual(values['running_column_id'], 'completed')
        self.assertEqual(values['completed_column_id'], 'in_progress')
        other = Store(self.store.path, self.store.create_board('Other'))
        other_values = other.settings()
        self.assertEqual(other_values['running_column_id'], other.columns()[1]['id'])
        target = self.store.create_column('Review')
        self.store.settings({'completed_column_id':target})
        self.assertEqual(Store(self.store.path).settings()['completed_column_id'], target)
        self.assertEqual(other.settings(), other_values)
        with self.assertRaises(ValueError):
            other.settings({'completed_column_id':target})

    def test_custom_destinations_receive_start_and_completion_and_delete_disables(self):
        running = self.store.create_column('Working')
        done = self.store.create_column('Review')
        self.store.settings({'running_column_id':running,'completed_column_id':done})
        self.assertEqual(self.store.observe_run('chat',{'turn_id':'t','status':'in_progress'},True),running)
        self.assertEqual(self.store.observe_run('chat',{'turn_id':'t','status':'completed'},True),done)
        self.assertEqual(self.store.observe_run('chat',{'turn_id':'t2','status':'in_progress'},True),running)
        self.store.delete_column(done,'not_started')
        self.assertIsNone(Store(self.store.path).settings()['completed_column_id'])
        self.assertEqual(self.store.observe_run('chat',{'turn_id':'t2','status':'completed'},True),running)

    def test_card_settings_are_saved_together_and_invalid_settings_change_nothing(self):
        icon = {'type':'emoji','value':'🎯'}
        before = self.store.cards()[0]
        for column, color, appearance in [('missing',2,icon),('completed',50,icon),('completed',2,{'type':'icon','value':'bad'})]:
            with self.assertRaises(ValueError):
                self.store.update_card('chat',column,color,appearance)
            self.assertEqual(self.store.cards()[0],before)
        self.store.update_card('chat','completed',12,icon)
        saved = Store(self.store.path).cards()[0]
        self.assertEqual((saved['column_id'],saved['color'],json.loads(saved['appearance'])),('completed',12,icon))
        self.store.update_card('chat','completed',12,None)
        self.assertIsNone(self.store.cards()[0]['appearance'])

    def test_draft_column_defaults_to_inbox_and_remains_board_local(self):
        self.store.set_column_lock(False)
        self.store.reorder_columns(['closed','completed','in_progress','not_started'])
        self.assertEqual(self.store.settings()['idea_column_id'], 'not_started')
        other = Store(self.store.path, self.store.create_board('Other'))
        other_column = other.columns()[0]['id']
        self.assertEqual(other.settings()['idea_column_id'], other_column)
        target = self.store.create_column('Plans')
        self.store.settings({'idea_column_id':target, 'auto_move':False})
        self.assertEqual(Store(self.store.path).settings()['idea_column_id'], target)
        self.assertEqual(other.settings()['idea_column_id'], other_column)
        with self.assertRaises(ValueError):
            other.settings({'idea_column_id':target})
        with self.assertRaises(ValueError):
            self.store.settings({'idea_column_id':'missing'})
        self.assertEqual(self.store.settings()['idea_column_id'], target)

    def test_custom_draft_column_survives_original_inbox_deletion(self):
        target = self.store.create_column('Plans')
        old = self.store.create_idea('not_started', 'Keep this plan.')
        self.store.settings({'idea_column_id':target})
        self.store.delete_column('not_started',target)
        self.store.rename_column(target,'Next Tasks')
        self.store.set_column_lock(False)
        self.store.reorder_columns([target,'closed','completed','in_progress'])
        restarted = Store(self.store.path)
        new = restarted.create_idea(target)
        self.assertEqual(restarted.settings()['idea_column_id'], target)
        self.assertEqual({c['column_id'] for c in restarted.cards() if c['thread_id'] in (old,new)}, {target})
        self.assertEqual(restarted.idea(old)['text'], 'Keep this plan.')
        self.assertEqual(restarted.idea(new)['text'], '')
        with self.assertRaises(ValueError):
            restarted.create_idea('completed')

    def test_deleted_draft_column_can_be_reassigned_without_restoring_defaults(self):
        self.store.delete_column('not_started','completed')
        self.assertIsNone(self.store.settings()['idea_column_id'])
        with self.assertRaises(ValueError):
            self.store.create_idea('completed')
        self.store.settings({'idea_column_id':'completed'})
        self.store.create_idea('completed','A saved plan.')
        self.assertNotIn('not_started', {c['id'] for c in self.store.columns()})
        self.store.settings({'idea_column_id':None})
        with self.assertRaises(ValueError):
            self.store.create_idea('completed')

    def test_legacy_board_without_inbox_uses_first_remaining_column(self):
        with self.store.connect() as db:
            db.execute("DELETE FROM columns WHERE id='not_started'")
            db.execute("DELETE FROM state WHERE key='idea_column_id'")
        restarted = Store(self.store.path)
        target = restarted.columns()[0]['id']
        self.assertEqual(restarted.settings()['idea_column_id'], target)
        restarted.create_idea(target)

    def test_selected_hidden_column_can_receive_drafts_without_starting_work(self):
        self.store.settings({'idea_column_id':'in_progress', 'auto_move':False})
        self.store.set_column_hidden('in_progress',True)
        idea = self.store.create_idea('in_progress', 'Start only after a manual drop.')
        self.assertEqual(self.store.idea(idea)['state'], 'draft')
        self.assertIsNone(self.store.idea(idea)['source_thread_id'])


class FastStatusTests(unittest.IsolatedAsyncioTestCase):
    async def test_status_order_includes_moved_cards_and_ideas(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory) / 'board.sqlite3')
            store.select_many(['moving', 'waiting'])
            store.move('waiting', 'in_progress')
            idea = store.create_idea('not_started', 'Keep the saved draft.')
            service = Service(store, auto_summary=False)
            service.transcripts['moving'] = (('fixture',), {})
            run = {'run': {'status': 'in_progress', 'turn_id': 'turn'}}
            with patch.object(service, 'read_transcript', return_value=run), patch.object(service, 'archived_path', return_value=False):
                result = service.run_statuses()
                self.assertEqual(result['cards'][0]['column_id'], 'in_progress')
                self.assertEqual(result['card_order'], [idea, 'waiting', 'moving'])
                self.assertEqual(service.run_statuses()['card_order'], result['card_order'])
                self.assertEqual([card['thread_id'] for card in store.cards()], result['card_order'])
            await service.close()

    async def test_run_moves_while_full_board_waits_on_rpc(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory) / 'board.sqlite3')
            store.select_many(['chat'])
            service = Service(store, auto_summary=False)
            path = Path(directory) / 'transcript.jsonl'
            rows = [{'type':'session_meta','payload':{'id':'chat'}}]
            def write():path.write_text('\n'.join(map(json.dumps,rows)))
            write()
            with patch('kanban.service.read_transcript', side_effect=lambda p,tid:parse_lines(p.read_text().splitlines(),tid)):
                service.read_transcript({'path':str(path)},'chat')
                gate = asyncio.Event()
                async def slow(*args):
                    await gate.wait()
                service.archived_chats = AsyncMock(return_value=set())
                service.source = slow
                full = asyncio.create_task(service.board())
                await asyncio.sleep(0)
                rows.append({'type':'event_msg','timestamp':'2026-10-13T18:00:00Z','payload':{'type':'task_started','turn_id':'t'}})
                write()
                result = service.run_statuses()['cards'][0]
                self.assertFalse(full.done())
                self.assertEqual((result['run']['status'],result['column_id']),('in_progress','in_progress'))
                rows.append({'type':'event_msg','payload':{'type':'task_complete','turn_id':'t'}})
                write()
                result = service.run_statuses()['cards'][0]
                self.assertEqual((result['run']['status'],result['column_id']),('completed','completed'))
                full.cancel()
                await asyncio.gather(full,return_exceptions=True)
            await service.close()
