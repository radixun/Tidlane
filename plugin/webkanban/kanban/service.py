"""Read selected chats and maintain the local board."""

import asyncio
import hashlib
import json
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .codex import generate_summary, reader, SUMMARY_VERSION, RPCError, LANGUAGES
from .projects import Projects
from .icons import NAMES
from .store import Store
from .transcript import read_transcript
from . import native


def now():
    return datetime.now(timezone.utc).isoformat()


class Service:
    def __init__(self, store=None, auto_summary=None):
        self.store = store or Store()
        self.task = None
        self.task_thread = None
        self.task_identity = None
        self.monitor = None
        self.auto_summary = auto_summary if auto_summary is not None else os.environ.get('WEBKANBAN_AUTO_SUMMARY', '1') != '0'
        self.models = None
        self.models_at = 0
        self.board_lock = asyncio.Lock()
        self.transcripts = {}
        self.input_flags = {}
        self.projects = Projects()
        from .pull_requests import PullRequests
        self.pull_requests = PullRequests(self.projects.icons)
        self.archived = set()
        self.archived_at = 0

    async def archived_chats(self, rpc):
        if time.monotonic() - self.archived_at < 5:
            return self.archived
        archived, cursors, cursor = set(), set(), None
        while True:
            page = await rpc.call('thread/list', {'archived':True, 'limit':100, 'useStateDbOnly':True,
                **({'cursor':cursor} if cursor else {})})
            archived.update(thread['id'] for thread in page['data'])
            cursor = page.get('nextCursor')
            if not cursor:
                break
            if cursor in cursors:
                raise ValueError('Codex returned the same archive page twice.')
            cursors.add(cursor)
        self.archived, self.archived_at = archived, time.monotonic()
        return archived

    @staticmethod
    def archived_path(thread):
        path = thread.get('path')
        home = Path(os.environ.get('CODEX_HOME', str(Path.home()/'.codex')))
        return bool(path and Path(path).resolve().is_relative_to((home/'archived_sessions').resolve()))

    def columns(self):
        columns = self.store.columns()
        for column in columns:
            appearance = column.get('appearance')
            if appearance and appearance['type'] == 'icon':
                svg = self.projects.icons.get(appearance['value'])
                if svg:
                    appearance['svg'] = svg
        return columns

    def boards(self):
        boards = self.store.boards()
        for board in boards:
            appearance = board.get('appearance')
            if appearance and appearance['type'] == 'icon':
                svg = self.projects.icons.get(appearance['value'])
                if svg:
                    appearance['svg'] = svg
        return boards

    def column_icons(self):
        return {'icons':[{'id':name,'svg':svg} for name in [*NAMES,'book','plane']
            if (svg := self.projects.icons.get(name))], 'git':[
                {'id':name,'label':label,'color':color} for name,label,color in (
                    ('open','Open PR','green'), ('merged','Merged PR','purple'),
                    ('closed','Closed PR','red'), ('draft','Draft PR','black'),
                    ('frozen','Frozen PR','blue'), ('issue','Issue','green'),
                    ('branch','Branch','purple'), ('commit','Commit','black'))]}

    async def list_projects(self, rpc=None):
        if rpc is None:
            async with reader() as client:
                return await self.list_projects(client)
        projects, cursors, cursor, cache = [], set(), None, {}
        while True:
            page = await rpc.call('project/list', {'limit':100, **({'cursor':cursor} if cursor else {})})
            for project in page['data']:
                roots = [r['path'] for r in project.get('roots',[]) if Path(r['path']).is_absolute() and Path(r['path']).is_dir()]
                if not roots:
                    continue
                cache[project['id']] = project
                resolved = await self.projects.resolve({'id':'','projectId':project['id'],'cwd':roots[0]},rpc,cache)
                projects.append({'id':project['id'],'name':project['name'],'roots':roots,'appearance':resolved['appearance']})
            cursor = page.get('nextCursor')
            if not cursor:
                return {'projects':projects}
            if cursor in cursors:
                raise ValueError('Codex returned the same project page twice.')
            cursors.add(cursor)

    async def move_cards(self, thread_ids, column_id, before_id=None, ideas=None):
        self.store.card_ids(thread_ids)
        with self.store.connect() as db:
            records = self.store._selected_cards(db, thread_ids)
        destination = next((c for c in self.store.columns() if c['id'] == column_id), None)
        if not destination:
            raise ValueError('Select a column on this board.')
        if before_id is not None and (before_id in thread_ids or not any(c['thread_id'] == before_id and c['column_id'] == column_id for c in self.store.cards())):
            raise ValueError('Select a card outside the selected group in the destination column.')
        ideas = ideas or {}
        if set(ideas) - set(thread_ids):
            raise ValueError('Supply text only for selected draft cards.')
        starts = []
        for record in records:
            saved = self.store.idea(record['thread_id'])
            if saved and destination['kind'] == 'in_progress':
                draft = ideas.get(record['thread_id'], saved)
                files = draft.get('attachments', saved['attachments'])
                if not draft['text'].strip() and not (json.loads(files) if isinstance(files, str) else files):
                    raise ValueError('Enter text in each draft card before you start work.')
                starts.append(record['thread_id'])
        # Check native command access before any card moves or starts.
        if starts:
            settings = self.values()
            if settings.get('draft_model'):
                await self.validate_model(settings['draft_model'], settings['draft_effort'])
            await native.preflight()
            project_ids = {(ideas.get(tid) or self.store.idea(tid)).get('project_id') for tid in starts} - {None}
            if project_ids:
                projects = {p['id'] for p in (await self.list_projects())['projects']}
                if project_ids - projects:
                    raise ValueError('A selected draft project is unavailable. Select a local project from Codex.')
        self.store.update_ideas(ideas)
        moved_ids = list(thread_ids)
        started = []
        for tid in starts:
            try:
                result = await self.move_card(tid, column_id, before_id)
                linked = result.get('started_idea')
                if not linked:
                    raise ValueError('Cannot confirm the draft start. Check its start status.')
                started.append(linked)
                moved_ids[moved_ids.index(tid)] = linked['thread_id']
            except Exception as error:
                raise ValueError(f'The group move stopped. Confirmed draft starts: {len(started)}. Read the board and check the failed card. {error}') from error
        self.store.move_many(moved_ids, column_id, before_id)
        board = await self.board()
        board['started_ideas'] = started
        return board

    async def move_card(self, thread_id, column_id, before_id=None, idea=None):
        destination = next((c for c in self.store.columns() if c['id'] == column_id), None)
        if not destination:
            raise ValueError('Select a column on this board.')
        if before_id is not None and not any(c['thread_id'] == before_id and c['column_id'] == column_id for c in self.store.cards()):
            raise ValueError('Select a card in the destination column.')
        saved = self.store.idea(thread_id)
        if saved and saved['state'] == 'linked':
            # A repeated drop from an old app cannot submit the idea again.
            return await self.board()
        if idea is not None:
            self.store.update_idea(thread_id,idea['text'],idea.get('project_id'),idea['revision'],idea.get('attachments'))
            saved = self.store.idea(thread_id)
        if not saved or destination['kind'] != 'in_progress':
            if saved and saved['state'] in ('creating','sending','uncertain'):
                raise ValueError('Check the card start status before you move this card.')
            self.store.move(thread_id,column_id,before_id)
            return await self.board()
        if not saved['text'].strip() and not json.loads(saved['attachments']):
            raise ValueError('Enter card text before you start work.')
        settings = self.values()
        draft_changes = {}
        if settings.get('draft_model'):
            await self.validate_model(settings['draft_model'], settings['draft_effort'])
            draft_changes = {'model':settings['draft_model'], 'effort':settings['draft_effort']}
        native_source = await native.preflight()
        async with reader() as rpc:
            project = next((p for p in (await self.list_projects(rpc))['projects'] if p['id'] == saved['project_id']), None) if saved['project_id'] else None
            if saved['project_id'] and not project:
                raise ValueError('This project is unavailable. Select a local project from Codex.')
            project_id = project['id'] if project else None
            roots = project['roots'] if project else [str(Path.home())]
            saved = self.store.claim_idea(thread_id,saved['revision'])
            source_id = saved['source_thread_id']
            admission_started = False
            try:
                if not source_id:
                    started = await rpc.call('thread/start', {'projectId':project_id,'cwd':roots[0],
                        'runtimeWorkspaceRoots':roots,'ephemeral':False, **({'model':draft_changes['model']} if draft_changes else {})})
                    source_id = started['thread']['id']
                    # Keep the start locked while the chat is prepared and released.
                    self.store.idea_state(thread_id,'creating',source_id)
                    if started['thread'].get('projectId') != project_id or started.get('cwd') != roots[0]:
                        raise ValueError('Codex did not use the selected project. No work was sent.')
                    # Save the empty chat before release. Without a name, it has no saved history.
                    await rpc.call('thread/name/set', {'threadId':source_id,'name':'New Chat'})
                    await rpc.call('thread/unsubscribe', {'threadId':source_id})
                else:
                    source = (await rpc.call('thread/read', {'threadId':source_id,'includeTurns':False}))['thread']
                    if source.get('projectId') != project_id or source.get('cwd') != roots[0] or self.archived_path(source):
                        raise ValueError('The new chat no longer uses the selected project. No work was sent.')
                await self.wait_for_chat_release(rpc, source_id)
                self.store.idea_state(thread_id,'sending',source_id,native_caller_id=native_source['threadId'])
                from .attachments import prepare_attachments
                native_text = saved.get('native_text')
                if native_text is None:
                    native_text = native.attachment_text(saved['text'], prepare_attachments(json.loads(saved['attachments']), self.store.path.parent))
                    with self.store.connect() as db:
                        db.execute('UPDATE ideas SET native_text=? WHERE board_id=? AND id=?', (native_text,self.store.board_id,thread_id))
                admission_started = True
                await native.admit(source_id, native_text, saved['message_id'], native_source, **({'changes':draft_changes} if draft_changes else {}))
                self.store.finish_idea(thread_id,column_id,before_id)
            except BaseException as error:
                # A lost response can follow a successful write. Never repeat it automatically.
                certain_failure = not admission_started and isinstance(error,(RPCError,ValueError))
                state = ('ready' if source_id else 'draft') if certain_failure else 'uncertain'
                self.store.idea_state(thread_id,state,source_id,str(error) or 'The start response was lost.')
                raise
        board = await self.board()
        board['started_idea'] = {'idea_id':thread_id,'thread_id':source_id}
        return board

    @staticmethod
    async def wait_for_chat_release(rpc, thread_id):
        for _ in range(50):
            thread = (await rpc.call('thread/read', {'threadId':thread_id,'includeTurns':False}))['thread']
            if thread.get('status',{}).get('type') == 'notLoaded':
                return
            await asyncio.sleep(.1)
        raise ValueError('Cannot release the new chat to Codex. No work was sent. Check the card start status.')

    async def check_idea(self, idea_id):
        idea = self.store.idea(idea_id)
        if not idea:
            raise ValueError('The card does not exist.')
        if idea['state'] == 'linked':
            return await self.board()
        source_id = idea['source_thread_id']
        if not source_id:
            raise ValueError('The chat start is unconfirmed. No retry was sent. Check Codex for a new chat.')
        async with reader() as rpc:
            cursor, cursors, found = None, set(), False
            while True:
                page = await rpc.call('thread/queue/list', {'threadId':source_id,'limit':100,**({'cursor':cursor} if cursor else {})})
                found = found or any(q.get('clientUserMessageId') == idea['message_id'] for q in page['data'])
                cursor = page.get('nextCursor')
                if found or not cursor:
                    break
                if cursor in cursors:
                    raise ValueError('Codex returned the same queue page twice.')
                cursors.add(cursor)
            if not found:
                thread = (await rpc.call('thread/read', {'threadId':source_id,'includeTurns':True}))['thread']
                found = any(item.get('id') == idea['message_id'] or item.get('clientId') == idea['message_id'] or
                            item.get('clientUserMessageId') == idea['message_id'] or
                            (item.get('type') == 'userMessage' and
                             ''.join(part.get('text','') for part in item.get('content',[]) if part.get('type') == 'text') == idea['text']) or
                            native.matches_input(item,idea.get('native_text') or idea['text'],idea.get('native_caller_id'))
                            for turn in thread.get('turns',[]) for item in turn.get('items',[]))
            if not found:
                raise ValueError('The start is still unconfirmed. Open the chat to check it. No retry was sent.')
        destination = next((c['id'] for c in self.store.columns() if c['kind'] == 'in_progress'), None)
        self.store.finish_idea(idea_id,destination)
        board = await self.board()
        board['started_idea'] = {'idea_id':idea_id,'thread_id':source_id}
        return board

    async def prepare_chat(self, thread_id):
        cards = self.store.cards()
        if not any(card['thread_id'] == thread_id or card.get('idea',{}).get('source_thread_id') == thread_id for card in cards):
            raise ValueError('Select a card on this board.')
        async with reader() as rpc:
            thread = (await rpc.call('thread/read', {'threadId':thread_id,'includeTurns':False}))['thread']
        status = thread.get('status',{}).get('type')
        # A local read does not resume the chat or take its writer lock.
        return {'ready':status == 'notLoaded','status':status or 'unknown'}

    @staticmethod
    def message_receipt(submission):
        return {key:submission[key] for key in ('id','thread_id','state','text','attachment_key','queue_id','error')}

    async def sent_board(self, submission):
        board = await self.board()
        board['sent'] = {'submission_id':submission['id'], 'thread_id':submission['thread_id'],
                         'queue_id':submission['queue_id'], 'status':'queued', 'needs_open':False}
        return board

    async def check_message(self, thread_id, submission_id):
        if not isinstance(submission_id,str) or not submission_id.strip() or len(submission_id) > 120:
            raise ValueError('Use a message ID with 1 to 120 characters.')
        saved = self.store.message(thread_id,submission_id)
        if saved is None and not any(card['thread_id'] == thread_id for card in self.store.cards()):
            raise ValueError('Select a card on this board.')
        if saved is None or saved['state'] in ('prepared','preparing'):
            self.store.cancel_unstarted_message(thread_id,submission_id)
        elif saved['state'] in ('sending','uncertain'):
            async with reader() as rpc:
                cursor, cursors, queue_id, found = None, set(), None, False
                while True:
                    page = await rpc.call('thread/queue/list', {'threadId':thread_id,'limit':100,**({'cursor':cursor} if cursor else {})})
                    match = next((row for row in page['data'] if row.get('clientUserMessageId') == submission_id), None)
                    if match is not None:
                        found, queue_id = True, match.get('id')
                        break
                    cursor = page.get('nextCursor')
                    if not cursor:
                        break
                    if cursor in cursors:
                        raise ValueError('Codex returned the same queue page twice.')
                    cursors.add(cursor)
                if not found:
                    thread = (await rpc.call('thread/read', {'threadId':thread_id,'includeTurns':True}))['thread']
                    found = any(item.get('type') == 'userMessage' and submission_id in
                                (item.get('id'),item.get('clientId'),item.get('clientUserMessageId'))
                                for turn in thread.get('turns',[]) for item in turn.get('items',[]))
                    if not found and saved.get('native_receipt'):
                        receipt = json.loads(saved['native_receipt'])
                        found = bool(set(native.receipt_ids(thread,receipt['text'],receipt['source_id'])) - set(receipt['prior_ids']))
            if found:
                self.store.finish_message(submission_id,queue_id)
            else:
                self.store.fail_message(submission_id,'The message is still unconfirmed. Open the chat to check it. No message was sent again.',uncertain=True)
        saved = self.store.message(thread_id,submission_id)
        if saved is None:
            raise ValueError('This message ID belongs to another card.')
        return {'board_id':self.store.board_id, 'submission':self.message_receipt(saved)}

    def prepare_message(self, thread_id, text, model=None, effort=None, fast=None, attachments=None, submission_id=None):
        saved, _ = self._prepare_message(thread_id,text,model,effort,fast,attachments,submission_id)
        return {'board_id':self.store.board_id, 'submission':self.message_receipt(saved)}

    def _prepare_message(self, thread_id, text, model, effort, fast, attachments, submission_id):
        if self.store.idea(thread_id):
            raise ValueError('Move the card to In Progress to start its chat.')
        if not any(r['thread_id'] == thread_id for r in self.store.cards()):
            raise ValueError('Select a card on this board.')
        if not isinstance(text,str) or (not text.strip() and not attachments) or len(text) > 32000:
            raise ValueError('Enter a message with 1 to 32000 characters.')
        from .attachments import decode_attachments
        decoded = decode_attachments(attachments)
        attachment_key = hashlib.sha256(json.dumps([[item['name'],item['type'],item['data']] for item in attachments or []],ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
        request_key = hashlib.sha256(json.dumps([text.strip(),attachment_key,model,effort,fast],ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
        saved, _ = self.store.claim_message(thread_id,submission_id or str(uuid.uuid4()),request_key,text.strip(),attachment_key)
        return saved, decoded

    async def send_message(self, thread_id, text, model=None, effort=None, fast=None, attachments=None, submission_id=None):
        from .attachments import prepare_attachments, discard_attachments
        saved, decoded = self._prepare_message(thread_id,text,model,effort,fast,attachments,submission_id)
        if not self.store.acquire_message(saved):
            if saved['state'] == 'queued':
                return await self.sent_board(saved)
            raise ValueError(saved['error'] or 'This message is unconfirmed. Select Check Send before you send again.')
        directories, may_have_admitted = [], False
        try:
            native_source = await native.preflight()
            async with reader() as rpc:
                thread, _, transcript = await self.source(thread_id,rpc)
                if self.archived_path(thread) or thread_id in await self.archived_chats(rpc):
                    self.store.remove(thread_id)
                    raise ValueError('This chat is archived. Select another chat.')
                active_run = transcript['run']['status'] == 'in_progress' or thread.get('status',{}).get('type') == 'active'
                source_settings = transcript.get('source_settings', {})
                changes = {}
                if model is not None or effort is not None:
                    selected_model = model or thread.get('model') or source_settings.get('model')
                    catalog = await self.catalog()
                    chosen = next((item for item in catalog if item['id'] == selected_model), None)
                    selected_effort = effort or (chosen['defaultReasoningEffort'] if model and chosen else thread.get('reasoningEffort') or source_settings.get('effort'))
                    await self.validate_model(selected_model, selected_effort)
                    changes.update(model=selected_model, effort=selected_effort)
                if fast is not None:
                    if type(fast) is not bool:
                        raise ValueError('Use a boolean value for Fast mode.')
                    selected_model = changes.get('model') or thread.get('model') or source_settings.get('model')
                    chosen = next((item for item in await self.catalog() if item['id'] == selected_model), None)
                    if fast and (not chosen or not any(tier['id'] == 'priority' for tier in chosen.get('serviceTiers', []))):
                        raise ValueError('Fast mode is not available for this model.')
                    changes['serviceTier'] = 'priority' if fast else 'default'
                current = {'model':thread.get('model') or source_settings.get('model'),
                           'effort':thread.get('reasoningEffort') or source_settings.get('effort'),
                           'serviceTier':'priority' if source_settings.get('serviceTier') in ('priority','fast') else 'default'}
                changes = {key:value for key,value in changes.items() if value != current.get(key)}
                if active_run and changes:
                    raise ValueError('Wait for the current run before you change message settings. Select Reset to queue with current settings.')
                native_status = await native.state(thread_id,native_source)
                if thread.get('status',{}).get('type') in ('active','idle') and native_status == 'notLoaded':
                    raise ValueError('The previous server still holds this chat. Wait for its work to finish, then send again. No work was sent.')
                if native_status not in ('notLoaded','idle','active'):
                    raise ValueError('Cannot confirm the chat state in this Codex app. No work was sent.')
                if native_status == 'active' and changes:
                    raise ValueError('Wait for the current run before you change message settings. Select Reset to queue with current settings.')
                if 'serviceTier' in changes:
                    raise ValueError('This Codex app cannot change Fast from the board. Select Reset, or change Fast in Codex before you send.')
                attachment_input = prepare_attachments(attachments,self.store.path.parent,directories=directories,decoded=decoded)
                if native_status == 'active':
                    # Only the desktop app can execute this queue. Never resume on this connection.
                    if not self.store.start_message(saved):
                        raise ValueError('This send was cancelled before admission. Send it again.')
                    may_have_admitted = True
                    try:
                        queued = await rpc.call('thread/queue/add', {'threadId':thread_id,
                            'clientUserMessageId':saved['id'], 'input':([{'type':'text','text':text.strip()}] if text.strip() else []) + attachment_input})
                    except RPCError:
                        may_have_admitted = False
                        raise
                    self.store.finish_message(saved['id'],queued['queuedSubmission']['id'])
                else:
                    native_text = native.attachment_text(text.strip(),attachment_input)
                    history = (await rpc.call('thread/read', {'threadId':thread_id,'includeTurns':True}))['thread']
                    prior_ids = native.receipt_ids(history,native_text,native_source['threadId'])
                    if not self.store.start_native_message(saved,native_source['threadId'],native_text,prior_ids):
                        raise ValueError('This send was cancelled before admission. Send it again.')
                    may_have_admitted = True
                    await native.send(thread_id,native_text,saved['id'],native_source,changes)
                    self.store.finish_message(saved['id'])
        except BaseException as error:
            self.store.fail_message(saved['id'],str(error) or 'The send stopped before confirmation.',uncertain=may_have_admitted)
            raise
        finally:
            if not may_have_admitted:
                discard_attachments(directories)
        return await self.sent_board(self.store.message(thread_id,saved['id']))

    async def catalog(self):
        if self.models is None or time.monotonic() - self.models_at > 300:
            async with reader() as rpc:
                self.models = (await rpc.call('model/list', {'limit': 100}))['data']
                self.models_at = time.monotonic()
        return self.models

    def values(self):
        return self.store.settings()

    async def list_chats(self, recent_only=False, active_only=False):
        selected = {r['thread_id'] for r in self.store.cards()}
        chats, seen, cursors, projects = [], set(), set(), {}
        unavailable = 0
        cutoff = time.time() - 86400
        async with reader() as rpc:
            cursor = None
            while True:
                page = await rpc.call('thread/list', {'limit':100, 'archived':False, 'sortKey':'updated_at',
                    'useStateDbOnly':True, **({'cursor':cursor} if cursor else {})})
                for thread in page['data']:
                    tid = thread['id']
                    if tid in seen or thread.get('ephemeral') or thread.get('parentThreadId') or thread.get('parent_thread_id') or self.archived_path(thread):
                        continue
                    seen.add(tid)
                    if 'state' not in projects:
                        projects['state'] = self.projects.state()
                    assignment = projects['state'].get('thread-project-assignments', {}).get(tid, {})
                    if assignment.get('projectKind') not in (None,'local'):
                        continue
                    if thread.get('path'):
                        try:
                            Path(thread['path']).stat()
                        except FileNotFoundError:
                            # The catalog can retain a chat after its local history is removed.
                            continue
                    if recent_only or active_only:
                        try:
                            transcript = self.read_transcript(thread, tid)
                            if active_only and transcript['run']['status'] != 'in_progress':
                                continue
                            if recent_only:
                                started = transcript.get('last_run_started_at')
                                stamp = datetime.fromisoformat(started.replace('Z','+00:00')).timestamp() if started else None
                                if stamp is None or not cutoff <= stamp <= cutoff + 86400:
                                    continue
                        except (OSError, ValueError, KeyError, TypeError):
                            unavailable += 1
                            continue
                    project = await self.projects.resolve(thread, rpc, projects)
                    project_id = project.get('id','unassigned')
                    chats.append({'thread_id':tid, 'title':thread.get('name') or thread.get('preview', '')[:120] or 'Untitled Chat',
                        'project':project['name'] if project_id != 'unassigned' else 'No Project', 'project_id':project_id,
                        'project_appearance':project['appearance'], 'selected':tid in selected, 'created_at':thread.get('createdAt')})
                cursor = page.get('nextCursor')
                if not cursor:
                    break
                if cursor in cursors:
                    raise ValueError('Codex returned the same chat page twice. Try again.')
                cursors.add(cursor)
        return {'chats':chats, 'unavailable':unavailable}

    async def add_active_chats(self):
        if not any(column['kind'] == 'in_progress' for column in self.store.columns()):
            raise ValueError('The In Progress column is not available on this board.')
        catalog = await self.list_chats(active_only=True)
        runs = {}
        unavailable = catalog['unavailable']
        async with reader() as rpc:
            for chat in catalog['chats']:
                tid = chat['thread_id']
                try:
                    thread = (await rpc.call('thread/read', {'threadId':tid,'includeTurns':False}))['thread']
                    if thread.get('archived') or self.archived_path(thread):
                        continue
                    run = self.read_transcript(thread,tid)['run']
                    if run['status'] == 'in_progress':
                        runs[tid] = run
                except Exception:
                    unavailable += 1
        addition = self.store.select_active(runs)
        board = await self.board()
        board['addition'] = {**addition, 'unavailable':unavailable}
        return board

    async def prepare_auto_add(self, mode, project_id=None):
        if mode not in ('off','all','project'):
            raise ValueError('Select a supported automatic addition mode.')
        current = self.store.auto_add()
        if current['mode'] == mode and current['project_id'] == (project_id if mode == 'project' else None):
            return None
        if mode == 'project':
            if not isinstance(project_id,str) or not any(p['id'] == project_id for p in (await self.list_projects())['projects']):
                raise ValueError('Select an available local Codex project.')
        # A complete read must succeed before the setting changes. Do not add old chats.
        chats = (await self.list_chats())['chats'] if mode != 'off' else []
        return mode, project_id, chats

    async def set_auto_add(self, mode, project_id=None):
        change = await self.prepare_auto_add(mode, project_id)
        if change is not None:
            self.store.set_auto_add(*change)
        return await self.board()

    async def poll_auto_add(self):
        stores = [self.store if board['id'] == self.store.board_id else Store(self.store.path,board['id']) for board in self.store.boards()]
        enabled = [(store,store.auto_add()) for store in stores if store.auto_add()['mode'] != 'off']
        if not enabled:
            return
        try:
            chats = (await self.list_chats())['chats']
        except Exception as error:
            for store, config in enabled:
                store.apply_auto_add(config,[],str(error)[:280])
            return
        for store, config in enabled:
            store.apply_auto_add(config,chats)

    async def watch_auto_add(self):
        while True:
            try:
                await self.poll_auto_add()
            except Exception:
                # Retry after a temporary database or connection failure.
                pass
            await asyncio.sleep(5)

    async def add_chats(self, thread_ids=None, mode=None):
        unavailable = 0
        if mode is not None:
            if mode not in ('all','recent'):
                raise ValueError('Select all chats or recent chats.')
            catalog = await self.list_chats(recent_only=mode == 'recent')
            thread_ids = [chat['thread_id'] for chat in catalog['chats']]
            unavailable = catalog['unavailable']
        if not isinstance(thread_ids,list) or any(not isinstance(tid,str) or not tid.strip() or len(tid)>120 for tid in thread_ids):
            raise ValueError('Select local chats from the list.')
        thread_ids = list(dict.fromkeys(tid.strip() for tid in thread_ids))
        existing = {card['thread_id'] for card in self.store.cards()}
        valid = []
        async with reader() as rpc:
            for tid in thread_ids:
                if tid in existing:
                    continue
                try:
                    thread = (await rpc.call('thread/read', {'threadId':tid,'includeTurns':False}))['thread']
                    self.read_transcript(thread,tid)
                    valid.append(tid)
                except Exception:
                    unavailable += 1
        added = self.store.select_many(valid)
        board = await self.board()
        board['addition'] = {'added':added, 'existing':len(set(thread_ids)&existing), 'unavailable':unavailable}
        return board

    async def select(self, thread_id, *, schedule=True):
        if not isinstance(thread_id, str) or not thread_id.strip() or len(thread_id) > 120:
            raise ValueError('Enter a local chat ID.')
        thread_id = thread_id.strip()
        async with reader() as rpc:
            thread = (await rpc.call('thread/read', {'threadId': thread_id, 'includeTurns': False}))['thread']
        self.read_transcript(thread, thread_id)
        self.store.select(thread_id, self.values()['model'], self.values()['effort'])
        return await self.board(schedule=schedule)

    async def settings(self, model=None, effort=None, auto_move=None, fast=None, language=None, auto_add=None, **movement):
        current = self.values()
        model = model if model is not None else current['model']
        effort = effort if effort is not None else current['effort']
        await self.validate_model(model, effort)
        if auto_move is not None and type(auto_move) is not bool:
            raise ValueError('Use a boolean value for automatic movement.')
        if fast is not None and type(fast) is not bool:
            raise ValueError('Use a boolean value for Fast mode.')
        if language is not None and language not in LANGUAGES:
            raise ValueError('Select a supported summary language.')
        draft_model = movement.get('draft_model', current.get('draft_model', ''))
        draft_effort = movement.get('draft_effort', current.get('draft_effort', ''))
        if draft_model:
            await self.validate_model(draft_model, draft_effort)
        elif draft_effort:
            raise ValueError('Select a draft chat model before reasoning effort.')
        if set(movement) - {'draft_model','draft_effort','idea_column_id','running_column_id','completed_column_id'}:
            raise ValueError('Select a supported column setting.')
        additions = await self.prepare_auto_add(auto_add['mode'], auto_add.get('project_id')) if auto_add is not None else None
        return self.store.settings({**movement, **({'language':language} if language is not None else {}), 'model':model, 'effort':effort, **({'auto_move':auto_move} if auto_move is not None else {}), **({'fast':fast} if fast is not None else {})}, auto_add=additions)

    async def update_card_settings(self, thread_id, column_id, color, appearance, title=None):
        self.store.appearance(appearance)
        if type(color) is not int or not 0 <= color <= 19:
            raise ValueError('Select a card color from 0 to 19.')
        if not any(c['id'] == column_id for c in self.store.columns()):
            raise ValueError('Select a column on this board.')
        card = next((c for c in self.store.cards() if c['thread_id'] == thread_id), None)
        if not card:
            raise ValueError('The card does not exist.')
        renamed = False
        if title is not None:
            if card.get('idea'):
                raise ValueError('This card has no chat name. Edit its text on the board.')
            if not isinstance(title, str) or not title.strip() or len(title.strip()) > 200:
                raise ValueError('Enter a chat name with 1 to 200 characters.')
            title = title.strip()
            async with reader() as rpc:
                thread = (await rpc.call('thread/read', {'threadId':thread_id, 'includeTurns':False}))['thread']
                if thread.get('name') != title:
                    # This request changes metadata without starting or resuming source work.
                    await rpc.call('thread/name/set', {'threadId':thread_id, 'name':title})
                    renamed = True
                saved = (await rpc.call('thread/read', {'threadId':thread_id, 'includeTurns':False}))['thread']
                if saved.get('name') != title:
                    raise ValueError('Codex did not confirm the new chat name. Check the chat and try again.')
        try:
            self.store.update_card(thread_id, column_id, color, appearance)
        except Exception as error:
            if renamed:
                raise ValueError('The chat name was saved, but the card settings were not saved. Open Card Settings and try again.') from error
            raise
        return await self.board()

    async def validate_model(self, model, effort):
        chosen = next((m for m in await self.catalog() if m['id'] == model), None)
        if not chosen or effort not in [r['reasoningEffort'] for r in chosen['supportedReasoningEfforts']]:
            raise ValueError('The selected model or reasoning effort is not available.')

    def read_transcript(self, thread, thread_id):
        path = Path(thread['path'])
        stamp = path.stat()
        identity = (str(path), stamp.st_mtime_ns, stamp.st_size, stamp.st_ino)
        cached = self.transcripts.get(thread_id)
        if not cached or cached[0] != identity:
            self.transcripts[thread_id] = identity, read_transcript(path, thread_id)
        return self.transcripts[thread_id][1]

    async def source(self, thread_id=None, rpc=None):
        thread_id = thread_id or self.store.get('thread_id')
        if not thread_id:
            return None
        if rpc is None:
            async with reader() as client:
                return await self.source(thread_id, client)
        thread = (await rpc.call('thread/read', {'threadId': thread_id, 'includeTurns': False}))['thread']
        try:
            goal = {'available': True, **await rpc.call('thread/goal/get', {'threadId': thread_id})}
        except Exception:
            goal = {'available': False, 'goal': None}
        return thread, goal, self.read_transcript(thread, thread_id)

    def run_statuses(self, *, update=True):
        """Read status without model, project, goal, or PR requests."""
        settings = self.values()
        cards = []
        for record in self.store.cards():
            tid = record['thread_id']
            cached = self.transcripts.get(tid)
            if not cached:
                continue
            try:
                path = cached[0][0]
                if self.archived_path({'path':path}):
                    continue
                transcript = self.read_transcript({'path':path}, tid)
                column_id = self.store.observe_run(tid,transcript['run'],settings['auto_move']) if update else record['column_id']
                if column_id:
                    cards.append({'thread_id':tid,'run':transcript['run'], 'needs_input':transcript.get('needs_input',False) or self.input_flags.get(tid,False), 'column_id':column_id})
            except (OSError, ValueError, KeyError):
                continue
        return {'board_id':self.store.board_id, 'cards':cards, 'card_order':[record['thread_id'] for record in self.store.cards()], 'checked_at':now()}

    @staticmethod
    def summary_source(selected, saved_text=''):
        thread, _, transcript = selected
        source = {'project': Path(thread['cwd']).name, 'title': thread.get('name'), **transcript['summary_input']}
        source['initial_requests'] = [text for text in source['initial_requests'] if text.strip()]
        if not source['initial_requests'] and saved_text.strip():
            source['initial_requests'] = [saved_text]
        return source

    @staticmethod
    def summary_key(thread_id, source, settings, revision=0):
        completed = source['last_completed_turn']
        identity = [thread_id, completed['id'] if completed else None,
                    source['initial_requests'] if not completed else None, settings['model'], settings['effort'], 'priority' if settings.get('fast',True) else 'default', SUMMARY_VERSION, settings.get('language','en'), revision]
        return hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()

    async def board(self, *, schedule=True):
        """Read the board. Disable scheduling for diagnostic reads."""
        async with self.board_lock:
            settings = self.values()
            cards, candidates = [], []
            all_records = self.store.cards()
            linked_ideas = self.store.linked_ideas()
            records = [record for record in all_records if not record.get('idea')]
            cards = [self.idea_card(record) for record in all_records if record.get('idea')]
            projects = {}
            if records:
                try:
                    async with reader() as rpc:
                        try:
                            archived = await self.archived_chats(rpc)
                        except Exception:
                            archived = set()
                        for record in records:
                            tid = record['thread_id']
                            if tid in archived:
                                if schedule:
                                    self.store.remove(tid)
                                self.transcripts.pop(tid,None)
                                continue
                            try:
                                selected = await self.source(tid, rpc)
                                thread, goal, transcript = selected
                                if self.archived_path(thread):
                                    if schedule:
                                        self.store.remove(tid)
                                    self.transcripts.pop(tid,None)
                                    continue
                                project = await self.projects.resolve(thread, rpc, projects)
                                self.input_flags[tid] = bool(set(thread.get('status',{}).get('activeFlags',[])) & {'waitingOnApproval','waitingOnUserInput'})
                                column_id = self.store.observe_run(tid, transcript['run'], settings['auto_move']) if schedule else record['column_id']
                                card = {'thread_id': tid, 'title': thread.get('name') or thread.get('preview') or 'Chat',
                                        'project': project['name'], 'project_appearance': project['appearance'], 'url': 'codex://threads/' + tid,
                                        'work_settings': {'model':thread.get('model') or transcript.get('source_settings',{}).get('model'), 'effort':thread.get('reasoningEffort') or transcript.get('source_settings',{}).get('effort'), 'service_tier':transcript.get('source_settings',{}).get('serviceTier')},
                                        'seen_turn_id':self.store.get('attention_seen:' + tid),
                                        'needs_input': bool(set(thread.get('status',{}).get('activeFlags',[])) & {'waitingOnApproval','waitingOnUserInput'}) or transcript.get('needs_input',False),
                                        'pull_requests': await self.pull_requests.read(tid, rpc),
                                        'run': transcript['run'], 'goal': goal, 'column_id': column_id, 'error': None}
                                source = self.summary_source(selected, linked_ideas.get(tid, {}).get('text', ''))
                                if source['initial_requests'] or source['last_completed_turn']:
                                    candidates.append((tid, source))
                            except Exception as error:
                                if schedule:
                                    self.store.refresh_unavailable(tid)
                                card = self.unavailable_card(record, str(error))
                            card.update(color=record['color'], summary=json.loads(record['summary']) if record['summary'] else None)
                            cards.append(card)
                except Exception as error:
                    for record in records:
                        if schedule:
                            self.store.refresh_unavailable(record['thread_id'])
                    cards = [self.idea_card(r) if r.get('idea') else self.unavailable_card(r, str(error)) for r in self.store.cards()]
            if schedule and (not self.task or self.task.done()):
                for tid, source in candidates:
                    record = next(r for r in records if r['thread_id'] == tid)
                    if (self.auto_summary or record['refresh_pending']) and await self.start_summary(tid, source, settings):
                        break
            statuses = {card['thread_id']:card for card in self.run_statuses(update=schedule)['cards']}
            for card in cards:
                if card['thread_id'] in statuses:
                    status = statuses[card['thread_id']]
                    card.update(run=status['run'],column_id=status['column_id'])
                    card['needs_input'] = card.get('needs_input',False) or status['needs_input']
            updated = {r['thread_id']: r for r in self.store.cards()}
            pending_messages = self.store.pending_messages()
            if schedule and self.task and not self.task.done() and self.task_thread not in updated:
                self.task.cancel()
                await asyncio.gather(self.task,return_exceptions=True)
                self.release_summary()
            cards = [card for card in cards if card['thread_id'] in updated]
            order = {tid:index for index,tid in enumerate(updated)}
            cards.sort(key=lambda card:order.get(card['thread_id'],len(order)))
            for card in cards:
                origin = linked_ideas.get(card['thread_id'])
                if origin:
                    card['origin_idea_id'] = origin['id']
                    card['initial_context'] = origin['text']
                    card['attachments'] = json.loads(origin['attachments'])
                record = updated.get(card['thread_id'])
                pending = pending_messages.get(card['thread_id'])
                if pending:
                    card['pending_send'] = self.message_receipt(pending)
                if record:
                    card.update(appearance=json.loads(record['appearance']) if record.get('appearance') else None, column_id=record['column_id'], color=record['color'],
                        summary=json.loads(record['summary']) if record['summary'] else None)
                    if card['appearance'] and card['appearance']['type'] == 'icon':
                        svg = self.projects.icons.get(card['appearance']['value'])
                        if svg:
                            card['appearance']['svg'] = svg
                    candidate = next((source for tid,source in candidates if tid == card['thread_id']), None)
                    current = candidate is not None and record['summary_key'] == self.summary_key(card['thread_id'],candidate,settings,record['refresh_revision'])
                    queued = candidate is not None and (bool(record['refresh_pending']) or bool(self.auto_summary and not current and not record['generation_error']))
                    card['generation'] = {'running': record['generation_until'] > time.time(), 'queued': queued, 'current':current, 'error': record['generation_error']}
            board = {'board_id':self.store.board_id, 'boards':self.boards(), 'cards': cards, 'columns': self.columns(), 'columns_locked':self.store.get('columns_locked',True), 'compact_cards':self.store.get('compact_cards',False), 'auto_add':self.store.auto_add(), 'settings': settings, 'checked_at': now()}
            # Retain the old read contract for local inspection tools.
            board['card'] = cards[0] if cards else None
            board['generation'] = board['card']['generation'] if cards else {'running': False, 'error': None}
            if schedule and (self.auto_summary or any(r['refresh_pending'] for r in updated.values())) and self.monitor is None:
                self.monitor = asyncio.create_task(self.watch())
            return board

    @staticmethod
    def idea_card(record):
        idea = {**record['idea'], 'attachments':json.loads(record['idea']['attachments'])}
        return {'thread_id':record['thread_id'],'idea':idea,'title':idea['text'].strip().split('\n')[0][:80] or 'New Card',
                'project':'','project_appearance':None,'url':'codex://threads/' + idea['source_thread_id'] if idea['source_thread_id'] else '',
                'column_id':record['column_id'],'color':record['color'],'summary':None,
                'run':{'status':'not_started','turn_id':None,'observed_at':None,'source':'idea','live_verified':False},
                'goal':{'available':False,'goal':None},'generation':{'running':False,'queued':False,'current':False,'error':None},'error':None}

    @staticmethod
    def unavailable_card(record, error):
        return {'thread_id': record['thread_id'], 'title': 'Chat Unavailable', 'project': 'Codex',
                'url': 'codex://threads/' + record['thread_id'], 'column_id': record['column_id'], 'color': record['color'],
                'run': {'status': 'unknown', 'turn_id': None, 'observed_at': None, 'source': 'local_transcript', 'live_verified': False},
                'goal': {'available': False, 'goal': None}, 'summary': json.loads(record['summary']) if record['summary'] else None,
                'generation': {'running': record['generation_until'] > time.time(), 'error': record['generation_error']}, 'error': error}

    async def start_summary(self, thread_id, source, settings):
        if not source['last_completed_turn'] and not any(text.strip() for text in source['initial_requests']):
            return False
        record = next((r for r in self.store.cards() if r['thread_id'] == thread_id), None)
        if not record:
            return False
        revision = record['refresh_revision']
        key = self.summary_key(thread_id, source, settings, revision)
        owner = str(uuid.uuid4())
        if not self.store.claim_summary(thread_id, key, owner):
            return False
        async def work():
            result, error = None, None
            try:
                await self.validate_model(settings['model'], settings['effort'])
                result = await generate_summary(source, settings['model'], settings['effort'], settings.get('fast',True), settings.get('language','en'))
                result['created_at'] = now()
                completed = source['last_completed_turn']
                result['source_turn_id'] = completed['id'] if completed else None
                result['source_has_context'] = bool(source['initial_requests'])
            except asyncio.CancelledError:
                error = 'Summary generation stopped. It will retry automatically.'
                raise
            except Exception as failure:
                error = str(failure)
            finally:
                self.store.finish_summary(thread_id, key, owner, result, error, revision)
        self.task_thread = thread_id
        self.task_identity = (thread_id,key,owner,revision)
        self.task = asyncio.create_task(work())
        return True

    def release_summary(self):
        if self.task_identity:
            tid,key,owner,revision = self.task_identity
            self.store.finish_summary(tid,key,owner,error='Summary generation stopped. It will retry automatically.',revision=revision)

    async def refresh_all(self):
        async with self.board_lock:
            self.store.request_refresh()
        return await self.board()

    async def refresh_card(self, thread_id):
        async with self.board_lock:
            self.store.request_refresh(thread_id)
        return await self.board()

    async def summarize(self):
        if self.task and not self.task.done():
            return {'started': False, 'running': True, 'thread_id':self.task_thread}
        selected = await self.source()
        if not selected:
            raise ValueError('Select a local chat first.')
        origin = self.store.linked_ideas().get(selected[0]['id'], {})
        started = await self.start_summary(selected[0]['id'], self.summary_source(selected, origin.get('text', '')), self.values())
        return {'started': started, 'running': started, 'thread_id':selected[0]['id'], **self.values()}

    async def watch(self):
        while True:
            await asyncio.sleep(5)
            try:
                await self.board()
            except Exception:
                # The next poll can recover from a temporary local service failure.
                continue

    async def close(self):
        await self.pull_requests.close()
        tasks = [t for t in (self.monitor, self.task) if t and not t.done()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.release_summary()
