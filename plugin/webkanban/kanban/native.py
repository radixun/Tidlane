"""Send source work through the current desktop app. Keep the board open."""
import asyncio
import contextvars
import json
import os
import select
import time
import uuid
from html import escape

caller = contextvars.ContextVar('native_caller', default={})
_lock = asyncio.Lock()
_buffer = b''


def exchange(request):
    global _buffer
    data = json.dumps(request).encode() + b'\n'
    while data:
        data = data[os.write(3, data):]
    deadline = time.monotonic() + 30
    while True:
        while b'\n' not in _buffer:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([4], [], [], remaining)[0]:
                raise TimeoutError('The native chat response is unconfirmed. Do not send again.')
            chunk = os.read(4, 65536)
            if not chunk:
                raise RuntimeError('The native chat connection closed.')
            _buffer += chunk
            if len(_buffer) > 8 * 1024 * 1024:
                raise RuntimeError('The native chat response is too large.')
        line, _buffer = _buffer.split(b'\n', 1)
        response = json.loads(line)
        if response.get('id') != request['id']:
            # A late response belongs to a command that already timed out.
            continue
        if response.get('error'):
            raise RuntimeError(response['error'])
        return response['result']


async def request(method, params):
    if os.environ.get('WEBKANBAN_NATIVE_BRIDGE') != '1':
        raise ValueError('Native chat control is unavailable. Open Tidlane in the desktop Codex app. No work was sent.')
    async with _lock:
        work = asyncio.create_task(asyncio.to_thread(exchange, {'id':str(uuid.uuid4()), 'method':method, 'params':params}))
        try:
            return await asyncio.shield(work)
        except asyncio.CancelledError:
            # Finish this response before another command can read the same pipe.
            await asyncio.gather(work, return_exceptions=True)
            raise


async def preflight():
    metadata = caller.get()
    turn = metadata.get('x-codex-turn-metadata', {})
    if isinstance(turn, str):
        try:
            turn = json.loads(turn)
        except ValueError:
            turn = {}
    if not isinstance(turn, dict):
        turn = {}
    thread_id = turn.get('thread_id') or next((metadata.get(key) for key in
        ('openai/threadId','openai/thread_id','codexThreadId','codex_thread_id','threadId','thread_id')
        if isinstance(metadata.get(key),str) and metadata[key]), None)
    if not thread_id:
        raise ValueError('Cannot identify the Codex window for this card. No work was sent.')
    try:
        result = await request('check', {})
    except Exception as error:
        raise ValueError('Native chat control is unavailable. No work was sent. ' + str(error)) from error
    if result.get('available') is not True:
        raise ValueError('This Codex app cannot start work without leaving the board. No work was sent.')
    return {'threadId':thread_id, 'turnId':turn.get('turn_id')}


def matches_input(item, text, source_id):
    """Match the native app receipt without accepting unrelated tool output."""
    if not source_id:
        return False
    expected = '\n'.join(('<codex_delegation>',
        f'  <source_thread_id>{escape(source_id, quote=False)}</source_thread_id>',
        f'  <input>{escape(text, quote=False)}</input>', '</codex_delegation>'))
    if item.get('type') == 'userMessage':
        actual = ''.join(part.get('text','') for part in item.get('content',[]) if part.get('type') == 'text')
    elif item.get('type') == 'functionCallOutput' and item.get('namespace') == 'codex_app' and item.get('name') == 'send_message_to_thread':
        actual = item.get('output')
        if isinstance(actual,list):
            actual = ''.join(part.get('text','') for part in actual if part.get('type') == 'input_text')
    else:
        return False
    return actual == expected


async def admit(thread_id, text, message_id, source, changes=None):
    result = await request('send', {'threadId':thread_id, 'text':text, 'messageId':message_id, 'source':source, **(changes or {})})
    if result.get('threadId') != thread_id:
        raise RuntimeError('The native send is unconfirmed. Check Start before sending again.')


async def state(thread_id, source):
    result = await request('state', {'threadId':thread_id, 'source':source})
    if result.get('threadId') != thread_id:
        raise ValueError('Cannot check this chat in the desktop app. No work was sent.')
    return result.get('status')


def attachment_text(text, items):
    """Give the native chat the saved files through absolute paths."""
    parts = [text] if text else []
    for item in items:
        if item['type'] == 'localImage':
            parts.append(f'Attached image: {item["path"]}\nUse the image viewing tool to read this image.')
        else:
            parts.append(item['text'])
    return '\n\n'.join(parts)


def receipt_ids(thread, text, source_id):
    return [f'{turn.get("id", "")}/{item["id"]}'
            for turn in thread.get('turns', []) for item in turn.get('items', [])
            if item.get('id') and matches_input(item,text,source_id)]


async def send(thread_id, text, message_id, source, changes):
    result = await request('send', {'threadId':thread_id, 'text':text, 'messageId':message_id,
                                   'source':source, 'model':changes.get('model'), 'effort':changes.get('effort')})
    if result.get('threadId') != thread_id:
        raise RuntimeError('The native send is unconfirmed. Select Check Send before sending again.')
