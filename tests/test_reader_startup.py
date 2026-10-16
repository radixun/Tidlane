"""Check reader recovery after a missing or stale Unix socket."""

import asyncio
import json
import os
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from websockets.asyncio.server import unix_serve

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugin/webkanban'))
from kanban.codex import reader, RPCError, start_reader_daemon


class ReaderStartupTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # macOS limits Unix socket paths to 104 bytes. Use a short runtime path.
        self.temp = tempfile.TemporaryDirectory(dir='/tmp', prefix='tidlane-reader-')
        self.home = Path(self.temp.name)
        self.path = self.home / 'app-server-control/app-server-control.sock'
        self.path.parent.mkdir()
        self.server = None
        self.calls = []
        self.env = patch.dict(os.environ, {'CODEX_HOME':str(self.home)})
        self.env.start()
        self.override = os.environ.pop('WEBKANBAN_CODEX_SOCKET', None)
        self.start = patch('kanban.codex.start_reader_daemon', new_callable=AsyncMock)
        self.daemon = self.start.start()
        self.daemon.side_effect = self.serve

    async def asyncTearDown(self):
        self.start.stop()
        if self.override is not None:
            os.environ['WEBKANBAN_CODEX_SOCKET'] = self.override
        self.env.stop()
        if self.server:
            self.server.close()
            await self.server.wait_closed()
        self.temp.cleanup()

    async def serve(self):
        if self.path.exists():
            self.path.unlink()
        async def handle(ws):
            async for message in ws:
                request = json.loads(message)
                self.calls.append(request['method'])
                if 'id' in request:
                    await ws.send(json.dumps({'id':request['id'], 'result':
                        {'data':[{'id':'saved-item'}]} if request['method'].endswith('/list') else {}}))
        self.server = await unix_serve(handle, str(self.path))

    async def read(self, method='project/list'):
        async with reader() as rpc:
            return await rpc.call(method, {'limit':100})

    async def test_missing_socket_recovers_projects_and_chat_catalog(self):
        self.assertEqual((await self.read())['data'][0]['id'], 'saved-item')
        self.assertEqual((await self.read('thread/list'))['data'][0]['id'], 'saved-item')
        self.daemon.assert_awaited_once()
        self.assertTrue(set(self.calls) <= {'initialize','initialized','project/list','thread/list'})

    async def test_stale_socket_recovers(self):
        with socket.socket(socket.AF_UNIX) as stale:
            stale.bind(str(self.path))
        await self.read()
        self.daemon.assert_awaited_once()

    async def test_concurrent_readers_start_one_server(self):
        results = await asyncio.gather(*(self.read() for _ in range(6)))
        self.assertTrue(all(result['data'] for result in results))
        self.daemon.assert_awaited_once()

    async def test_healthy_socket_does_not_start_server(self):
        await self.serve()
        await self.read()
        self.daemon.assert_not_awaited()

    async def test_custom_socket_never_starts_default_server(self):
        os.environ['WEBKANBAN_CODEX_SOCKET'] = str(self.path)
        with self.assertRaisesRegex(RPCError, 'WEBKANBAN_CODEX_SOCKET'):
            await self.read()
        self.daemon.assert_not_awaited()

    async def test_failed_start_is_not_an_empty_catalog(self):
        self.daemon.side_effect = RPCError('Start failed.')
        with self.assertRaisesRegex(RPCError, 'Start failed'):
            await self.read()

    async def test_start_without_socket_reports_connection_failure(self):
        self.daemon.side_effect = None
        with self.assertRaisesRegex(RPCError, 'after server startup'):
            await self.read()

    async def test_error_after_connection_does_not_restart_or_repeat_work(self):
        await self.serve()
        with self.assertRaises(FileNotFoundError):
            async with reader():
                raise FileNotFoundError('An application file is missing.')
        self.daemon.assert_not_awaited()
        self.assertEqual(self.calls.count('initialize'), 1)


class DaemonCommandTests(unittest.IsolatedAsyncioTestCase):
    async def test_start_uses_native_command_without_restart_or_bootstrap(self):
        process = AsyncMock()
        process.returncode = 0
        with patch('kanban.codex.asyncio.create_subprocess_exec', return_value=process) as spawn, \
             patch.dict(os.environ, {'WEBKANBAN_CODEX_BIN':'/selected/codex'}):
            await start_reader_daemon()
        self.assertEqual(spawn.call_args.args, ('/selected/codex','app-server','daemon','start'))

    async def test_missing_executable_reports_setup_error(self):
        with patch('kanban.codex.asyncio.create_subprocess_exec', side_effect=FileNotFoundError):
            with self.assertRaisesRegex(RPCError, 'WEBKANBAN_CODEX_BIN'):
                await start_reader_daemon()

    async def test_nonzero_exit_reports_start_failure(self):
        process = AsyncMock()
        process.returncode = 1
        with patch('kanban.codex.asyncio.create_subprocess_exec', return_value=process):
            with self.assertRaisesRegex(RPCError, 'Cannot start'):
                await start_reader_daemon()


if __name__ == '__main__':
    unittest.main()
