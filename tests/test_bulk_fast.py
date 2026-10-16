"""Check bulk selection, the run time filter, and summary speed."""
import json
import sys
import tempfile
import unittest
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'plugin/webkanban'))
from kanban.codex import generate_summary, inference_command
from kanban.service import Service
from kanban.store import Store
from kanban.transcript import parse_lines


class BulkTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.service = Service(Store(Path(self.directory.name)/'board.sqlite3'), auto_summary=False)
        self.rpc = AsyncMock()
        @asynccontextmanager
        async def fake_reader(): yield self.rpc
        self.reader = patch('kanban.service.reader', fake_reader)
        self.reader.start()
        self.service.board = AsyncMock(return_value={'cards':[]})

    async def asyncTearDown(self):
        self.reader.stop()
        await self.service.close()
        self.directory.cleanup()

    async def test_bulk_preserves_existing_cards_and_reports_unavailable(self):
        store=self.service.store
        store.select('existing','','')
        store.move('existing','closed')
        store.color('existing',17)
        self.rpc.call.side_effect=[{'thread':{'id':'new'}},ValueError('Deleted chat')]
        self.service.read_transcript=Mock(return_value={})
        result=await self.service.add_chats(['existing','new','new','deleted'])
        self.assertEqual(result['addition'],{'added':1,'existing':1,'unavailable':1})
        self.assertEqual(len(store.cards()),2)
        existing=next(c for c in store.cards() if c['thread_id']=='existing')
        self.assertEqual((existing['column_id'],existing['color']),('closed',17))
        self.service.board.assert_awaited_once()
        self.assertEqual(self.rpc.call.await_count,2)

    async def test_all_and_recent_modes_use_catalog_and_do_not_duplicate(self):
        self.service.list_chats=AsyncMock(return_value={'chats':[{'thread_id':'new'}],'unavailable':2})
        self.rpc.call.return_value={'thread':{'id':'new'}}
        self.service.read_transcript=Mock(return_value={})
        first=await self.service.add_chats(mode='recent')
        self.service.list_chats.assert_awaited_with(recent_only=True)
        self.assertEqual(first['addition']['added'],1)
        second=await self.service.add_chats(mode='all')
        self.service.list_chats.assert_awaited_with(recent_only=False)
        self.assertEqual(second['addition']['added'],0)
        self.assertEqual(len(self.service.store.cards()),1)

    async def test_recent_filter_uses_start_time_not_metadata_or_completion(self):
        fixed=1791828000
        threads=[{'id':name,'name':name,'cwd':'/project','updatedAt':fixed} for name in ('recent','boundary','old','empty','future','missing')]
        self.rpc.call.return_value={'data':threads,'nextCursor':None}
        stamps={'recent':fixed-3600,'boundary':fixed-86400,'old':fixed-86401,'empty':None,'future':fixed+1}
        def transcript(thread,tid):
            if tid=='missing':raise OSError('Missing transcript')
            stamp=stamps[tid]
            return {'last_run_started_at':datetime.fromtimestamp(stamp,timezone.utc).isoformat() if stamp else None}
        self.service.read_transcript=Mock(side_effect=transcript)
        self.service.projects.state=lambda:{}
        self.service.projects.resolve=AsyncMock(return_value={'id':'project','name':'Project','appearance':None})
        with patch('kanban.service.time.time',return_value=fixed):
            result=await self.service.list_chats(recent_only=True)
        self.assertEqual([c['thread_id'] for c in result['chats']],['recent','boundary'])
        self.assertEqual(result['unavailable'],1)
        self.assertEqual(self.service.store.cards(),[])

    async def test_invalid_bulk_request_cannot_add_cards(self):
        for ids in ('chat',[None],[''],['a'*121]):
            with self.assertRaises(ValueError):await self.service.add_chats(ids)
        self.assertEqual(self.service.store.cards(),[])

    async def test_catalog_omits_missing_local_history_in_all_modes(self):
        path = Path(self.directory.name) / 'chat.jsonl'
        path.write_text('')
        self.rpc.call.return_value = {'data':[
            {'id':'saved','cwd':'/project','path':str(path)},
            *[{'id':f'missing-{i}','cwd':'/project','path':str(path.parent / f'missing-{i}.jsonl')} for i in range(24)],
        ], 'nextCursor':None}
        self.service.projects.state = lambda: {}
        self.service.projects.resolve = AsyncMock(return_value={'id':'project','name':'Project','appearance':None})
        self.service.read_transcript = Mock(return_value={'run':{'status':'in_progress'},
            'last_run_started_at':datetime.now(timezone.utc).isoformat()})
        for options in ({}, {'recent_only':True}, {'active_only':True}):
            with self.subTest(options=options):
                catalog = await self.service.list_chats(**options)
                self.assertEqual([chat['thread_id'] for chat in catalog['chats']], ['saved'])
                self.assertEqual(catalog['unavailable'], 0)
        self.service.read_transcript.assert_called_with({'id':'saved','cwd':'/project','path':str(path)}, 'saved')
        self.assertEqual(self.service.store.cards(), [])

    async def test_active_catalog_checks_all_pages_and_excludes_other_chats(self):
        self.service.projects.state = lambda: {'thread-project-assignments':{'remote':{'projectKind':'remote'}}}
        self.service.projects.resolve = AsyncMock(return_value={'id':'project','name':'Project','appearance':None})
        self.rpc.call.side_effect = [
            {'data':[{'id':'active'},{'id':'done'},{'id':'child','parentThreadId':'parent'},
                     {'id':'remote'},{'id':'archived','path':str(Path.home()/'.codex/archived_sessions/chat.jsonl')}], 'nextCursor':'page2'},
            {'data':[{'id':'active2'},{'id':'missing'}], 'nextCursor':None},
        ]
        def transcript(thread, tid):
            if tid == 'missing':
                raise OSError('Missing transcript')
            return {'run':{'status':'completed' if tid == 'done' else 'in_progress'}}
        self.service.read_transcript = Mock(side_effect=transcript)
        catalog = await self.service.list_chats(active_only=True)
        self.assertEqual([chat['thread_id'] for chat in catalog['chats']], ['active','active2'])
        self.assertEqual(catalog['unavailable'], 1)
        self.assertEqual(self.rpc.call.await_args_list[1].args[1]['cursor'], 'page2')
        self.assertEqual(self.service.store.cards(), [])

    async def test_active_add_moves_existing_and_rechecks_completed_runs(self):
        store = self.service.store
        store.select_many(['existing','unrelated'])
        store.move('existing','closed')
        store.color('existing',17)
        store.settings({'auto_move':False})
        self.service.list_chats = AsyncMock(return_value={'chats':[{'thread_id':tid} for tid in ('new','existing','ended','missing')], 'unavailable':2})
        self.rpc.call.side_effect = [{'thread':{'id':tid}} for tid in ('new','existing','ended')] + [OSError('Missing chat')]
        self.service.read_transcript = Mock(side_effect=lambda thread,tid: {'run':{'status':'completed' if tid == 'ended' else 'in_progress','turn_id':'turn-'+tid}})
        result = await self.service.add_active_chats()
        self.service.list_chats.assert_awaited_once_with(active_only=True)
        self.assertEqual(result['addition'], {'added':1,'existing':1,'moved':1,'unavailable':3})
        cards = {card['thread_id']:card for card in store.cards()}
        self.assertEqual(set(cards), {'new','existing','unrelated'})
        self.assertEqual(cards['new']['column_id'], 'in_progress')
        self.assertEqual((cards['existing']['column_id'],cards['existing']['color']), ('in_progress',17))
        self.assertEqual(cards['unrelated']['column_id'], 'not_started')
        self.assertFalse(store.settings()['auto_move'])
        self.assertTrue(all(call.args[0] == 'thread/read' for call in self.rpc.call.await_args_list))

    async def test_active_add_requires_destination_before_catalog_read(self):
        self.service.store.delete_column('in_progress','not_started')
        self.service.list_chats = AsyncMock()
        with self.assertRaisesRegex(ValueError,'In Progress'):
            await self.service.add_active_chats()
        self.service.list_chats.assert_not_awaited()
        self.assertEqual(self.service.store.cards(), [])

    def test_active_add_is_repeatable_and_scoped_to_one_board(self):
        store = self.service.store
        other = Store(store.path,store.create_board('Other'))
        other.select_many(['active'])
        runs = {'active':{'status':'in_progress','turn_id':'turn'}}
        store.rename_column('in_progress','Working')
        store.settings({'running_column_id':'completed'})
        self.assertEqual(store.select_active(runs), {'added':1,'existing':0,'moved':0})
        self.assertEqual(store.observe_run('active',runs['active'],True), 'in_progress')
        self.assertEqual(store.select_active(runs), {'added':0,'existing':1,'moved':0})
        self.assertEqual(other.cards()[0]['column_id'], other.columns()[0]['id'])
        store.delete_column('in_progress','not_started')
        with self.assertRaisesRegex(ValueError,'In Progress'):
            store.select_active({'new':runs['active']})
        self.assertEqual([card['thread_id'] for card in store.cards()], ['active'])

    async def test_fast_settings_persist_and_change_summary_identity(self):
        self.service.validate_model=AsyncMock()
        source={'last_completed_turn':None,'initial_requests':[]}
        before=self.service.summary_key('chat',source,self.service.values())
        await self.service.settings(fast=False)
        self.assertFalse(Store(self.service.store.path).settings()['fast'])
        self.assertNotEqual(before,self.service.summary_key('chat',source,self.service.values()))
        with self.assertRaises(ValueError):await self.service.settings(fast='false')
        self.assertFalse(self.service.values()['fast'])


