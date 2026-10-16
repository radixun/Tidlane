"""Check a relocated launcher and both MCP configurations on macOS."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]


class LauncherTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='tidlane-launcher-')
        self.root = Path(self.temp.name)/'Moved Workspace With Spaces'
        self.plugin = self.root/'plugin/webkanban'
        self.plugin.mkdir(parents=True)
        (self.plugin/'start-server').write_bytes((ROOT/'plugin/webkanban/start-server').read_bytes())
        (self.plugin/'server.py').write_text('print("Fixture server started.")\n')
        self.env = {**os.environ,'WEBKANBAN_PYTHON':'','WEBKANBAN_RUNTIME_DIR':str(self.root/'No Runtime'),
                    'WEBKANBAN_DATA_DIR':str(self.root/'Data'),'WEBKANBAN_AUTO_SUMMARY':'0',
                    'WEBKANBAN_CODEX_SOCKET':str(self.root/'No Socket')}

    async def asyncTearDown(self):
        self.temp.cleanup()

    def run_launcher(self):
        return subprocess.run(['sh',str(self.plugin/'start-server')],cwd=self.temp.name,env=self.env,
                              text=True,capture_output=True,timeout=15)

    def python_link(self, path):
        path.parent.mkdir(parents=True)
        path.symlink_to(sys.executable)

    async def test_relative_checkout_environment_and_spaces(self):
        self.python_link(self.root/'.venv/bin/python')
        result = self.run_launcher()
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('Fixture server started.',result.stdout)

    async def test_shared_runtime_and_explicit_override(self):
        runtime = self.root/'Shared Runtime'
        self.python_link(runtime/'bin/python')
        self.env['WEBKANBAN_RUNTIME_DIR'] = str(runtime)
        self.assertEqual(self.run_launcher().returncode,0)
        self.env['WEBKANBAN_PYTHON'] = '/missing-python'
        result = self.run_launcher()
        self.assertNotEqual(result.returncode,0)
        self.assertIn('WEBKANBAN_PYTHON',result.stderr)
        self.env['WEBKANBAN_PYTHON'] = sys.executable
        self.assertEqual(self.run_launcher().returncode,0)

    async def test_missing_environment_has_a_clear_error(self):
        result = self.run_launcher()
        self.assertNotEqual(result.returncode,0)
        self.assertIn('Cannot find the Python environment',result.stderr)

    async def test_both_mcp_formats_start_the_relocated_product(self):
        shutil.copytree(ROOT/'plugin/webkanban',self.plugin,dirs_exist_ok=True,ignore=shutil.ignore_patterns('__pycache__'))
        self.env['WEBKANBAN_PYTHON'] = sys.executable
        for name in ('mcp.json','.mcp.json'):
            config = json.loads((self.plugin/name).read_text())['mcpServers']['webkanban']
            parameters = StdioServerParameters(command=config['command'],
                args=[arg.replace('${PLUGIN_ROOT}',str(self.plugin)) for arg in config['args']],
                cwd=str(self.plugin),env=self.env)
            async with stdio_client(parameters) as (read,write):
                async with ClientSession(read,write) as client:
                    initialized = await client.initialize()
                    self.assertEqual(initialized.serverInfo.version, json.loads((self.plugin/'plugin.json').read_text())['version'])
                    tools = {tool.name:tool for tool in (await client.list_tools()).tools}
                    names = set(tools)
                    self.assertTrue({'open_board','prepare_chat_message','send_chat_message','check_chat_message'} <= names)
                    self.assertEqual(set(tools['send_chat_message'].inputSchema['required']),{'thread_id','text','submission_id'})
                    self.assertEqual(set(tools['prepare_chat_message'].inputSchema['required']),{'thread_id','text','submission_id'})
                    resource = await client.read_resource(tools['open_board'].meta['ui']['resourceUri'])
                    self.assertIn('<title>Tidlane</title>',resource.contents[0].text)

    async def test_ui_update_changes_address_and_keeps_running_resource(self):
        shutil.copytree(ROOT/'plugin/webkanban',self.plugin,dirs_exist_ok=True,ignore=shutil.ignore_patterns('__pycache__'))
        self.env['WEBKANBAN_PYTHON'] = sys.executable
        parameters = StdioServerParameters(command=sys.executable,args=[str(self.plugin/'server.py')],
            cwd=str(self.plugin),env=self.env)
        ui = self.plugin/'ui/index.html'
        old_html = ui.read_text()
        async with stdio_client(parameters) as (read,write):
            async with ClientSession(read,write) as client:
                await client.initialize()
                tool = next(t for t in (await client.list_tools()).tools if t.name == 'open_board')
                old_uri = tool.meta['ui']['resourceUri']
                resources = (await client.list_resources()).resources
                self.assertEqual([str(r.uri) for r in resources],[old_uri])
                self.assertNotEqual(old_uri,'ui://webkanban/board')
                ui.unlink()
                self.assertEqual((await client.read_resource(old_uri)).contents[0].text,old_html)
                self.assertEqual((await client.read_resource('ui://webkanban/board')).contents[0].text,old_html)
                ui.write_text(old_html+'\n<!-- UI update fixture. -->')
                self.assertEqual((await client.read_resource(old_uri)).contents[0].text,old_html)
        async with stdio_client(parameters) as (read,write):
            async with ClientSession(read,write) as client:
                await client.initialize()
                tool = next(t for t in (await client.list_tools()).tools if t.name == 'open_board')
                new_uri = tool.meta['ui']['resourceUri']
                self.assertNotEqual(new_uri,old_uri)
                self.assertEqual((await client.read_resource(new_uri)).contents[0].text,ui.read_text())


if __name__ == '__main__':
    unittest.main()
