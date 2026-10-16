"""Check column removal boundaries with temporary data."""
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'plugin/webkanban'))
from kanban.store import Store

class ClearColumnTests(unittest.TestCase):
    def test_removal_is_scoped_and_chats_can_return(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory) / 'board.sqlite3')
            store.select_many(['a', 'b', 'c'])
            store.move('c', 'completed')
            idea = store.create_idea('not_started', 'Draft task')
            other = Store(store.path, store.create_board('Other'))
            other.select_many(['a'])
            store.clear_column('not_started')
            self.assertEqual([c['thread_id'] for c in store.cards()], ['c'])
            self.assertEqual([c['thread_id'] for c in other.cards()], ['a'])
            with store.connect() as db:
                self.assertIsNone(db.execute('SELECT id FROM ideas WHERE id=?', (idea,)).fetchone())
                self.assertEqual({r[0] for r in db.execute('SELECT thread_id FROM auto_add_seen WHERE board_id=?', (store.board_id,))}, {'a','b'})
            store.select_many(['a'])
            self.assertEqual({c['thread_id'] for c in store.cards()}, {'a', 'c'})

    def test_unconfirmed_start_blocks_the_complete_operation(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory) / 'board.sqlite3')
            store.select_many(['a'])
            idea = store.create_idea('not_started', 'Draft task')
            with store.connect() as db:
                db.execute("UPDATE ideas SET state='uncertain' WHERE id=?", (idea,))
            with self.assertRaises(ValueError):
                store.clear_column('not_started')
            self.assertEqual({c['thread_id'] for c in store.cards()}, {'a', idea})
            with self.assertRaises(ValueError):
                store.clear_column('missing')

if __name__ == '__main__':
    unittest.main()
