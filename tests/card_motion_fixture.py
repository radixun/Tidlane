"""Serve the desktop test host with temporary board data."""
import asyncio
import importlib.util
import json
import os
import sys
import tempfile
import threading
import time
from contextlib import asynccontextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
TEMP = tempfile.TemporaryDirectory(prefix='tidlane-card-motion-')
os.environ['WEBKANBAN_DATA_DIR'] = TEMP.name
os.environ['WEBKANBAN_AUTO_SUMMARY'] = '0'
sys.path.insert(0,str(ROOT/'plugin/webkanban'))
import kanban.service
import server

CHATS = {
    'fixture-a': {'title':'Search Notes','status':'in_progress'},
    'fixture-b': {'title':'Review export formatting with a long complete title that must stay visible on the card','status':'completed'},
    'fixture-c': {'title':'Review a long task title with detailed requirements for the planning and release process','status':'not_started'},
}
QUEUE = []
MODE = {}
class RPC:
    async def call(self,name,args,**kwargs):
        if name == 'thread/list':
            return {'data': [] if args.get('archived') else [{'id':tid,'name':c['title'],'cwd':'/fixture'} for tid,c in CHATS.items()]}
        if name == 'thread/read':
            tid=args['threadId']
            return {'thread':{'id':tid,'name':CHATS[tid]['title'],'cwd':'/fixture','model':'gpt-6-luna','reasoningEffort':'low','status':{'type':CHATS[tid].get('rpc_status','idle')}}}
        if name == 'thread/name/set':
            CHATS[args['threadId']]['title'] = args['name']
            return {}
        if name == 'thread/queue/add':
            queued = {'id':f'fixture-queue-{len(QUEUE)+1}', **args}
            QUEUE.append(queued)
            if MODE.pop('lose_queue_reply',False):
                raise TimeoutError('Fixture queue reply was lost after admission.')
            return {'queuedSubmission':{'id':queued['id']}}
        if name == 'thread/queue/list':
            return {'data':[item for item in QUEUE if item['threadId'] == args['threadId']]}
        if name == 'thread/goal/get': return {'goal':{'status':'active','objective':'Finish search'} if args['threadId']=='fixture-a' else None}
        if name == 'model/list':
            return {'data':[{'id':'gpt-6-luna','displayName':'GPT-6 Luna','defaultReasoningEffort':'low','supportedReasoningEfforts':[{'reasoningEffort':'low'}],'serviceTiers':[{'id':'priority','name':'Fast'}]}]}
        raise ValueError('Unknown test request: '+name)
@asynccontextmanager
async def reader(): yield RPC()
def transcript(self,thread,tid):
    return {'run':{'status':CHATS[tid]['status'],'turn_id':'fixture-turn','observed_at':None,'source':'fixture','live_verified':False},
            'needs_input':tid=='fixture-c', 'summary_input':{'initial_requests':['Test task'],'last_completed_turn':None},'source_settings':{'model':'gpt-6-luna','effort':'low','serviceTier':'default'}}
async def project(self,*args): return {'id':'fixture','name':'Fixture','appearance':{'color':'blue','marker':{'kind':'icon','icon':'function'},'svg':self.icons.get('function')}}
async def summary(*args): return {'context':'Test context','last_run':'Test result','model':'gpt-6-luna','effort':'low'}
async def prs(self,tid,rpc):
    state='merged' if tid=='fixture-b' else 'open'
    return [{'url':'https://github.com/example/example/pull/1','state':state,'checks':'pending','label':state.title()+' PR','svg':self.icons.get('pr-'+state)}]
from kanban.pull_requests import PullRequests
PullRequests.read=prs
kanban.service.reader=reader
async def native_preflight(): return {'threadId':'fixture-board','turnId':None}
async def native_state(thread_id, source): return 'active'
async def native_admit(thread_id,text,message_id,source):
    CHATS[thread_id]['requests'] = [text]
    await RPC().call('thread/queue/add',{'threadId':thread_id,'clientUserMessageId':message_id,'input':[{'type':'text','text':text}]})
