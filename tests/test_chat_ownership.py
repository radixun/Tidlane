"""Check subscription release and safe chat navigation."""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'plugin/webkanban'))
from kanban.codex import reader, RPCError
from kanban.lease import hold_until_idle
import test_ideas as fixtures


class ReaderReleaseTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.lease_patch = patch('kanban.lease.keep_work_alive',new_callable=AsyncMock)
        self.lease = self.lease_patch.start()
        self.addCleanup(self.lease_patch.stop)
    def socket(self, responses):
        ws=AsyncMock()
        ws.recv.side_effect=[json.dumps({'id':i+1,**value}) for i,value in enumerate(responses)]
        connect=AsyncMock()
        connect.__aenter__.return_value=ws
        return ws,connect

    async def test_created_chat_is_unsubscribed_after_queue_admission(self):
        ws,connect=self.socket([{'result':{}},{'result':{'thread':{'id':'owned'}}},
            {'result':{'queuedSubmission':{'id':'queue'}}},{'result':{'status':'unsubscribed'}}])
        with patch('kanban.codex.unix_connect',return_value=connect):
            async with reader() as rpc:
                await rpc.call('thread/start',{})
                await rpc.call('thread/queue/add',{'threadId':'owned','input':[]})
        requests=[json.loads(call.args[0]) for call in ws.send.call_args_list]
        self.assertEqual([r['method'] for r in requests],['initialize','initialized','thread/start','thread/queue/add','thread/unsubscribe'])
        self.assertEqual(requests[-1]['params'],{'threadId':'owned'})
        self.lease.assert_awaited_once_with('owned')

    async def test_read_only_connection_does_not_unsubscribe_another_owner(self):
        ws,connect=self.socket([{'result':{}},{'result':{'thread':{'id':'other'}}}])
        with patch('kanban.codex.unix_connect',return_value=connect):
            async with reader() as rpc:await rpc.call('thread/read',{'threadId':'other'})
        self.assertFalse(any('thread/unsubscribe' in call.args[0] for call in ws.send.call_args_list))

    async def test_failed_resume_does_not_release_the_existing_writer(self):
        ws,connect=self.socket([{'result':{}},{'error':{'message':'already has an active writer'}}])
        with patch('kanban.codex.unix_connect',return_value=connect):
            with self.assertRaises(RPCError):
                async with reader() as rpc:await rpc.call('thread/resume',{'threadId':'other'})
        self.assertFalse(any('thread/unsubscribe' in call.args[0] for call in ws.send.call_args_list))

    async def test_failure_after_resume_still_releases_this_subscription(self):
        ws,connect=self.socket([{'result':{}},{'result':{'thread':{'id':'owned'}}},{'result':{'status':'unsubscribed'}}])
        with patch('kanban.codex.unix_connect',return_value=connect):
            with self.assertRaisesRegex(ValueError,'No admission'):
                async with reader() as rpc:
                    await rpc.call('thread/resume',{'threadId':'owned'})
                    raise ValueError('No admission')
        self.assertIn('thread/unsubscribe',ws.send.call_args.args[0])


class ChatPreparationTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.IdeaTests.asyncSetUp
    asyncTearDown = fixtures.IdeaTests.asyncTearDown
    async def test_navigation_waits_without_resuming_or_interrupting(self):
        self.store.select_many(['new-chat'])
        for status,ready in [('active',False),('idle',False),('notLoaded',True)]:
            self.thread['status']={'type':status}
            self.calls.clear()
            result=await self.service.prepare_chat('new-chat')
            self.assertEqual(result,{'ready':ready,'status':status})
            self.assertEqual([method for method,params in self.calls],['thread/read'])

    async def test_navigation_rejects_an_unselected_chat(self):
        with self.assertRaises(ValueError):await self.service.prepare_chat('other')
        self.rpc.call.assert_not_awaited()

    async def test_uncertain_idea_can_check_its_known_source(self):
        self.store.idea_state(self.id,'uncertain','new-chat')
        self.thread['status']={'type':'notLoaded'}
        self.assertTrue((await self.service.prepare_chat('new-chat'))['ready'])


class WorkLeaseTests(unittest.IsolatedAsyncioTestCase):
    async def test_active_work_and_pending_messages_keep_the_subscription(self):
        rpc=AsyncMock()
        rpc.events=[]
        rpc.call.side_effect=[
            {'thread':{'status':{'type':'active'}}},{'data':[]},
            {'thread':{'status':{'type':'idle'}}},{'data':[{'id':'pending'}]},
            {'thread':{'status':{'type':'idle'}}},{'data':[]},
            {'thread':{'status':{'type':'idle'}}},{'data':[]}]
        with patch('kanban.lease.asyncio.sleep',new_callable=AsyncMock) as sleep:
            await hold_until_idle(rpc,'source')
        self.assertEqual(rpc.call.await_count,8)
        self.assertEqual(sleep.await_count,3)
        self.assertFalse(any(call.args[0] in ('turn/interrupt','thread/unsubscribe') for call in rpc.call.call_args_list))

    async def test_navigation_requires_two_idle_observations(self):
        rpc=AsyncMock();rpc.events=[]
        rpc.call.side_effect=[{'thread':{'status':{'type':'notLoaded'}}},{'data':[]},
            {'thread':{'status':{'type':'notLoaded'}}},{'data':[]}]
        with patch('kanban.lease.asyncio.sleep',new_callable=AsyncMock):await hold_until_idle(rpc,'source')
        self.assertEqual(rpc.call.await_count,4)
