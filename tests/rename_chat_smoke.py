"""Check name changes with an isolated local App Server. Do not start a turn."""
import asyncio
import json
import os
import sys
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugin/webkanban'))
from kanban.codex import RPC, inference_command
from kanban.service import Service
from kanban.store import Store


@asynccontextmanager
async def isolated_server(home):
    env = {**os.environ, 'CODEX_HOME':str(home)}
    with patch.dict(os.environ, {'CODEX_HOME':str(home)}):
        command = inference_command()
    process = await asyncio.create_subprocess_exec(
        *command, cwd=str(home), env=env,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    async def send(text):
        process.stdin.write((text + '\n').encode())
        await process.stdin.drain()
    async def receive():
        line = await process.stdout.readline()
        if not line:
            detail = (await process.stderr.read()).decode()
            raise RuntimeError('The test App Server stopped: ' + detail)
        return line.decode()
    rpc = RPC(send, receive)
    try:
        await rpc.initialize()
        yield rpc
    finally:
        if process.returncode is None:
            process.terminate()
        try:
            await asyncio.wait_for(process.wait(), 5)
        except TimeoutError:
            process.kill()
            await process.wait()


async def main():
    with tempfile.TemporaryDirectory(prefix='tidlane-rename-') as path:
        home = Path(path)
        async with isolated_server(home) as rpc:
            thread = (await rpc.call('thread/start', {
                'cwd':str(home), 'ephemeral':False,
                'approvalPolicy':'never', 'sandbox':'read-only',
                'baseInstructions':'This is a local test. Do not start work.',
            }))['thread']
            tid = thread['id']
            store = Store(home / 'board.sqlite3')
            store.select_many([tid])
            service = Service(store, auto_summary=False)
            service.board = AsyncMock(return_value={'board_id':'default'})
            @asynccontextmanager
            async def reader():
                yield rpc
            try:
                with patch('kanban.service.reader', reader):
                    await service.update_card_settings(tid, 'not_started', 12, None, 'Manual Test Name')
                actual = (await rpc.call('thread/read', {'threadId':tid, 'includeTurns':False}))['thread']
                assert actual['name'] == 'Manual Test Name'
                assert actual['id'] == tid
                assert store.cards()[0]['color'] == 12
            finally:
                await service.close()
        async with isolated_server(home) as rpc:
            actual = (await rpc.call('thread/read', {'threadId':tid, 'includeTurns':False}))['thread']
            assert actual['name'] == 'Manual Test Name'
            assert actual['id'] == tid
    print(json.dumps({'rename':True, 'same_chat':True, 'persisted_after_restart':True, 'turns_started':0, 'temporary_data_removed':True}))


if __name__ == '__main__':
    asyncio.run(main())