kanban.service.native.preflight=native_preflight
kanban.service.native.state=native_state
kanban.service.native.admit=native_admit
kanban.service.Service.read_transcript=transcript
kanban.service.Projects.resolve=project
kanban.service.generate_summary=summary
server.root_service.store.select_many(['fixture-a','fixture-b','fixture-c'])
for tid in ['fixture-a','fixture-b']:
    server.root_service.store.claim_summary(tid,'initial','fixture')
    server.root_service.store.finish_summary(tid,'initial','fixture',{'source_turn_id':'1','context':'Build a search tool for saved notes.','last_run':'Тестовый прогон завершён.\nПолучено сообщение «test».\nОтвет: «Сообщение получено».' if tid == 'fixture-a' else 'Export formatting is complete for the sample report.\nThe Markdown and HTML files are ready. Links, tables, and code blocks passed the export checks. The full result is ready for review.'})
for index, name in enumerate(['d','e','f','g','h','i','j','k','l','m']):
    tid='fixture-'+name
    CHATS[tid]={'title': 'Test task '+name.upper(), 'status':'not_started'}
    server.root_service.store.select_many([tid])
    server.root_service.store.claim_summary(tid,'initial','fixture')
    server.root_service.store.finish_summary(tid,'initial','fixture',{'context':'Check smooth card movement.','last_run':'The desktop check is ready. The result remains visible on this card.'})
for tid in CHATS:
    CHATS[tid]['status']='in_progress' if tid in ['fixture-b','fixture-e'] else 'not_started'
    server.root_service.store.move(tid, 'not_started' if tid not in ['fixture-b','fixture-e'] else 'in_progress')

def transcript(self,thread,tid):
    self.transcripts[tid] = (('/fixture/' + tid,), {})
    return {'run':{'status':CHATS[tid]['status'],'turn_id':str(CHATS[tid].get('turn',1)), 'observed_at':None,'source':'fixture','live_verified':False}, 'needs_input':False, 'summary_input':{'initial_requests':CHATS[tid].get('requests',['Test task']),'last_completed_turn':None},'source_settings':{'model':'gpt-6-luna','effort':'low','serviceTier':'default'}}
kanban.service.Service.read_transcript=transcript
original_call=RPC.call
async def rpc_call(self,name,args,**kwargs):
    if name == 'thread/unsubscribe':
        CHATS[args['threadId']]['rpc_status']='notLoaded'
        return {'status':'unsubscribed'}
    if name == 'project/list': return {'data':[{'id':'fixture','name':'Fixture Project','roots':[{'path':str(ROOT)}]}]}
    if name == 'thread/start':
        CHATS['fixture-idea-chat']={'title':'Started Test Idea','status':'in_progress'}
        return {'thread':{'id':'fixture-idea-chat','projectId':None},'cwd':str(Path.home())}
    return await original_call(self,name,args,**kwargs)
RPC.call=rpc_call
if '--demo' in sys.argv:
    from demo_data import seed
    seed(globals())

