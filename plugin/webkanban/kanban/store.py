"""Store the selected card and its settings."""

import hashlib
import json
import os
import sqlite3
import time
import uuid
from datetime import datetime
from contextlib import contextmanager
from pathlib import Path

from .icons import NAMES


_UNSET = object()
STATUS_KINDS = {'not_started', 'in_progress', 'completed'}
NATIVE_COLORS = {'black', 'pink', 'red', 'orange', 'yellow', 'green', 'blue', 'purple'}
GIT_ICONS = {'open', 'merged', 'closed', 'draft', 'frozen', 'issue', 'branch', 'commit'}


def data_dir() -> Path:
    return Path(os.environ.get("WEBKANBAN_DATA_DIR", str(Path.home() / "Library/Application Support/WebKanban")))


class Store:
    def __init__(self, path: Path | None = None, board_id="default"):
        self.board_id = board_id
        self.path = path or data_dir() / "board.sqlite3"
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS columns (id TEXT PRIMARY KEY, title TEXT NOT NULL, kind TEXT, position INTEGER NOT NULL)")
            db.execute("""CREATE TABLE IF NOT EXISTS cards (
                thread_id TEXT PRIMARY KEY, column_id TEXT NOT NULL DEFAULT 'not_started',
                color INTEGER NOT NULL DEFAULT 0, summary TEXT, last_run_key TEXT,
                summary_key TEXT, attempt_key TEXT, attempts INTEGER NOT NULL DEFAULT 0,
                retry_after REAL NOT NULL DEFAULT 0, generation_error TEXT,
                generation_owner TEXT, generation_until REAL NOT NULL DEFAULT 0)""")
            db.execute("CREATE TABLE IF NOT EXISTS summary_lock (id INTEGER PRIMARY KEY CHECK(id=1), owner TEXT, expires REAL NOT NULL)")
            fields = {r['name'] for r in db.execute('PRAGMA table_info(cards)')}
            for field in ('refresh_revision', 'refresh_pending'):
                if field not in fields:
                    db.execute(f'ALTER TABLE cards ADD COLUMN {field} INTEGER NOT NULL DEFAULT 0')
            if 'appearance' not in fields:
                db.execute('ALTER TABLE cards ADD COLUMN appearance TEXT')
            if 'position' not in fields:
                db.execute('ALTER TABLE cards ADD COLUMN position INTEGER NOT NULL DEFAULT 0')
                for index, row in enumerate(db.execute('SELECT thread_id FROM cards ORDER BY rowid').fetchall()):
                    db.execute('UPDATE cards SET position=? WHERE thread_id=?', (index,row['thread_id']))
            if 'last_run_started_at' not in fields:
                db.execute('ALTER TABLE cards ADD COLUMN last_run_started_at REAL')
            column_fields = {r['name'] for r in db.execute('PRAGMA table_info(columns)')}
            if 'appearance' not in column_fields:
                db.execute('ALTER TABLE columns ADD COLUMN appearance TEXT')
            if 'hidden' not in column_fields:
                db.execute('ALTER TABLE columns ADD COLUMN hidden INTEGER NOT NULL DEFAULT 0')
            db.execute("CREATE TABLE IF NOT EXISTS boards (id TEXT PRIMARY KEY, title TEXT NOT NULL, appearance TEXT, position INTEGER NOT NULL)")
            db.execute("INSERT OR IGNORE INTO boards VALUES ('default','Standard',NULL,0)")
            if 'board_id' not in {r['name'] for r in db.execute('PRAGMA table_info(columns)')}:
                db.execute("ALTER TABLE columns ADD COLUMN board_id TEXT NOT NULL DEFAULT 'default'")
            if 'board_id' not in {r['name'] for r in db.execute('PRAGMA table_info(cards)')}:
                schema = db.execute("SELECT sql FROM sqlite_master WHERE name='cards'").fetchone()[0]
                fields = ','.join(r['name'] for r in db.execute('PRAGMA table_info(cards)'))
                db.execute('ALTER TABLE cards RENAME TO cards_previous')
                schema = schema.replace('thread_id TEXT PRIMARY KEY', 'thread_id TEXT NOT NULL')
                schema = schema.rstrip()[:-1] + ", board_id TEXT NOT NULL DEFAULT 'default', PRIMARY KEY(board_id,thread_id))"
                db.execute(schema)
                db.execute(f'INSERT INTO cards ({fields}) SELECT {fields} FROM cards_previous')
                db.execute('DROP TABLE cards_previous')
            db.execute('CREATE INDEX IF NOT EXISTS columns_board ON columns(board_id,position)')
            db.execute('''CREATE TABLE IF NOT EXISTS auto_add_seen (
                board_id TEXT NOT NULL, thread_id TEXT NOT NULL,
                PRIMARY KEY(board_id,thread_id))''')
            db.execute('''CREATE TABLE IF NOT EXISTS ideas (
                board_id TEXT NOT NULL, id TEXT NOT NULL, text TEXT NOT NULL DEFAULT '',
                project_id TEXT, revision INTEGER NOT NULL DEFAULT 0,
                state TEXT NOT NULL DEFAULT 'draft', source_thread_id TEXT,
                message_id TEXT NOT NULL, error TEXT, PRIMARY KEY(board_id,id))''')
            db.execute('''CREATE TABLE IF NOT EXISTS idea_creations (
                board_id TEXT NOT NULL, request_id TEXT NOT NULL, request_key TEXT NOT NULL,
                idea_id TEXT NOT NULL, PRIMARY KEY(board_id,request_id))''')
            for field, default in [('attachments', "'[]'"), ('native_text', "NULL")]:
                if field not in {r['name'] for r in db.execute('PRAGMA table_info(ideas)')}:
                    db.execute(f'ALTER TABLE ideas ADD COLUMN {field} TEXT DEFAULT {default}')
            if 'native_caller_id' not in {r['name'] for r in db.execute('PRAGMA table_info(ideas)')}:
                db.execute('ALTER TABLE ideas ADD COLUMN native_caller_id TEXT')
            db.execute('''CREATE TABLE IF NOT EXISTS message_submissions (
                id TEXT PRIMARY KEY, board_id TEXT NOT NULL, thread_id TEXT NOT NULL,
                request_key TEXT NOT NULL, text TEXT NOT NULL, attachment_key TEXT NOT NULL,
                state TEXT NOT NULL, owner TEXT NOT NULL, queue_id TEXT, error TEXT,
                acknowledged INTEGER NOT NULL DEFAULT 0)''')
            db.execute('CREATE INDEX IF NOT EXISTS message_pending ON message_submissions(board_id,thread_id,acknowledged,state)')
            if 'native_receipt' not in {r['name'] for r in db.execute('PRAGMA table_info(message_submissions)')}:
                db.execute('ALTER TABLE message_submissions ADD COLUMN native_receipt TEXT')
            if not db.execute('SELECT 1 FROM boards WHERE id=?', (self.board_id,)).fetchone():
                raise ValueError('The board does not exist.')
            if not db.execute("SELECT 1 FROM state WHERE key='columns_initialized'").fetchone():
                for index, (kind, title) in enumerate((('not_started','Inbox'), ('in_progress','In Progress'), ('completed','Done'), ('closed','Closed'))):
                    db.execute("INSERT OR IGNORE INTO columns (id,title,kind,position) VALUES (?, ?, ?, ?)", (kind, title, kind, index))
                db.execute("INSERT INTO state VALUES ('columns_initialized','true')")
            if not db.execute("SELECT 1 FROM state WHERE key='board_schema'").fetchone():
                legacy = {r[0]: json.loads(r[1]) for r in db.execute("SELECT key, value FROM state")}
                if legacy.get('thread_id'):
                    db.execute("INSERT OR IGNORE INTO cards (thread_id, summary, column_id, position) VALUES (?, ?, ?, ?)",
                               (legacy['thread_id'], json.dumps(legacy['summary'], ensure_ascii=False) if legacy.get('summary') else None,
                                self._initial_column(db), self._next_position(db,self._initial_column(db))))
                for key, value in {'board_schema':2, 'model':'gpt-6-luna', 'effort':'low', 'auto_move':True}.items():
                    db.execute("INSERT INTO state VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key,json.dumps(value)))
            if not db.execute("SELECT 1 FROM state WHERE key='english_labels'").fetchone():
                for kind,old,title in [('not_started','Не начат','Inbox'),('in_progress','В работе','In Progress'),('completed','Готово','Done'),('closed','Закрыто','Closed')]:
                    db.execute('UPDATE columns SET title=? WHERE kind=? AND title=?', (title,kind,old))
                db.execute("UPDATE boards SET title='Standard' WHERE id='default' AND title='Стандартная'")
                db.execute("INSERT INTO state VALUES ('english_labels','true')")
        self.path.chmod(0o600)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def boards(self):
        with self.connect() as db:
            rows = [dict(row) for row in db.execute('SELECT id,title,appearance FROM boards ORDER BY position,rowid')]
        for row in rows:
            row['appearance'] = json.loads(row['appearance']) if row['appearance'] else None
        return rows

    def create_board(self, title, appearance=None):
        title, appearance = self.title(title), self.appearance(appearance)
        board_id = str(uuid.uuid4())
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('INSERT INTO boards VALUES (?,?,?,(SELECT COALESCE(MAX(position),-1)+1 FROM boards))',
                       (board_id,title,json.dumps(appearance,ensure_ascii=False) if appearance else None))
            for index,(kind,name) in enumerate((('not_started','Inbox'),('in_progress','In Progress'),('completed','Done'),('closed','Closed'))):
                db.execute('INSERT INTO columns (id,title,kind,position,board_id) VALUES (?,?,?,?,?)',
                           (str(uuid.uuid4()),name,kind,index,board_id))
        return board_id

    def update_board(self, title, appearance=None):
        title, appearance = self.title(title), self.appearance(appearance)
        with self.connect() as db:
            db.execute('UPDATE boards SET title=?,appearance=? WHERE id=?',
                       (title,json.dumps(appearance,ensure_ascii=False) if appearance else None,self.board_id))

    def state_key(self, key):
        if self.board_id != 'default' and key in ('thread_id','columns_locked','compact_cards','draft_model','draft_effort','idea_column_id','running_column_id','completed_column_id','auto_add'):
            return f'board:{self.board_id}:{key}'
        return key

    def get(self, key, default=None):
        key = self.state_key(key)
        with self.connect() as db:
            row = db.execute("SELECT value FROM state WHERE key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def put(self, key, value):
        key = self.state_key(key)
        with self.connect() as db:
            db.execute("INSERT INTO state VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, json.dumps(value, ensure_ascii=False)))

    def auto_add(self):
        return self.get('auto_add', {'mode':'off', 'project_id':None, 'error':None})

    def set_auto_add(self, mode, project_id, chats):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            return self._save_auto_add(db, mode, project_id, chats)

    def _save_auto_add(self, db, mode, project_id, chats):
        if mode not in ('off','all','project') or (mode == 'project' and not project_id):
            raise ValueError('Select all new chats or a project, or disable automatic additions.')
        config = {'mode':mode, 'project_id':project_id if mode == 'project' else None,
                  'enabled_at':int(time.time()), 'revision':str(uuid.uuid4()), 'error':None}
        # Keep prior observations so a removed card cannot return after a mode change.
        db.executemany('INSERT OR IGNORE INTO auto_add_seen VALUES (?,?)',
                       ((self.board_id,c['thread_id']) for c in chats))
        db.execute('INSERT OR IGNORE INTO auto_add_seen SELECT board_id,thread_id FROM cards WHERE board_id=?', (self.board_id,))
        db.execute('INSERT INTO state VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                   (self.state_key('auto_add'),json.dumps(config)))
        return config

    def apply_auto_add(self, config, chats, error=None):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            key = self.state_key('auto_add')
            row = db.execute('SELECT value FROM state WHERE key=?', (key,)).fetchone()
            current = json.loads(row[0]) if row else {}
            if current.get('mode','off') == 'off' or current.get('revision') != config.get('revision'):
                return 0
            added = 0
            if error is None:
                # Wait until a new idea chat has a saved ID. Another process can list it first.
                if db.execute("SELECT 1 FROM ideas WHERE board_id=? AND state='creating' AND source_thread_id IS NULL", (self.board_id,)).fetchone():
                    return 0
                seen = {r[0] for r in db.execute('SELECT thread_id FROM auto_add_seen WHERE board_id=?', (self.board_id,))}
                pending = {r[0] for r in db.execute("SELECT source_thread_id FROM ideas WHERE board_id=? AND state!='linked'", (self.board_id,))}
                column_id = self._initial_column(db)
                position = self._next_position(db,column_id)
                for chat in chats:
                    tid = chat['thread_id']
                    if tid in seen:
                        continue
                    created = self._timestamp(chat.get('created_at'))
                    matches = current['mode'] == 'all' or chat.get('project_id') == current['project_id']
                    if created is not None and created >= current['enabled_at'] and matches and tid not in pending:
                        inserted = db.execute('INSERT OR IGNORE INTO cards (thread_id,column_id,position,board_id) VALUES (?,?,?,?)',
                                              (tid,column_id,position,self.board_id)).rowcount
                        added += inserted
                        position += inserted
                    db.execute('INSERT OR IGNORE INTO auto_add_seen VALUES (?,?)', (self.board_id,tid))
                    seen.add(tid)
            current['error'] = error
            db.execute('UPDATE state SET value=? WHERE key=?', (json.dumps(current),key))
        return added

    def settings(self, changed=None, auto_add=None):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            columns = [dict(row) for row in db.execute('SELECT id,kind FROM columns WHERE board_id=? ORDER BY position,rowid', (self.board_id,))]
            self._idea_column(db)
            for key, index in (('running_column_id', 1), ('completed_column_id', 2)):
                state_key = self.state_key(key)
                fallback = columns[index]['id'] if len(columns) > index else None
                db.execute('INSERT OR IGNORE INTO state VALUES (?,?)', (state_key,json.dumps(fallback)))
            if changed:
                for key, value in changed.items():
                    if key in ('idea_column_id', 'running_column_id', 'completed_column_id') and value is not None and value not in {c['id'] for c in columns}:
                        raise ValueError('Select a column on this board.')
                    db.execute("INSERT INTO state VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (self.state_key(key),json.dumps(value)))
            if auto_add is not None:
                self._save_auto_add(db, *auto_add)
            saved = {r['key']:json.loads(r['value']) for r in db.execute("SELECT key,value FROM state WHERE key IN ('model','effort','auto_move','fast','language')")}
            for key in ('idea_column_id', 'running_column_id', 'completed_column_id'):
                saved[key] = json.loads(db.execute('SELECT value FROM state WHERE key=?', (self.state_key(key),)).fetchone()[0])
            for key in ('draft_model', 'draft_effort'):
                row = db.execute('SELECT value FROM state WHERE key=?', (self.state_key(key),)).fetchone()
                saved[key] = json.loads(row[0]) if row else ''
        return {'draft_model':saved['draft_model'], 'draft_effort':saved['draft_effort'], 'model':saved.get('model','gpt-6-luna'), 'effort':saved.get('effort','low'), 'auto_move':saved.get('auto_move',True), 'fast':saved.get('fast',True), 'language':saved.get('language','en'), **{key:saved[key] for key in ('idea_column_id','running_column_id','completed_column_id')}}

    def _idea_column(self, db):
        key = self.state_key('idea_column_id')
        row = db.execute('SELECT value FROM state WHERE key=?', (key,)).fetchone()
        if row:
            return json.loads(row['value'])
        # Keep the existing Inbox. Use the first remaining column if it was deleted.
        column_id = self._initial_column(db)
        db.execute('INSERT INTO state VALUES (?,?)', (key,json.dumps(column_id)))
        return column_id

    def _initial_column(self, db):
        row = db.execute("SELECT id FROM columns WHERE board_id=? ORDER BY CASE WHEN kind='not_started' THEN 0 ELSE 1 END,position,rowid LIMIT 1", (self.board_id,)).fetchone()
        if not row:
            raise ValueError('The board must have at least one column.')
        return row['id']

    @staticmethod
    def _next_position(db, column_id):
        return db.execute('SELECT COALESCE(MAX(position),-1)+1 FROM cards WHERE column_id=?', (column_id,)).fetchone()[0]

    def select_many(self, thread_ids):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            column_id = self._initial_column(db)
            position = self._next_position(db,column_id)
            added = 0
            for thread_id in thread_ids:
                inserted = db.execute('INSERT OR IGNORE INTO cards (thread_id,column_id,position,board_id) VALUES (?,?,?,?)', (thread_id,column_id,position,self.board_id)).rowcount
                added += inserted
                position += inserted
            if thread_ids:
                db.execute("INSERT INTO state VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (self.state_key("thread_id"),json.dumps(thread_ids[-1])))
        return added

    def select_active(self, runs):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            column = db.execute("SELECT id FROM columns WHERE board_id=? AND kind='in_progress'", (self.board_id,)).fetchone()
            if not column:
                raise ValueError('The In Progress column is not available on this board.')
            column_id = column['id']
            added, existing, moved = 0, 0, 0
            for tid, run in runs.items():
                row = db.execute('SELECT column_id FROM cards WHERE thread_id=? AND board_id=?', (tid,self.board_id)).fetchone()
                position = self._next_position(db,column_id)
                if row:
                    existing += 1
                    if row['column_id'] != column_id:
                        db.execute('UPDATE cards SET column_id=?,position=? WHERE thread_id=? AND board_id=?', (column_id,position,tid,self.board_id))
                        moved += 1
                else:
                    db.execute('INSERT INTO cards (thread_id,column_id,position,board_id) VALUES (?,?,?,?)', (tid,column_id,position,self.board_id))
                    added += 1
                db.execute('UPDATE cards SET last_run_key=?,last_run_started_at=COALESCE(?,last_run_started_at) WHERE thread_id=? AND board_id=?',
                           (json.dumps([run.get('turn_id'),run['status']]),self._timestamp(run.get('started_at')),tid,self.board_id))
        return {'added':added, 'existing':existing, 'moved':moved}

    def select(self, thread_id: str, model: str, effort: str):
        # Add only the chat that the user selected. Preserve other cards.
        self.select_many([thread_id])

    def cards(self):
        with self.connect() as db:
            cards = [dict(row) for row in db.execute("SELECT cards.* FROM cards LEFT JOIN columns ON columns.id=cards.column_id WHERE cards.board_id=? ORDER BY columns.position,columns.rowid,cards.position,cards.rowid", (self.board_id,))]
            ideas = {row['id']:dict(row) for row in db.execute('SELECT * FROM ideas WHERE board_id=?', (self.board_id,))}
        for card in cards:
            if card['thread_id'] in ideas:
                card['idea'] = ideas[card['thread_id']]
        return cards

    def message(self, thread_id, submission_id):
        with self.connect() as db:
            row = db.execute('SELECT * FROM message_submissions WHERE id=? AND board_id=? AND thread_id=?',
                             (submission_id,self.board_id,thread_id)).fetchone()
        return dict(row) if row else None

    def pending_messages(self):
        with self.connect() as db:
            return {row['thread_id']:dict(row) for row in db.execute('''SELECT * FROM message_submissions
                WHERE board_id=? AND acknowledged=0 AND state IN ('prepared','preparing','sending','uncertain','queued')''', (self.board_id,))}

    def claim_message(self, thread_id, submission_id, request_key, text, attachment_key):
        if not isinstance(submission_id,str) or not submission_id.strip() or len(submission_id) > 120:
            raise ValueError('Use a message ID with 1 to 120 characters.')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM message_submissions WHERE id=?', (submission_id,)).fetchone()
            if row:
                if row['board_id'] != self.board_id or row['thread_id'] != thread_id:
                    raise ValueError('This message ID belongs to another card.')
                if row['state'] != 'cancelled' and row['request_key'] != request_key:
                    raise ValueError('This message ID has different text, files, or settings.')
                return dict(row), False
            if db.execute('''SELECT 1 FROM message_submissions WHERE board_id=? AND thread_id=?
                AND acknowledged=0 AND state IN ('prepared','preparing','sending','uncertain','queued')''', (self.board_id,thread_id)).fetchone():
                raise ValueError('Check the previous message before you send another one.')
            db.execute('''INSERT INTO message_submissions
                (id,board_id,thread_id,request_key,text,attachment_key,state,owner) VALUES (?,?,?,?,?,?,'prepared',?)''',
                (submission_id,self.board_id,thread_id,request_key,text,attachment_key,str(uuid.uuid4())))
            return dict(db.execute('SELECT * FROM message_submissions WHERE id=?', (submission_id,)).fetchone()), True

    def acquire_message(self, submission):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute("""SELECT 1 FROM message_submissions WHERE thread_id=? AND id<>?
                AND state IN ('preparing','sending','uncertain')""",
                (submission['thread_id'],submission['id'])).fetchone():
                raise ValueError('Check the pending message for this chat before you send another one.')
            return bool(db.execute("UPDATE message_submissions SET state='preparing' WHERE id=? AND owner=? AND state='prepared'",
                                   (submission['id'],submission['owner'])).rowcount)

    def start_message(self, submission):
        with self.connect() as db:
            return bool(db.execute("UPDATE message_submissions SET state='sending' WHERE id=? AND owner=? AND state='preparing'",
                                   (submission['id'],submission['owner'])).rowcount)

    def start_native_message(self, submission, source_id, text, prior_ids):
        receipt = json.dumps({'source_id':source_id,'text':text,'prior_ids':prior_ids})
        with self.connect() as db:
            return bool(db.execute("""UPDATE message_submissions SET state='sending',native_receipt=?
                WHERE id=? AND owner=? AND state='preparing'""",
                (receipt,submission['id'],submission['owner'])).rowcount)

    def finish_message(self, submission_id, queue_id=None):
        with self.connect() as db:
            db.execute("""UPDATE message_submissions SET state='queued',queue_id=COALESCE(?,queue_id),error=NULL
                WHERE id=? AND board_id=? AND state IN ('sending','uncertain')""", (queue_id,submission_id,self.board_id))

    def fail_message(self, submission_id, error, *, uncertain=False):
        with self.connect() as db:
            states = ('sending','uncertain') if uncertain else ('preparing','sending')
            db.execute(f"UPDATE message_submissions SET state=?,error=? WHERE id=? AND board_id=? AND state IN ({','.join('?' for _ in states)})",
                       ('uncertain' if uncertain else 'failed',error,submission_id,self.board_id,*states))

    def cancel_unstarted_message(self, thread_id, submission_id):
        # A receipt also stops a request that arrives after this check.
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            error = 'The message was not sent. Send it again.'
            db.execute('''INSERT OR IGNORE INTO message_submissions
                (id,board_id,thread_id,request_key,text,attachment_key,state,owner,error)
                VALUES (?,?,?,'','','','cancelled','',?)''', (submission_id,self.board_id,thread_id,error))
            db.execute("""UPDATE message_submissions SET state='cancelled',error=?
                WHERE id=? AND board_id=? AND thread_id=? AND state IN ('prepared','preparing')""", (error,submission_id,self.board_id,thread_id))

    def acknowledge_message(self, thread_id, submission_id):
        with self.connect() as db:
            changed = db.execute("""UPDATE message_submissions SET acknowledged=1
                WHERE id=? AND board_id=? AND thread_id=? AND state='queued'""", (submission_id,self.board_id,thread_id)).rowcount
            if not changed:
                raise ValueError('Confirm the message before you acknowledge it.')

    def idea(self, idea_id):
        with self.connect() as db:
            row = db.execute('SELECT * FROM ideas WHERE board_id=? AND id=?', (self.board_id,idea_id)).fetchone()
        return dict(row) if row else None

    def linked_ideas(self):
        with self.connect() as db:
            rows = db.execute("SELECT * FROM ideas WHERE board_id=? AND state='linked'", (self.board_id,)).fetchall()
        return {row['source_thread_id']: dict(row) for row in rows}

    def create_idea(self, column_id, text='', project_id=None, attachments=None, creation_id=None):
        from .attachments import decode_attachments
        decode_attachments(attachments)
        if not isinstance(text,str) or len(text) > 32000:
            raise ValueError('Use at most 32000 characters.')
        if project_id is not None and (not isinstance(project_id,str) or not project_id):
            raise ValueError('Select a project from Codex or use No Project.')
        if creation_id is not None and (not isinstance(creation_id,str) or not creation_id.strip() or len(creation_id) > 120):
            raise ValueError('Use a card creation ID with 1 to 120 characters.')
        request_key = hashlib.sha256(json.dumps([column_id,text,project_id,attachments or []], ensure_ascii=False,sort_keys=True).encode()).hexdigest()
        idea_id = 'idea:' + str(uuid.uuid4())
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if creation_id is not None:
                receipt = db.execute('SELECT request_key,idea_id FROM idea_creations WHERE board_id=? AND request_id=?', (self.board_id,creation_id)).fetchone()
                if receipt:
                    if receipt['request_key'] != request_key:
                        raise ValueError('This card creation ID has different text, files, project, or column.')
                    return receipt['idea_id']
            if column_id != self._idea_column(db) or not db.execute('SELECT 1 FROM columns WHERE board_id=? AND id=?', (self.board_id,column_id)).fetchone():
                raise ValueError('Select the draft card column in Board Settings. Add the card there.')
            db.execute('INSERT INTO ideas (board_id,id,message_id,text,project_id,attachments) VALUES (?,?,?,?,?,?)', (self.board_id,idea_id,str(uuid.uuid4()),text,project_id,json.dumps(attachments or [])))
            db.execute('INSERT INTO cards (thread_id,board_id,column_id,position) VALUES (?,?,?,?)',
                       (idea_id,self.board_id,column_id,self._next_position(db,column_id)))
            if creation_id is not None:
                db.execute('INSERT INTO idea_creations VALUES (?,?,?,?)', (self.board_id,creation_id,request_key,idea_id))
        return idea_id

    def update_idea(self, idea_id, text, project_id, revision, attachments=None):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            self._update_idea(db, idea_id, text, project_id, revision, attachments)

    def update_ideas(self, drafts):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            for tid, draft in drafts.items():
                self._update_idea(db, tid, draft['text'], draft.get('project_id'), draft['revision'], draft.get('attachments'))

    def _update_idea(self, db, idea_id, text, project_id, revision, attachments):
        from .attachments import decode_attachments
        decode_attachments(attachments)
        if not isinstance(text,str) or len(text) > 32000:
            raise ValueError('Use at most 32000 characters.')
        if project_id is not None and (not isinstance(project_id,str) or not project_id):
            raise ValueError('Select a project from Codex.')
        row = db.execute('SELECT * FROM ideas WHERE board_id=? AND id=?', (self.board_id,idea_id)).fetchone()
        if not row or not db.execute('SELECT 1 FROM cards WHERE board_id=? AND thread_id=?', (self.board_id,idea_id)).fetchone():
            raise ValueError('The card is no longer on this board.')
        files = json.dumps(attachments) if attachments is not None else row['attachments']
        if row['text'] == text and row['project_id'] == project_id and row['attachments'] == files:
            return
        if row['state'] != 'draft':
            raise ValueError('This card has a chat. Check its start status before you make changes.')
        if type(revision) is not int or row['revision'] != revision:
            raise ValueError('This card changed in another window. Read the board before you edit it.')
        db.execute('UPDATE ideas SET text=?,project_id=?,attachments=?,revision=revision+1,error=NULL WHERE board_id=? AND id=?',
                   (text,project_id,files,self.board_id,idea_id))


    def claim_idea(self, idea_id, revision):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM ideas WHERE board_id=? AND id=?', (self.board_id,idea_id)).fetchone()
            if not row or row['revision'] != revision or row['state'] not in ('draft','ready'):
                raise ValueError('The card changed or its start is pending. Check its status.')
            if not row['text'].strip() and not json.loads(row['attachments']):
                raise ValueError('Enter card text before you start work.')
            if not db.execute('SELECT 1 FROM cards WHERE board_id=? AND thread_id=?', (self.board_id,idea_id)).fetchone():
                raise ValueError('The card is no longer on this board.')
            state = 'sending' if row['source_thread_id'] else 'creating'
            db.execute('UPDATE ideas SET state=?,error=NULL WHERE board_id=? AND id=?', (state,self.board_id,idea_id))
        return dict(row)

    def idea_state(self, idea_id, state, thread_id=None, error=None, native_caller_id=None):
        with self.connect() as db:
            db.execute("UPDATE ideas SET state=?,source_thread_id=COALESCE(?,source_thread_id),error=?,native_caller_id=COALESCE(?,native_caller_id) WHERE board_id=? AND id=? AND state!='linked'",
                       (state,thread_id,error,native_caller_id,self.board_id,idea_id))

    def finish_idea(self, idea_id, column_id, before_id=None):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM ideas WHERE board_id=? AND id=?', (self.board_id,idea_id)).fetchone()
            if not row or not row['source_thread_id']:
                raise ValueError('The card has no chat.')
            if row['state'] == 'linked':
                return row['source_thread_id']
            # Keep the chat link even if the destination changed during the request.
            if not db.execute('SELECT 1 FROM columns WHERE board_id=? AND id=?', (self.board_id,column_id)).fetchone():
                column_id = self._initial_column(db)
            existing = db.execute('SELECT 1 FROM cards WHERE board_id=? AND thread_id=?',
                                  (self.board_id,row['source_thread_id'])).fetchone()
            if existing:
                # Keep the existing source card and its saved settings.
                db.execute('DELETE FROM cards WHERE board_id=? AND thread_id=?', (self.board_id,idea_id))
            else:
                db.execute('UPDATE cards SET thread_id=?,column_id=?,position=? WHERE board_id=? AND thread_id=?',
                           (row['source_thread_id'],column_id,self._next_position(db,column_id),self.board_id,idea_id))
            db.execute("UPDATE ideas SET state='linked',error=NULL WHERE board_id=? AND id=?", (self.board_id,idea_id))
        if not existing and before_id and any(c['thread_id'] == before_id and c['column_id'] == column_id for c in self.cards()):
            self.move(row['source_thread_id'],column_id,before_id)
        return row['source_thread_id']

    def request_refresh(self, thread_id=None):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if thread_id is not None:
                if not db.execute('SELECT 1 FROM cards WHERE thread_id=? AND board_id=?', (thread_id,self.board_id)).fetchone():
                    raise ValueError('The card does not exist.')
                db.execute('''UPDATE cards SET refresh_revision=refresh_revision+1, refresh_pending=1,
                    attempts=0, retry_after=0, generation_error=NULL WHERE thread_id=? AND board_id=? AND refresh_pending=0
                    AND thread_id NOT IN (SELECT id FROM ideas WHERE board_id=?)''', (thread_id,self.board_id,self.board_id))
                return
            db.execute("""UPDATE cards SET refresh_revision=refresh_revision+1, refresh_pending=1,
                attempts=0, retry_after=0, generation_error=NULL
                WHERE board_id=? AND column_id NOT IN (SELECT id FROM columns WHERE kind='closed') AND refresh_pending=0
                AND thread_id NOT IN (SELECT id FROM ideas WHERE board_id=?)""", (self.board_id,self.board_id))

    def refresh_unavailable(self, thread_id):
        with self.connect() as db:
            db.execute('UPDATE cards SET refresh_pending=0 WHERE thread_id=? AND board_id=? AND generation_until<=?', (thread_id,self.board_id,time.time()))

    def columns(self):
        with self.connect() as db:
            rows = [dict(row) for row in db.execute("SELECT id,title,kind,appearance,hidden FROM columns WHERE board_id=? ORDER BY position,rowid", (self.board_id,))]
        for row in rows:
            row['appearance'] = json.loads(row['appearance']) if row['appearance'] else None
            row['hidden'] = bool(row['hidden'])
        return rows

    def set_column_lock(self, locked):
        if type(locked) is not bool:
            raise ValueError('Use a boolean value for the column lock.')
        self.put('columns_locked', locked)

    def reorder_columns(self, ids):
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            raise ValueError('Supply the complete column order.')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            locked = db.execute("SELECT value FROM state WHERE key=?", (self.state_key("columns_locked"),)).fetchone()
            if not locked or json.loads(locked[0]):
                raise ValueError('Unlock the column order first.')
            current = {r['id'] for r in db.execute('SELECT id FROM columns WHERE board_id=?', (self.board_id,))}
            if len(ids) != len(current) or set(ids) != current:
                raise ValueError('The columns changed. Read the board and try again.')
            db.executemany('UPDATE columns SET position=? WHERE id=?', enumerate(ids))

    def remove(self, thread_id):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            idea = db.execute('SELECT state FROM ideas WHERE board_id=? AND id=?', (self.board_id,thread_id)).fetchone()
            if idea and idea['state'] in ('creating','sending','uncertain'):
                raise ValueError('Check the card start status before you remove this card.')
            if not idea and db.execute('SELECT 1 FROM cards WHERE board_id=? AND thread_id=?', (self.board_id,thread_id)).fetchone():
                db.execute('INSERT OR IGNORE INTO auto_add_seen VALUES (?,?)', (self.board_id,thread_id))
            db.execute('DELETE FROM ideas WHERE board_id=? AND id=?', (self.board_id,thread_id))
            # The inference owner releases its lease after the process stops.
            db.execute("DELETE FROM cards WHERE thread_id=? AND board_id=?", (thread_id,self.board_id))
            selected = db.execute("SELECT value FROM state WHERE key=?", (self.state_key("thread_id"),)).fetchone()
            if selected and json.loads(selected['value']) == thread_id:
                db.execute("DELETE FROM state WHERE key=?", (self.state_key("thread_id"),))

    def clear_column(self, column_id):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute('SELECT 1 FROM columns WHERE board_id=? AND id=?', (self.board_id,column_id)).fetchone():
                raise ValueError('This column is no longer on this board.')
            if db.execute("SELECT 1 FROM ideas JOIN cards ON cards.board_id=ideas.board_id AND cards.thread_id=ideas.id WHERE cards.board_id=? AND cards.column_id=? AND ideas.state IN ('creating','sending','uncertain')", (self.board_id,column_id)).fetchone():
                raise ValueError('Check each unconfirmed card start before you remove these cards.')
            ids = {r[0] for r in db.execute('SELECT thread_id FROM cards WHERE board_id=? AND column_id=?', (self.board_id,column_id))}
            db.execute('INSERT OR IGNORE INTO auto_add_seen SELECT cards.board_id,cards.thread_id FROM cards LEFT JOIN ideas ON ideas.board_id=cards.board_id AND ideas.id=cards.thread_id WHERE cards.board_id=? AND cards.column_id=? AND ideas.id IS NULL', (self.board_id,column_id))
            db.execute('DELETE FROM ideas WHERE board_id=? AND id IN (SELECT thread_id FROM cards WHERE board_id=? AND column_id=?)', (self.board_id,self.board_id,column_id))
            # Keep inference leases until their owner stops the process.
            db.execute('DELETE FROM cards WHERE board_id=? AND column_id=?', (self.board_id,column_id))
            selected = db.execute('SELECT value FROM state WHERE key=?', (self.state_key('thread_id'),)).fetchone()
            if selected and json.loads(selected['value']) in ids:
                db.execute('DELETE FROM state WHERE key=?', (self.state_key('thread_id'),))

    @staticmethod
    def card_ids(ids):
        if not isinstance(ids, list) or not ids or not all(isinstance(i, str) and i for i in ids) or len(set(ids)) != len(ids):
            raise ValueError('Select one or more different cards.')
        return ids

    def _selected_cards(self, db, ids):
        self.card_ids(ids)
        records = {r['thread_id']: dict(r) for r in db.execute('SELECT cards.*,ideas.state AS idea_state FROM cards LEFT JOIN ideas ON ideas.board_id=cards.board_id AND ideas.id=cards.thread_id WHERE cards.board_id=?', (self.board_id,))}
        if any(i not in records for i in ids):
            raise ValueError('A selected card is no longer on this board. Select the cards again.')
        if any(records[i]['idea_state'] in ('creating', 'sending', 'uncertain') for i in ids):
            raise ValueError('Check each unconfirmed card start before you change these cards.')
        return [records[i] for i in ids]

    def remove_many(self, ids):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            records = self._selected_cards(db, ids)
            db.executemany('INSERT OR IGNORE INTO auto_add_seen VALUES (?,?)', ((self.board_id,r['thread_id']) for r in records if r['idea_state'] is None))
            db.executemany('DELETE FROM ideas WHERE board_id=? AND id=?', ((self.board_id,i) for i in ids))
            # Keep inference leases until their owner stops the process.
            db.executemany('DELETE FROM cards WHERE board_id=? AND thread_id=?', ((self.board_id,i) for i in ids))
            selected = db.execute('SELECT value FROM state WHERE key=?', (self.state_key('thread_id'),)).fetchone()
            if selected and json.loads(selected['value']) in ids:
                db.execute('DELETE FROM state WHERE key=?', (self.state_key('thread_id'),))

    def move_many(self, ids, column_id, before_id=None):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            self._selected_cards(db, ids)
            column = db.execute('SELECT kind FROM columns WHERE board_id=? AND id=?', (self.board_id,column_id)).fetchone()
            if not column:
                raise ValueError('Select a column on this board.')
            remaining = [r['thread_id'] for r in db.execute('SELECT thread_id FROM cards WHERE board_id=? AND column_id=? ORDER BY position,rowid', (self.board_id,column_id)) if r['thread_id'] not in ids]
            if before_id in ids:
                raise ValueError('Select a card outside the selected group.')
            if before_id is not None and before_id not in remaining:
                raise ValueError('Select a card in the destination column.')
            at = remaining.index(before_id) if before_id is not None else len(remaining)
            remaining[at:at] = ids
            db.executemany('UPDATE cards SET column_id=? WHERE board_id=? AND thread_id=?', ((column_id,self.board_id,i) for i in ids))
            db.executemany('UPDATE cards SET position=? WHERE board_id=? AND thread_id=?', ((n,self.board_id,i) for n,i in enumerate(remaining)))

    @staticmethod
    def title(value):
        if not isinstance(value, str) or not value.strip() or len(value.strip()) > 60:
            raise ValueError("Use a name with 1 to 60 characters.")
        return value.strip()

    @staticmethod
    def appearance(value):
        if value is None:
            return None
        if not isinstance(value,dict) or set(value) - {'type','value','color'}:
            raise ValueError('Select an icon or emoji.')
        kind, marker, color = value.get('type'), value.get('value'), value.get('color')
        if not isinstance(marker,str) or not marker.strip():
            raise ValueError('Select an icon or emoji.')
        if kind == 'icon':
            valid = marker in NAMES or marker in ('book','plane')
        elif kind == 'git':
            valid = marker in GIT_ICONS
        elif kind == 'emoji':
            valid = len(marker) <= 32 and not any(ord(c) < 32 for c in marker) and any(0x1F000 <= ord(c) <= 0x1FAFF or 0x2600 <= ord(c) <= 0x27BF or ord(c) in (0xA9,0xAE,0x2122,0x20E3) for c in marker)
        else:
            valid = False
        if not valid or color is not None and (not isinstance(color,str) or color not in NATIVE_COLORS):
            raise ValueError('Select a supported icon and color.')
        return {'type':kind,'value':marker, **({'color':color} if color is not None else {})}

    def create_column(self, title, appearance=None):
        title, appearance = self.title(title), self.appearance(appearance)
        column_id = str(uuid.uuid4())
        with self.connect() as db:
            db.execute("INSERT INTO columns (id,title,kind,position,appearance,board_id) VALUES (?, ?, NULL, (SELECT COALESCE(MAX(position),-1)+1 FROM columns WHERE board_id=?), ?, ?)",
                       (column_id,title,self.board_id,json.dumps(appearance,ensure_ascii=False) if appearance else None,self.board_id))
        return column_id

    def update_column(self, column_id, title=None, appearance=_UNSET):
        if title is not None:
            title = self.title(title)
        if appearance is not _UNSET:
            appearance = self.appearance(appearance)
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute('SELECT 1 FROM columns WHERE id=? AND board_id=?', (column_id,self.board_id)).fetchone():
                raise ValueError('The column does not exist.')
            if title is not None:
                db.execute('UPDATE columns SET title=? WHERE id=?', (title,column_id))
            if appearance is not _UNSET:
                db.execute('UPDATE columns SET appearance=? WHERE id=?', (json.dumps(appearance,ensure_ascii=False) if appearance else None,column_id))

    def rename_column(self, column_id, title):
        self.update_column(column_id,title=title)

    def set_column_hidden(self, column_id, hidden):
        if type(hidden) is not bool:
            raise ValueError('Use a boolean value for the column visibility.')
        with self.connect() as db:
            if not db.execute('UPDATE columns SET hidden=? WHERE id=? AND board_id=?', (int(hidden),column_id,self.board_id)).rowcount:
                raise ValueError('The column does not exist.')

    def delete_column(self, column_id, destination_id=None):
        self.settings()
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute('SELECT 1 FROM columns WHERE id=? AND board_id=?', (column_id,self.board_id)).fetchone():
                raise ValueError('The column does not exist.')
            others = db.execute("SELECT id FROM columns WHERE id!=? AND board_id=? ORDER BY CASE WHEN kind='not_started' THEN 0 ELSE 1 END,position,rowid", (column_id,self.board_id)).fetchall()
            if not others:
                raise ValueError('Keep at least one column.')
            if destination_id is None:
                destination_id = others[0]['id']
            elif destination_id not in {row['id'] for row in others}:
                raise ValueError('Select another column for the cards.')
            position = self._next_position(db,destination_id)
            cards = db.execute('SELECT thread_id FROM cards WHERE column_id=? ORDER BY position,rowid', (column_id,)).fetchall()
            for index, row in enumerate(cards):
                db.execute('UPDATE cards SET column_id=?,position=? WHERE thread_id=? AND board_id=?', (destination_id,position+index,row['thread_id'],self.board_id))
            db.execute('DELETE FROM columns WHERE id=?', (column_id,))
            for key in ('idea_column_id', 'running_column_id', 'completed_column_id'):
                db.execute("UPDATE state SET value='null' WHERE key=? AND value=?", (self.state_key(key),json.dumps(column_id)))

    def update_card(self, thread_id, column_id, color, appearance):
        appearance = self.appearance(appearance)
        if type(color) is not int or not 0 <= color <= 19:
            raise ValueError('Select a card color from 0 to 19.')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute('SELECT 1 FROM columns WHERE id=? AND board_id=?', (column_id,self.board_id)).fetchone():
                raise ValueError('Select a column on this board.')
            row = db.execute('SELECT column_id,position FROM cards WHERE thread_id=? AND board_id=?', (thread_id,self.board_id)).fetchone()
            if not row:
                raise ValueError('The card does not exist.')
            position = row['position'] if row['column_id'] == column_id else self._next_position(db,column_id)
            db.execute('UPDATE cards SET column_id=?,position=?,color=?,appearance=? WHERE thread_id=? AND board_id=?',
                       (column_id,position,color,json.dumps(appearance,ensure_ascii=False) if appearance else None,thread_id,self.board_id))

    def move(self, thread_id, column_id, before_id=_UNSET):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute("SELECT 1 FROM columns WHERE id=? AND board_id=?", (column_id,self.board_id)).fetchone():
                raise ValueError("The column does not exist.")
            row = db.execute('SELECT column_id FROM cards WHERE thread_id=? AND board_id=?', (thread_id,self.board_id)).fetchone()
            if not row:
                raise ValueError('The card does not exist.')
            if before_id is _UNSET:
                if row['column_id'] == column_id:
                    return
                before_id = None
            if before_id == thread_id:
                if row['column_id'] == column_id:
                    return
                raise ValueError('Select a card in the destination column.')
            ids = [r['thread_id'] for r in db.execute('SELECT thread_id FROM cards WHERE column_id=? AND thread_id!=? ORDER BY position,rowid', (column_id,thread_id))]
            if before_id is not None and before_id not in ids:
                raise ValueError('Select a card in the destination column.')
            ids.insert(ids.index(before_id) if before_id is not None else len(ids),thread_id)
            db.execute('UPDATE cards SET column_id=? WHERE thread_id=? AND board_id=?', (column_id,thread_id,self.board_id))
            db.executemany('UPDATE cards SET position=? WHERE thread_id=? AND board_id=?', ((i,tid,self.board_id) for i,tid in enumerate(ids)))

    def sort_cards(self, direction='newest_first'):
        if direction not in ('newest_first','newest_last','active_first'):
            raise ValueError('Select a supported card order.')
        order = 'DESC' if direction == 'newest_first' else 'ASC'
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            for column in db.execute('SELECT id FROM columns WHERE board_id=?', (self.board_id,)).fetchall():
                if direction == 'active_first':
                    rows = db.execute('SELECT thread_id,last_run_key FROM cards WHERE column_id=? ORDER BY position,rowid', (column['id'],)).fetchall()
                    def active(row):
                        try:
                            state = json.loads(row['last_run_key'] or 'null')
                            return isinstance(state, list) and len(state) == 2 and state[1] == 'in_progress'
                        except (ValueError, TypeError):
                            return False
                    rows = sorted(rows, key=active, reverse=True)
                    db.executemany('UPDATE cards SET position=? WHERE thread_id=? AND board_id=?', ((i,row['thread_id'],self.board_id) for i,row in enumerate(rows)))
                    continue
                rows = db.execute(f'SELECT thread_id FROM cards WHERE column_id=? ORDER BY last_run_started_at {order},position,rowid', (column['id'],)).fetchall()
                db.executemany('UPDATE cards SET position=? WHERE thread_id=? AND board_id=?', ((i,row['thread_id'],self.board_id) for i,row in enumerate(rows)))

    def set_compact_mode(self, enabled):
        if type(enabled) is not bool:
            raise ValueError('Use a boolean value for compact mode.')
        self.put('compact_cards', enabled)

    def color(self, thread_id, color):
        if type(color) is not int or not 0 <= color < 20:
            raise ValueError("Select one of the 20 card colors.")
        with self.connect() as db:
            if not db.execute("UPDATE cards SET color=? WHERE thread_id=? AND board_id=?", (color,thread_id,self.board_id)).rowcount:
                raise ValueError("The card does not exist.")

    def color_many(self, ids, color):
        if type(color) is not int or not 0 <= color < 20:
            raise ValueError('Select one of the 20 card colors.')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            self._selected_cards(db, ids)
            db.executemany('UPDATE cards SET color=? WHERE board_id=? AND thread_id=?',
                           ((color, self.board_id, thread_id) for thread_id in ids))

    def card_appearance(self, thread_id, appearance):
        appearance = self.appearance(appearance)
        with self.connect() as db:
            if not db.execute('UPDATE cards SET appearance=? WHERE thread_id=? AND board_id=?',
                (json.dumps(appearance,ensure_ascii=False) if appearance else None,thread_id,self.board_id)).rowcount:
                raise ValueError('The card does not exist.')

    @staticmethod
    def _timestamp(value):
        if value is None or isinstance(value,bool):
            return None
        try:
            if isinstance(value,(int,float)):
                stamp = float(value)
            elif isinstance(value,str):
                stamp = datetime.fromisoformat(value.replace('Z','+00:00')).timestamp()
            else:
                return None
            return stamp if 0 <= stamp < 1e12 else None
        except (ValueError,OverflowError,OSError):
            return None

    def observe_run(self, thread_id, run, auto_move):
        settings = self.settings()
        key = json.dumps([run.get('turn_id'),run['status']])
        stamp = self._timestamp(run.get('started_at',run.get('last_run_started_at')))
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute("SELECT c.column_id,c.last_run_key,c.position,k.kind FROM cards c LEFT JOIN columns k ON k.id=c.column_id WHERE c.thread_id=? AND c.board_id=?", (thread_id,self.board_id)).fetchone()
            if not row:
                return None
            column_id, position = row['column_id'], row['position']
            managed = row['kind'] in STATUS_KINDS or column_id in (settings['running_column_id'], settings['completed_column_id'])
            if auto_move and key != row['last_run_key'] and managed and run['status'] in STATUS_KINDS:
                destination = settings.get({'in_progress':'running_column_id','completed':'completed_column_id'}.get(run['status'],''))
                target = db.execute('SELECT id FROM columns WHERE id=? AND board_id=?', (destination,self.board_id)).fetchone() if run['status'] != 'not_started' else db.execute("SELECT id FROM columns WHERE kind='not_started' AND board_id=?", (self.board_id,)).fetchone()
                if target and target['id'] != column_id:
                    column_id = target['id']
                    position = self._next_position(db,column_id)
            db.execute("UPDATE cards SET column_id=?,position=?,last_run_key=?,last_run_started_at=COALESCE(?,last_run_started_at) WHERE thread_id=? AND board_id=?", (column_id,position,key,stamp,thread_id,self.board_id))
            return column_id

    def claim_summary(self, thread_id, key, owner):
        stamp = time.time()
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            card = db.execute("SELECT * FROM cards WHERE thread_id=? AND board_id=?", (thread_id,self.board_id)).fetchone()
            if not card or card['summary_key'] == key:
                return False
            if card['attempt_key'] == key and (card['retry_after'] > stamp or card['attempts'] >= 3):
                return False
            lock = db.execute("SELECT owner,expires FROM summary_lock WHERE id=1").fetchone()
            if lock and lock['expires'] > stamp:
                return False
            attempts = card['attempts'] + 1 if card['attempt_key'] == key else 1
            db.execute("INSERT INTO summary_lock VALUES (1,?,?) ON CONFLICT(id) DO UPDATE SET owner=excluded.owner,expires=excluded.expires", (owner,stamp+300))
            db.execute("UPDATE cards SET attempt_key=?,attempts=?,generation_owner=?,generation_until=?,generation_error=NULL WHERE thread_id=? AND board_id=?", (key,attempts,owner,stamp+300,thread_id,self.board_id))
            return True

    def finish_summary(self, thread_id, key, owner, result=None, error=None, revision=None):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute("SELECT * FROM cards WHERE thread_id=? AND board_id=? AND generation_owner=?", (thread_id,self.board_id,owner)).fetchone()
            if row:
                if result is not None:
                    db.execute("UPDATE cards SET summary=?,summary_key=?,generation_error=NULL,retry_after=0,generation_owner=NULL,generation_until=0 WHERE thread_id=? AND board_id=?", (json.dumps(result,ensure_ascii=False),key,thread_id,self.board_id))
                else:
                    db.execute("UPDATE cards SET generation_error=?,retry_after=?,generation_owner=NULL,generation_until=0 WHERE thread_id=? AND board_id=?", (error,time.time()+60*2**(row['attempts']-1),thread_id,self.board_id))
                if result is not None or row['attempts'] >= 3:
                    db.execute('UPDATE cards SET refresh_pending=0 WHERE thread_id=? AND board_id=? AND refresh_revision=?', (thread_id,self.board_id,revision))
            db.execute("DELETE FROM summary_lock WHERE owner=?", (owner,))
