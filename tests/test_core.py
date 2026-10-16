import asyncio
import json
import sys
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugin/webkanban"))
from kanban.codex import RPC, RPCError
from kanban.service import Service
from kanban.store import Store
from kanban.transcript import parse_lines


def row(kind, payload):
    return json.dumps({"type": kind, "timestamp": "2026-10-12T12:00:00Z", "payload": payload})


class LifecycleTests(unittest.TestCase):
    def test_late_completion_does_not_complete_new_run(self):
        rows = [row("session_meta", {"id": "chat"}),
                row("event_msg", {"type": "task_started", "turn_id": "first"}),
                row("response_item", {"type": "message", "role": "assistant", "phase": "analysis", "content": [{"type": "output_text", "text": "private reasoning"}]}),
                row("response_item", {"type": "message", "role": "assistant", "phase": "final", "content": [{"type": "output_text", "text": "first result"}]}),
                row("event_msg", {"type": "task_started", "turn_id": "second"}),
                row("event_msg", {"type": "task_complete", "turn_id": "first"})]
        result = parse_lines(rows, "chat")
        self.assertEqual(result["run"]["status"], "in_progress")
        completed = result["summary_input"]["last_completed_turn"]
        self.assertEqual(completed["id"], "first")
        self.assertNotIn("private reasoning", str(completed))
        self.assertFalse(result["run"]["live_verified"])

    def test_stop_interrupt_and_incomplete_line(self):
        rows = [row("session_meta", {"id": "chat"}), row("event_msg", {"type": "task_started", "turn_id": "run"}), row("event_msg", {"type": "turn_aborted", "turn_id": "run"}), '{"partial":']
        result = parse_lines(rows, "chat")
        self.assertEqual(result["run"]["status"], "interrupted")
        self.assertIsNone(result["summary_input"]["last_completed_turn"])

    def test_wrong_transcript_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_lines([row("session_meta", {"id": "another"})], "chat")

    def test_empty_chat_has_no_runs(self):
        self.assertEqual(parse_lines([row("session_meta", {"id": "chat"})], "chat")["run"]["status"], "not_started")

    def test_page_context_is_not_a_user_request(self):
        marker = '<external_codex_apps_open_page>{"page_id":null}</external_codex_apps_open_page>'
        def message(text):
            return row('response_item', {'type':'message','role':'user','content':[{'type':'input_text','text':text}]})
        rows = [row('session_meta', {'id':'chat'}), row('event_msg', {'type':'task_started','turn_id':'turn'}),
            message(marker), message(marker + '\nCheck the desktop board.'),
            message('Keep <example> in the requested text.'), row('event_msg', {'type':'task_complete','turn_id':'turn'})]
        source = parse_lines(rows, 'chat')['summary_input']
        expected = ['Check the desktop board.', 'Keep <example> in the requested text.']
        self.assertEqual(source['initial_requests'], expected)
        self.assertEqual([message['text'] for message in source['last_completed_turn']['messages']], expected)


class ServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_board_uses_transcript_state_and_preserves_active_goal(self):
        with tempfile.TemporaryDirectory() as directory:
            service = Service(Store(Path(directory) / "test.sqlite3"), auto_summary=False)
            service.store.select("source", "valid", "high")
            rpc = AsyncMock()
            rpc.call.side_effect = [
                {"data":[], "nextCursor":None},
                {"thread": {"id": "source", "name": "Source", "cwd": "/project", "path": "/ignored", "status": {"type": "notLoaded"}}},
                {"goal": {"status": "active", "objective": "Check the prototype", "tokensUsed": 20}},
            ]
            @asynccontextmanager
            async def fake_reader():
                yield rpc
            transcript = {"run": {"status": "in_progress", "source": "local_transcript"}}
            transcript['summary_input'] = {'initial_requests':[], 'last_completed_turn':None}
            with patch("kanban.service.reader", fake_reader), patch.object(service, 'read_transcript', return_value=transcript):
                board = await service.board()
            self.assertEqual(board["card"]["run"]["status"], "in_progress")
            self.assertEqual(board["card"]["goal"]["goal"]["status"], "active")
            self.assertTrue(board["card"]["goal"]["available"])
            self.assertNotIn('initial_context', board['card'])

    async def test_settings_reject_unavailable_model_and_effort(self):
        with tempfile.TemporaryDirectory() as directory:
            service = Service(Store(Path(directory) / "test.sqlite3"))
            service.catalog = AsyncMock(return_value=[{"id": "valid", "supportedReasoningEfforts": [{"reasoningEffort": "high"}]}])
            with self.assertRaises(ValueError):
                await service.settings("invalid", "high")
            with self.assertRaises(ValueError):
                await service.settings("valid", "ultra")
            self.assertEqual(service.store.get("model"), 'gpt-6-luna')

    async def test_generation_does_not_restore_removed_card(self):
        with tempfile.TemporaryDirectory() as directory:
            service = Service(Store(Path(directory) / "test.sqlite3"))
            service.store.select("source", "valid", "high")
            service.source = AsyncMock(return_value=({"id": "source", "name": "Source", "cwd": "/project"}, {}, {"summary_input": {'initial_requests':[], "last_completed_turn": {"id": "turn"}}}))
            service.validate_model = AsyncMock()
            gate = asyncio.Event()
            async def generate(*args):
                await gate.wait()
                return {"context": "context", "last_run": "result"}
            with patch("kanban.service.generate_summary", generate):
                await service.summarize()
                service.store.remove('source')
                service.store.select("other", "valid", "high")
                gate.set()
                await service.task
            self.assertEqual([c['thread_id'] for c in service.store.cards()], ['other'])
            self.assertIsNone(service.store.cards()[0]['summary'])

    async def test_rpc_error_does_not_become_empty_success(self):
        rpc = RPC(AsyncMock(), AsyncMock(return_value=json.dumps({"id": 1, "error": {"code": -1, "message": "Unavailable"}})))
        with self.assertRaisesRegex(RPCError, "Unavailable"):
            await rpc.call("thread/read", {})

    async def test_client_actions_are_refused(self):
        send = AsyncMock()
        rpc = RPC(send, AsyncMock(return_value=json.dumps({"id": 55, "method": "item/tool/call", "params": {}})))
        with self.assertRaises(RPCError):
            await rpc.next()
        self.assertEqual(json.loads(send.call_args.args[0])["error"]["code"], -32601)


if __name__ == "__main__":
    unittest.main()