class SpeedTests(unittest.IsolatedAsyncioTestCase):
    def test_completion_does_not_replace_start_time(self):
        rows=[{'type':'session_meta','payload':{'id':'chat'}},
              {'type':'event_msg','timestamp':'2026-10-10T12:00:00Z','payload':{'type':'task_started','turn_id':'turn'}},
              {'type':'event_msg','timestamp':'2026-10-12T12:00:00Z','payload':{'type':'task_complete','turn_id':'turn'}}]
        parsed=parse_lines(map(json.dumps,rows),'chat')
        self.assertEqual(parsed['last_run_started_at'],'2026-10-10T12:00:00Z')

    async def test_speed_reaches_process_thread_and_turn(self):
        for fast,tier in ((False,'default'),(True,'priority')):
            process=Mock(returncode=None,wait=AsyncMock(return_value=0))
            rpc=AsyncMock()
            rpc.events=[]
            rpc.call.return_value={'thread':{'id':'isolated'},'model':'gpt-6-luna','modelProvider':'openai','reasoningEffort':'low','serviceTier':tier}
            rpc.next.side_effect=[{'method':'item/completed','params':{'item':{'type':'agentMessage','text':'{"context":"Task","last_run":"Ready"}'}}}, {'method':'turn/completed','params':{'turn':{'status':'completed'}}}]
            with patch('kanban.codex.RPC',return_value=rpc),patch('kanban.codex.asyncio.create_subprocess_exec',AsyncMock(return_value=process)) as launch:
                result=await generate_summary({},'gpt-6-luna','low',fast)
            self.assertIn(f'service_tier="{tier}"',launch.call_args.args)
            self.assertEqual([c.args[1]['serviceTier'] for c in rpc.call.await_args_list],[tier,tier])
            self.assertEqual(result['service_tier'],tier)
            process.terminate.assert_called_once()
            process.wait.assert_awaited_once()
