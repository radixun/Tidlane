"""Check automatic additions, restart recovery, and concurrent changes."""
import sys
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'plugin/webkanban'))
from kanban.service import Service
from kanban.store import Store


def chat(tid, project='a', created=200):
    return {'thread_id':tid,'project_id':project,'created_at':created}


class AutoAddStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)/'board.sqlite3'
        self.store = Store(self.path)

    def tearDown(self):
        self.temp.cleanup()

    def enable(self, store=None, mode='all', project=None, baseline=()):
        with patch('kanban.store.time.time',return_value=100):
            return (store or self.store).set_auto_add(mode,project,baseline)

    def ids(self, store=None):
        return [r['thread_id'] for r in (store or self.store).cards()]

    def test_default_is_off_and_settings_are_separate_per_board(self):
        other = Store(self.path,self.store.create_board('Other'))
        self.assertEqual(self.store.auto_add()['mode'],'off')
        self.enable(other,'project','a')
        self.assertEqual(self.store.auto_add()['mode'],'off')
        self.assertEqual(Store(self.path,other.board_id).auto_add()['project_id'],'a')

    def test_baseline_old_imports_and_unknown_dates_do_not_enter(self):
        config = self.enable(baseline=[chat('existing')])
        self.store.apply_auto_add(config,[chat('existing'),chat('old',created=99),chat('unknown',created=None),chat('new')])
        self.assertEqual(self.ids(),['new'])

    def test_project_filter_does_not_add_an_old_chat_after_reassignment(self):
        config = self.enable(mode='project',project='a')
        self.store.apply_auto_add(config,[chat('a'),chat('b','b')])
        self.store.apply_auto_add(config,[chat('a'),chat('b','a')])
        self.assertEqual(self.ids(),['a'])

    def test_two_readers_and_restart_do_not_duplicate_or_restore_removals(self):
        config = self.enable()
        second = Store(self.path)
        self.assertEqual(self.store.apply_auto_add(config,[chat('new')]),1)
        self.assertEqual(second.apply_auto_add(config,[chat('new')]),0)
        self.store.remove('new')
        restarted = Store(self.path)
        restarted.apply_auto_add(restarted.auto_add(),[chat('new'),chat('offline')])
        self.assertEqual(self.ids(restarted),['offline'])

    def test_stale_poll_cannot_add_after_disable_or_change(self):
        config = self.enable()
        self.store.set_auto_add('off',None,[])
        self.assertEqual(self.store.apply_auto_add(config,[chat('late')]),0)
        self.enable(mode='project',project='a')
        self.assertEqual(self.store.apply_auto_add(config,[chat('late')]),0)
        self.assertEqual(self.ids(),[])

    def test_manual_removal_before_first_poll_survives_restart_and_scope_change(self):
        self.enable()
        self.store.select_many(['new'])
        self.store.remove('new')
        restarted = Store(self.path)
        config = self.enable(restarted,'project','a')
        self.assertEqual(restarted.apply_auto_add(config,[chat('new')]),0)
        self.assertEqual(self.ids(restarted),[])
        other = Store(self.path,self.store.create_board('Other'))
        self.assertEqual(other.apply_auto_add(self.enable(other),[chat('new')]),1)
        restarted.select_many(['new'])
        self.assertEqual(self.ids(restarted),['new'])

    def test_removed_linked_idea_cannot_return_on_first_poll(self):
        config = self.enable()
        idea = self.store.create_idea('not_started','Work')
        self.store.idea_state(idea,'sending','source')
        self.store.finish_idea(idea,'in_progress')
        self.store.remove('source')
        self.assertEqual(self.store.apply_auto_add(config,[chat('source')]),0)
        self.assertEqual(self.ids(),[])
        self.assertEqual(self.store.idea(idea)['state'],'linked')

    def test_failure_keeps_checkpoint_and_clears_error_after_recovery(self):
        config = self.enable()
        self.store.apply_auto_add(config,[],error='Connection failed.')
        self.assertEqual(self.store.auto_add()['error'],'Connection failed.')
        self.store.apply_auto_add(config,[chat('recovered')])
        self.assertEqual(self.ids(),['recovered'])
        self.assertIsNone(self.store.auto_add()['error'])

    def test_existing_card_settings_and_order_survive(self):
        self.store.select_many(['existing'])
        self.store.move('existing','closed')
        self.store.color('existing',17)
        config = self.enable()
        self.store.apply_auto_add(config,[chat('existing'),chat('new'),chat('new')])
        old = next(r for r in self.store.cards() if r['thread_id'] == 'existing')
        self.assertEqual((old['column_id'],old['color']),('closed',17))
        self.assertEqual(len(self.ids()),2)

    def test_deleted_inbox_uses_first_column_without_recreating_it(self):
        self.store.delete_column('not_started','in_progress')
        config = self.enable()
        self.store.apply_auto_add(config,[chat('new')])
        self.assertEqual(self.store.cards()[0]['column_id'],'in_progress')
        self.assertNotIn('not_started',[c['id'] for c in self.store.columns()])

    def test_pending_idea_source_is_not_added_as_a_second_card(self):
        idea = self.store.create_idea('not_started','Work')
        self.store.idea_state(idea,'sending','source')
        config = self.enable()
        self.store.apply_auto_add(config,[chat('source')])
        self.assertEqual(self.ids(),[idea])

    def test_idea_creation_defers_additions_until_its_source_id_is_saved(self):
        idea = self.store.create_idea('not_started','Work')
        self.store.claim_idea(idea,0)
        config = self.enable()
        self.store.apply_auto_add(config,[chat('source'),chat('unrelated')])
        self.assertEqual(self.ids(),[idea])
        self.store.idea_state(idea,'sending','source')
        self.store.apply_auto_add(config,[chat('source'),chat('unrelated')])
        self.store.finish_idea(idea,'in_progress')
        self.assertEqual(set(self.ids()),{'source','unrelated'})

    def test_iso_dates_and_same_second_creation_are_supported(self):
        config = self.enable()
        self.store.apply_auto_add(config,[chat('boundary',created=100),chat('iso',created='1970-01-01T00:03:20Z')])
        self.assertEqual(self.ids(),['boundary','iso'])


class AutoAddServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.service = Service(Store(Path(self.temp.name)/'board.sqlite3'),auto_summary=False)
        self.service.board = AsyncMock(return_value={})
        self.service.list_projects = AsyncMock(return_value={'projects':[{'id':'a'}]})
        self.service.list_chats = AsyncMock(return_value={'chats':[chat('existing')]})

    async def asyncTearDown(self):
        await self.service.close()
        self.temp.cleanup()

    async def test_failed_baseline_and_invalid_project_cannot_enable(self):
        self.service.list_chats.side_effect = ValueError('Page failed.')
        with self.assertRaises(ValueError):
            await self.service.set_auto_add('all')
        with self.assertRaises(ValueError):
            await self.service.set_auto_add('project','missing')
        self.assertEqual(self.service.store.auto_add()['mode'],'off')

    async def test_unchanged_save_keeps_checkpoint_and_disable_needs_no_connection(self):
        await self.service.set_auto_add('all')
        revision = self.service.store.auto_add()['revision']
        self.service.list_chats.side_effect = OSError('Offline')
        await self.service.set_auto_add('all')
        self.assertEqual(self.service.store.auto_add()['revision'],revision)
        await self.service.set_auto_add('off')
        self.assertEqual(self.service.store.auto_add()['mode'],'off')

    async def test_one_catalog_updates_inactive_boards_and_recovers_after_failure(self):
        store = self.service.store
        other = Store(store.path,store.create_board('Other'))
        with patch('kanban.store.time.time',return_value=100):
            other.set_auto_add('project','a',[])
        self.service.list_chats.side_effect = OSError('Offline')
        await self.service.poll_auto_add()
        self.assertEqual(other.auto_add()['error'],'Offline')
        self.service.list_chats.side_effect = None
        self.service.list_chats.return_value = {'chats':[chat('a'),chat('b','b')]}
        await self.service.poll_auto_add()
        self.assertEqual([c['thread_id'] for c in other.cards()],['a'])
        self.assertIsNone(other.auto_add()['error'])
        self.assertEqual(store.cards(),[])
        self.service.board.assert_not_awaited()

    async def test_disabled_boards_do_not_read_codex(self):
        await self.service.poll_auto_add()
        self.service.list_chats.assert_not_awaited()

    async def test_catalog_excludes_temporary_child_cloud_and_archived_chats(self):
        rpc = AsyncMock()
        rpc.call.side_effect = [
            {'data':[{'id':tid,'cwd':'/test','createdAt':200,**extra} for tid,extra in [
                ('normal',{}),('ephemeral',{'ephemeral':True}),('child',{'parentThreadId':'parent'}),
                ('cloud',{}),('archived',{'path':str(Path.home()/'.codex/archived_sessions/test.jsonl')})]],'nextCursor':'next'},
            {'data':[{'id':'second','cwd':'/test','createdAt':200}],'nextCursor':None}]
        @asynccontextmanager
        async def reader():
            yield rpc
        self.service.projects.state = lambda: {'thread-project-assignments':{'cloud':{'projectKind':'cloud'}}}
        self.service.projects.resolve = AsyncMock(return_value={'id':'a','name':'A','appearance':None})
        with patch('kanban.service.reader',reader):
            result = await Service.list_chats(self.service)
        self.assertEqual([c['thread_id'] for c in result['chats']],['normal','second'])
        self.assertEqual(result['chats'][0]['created_at'],200)
        self.assertEqual([call.args[0] for call in rpc.call.await_args_list],['thread/list','thread/list'])


if __name__ == '__main__':
    unittest.main()
