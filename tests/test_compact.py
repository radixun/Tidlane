"""Check summary limits, project appearance, and manual board updates."""

import asyncio
import json
import sys
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'plugin/webkanban'))
from kanban.codex import validate_summary, RPCError
from kanban.projects import Projects
from kanban.service import Service
from kanban.store import Store


class SummaryLimitTests(unittest.TestCase):
    def test_limits_use_characters_and_reject_excess_text(self):
        self.assertEqual(len(validate_summary({'context':'я'*100,'last_run':'я'*300})['context']),100)
        for result in ({'context':'я'*101,'last_run':'Result'}, {'context':'Task','last_run':'я'*301},
                       {'context':' ','last_run':'Result'}, [], {'context':'Task'}):
            with self.assertRaises(RPCError): validate_summary(result)

    def test_generated_line_breaks_become_normal_paragraph_spacing(self):
        result = validate_summary({'context':'Task', 'last_run':'Ready.\n\nOne\nword\nper\nline.\tChecks passed.'})
        self.assertEqual(result['last_run'], 'Ready. One word per line. Checks passed.')


class ProjectTests(unittest.IsolatedAsyncioTestCase):
    async def test_canonical_project_metadata_has_priority_and_is_cached(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'state.json'
            path.write_text('{}')
            projects=Projects(path)
            projects.icons.get=lambda name: '<svg viewBox="0 0 16 16"><path d="M1 2" /></svg>'
            rpc=AsyncMock()
            rpc.call.return_value={'project':{'name':'Project Name','metadata':{
                'appearance.color':'green','appearance.marker':json.dumps({'kind':'icon','icon':'function'})}}}
            thread={'id':'source','cwd':'/folder','projectId':'canonical'}
            cache={}
            result=await projects.resolve(thread,rpc,cache)
            await projects.resolve(thread,rpc,cache)
            self.assertEqual(result['name'],'Project Name')
            self.assertEqual(result['id'],'canonical')
            self.assertEqual(result['appearance']['marker'],{'kind':'icon','icon':'function'})
            self.assertIn('<svg',result['appearance']['svg'])
            self.assertEqual(rpc.call.await_count,1)

    async def test_legacy_assignment_preserves_emoji_and_migrated_project(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'state.json'
            projects=Projects(path)
            path.write_text(json.dumps({'thread-project-assignments':{'source':{'projectKind':'local','projectId':'old'}},
                'local-projects':{'old':{'name':'Named Project'}},
                'project-appearances':{'old':{'color':'orange','marker':{'kind':'emoji','emoji':'😎'}}},
                'app-server-project-id-by-legacy-project-id-by-host':{'local:'+str(projects.home):{'old':'canonical'}}}))
            rpc=AsyncMock()
            rpc.call.return_value={'project':{'name':'New Name','metadata':{}}}
            result=await projects.resolve({'id':'source','cwd':'/folder'},rpc,{})
            self.assertEqual(result['name'],'New Name')
            self.assertEqual(result['appearance']['marker']['emoji'],'😎')
            rpc.call.assert_awaited_once_with('project/read',{'projectId':'canonical'})
            path.write_text('{')
            self.assertEqual(await projects.resolve({'id':'source','cwd':'/folder'},rpc,{}),{'id':'unassigned','name':'folder','appearance':None})


class RefreshTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory=tempfile.TemporaryDirectory()
        self.service=Service(Store(Path(self.directory.name)/'board.sqlite3'),auto_summary=False)
        self.service.validate_model=AsyncMock()
        self.service.projects.resolve=AsyncMock(return_value={'name':'Project','appearance':None})
        self.service.source=AsyncMock(side_effect=lambda tid,*args: (
            {'id':tid,'cwd':'/project','name':tid}, {'available':True,'goal':None},
            {'run':{'status':'completed','turn_id':'last'},'summary_input':{'initial_requests':['Task'],'last_completed_turn':{'id':'last','messages':[]}}}))
        @asynccontextmanager
        async def fake_reader():yield None
        self.reader=patch('kanban.service.reader',fake_reader)
        self.reader.start()
        self.generate=AsyncMock(return_value={'context':'Task','last_run':'Result'})
        self.inference=patch('kanban.service.generate_summary',self.generate)
        self.inference.start()
        for tid in ('first','second','closed'):
            self.service.store.select(tid,'','')
        self.service.store.move('closed','closed')

    async def asyncTearDown(self):
        await self.service.close()
        self.inference.stop()
        self.reader.stop()
        self.directory.cleanup()

    async def test_refresh_forces_saved_summaries_once_for_all_open_cards(self):
        await self.service.refresh_all()
        await self.service.task
        board=await self.service.board()
        await self.service.task
        await self.service.board()
        self.assertEqual(self.generate.await_count,2)
        self.assertFalse(any(r['refresh_pending'] for r in self.service.store.cards()))
        self.assertEqual(board['cards'][-1]['column_id'],'closed')
        self.assertIsNone(self.service.store.cards()[-1]['summary'])
        await self.service.refresh_all()
        await self.service.task
        await self.service.board()
        await self.service.task
        self.assertEqual(self.generate.await_count,4)
        self.generate.assert_awaited_with(unittest.mock.ANY,'gpt-6-luna','low',True,'en')

    async def test_single_refresh_updates_only_target_and_allows_closed_card(self):
        await self.service.refresh_card('closed')
        await self.service.task
        board=await self.service.board()
        self.assertEqual(self.generate.await_count,1)
        cards={c['thread_id']:c for c in board['cards']}
        self.assertIsNotNone(cards['closed']['summary'])
        self.assertIsNone(cards['first']['summary'])
        self.assertIsNone(cards['second']['summary'])
        self.service.store.set_compact_mode(True)
        self.assertTrue((await self.service.board())['compact_cards'])
        self.assertEqual(self.generate.await_count,1)

    async def test_single_refresh_repeated_requests_share_one_revision(self):
        gate=asyncio.Event()
        async def generate(*args):
            await gate.wait()
            return {'context':'Task','last_run':'Result'}
        self.generate.side_effect=generate
        await self.service.refresh_card('second')
        await self.service.refresh_card('second')
        records={r['thread_id']:r for r in self.service.store.cards()}
        self.assertEqual(records['second']['refresh_revision'],1)
        self.assertEqual(records['first']['refresh_revision'],0)
        self.assertEqual(records['closed']['refresh_revision'],0)
        with self.assertRaises(ValueError):await self.service.refresh_card('removed')
        gate.set()
        await self.service.task
        await self.service.board()
        self.assertEqual(self.generate.await_count,1)

    async def test_refresh_during_existing_job_is_not_lost_or_duplicated(self):
        gate=asyncio.Event()
        async def generate(*args):
            await gate.wait()
            return {'context':'Task','last_run':'Result'}
        self.generate.side_effect=generate
        selected=await self.service.source('first')
        await self.service.start_summary('first',self.service.summary_source(selected),self.service.values())
        await self.service.refresh_all()
        await self.service.refresh_all()
        self.assertEqual(self.service.store.cards()[0]['refresh_revision'],1)
        gate.set()
        await self.service.task
        self.assertEqual(self.service.store.cards()[0]['refresh_pending'],1)
        await self.service.board()
        await self.service.task
        self.assertEqual(self.service.store.cards()[0]['refresh_pending'],0)
        self.assertEqual(self.generate.await_count,2)

    async def test_unavailable_source_keeps_saved_summary_and_does_not_hold_queue(self):
        self.service.source.side_effect=RuntimeError('Unavailable')
        board=await self.service.refresh_all()
        self.assertTrue(all(c['error'] for c in board['cards']))
        self.assertFalse(any(r['refresh_pending'] for r in self.service.store.cards()))
        self.generate.assert_not_awaited()

    async def test_refresh_retry_limit_releases_queue_and_allows_new_request(self):
        self.generate.side_effect=RuntimeError('Unavailable')
        await self.service.refresh_all()
        for _ in range(3):
            await self.service.task
            with self.service.store.connect() as db:
                db.execute('UPDATE cards SET retry_after=0')
            await self.service.board()
        self.assertEqual(self.service.store.cards()[0]['refresh_pending'],0)
        self.assertEqual(self.service.store.cards()[0]['attempts'],3)
        await self.service.refresh_all()
        self.assertEqual(self.service.store.cards()[0]['refresh_revision'],2)


if __name__=='__main__':unittest.main()
