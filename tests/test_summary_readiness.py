"""Check summary input before the first source turn."""
import json
import unittest
from unittest.mock import AsyncMock, patch
import test_ideas as fixtures


class SummaryReadinessTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.IdeaTests.asyncSetUp
    asyncTearDown = fixtures.IdeaTests.asyncTearDown

    async def test_empty_source_does_not_start_inference(self):
        self.store.select('empty','','')
        with patch('kanban.service.generate_summary',new_callable=AsyncMock) as generate:
            for requests in ([], [' ', '\n']):
                started = await self.service.start_summary('empty',{'initial_requests':requests,'last_completed_turn':None},self.service.values())
                self.assertFalse(started)
            self.assertIsNone(self.service.task)
            generate.assert_not_awaited()
        self.assertEqual(self.store.cards()[-1]['generation_until'],0)

    async def test_linked_plan_reaches_summary_before_transcript_input(self):
        self.store.update_idea(self.id,'Build the desktop tool.',None,0)
        await self.service.move_card(self.id,'in_progress')
        self.service.auto_summary = True
        self.service.validate_model = AsyncMock()
        with patch('kanban.service.generate_summary',new_callable=AsyncMock,return_value={'context':'Build the tool.','last_run':'Work is in progress.'}) as generate:
            await self.service.board()
            await self.service.task
            self.assertEqual(generate.call_args.args[0]['initial_requests'],['Build the desktop tool.'])
        summary = json.loads(self.store.cards()[0]['summary'])
        self.assertTrue(summary['source_has_context'])
        self.assertIsNone(summary['source_turn_id'])

    async def test_empty_chat_refresh_waits_without_a_spinner(self):
        self.store.remove(self.id)
        self.store.select('empty','','')
        self.service.auto_summary = True
        self.thread['id'] = 'empty'
        self.service.source = AsyncMock(return_value=(self.thread,{'available':False,'goal':None},
            {'run':{'status':'not_started','turn_id':None},'summary_input':{'initial_requests':[],'last_completed_turn':None}}))
        self.service.projects.resolve = AsyncMock(return_value={'name':'Project','appearance':None})
        self.store.request_refresh('empty')
        with patch('kanban.service.generate_summary',new_callable=AsyncMock) as generate:
            board = await self.service.board()
            self.assertFalse(board['cards'][0]['generation']['queued'])
            self.assertIsNone(self.service.task)
            generate.assert_not_awaited()
        self.assertTrue(self.store.cards()[0]['refresh_pending'])

    async def test_completed_turn_can_supply_context_without_initial_requests(self):
        self.store.select('completed','','')
        self.service.validate_model = AsyncMock()
        source = {'initial_requests':[], 'last_completed_turn':{'id':'first','messages':[{'role':'user','text':'Check the tool.'},{'role':'assistant','text':'The check passed.'}]}}
        with patch('kanban.service.generate_summary',new_callable=AsyncMock,return_value={'context':'Check the tool.','last_run':'The check passed.'}):
            self.assertTrue(await self.service.start_summary('completed',source,self.service.values()))
            await self.service.task
        summary = json.loads(next(card for card in self.store.cards() if card['thread_id']=='completed')['summary'])
        self.assertEqual(summary['source_turn_id'],'first')

    async def test_linked_card_keeps_the_saved_plan_before_its_summary(self):
        self.store.update_idea(self.id, 'Build the desktop tool.', None, 0)
        await self.service.move_card(self.id, 'in_progress')
        self.service.source = AsyncMock(return_value=(self.thread, {'available':False,'goal':None},
            {'run':{'status':'in_progress','turn_id':'turn'},
             'summary_input':{'initial_requests':['A long source request. ' * 1000], 'last_completed_turn':None}}))
        self.service.projects.resolve = AsyncMock(return_value={'name':'Project','appearance':None})
        board = await self.service.board(schedule=False)
        self.assertEqual(board['cards'][0]['initial_context'], 'Build the desktop tool.')
