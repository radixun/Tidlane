"""Check group changes and one-time draft starts."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'plugin/webkanban'))
from kanban.store import Store
from kanban.service import Service


class GroupStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name) / 'board.sqlite3')
        self.store.select_many(['a', 'b', 'c', 'd'])

    def test_group_color_keeps_columns_drafts_and_other_boards(self):
        other = Store(self.store.path, self.store.create_board('Other'))
        other.select_many(['a'])
        idea = self.store.create_idea('not_started', 'Keep this text.')
        self.store.move_many([idea], 'completed')
        before = {c['thread_id']:c['column_id'] for c in self.store.cards()}
        self.store.color_many(['a', 'c', idea], 12)
        cards = {c['thread_id']:c for c in self.store.cards()}
        self.assertTrue(all(cards[i]['color'] == 12 for i in ['a', 'c', idea]))
        self.assertEqual(cards['b']['color'], 0)
        self.assertEqual({i:c['column_id'] for i,c in cards.items()}, before)
        self.assertEqual(self.store.idea(idea)['text'], 'Keep this text.')
        self.assertEqual(other.cards()[0]['color'], 0)

    def test_group_color_failure_keeps_every_saved_color(self):
        before = self.store.cards()
        for ids, color in [(['a', 'missing'], 12), (['a', 'a'], 12), ([], 12), (['a'], 20), (['a'], True)]:
            with self.assertRaises(ValueError):
                self.store.color_many(ids, color)
            self.assertEqual(self.store.cards(), before)
        with self.store.connect() as db:
            db.execute("CREATE TRIGGER reject_color BEFORE UPDATE OF color ON cards WHEN OLD.thread_id='b' BEGIN SELECT RAISE(ABORT, 'Test color failure.'); END")
        import sqlite3
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.color_many(['a', 'b'], 12)
        self.assertEqual(self.store.cards(), before)

    def test_move_keeps_group_order_and_other_board(self):
        other = Store(self.store.path, self.store.create_board('Other'))
        other.select_many(['a'])
        self.store.move_many(['b', 'd'], 'completed')
        self.store.move_many(['b', 'd'], 'not_started', 'a')
        self.assertEqual([c['thread_id'] for c in self.store.cards()], ['b', 'd', 'a', 'c'])
        self.assertEqual(other.cards()[0]['column_id'], other.columns()[0]['id'])
        self.store.move_many(['a', 'c'], 'not_started', 'd')
        self.assertEqual([c['thread_id'] for c in self.store.cards()], ['b', 'a', 'c', 'd'])

    def test_remove_keeps_other_board_and_records_removed_chats(self):
        other = Store(self.store.path, self.store.create_board('Other'))
        other.select_many(['a'])
        idea = self.store.create_idea('not_started', 'Check the change.')
        self.store.remove_many(['a', idea, 'c'])
        self.assertEqual({c['thread_id'] for c in self.store.cards()}, {'b', 'd'})
        self.assertEqual([c['thread_id'] for c in other.cards()], ['a'])
        self.assertIsNone(self.store.idea(idea))
        with self.store.connect() as db:
            self.assertEqual({r[0] for r in db.execute('SELECT thread_id FROM auto_add_seen WHERE board_id=?', ('default',))}, {'a', 'c'})
        self.store.select_many(['a'])
        self.assertIn('a', {c['thread_id'] for c in self.store.cards()})

    def test_unconfirmed_start_and_missing_card_block_all_changes(self):
        idea = self.store.create_idea('not_started', 'Check the change.')
        with self.store.connect() as db:
            db.execute("UPDATE ideas SET state='uncertain' WHERE id=?", (idea,))
        before = self.store.cards()
        for action in [lambda: self.store.color_many(['a', idea], 12), lambda: self.store.remove_many(['a', idea]), lambda: self.store.move_many(['a', idea], 'completed'), lambda: self.store.remove_many(['a', 'missing']), lambda: self.store.move_many(['a', 'missing'], 'completed'), lambda: self.store.move_many(['a', 'b'], 'completed', 'a')]:
            with self.assertRaises(ValueError): action()
            self.assertEqual(self.store.cards(), before)

    def test_draft_revision_error_rolls_back_other_draft_edits(self):
        first = self.store.create_idea('not_started', 'First.')
        second = self.store.create_idea('not_started', 'Second.')
        self.store.update_idea(second, 'New second.', None, 0)
        with self.assertRaises(ValueError):
            self.store.update_ideas({first:{'text':'Changed first.', 'project_id':None,'revision':0}, second:{'text':'Changed second.', 'project_id':None,'revision':0}})
        self.assertEqual(self.store.idea(first)['text'], 'First.')


class GroupServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name) / 'board.sqlite3')
        self.service = Service(self.store, auto_summary=False)
        self.addAsyncCleanup(self.service.close)
        self.service.board = AsyncMock(side_effect=lambda: self.board())
        self.store.select_many(['a', 'b'])

    def board(self):
        return {'board_id':'default','cards':self.store.cards()}

    async def test_regular_group_does_not_start_source_work(self):
        with patch('kanban.service.native.preflight', new_callable=AsyncMock) as native:
            await self.service.move_cards(['b', 'a'], 'completed')
            native.assert_not_called()
        self.assertEqual([c['thread_id'] for c in self.store.cards()], ['b', 'a'])

    async def test_native_failure_keeps_all_positions(self):
        idea = self.store.create_idea('not_started', 'Check the task.')
        before = self.store.cards()
        with patch('kanban.service.native.preflight', new_callable=AsyncMock, side_effect=ValueError('Unavailable.')):
            with self.assertRaises(ValueError): await self.service.move_cards(['a', idea], 'in_progress')
        self.assertEqual(self.store.cards(), before)

    async def test_empty_draft_blocks_before_native_start(self):
        first = self.store.create_idea('not_started', 'First task.')
        second = self.store.create_idea('not_started')
        with patch('kanban.service.native.preflight', new_callable=AsyncMock) as native:
            with self.assertRaises(ValueError): await self.service.move_cards([first, second], 'in_progress')
            native.assert_not_called()

    async def test_confirmed_starts_replace_ids_in_group_order(self):
        first = self.store.create_idea('not_started', 'First task.')
        second = self.store.create_idea('not_started', 'Second task.')
        async def start(tid, column, before=None):
            self.store.claim_idea(tid, self.store.idea(tid)['revision'])
            source = 'chat-' + tid
            self.store.idea_state(tid, 'sending', source)
            self.store.finish_idea(tid, column, before)
            return {'started_idea':{'idea_id':tid, 'thread_id':source}}
        self.service.move_card = AsyncMock(side_effect=start)
        with patch('kanban.service.native.preflight', new_callable=AsyncMock):
            result = await self.service.move_cards(['a', first, 'b', second], 'in_progress')
        self.assertEqual([c['thread_id'] for c in result['cards']], ['a', 'chat-'+first, 'b', 'chat-'+second])
        self.assertEqual(self.service.move_card.await_count, 2)
        await self.service.move_cards(['a', 'chat-'+first, 'b', 'chat-'+second], 'completed')
        self.assertEqual(self.service.move_card.await_count, 2)

    async def test_partial_start_keeps_confirmed_chat_and_stops_remaining_drafts(self):
        drafts = [self.store.create_idea('not_started', f'Task {n}.') for n in range(3)]
        async def start(tid, column, before=None):
            if tid == drafts[1]:
                self.store.idea_state(tid, 'uncertain', 'lost-chat')
                raise RuntimeError('Response lost.')
            self.store.claim_idea(tid, self.store.idea(tid)['revision'])
            self.store.idea_state(tid, 'sending', 'confirmed-chat')
            self.store.finish_idea(tid, column, before)
            return {'started_idea':{'idea_id':tid, 'thread_id':'confirmed-chat'}}
        self.service.move_card = AsyncMock(side_effect=start)
        with patch('kanban.service.native.preflight', new_callable=AsyncMock):
            with self.assertRaisesRegex(ValueError, 'Confirmed draft starts: 1'):
                await self.service.move_cards(['a', *drafts], 'in_progress')
            with self.assertRaises(ValueError):
                await self.service.move_cards(['a', 'confirmed-chat', *drafts[1:]], 'in_progress')
        self.assertEqual(self.service.move_card.await_count, 2)
        self.assertEqual(self.store.idea(drafts[0])['state'], 'linked')
        self.assertEqual(self.store.idea(drafts[2])['state'], 'draft')
        self.assertIn('confirmed-chat', {c['thread_id'] for c in self.store.cards()})

    async def test_uncertain_start_stops_later_starts_and_blocks_retry(self):
        first = self.store.create_idea('not_started', 'First task.')
        second = self.store.create_idea('not_started', 'Second task.')
        async def fail(tid, column, before=None):
            self.store.idea_state(tid, 'uncertain', 'pending-chat')
            raise RuntimeError('Response lost.')
        self.service.move_card = AsyncMock(side_effect=fail)
        with patch('kanban.service.native.preflight', new_callable=AsyncMock):
            with self.assertRaisesRegex(ValueError, 'Confirmed draft starts: 0'):
                await self.service.move_cards(['a', first, second], 'in_progress')
            with self.assertRaises(ValueError): await self.service.move_cards(['a', first, second], 'in_progress')
        self.assertEqual(self.service.move_card.await_count, 1)
        self.assertEqual(self.store.idea(second)['state'], 'draft')
        self.assertEqual(next(c for c in self.store.cards() if c['thread_id']=='a')['column_id'], 'not_started')

if __name__ == '__main__':
    unittest.main()
