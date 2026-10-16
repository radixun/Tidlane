"""Keep queued work alive until the shared server can release its chat."""
import asyncio
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from websockets.asyncio.client import unix_connect

from .codex import RPC
from .store import data_dir

_children = []
_reapers = set()


async def reap(process):
    while process.poll() is None:
        await asyncio.sleep(1)
    if process in _children:
        _children.remove(process)


async def hold_until_idle(rpc, thread_id):
    idle = 0
    while idle < 2:
        thread = (await rpc.call('thread/read', {'threadId':thread_id,'includeTurns':False}))['thread']
        queue = await rpc.call('thread/queue/list', {'threadId':thread_id,'limit':1})
        status = thread.get('status',{}).get('type')
        idle = idle + 1 if status in ('idle','notLoaded') and not queue['data'] else 0
        rpc.events.clear()
        if idle < 2:
            await asyncio.sleep(.5)


async def keep_work_alive(thread_id):
    """Transfer this subscription to a short-lived client of the same server."""
    global _children
    _children = [process for process in _children if process.poll() is None]
    root = Path(__file__).resolve().parents[1]
    env = {**os.environ,'PYTHONPATH':str(root) + os.pathsep + os.environ.get('PYTHONPATH','')}
    process = subprocess.Popen([sys.executable,'-B','-m','kanban.lease',thread_id],
        cwd=root,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,start_new_session=True)
    try:
        response = await asyncio.wait_for(asyncio.to_thread(process.stdout.readline),10)
        if not response or json.loads(response).get('ready') is not True:
            raise RuntimeError('Cannot retain the chat subscription.')
        _children.append(process)
        task = asyncio.create_task(reap(process))
        _reapers.add(task)
        task.add_done_callback(_reapers.discard)
    except BaseException:
        if process.poll() is None:
            process.terminate()
        await asyncio.to_thread(process.wait)
        raise
    finally:
        process.stdout.close()


async def run(thread_id):
    directory = data_dir()/'work-leases'
    directory.mkdir(parents=True,exist_ok=True,mode=0o700)
    receipt = directory/(hashlib.sha256(thread_id.encode()).hexdigest() + f'-{os.getpid()}.json')
    receipt.write_text(json.dumps({'thread_id':thread_id,'pid':os.getpid()}))
    receipt.chmod(0o600)
    home = Path(os.environ.get('CODEX_HOME', str(Path.home()/'.codex')))
    socket = os.environ.get('WEBKANBAN_CODEX_SOCKET',str(home/'app-server-control/app-server-control.sock'))
    try:
        async with unix_connect(socket,uri='ws://localhost',open_timeout=5,max_size=16*1024*1024) as ws:
            rpc = RPC(ws.send,ws.recv)
            await rpc.initialize()
            await rpc.call('thread/resume',{'threadId':thread_id,'excludeTurns':True})
            print(json.dumps({'ready':True}),flush=True)
            await hold_until_idle(rpc,thread_id)
            await rpc.call('thread/unsubscribe',{'threadId':thread_id})
    finally:
        receipt.unlink(missing_ok=True)


if __name__ == '__main__':
    asyncio.run(run(sys.argv[1]))