LOOP=asyncio.new_event_loop()
worker=threading.Thread(target=LOOP.run_forever)
worker.start()
async def release_setup():
    await asyncio.gather(*(service.close() for service in server.services.values()))
    server.root_service = kanban.service.Service(kanban.service.Store(Path(TEMP.name)/('release-'+os.urandom(8).hex()+'.sqlite3')),auto_summary=False)
    server.services.clear()
    server.services['default'] = server.root_service
    store = server.root_service.store
    store.select_many(['fixture-a','fixture-b'])
    for tid in ('fixture-a','fixture-b'):
        CHATS[tid]['status'] = 'not_started'
    idea = store.create_idea('not_started','Save the first draft.')
    other = store.create_board('Second Board')
    kanban.service.Store(store.path,other).select_many(['fixture-a'])
    QUEUE.clear(); MODE.clear()
    return {'other_board':other,'idea':idea}

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def send(self,data,kind='application/json'):
        self.send_response(200);self.send_header('Content-Type',kind);self.end_headers();self.wfile.write(data)
    def do_GET(self):
        if self.path.startswith('/app'):
            text=(ROOT/'plugin/webkanban/ui/index.html').read_text()
            if 'fast=1' in self.path:
                text=text.replace('<div id="root">','<script>const originalTimeout=window.setTimeout;window.setTimeout=(callback,delay,...args)=>originalTimeout(callback,delay===1000?80:delay===3000?120:delay,...args);</script><div id="root">')
        else:
            text=(ROOT/'tests/fixtures/card_motion_host.html').read_text()
            if 'fast=1' in self.path: text=text.replace('src="/app"','src="/app?fast=1"')
        self.send(text.encode(),'text/html; charset=utf-8')
    def do_POST(self):
        request=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if self.path=='/control':
            result = {}
            if request.get('shutdown'):
                http.release_response.set()
                threading.Thread(target=http.shutdown).start()
            elif request.get('release_setup'):
                result = asyncio.run_coroutine_threadsafe(release_setup(),LOOP).result(timeout=15)
            elif request.get('delay_next_move'):
                MODE['move_delay'] = request['delay_next_move']
            elif request.get('hold_idea_response'):
                http.release_response.clear(); http.waiting_response.clear(); MODE['hold_idea_response'] = True
            elif request.get('release_response'):
                http.release_response.set()
            elif 'block_checks' in request:
                MODE['block_checks'] = request['block_checks']
            elif request.get('lose_queue_reply'):
                MODE['lose_queue_reply'] = True
            elif request.get('lose_tool_reply'):
                MODE['lose_tool_reply'] = request['lose_tool_reply']
            elif request.get('inspect'):
                store = server.root_service.store
                result = {'waiting_response':http.waiting_response.is_set(),'accepted':len(QUEUE),
                          'boards':{board['id']:{'columns_locked':kanban.service.Store(store.path,board['id']).get('columns_locked',True),
                            'pending':kanban.service.Store(store.path,board['id']).pending_messages()} for board in store.boards()}}
            elif request.get('status'):
                CHATS[request['id']]['status']=request['status']
                if request['status']=='in_progress': CHATS[request['id']]['turn']=CHATS[request['id']].get('turn',1)+1
            elif request.get('chat_content'):
                tid = request['id']
                CHATS[tid]['title'] = request['title']
                CHATS[tid]['requests'] = request['requests']
                if 'summary' in request:
                    store = server.root_service.store
                    key = 'fixture-content-' + str(time.time_ns())
                    store.claim_summary(tid,key,'fixture')
                    store.finish_summary(tid,key,'fixture',request['summary'])
            elif request.get('move'): server.root_service.store.move(request['id'],request['move'],request.get('before'))
            elif request.get('fail_next'): self.server.fail_next=True
            self.send(json.dumps(result).encode()); return
        try:
            if request['name']=='check_chat_message' and MODE.get('block_checks'):
                raise OSError('Fixture receipt check is unavailable.')
            if request['name'] in ('move_card','move_cards','set_card_color','set_cards_color') and getattr(http,'fail_next',False):
                http.fail_next=False
                raise ValueError('Test move rejected.')
            if request['name'] == 'move_card':
                time.sleep(MODE.pop('move_delay', 0))
            future=asyncio.run_coroutine_threadsafe(server.call_tool(request['name'],request.get('arguments',{})),LOOP)
            data={'content':[],'structuredContent':future.result(timeout=15)}
            if request['name']=='update_idea' and MODE.pop('hold_idea_response',False):
                http.waiting_response.set()
                if not http.release_response.wait(timeout=20):
                    raise TimeoutError('Fixture response wait expired.')
            if MODE.get('lose_tool_reply') == request['name']:
                MODE.pop('lose_tool_reply')
                raise TimeoutError('Fixture tool reply was lost after completion.')
        except Exception as error: data={'isError':True,'content':[{'type':'text','text':str(error)}]}
        self.send(json.dumps(data).encode())
http=ThreadingHTTPServer(('127.0.0.1',43186),Handler)
http.release_response = threading.Event()
http.waiting_response = threading.Event()
try:
    print('Animation test host ready on 43186',flush=True)
    http.serve_forever()
finally:
    http.server_close()
    async def close(): await asyncio.gather(*(s.close() for s in server.services.values()))
    asyncio.run_coroutine_threadsafe(close(),LOOP).result(timeout=10)
    LOOP.call_soon_threadsafe(LOOP.stop);worker.join();TEMP.cleanup()
