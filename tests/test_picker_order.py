"""Check chat selection, native icon data, and protected column order."""

import json
import struct
import sys
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'plugin/webkanban'))
from kanban.icons import NAMES, NativeIcons, safe_svg
from kanban.service import Service
from kanban.store import Store


class ColumnOrderTests(unittest.TestCase):
    def test_lock_default_and_persisted_order_cover_all_columns(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'board.sqlite3'
            store=Store(path)
            store.create_column('Review')
            ids=[c['id'] for c in store.columns()]
            with self.assertRaises(ValueError):store.reorder_columns(ids[::-1])
            store.set_column_lock(False)
            store.reorder_columns(ids[::-1])
            self.assertEqual([c['id'] for c in Store(path).columns()],ids[::-1])
            store.set_column_lock(True)
            with self.assertRaises(ValueError):Store(path).reorder_columns(ids)
            self.assertEqual([c['id'] for c in store.columns()],ids[::-1])

    def test_invalid_or_stale_order_cannot_remove_duplicate_or_add_columns(self):
        with tempfile.TemporaryDirectory() as directory:
            store=Store(Path(directory)/'board.sqlite3')
            store.set_column_lock(False)
            ids=[c['id'] for c in store.columns()]
            for order in (ids[:-1],ids+[ids[0]],ids[:-1]+['missing'],[None]+ids[1:]):
                with self.assertRaises(ValueError):store.reorder_columns(order)
                self.assertEqual([c['id'] for c in store.columns()],ids)
            store.create_column('New')
            with self.assertRaises(ValueError):store.reorder_columns(ids)


class NativeIconTests(unittest.TestCase):
    def test_missing_app_uses_the_local_icon_catalog(self):
        with tempfile.TemporaryDirectory() as directory:
            icons = NativeIcons(Path(directory) / 'missing.asar')
            for name in [*NAMES, 'book', 'plane']:
                with self.subTest(name=name):
                    svg = icons.get(name)
                    self.assertTrue(svg and svg.startswith('<svg '))
                    self.assertIn('currentColor', svg)
                    self.assertNotRegex(svg, r'(?i)<(?:script|image|foreignObject)|href=|on\w+=|url\(')
            self.assertIsNone(icons.get('unknown'))

    def test_function_marker_uses_installed_braces_asset_and_cache_refresh(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'app.asar'
            def write(d):
                text=('name:`braces-light-16`,canvas:{},body:`<path d="'+d+'" fill="currentColor"/>`').encode()
                header=json.dumps({'files':{'webview':{'files':{'assets':{'files':{
                    'app-shared-test.js':{'size':len(text),'offset':'0'}}}}}}}).encode()
                path.write_bytes(struct.pack('<4I',4,8+len(header),4+len(header),len(header))+header+text)
            write('M1 2L3 4')
            icons=NativeIcons(path)
            self.assertIn('M1 2L3 4',icons.get('function'))
            write('M2 3L4 5L6 7')
            self.assertIn('M2 3L4 5L6 7',icons.get('function'))
            self.assertIsNone(icons.get('unknown'))

    def test_native_svg_cannot_run_code_or_load_external_content(self):
        self.assertIsNotNone(safe_svg('<path d="M1 2" fill="currentColor"/>'))
        for body in ('<script>alert(1)</script>','<path onload="x"/>','<image href="https://example.com"/>',
                     '<path fill="url(https://example.com)"/>','<!ENTITY x "y">','<foreignObject/>'):
            self.assertIsNone(safe_svg(body))


class PickerTests(unittest.IsolatedAsyncioTestCase):
    async def test_all_pages_preserve_project_identity_and_do_not_add_cards(self):
        with tempfile.TemporaryDirectory() as directory:
            service=Service(Store(Path(directory)/'board.sqlite3'),auto_summary=False)
            service.store.select('existing','','')
            rpc=AsyncMock()
            rpc.call.side_effect=[{'data':[
                {'id':'existing','name':'Existing','cwd':'/project'},
                {'id':'child','cwd':'/project','parentThreadId':'parent'},
                {'id':'temporary','cwd':'/project','ephemeral':True}], 'nextCursor':'page2'},
                {'data':[{'id':'existing','cwd':'/project'},{'id':'other','name':'Other','cwd':'/project'}],'nextCursor':None}]
            @asynccontextmanager
            async def fake_reader():yield rpc
            service.projects.state=lambda: {}
            service.projects.resolve=AsyncMock(return_value={'id':'project','name':'Project','appearance':None})
            with patch('kanban.service.reader',fake_reader):
                result=await service.list_chats()
            self.assertEqual([c['thread_id'] for c in result['chats']],['existing','other'])
            self.assertTrue(result['chats'][0]['selected'])
            self.assertFalse(result['chats'][1]['selected'])
            self.assertEqual(len(service.store.cards()),1)
            self.assertEqual(rpc.call.await_args_list[1].args[1]['cursor'],'page2')

    async def test_failed_or_repeated_page_does_not_claim_complete_catalog(self):
        with tempfile.TemporaryDirectory() as directory:
            service=Service(Store(Path(directory)/'board.sqlite3'),auto_summary=False)
            rpc=AsyncMock()
            rpc.call.return_value={'data':[],'nextCursor':'same'}
            @asynccontextmanager
            async def fake_reader():yield rpc
            with patch('kanban.service.reader',fake_reader):
                with self.assertRaises(ValueError):await service.list_chats()
            self.assertEqual(service.store.cards(),[])

    async def test_saved_summary_is_not_marked_current_after_settings_change(self):
        with tempfile.TemporaryDirectory() as directory:
            service=Service(Store(Path(directory)/'board.sqlite3'),auto_summary=False)
            service.store.select('source','','')
            source={'initial_requests':['Read the notes.'],'last_completed_turn':None}
            key=service.summary_key('source',source,service.values())
            service.store.claim_summary('source',key,'owner')
            service.store.finish_summary('source',key,'owner',{'context':'Task','last_run':'Result'})
            service.source=AsyncMock(return_value=({'id':'source','cwd':'/project'}, {'available':True,'goal':None},
                {'run':{'status':'completed'},'summary_input':source}))
            service.projects.resolve=AsyncMock(return_value={'name':'Project','appearance':None})
            @asynccontextmanager
            async def fake_reader():yield None
            with patch('kanban.service.reader',fake_reader):
                self.assertTrue((await service.board())['cards'][0]['generation']['current'])
                service.store.settings({'effort':'medium'})
                self.assertFalse((await service.board())['cards'][0]['generation']['current'])


if __name__=='__main__':unittest.main()
