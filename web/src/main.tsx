import { Mark } from './Marks';
import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { call, openChat } from './bridge';
import { DEFAULT_COLUMNS, DEFAULT_SETTINGS, type Board, type Card, type Column, type Settings, type ColumnAppearance, type BoardInfo, type RunStatuses, type ProjectChoice, type IdeaDraft, type AutoAdd, type SendReceipt } from './types';
import './styles.css';
import './finish.css';
import { ProjectMark } from './ProjectMark';
import { ChatPicker } from './ChatPicker';
import { ColumnMark } from './ColumnMark';
import { ToolbarMenu } from './ToolbarMenu';
import { AppearancePicker } from './AppearancePicker';
import { WorkComposer, type WorkOptions, type Attachment } from './WorkComposer';
import { IdeaCard } from './IdeaCard';
import { AttachmentPreview } from './AttachmentPreview';
import { BoardSettings } from './BoardSettings';
import { CardMotion } from './CardMotion';
import { useBoardSelection } from './useBoardSelection';
import { RunStatus } from './RunStatus';
import { applyRunStatuses } from './runStatuses';
import { attachmentKey, newMessageId } from './messageReceipt';

type PendingSend = SendReceipt & { files?: Attachment[] };

const COLORS = ['None', 'Mist', 'Silver', 'Sand', 'Linen', 'Peach', 'Apricot', 'Rose', 'Blush', 'Lilac', 'Lavender', 'Iris', 'Sky', 'Ice', 'Aqua', 'Mint', 'Sage', 'Olive', 'Lemon', 'Vanilla'];
const GOALS: Record<string, string> = { active: 'active', paused: 'paused', blocked: 'blocked', usageLimited: 'account limit', budgetLimited: 'budget limit', complete: 'complete', completed: 'complete' };
const EMPTY: Record<string, string> = { not_started: 'Add a chat to start', in_progress: 'Active work appears here', completed: 'Completed work appears here', closed: 'Keep closed tasks here' };
const safeError = (error: unknown) => (error instanceof Error ? error.message : 'The action failed.').slice(0, 280);

function Icon({ name }: { name: 'plus' | 'gear' | 'more' | 'close' | 'board' | 'arrow' | 'folder' | 'check' | 'refresh' | 'lock' | 'unlock' | 'trash' }) {
  const paths = {
    trash: <><path d="M4 7h16M9 7V4h6v3M6 7l1 14h10l1-14M10 11v6M14 11v6" /></>,
    plus: <path d="M12 5v14M5 12h14" />,
    gear: <><path d="m9 3-.6 2.4-2 .9-2.2-.6-2 3.4 1.6 1.8v2.2l-1.6 1.8 2 3.4 2.3-.6 1.9 1 .6 2.3h4l.6-2.4 2-.9 2.2.6 2-3.4-1.6-1.8v-2.2l1.6-1.8-2-3.4-2.3.6-1.9-1L13 3Z" /><circle cx="11" cy="12" r="3" /></>,
    more: <><circle cx="5" cy="12" r="1" /><circle cx="12" cy="12" r="1" /><circle cx="19" cy="12" r="1" /></>,
    close: <path d="m6 6 12 12M6 18 18 6" />,
    board: <><rect x="3" y="4" width="4" height="6" rx="1" /><rect x="3" y="14" width="4" height="6" rx="1" /><rect x="10" y="4" width="4" height="6" rx="1" /><rect x="10" y="14" width="4" height="6" rx="1" /><rect x="17" y="4" width="4" height="6" rx="1" /></>,
    arrow: <path d="M5 12h14m-5-5 5 5-5 5" />,
    folder: <path d="M3 7V5h6l2 2h10v12H3Z" />,
    check: <path d="m5 12 4 4L19 6" />,
    refresh: <><path d="M20 8a9 9 0 1 0 1 7M20 3v6h-6" /></>,
    lock: <><rect x="5" y="10" width="14" height="11" rx="2" /><path d="M8 10V6a4 4 0 0 1 8 0v4M12 14v3" /></>,
    unlock: <><rect x="5" y="10" width="14" height="11" rx="2" /><path d="M8 10V6a4 4 0 0 1 8 0M12 14v3" /></>,
  };
  return <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{paths[name]}</svg>;
}

function SummaryStatus({ card, busy, refresh }: { card: Card; busy: boolean; refresh: () => void }) {
  const pending = card.generation.running || card.generation.queued;
  const error = card.generation.error || card.error;
  const updated = !pending && !error && !!card.summary && card.generation.current !== false;
  const title = error ? 'Summary update failed' : pending ? card.generation.running ? 'Updating summary' : 'Summary update queued' : updated ? 'Summary is current' : 'No current summary';
  const statusClass = `summary-status ${error ? 'summary-status-error' : pending ? 'summary-status-pending' : updated ? 'summary-status-ok' : 'summary-status-empty'}`;
  const tooltip = error ? `${title}: ${safeError(new Error(error))}` : updated ? `${title}. Select to update this card` : title;
  const glyph = updated ? <Mark name="FileCheck2" /> : <>
    {pending && !error ? <svg className="summary-spinner" width="16" height="16" viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="7" fill="none" stroke="currentColor" strokeWidth="2" opacity=".2" /><path d="M10 3a7 7 0 0 1 7 7" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" /></svg> : <svg width="16" height="16" viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="8" fill="none" stroke="currentColor" />{error && <path d="M10 5v6m0 3v1" stroke="currentColor" strokeWidth="1.5" />}</svg>}
  </>;
  return updated ? <button className={statusClass} aria-label={`Update summary: ${card.title}`} title={tooltip} disabled={busy} onClick={refresh}>{glyph}</button> : <span className={statusClass} role="img" aria-label={title} title={tooltip} tabIndex={0}>{glyph}</span>;
}

function BoardMark({ board }: { board: BoardInfo }) {
  return board.appearance ? <ColumnMark column={{ ...board, kind: null }} /> : <Icon name="board" />;
}

type Overlay = { kind:'remove-selected'; ids:string[] } | { kind: 'create-board' } | { kind: 'edit-board'; board: BoardInfo } | { kind: 'add' } | { kind: 'settings' } | { kind: 'create' } | { kind: 'column'; column: Column } | { kind: 'card'; id: string } | { kind: 'remove'; id: string } | { kind: 'delete'; column: Column } | { kind: 'clear-column'; column: Column };

function Dialog({ title, close, focusKey, children, compact = false, returnFocus, anchor, headerAction }: { anchor?: HTMLElement | null; title: string; close: () => void; focusKey: string; children: React.ReactNode; compact?: boolean; returnFocus: () => void; headerAction?: React.ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  const onReturn = useRef(returnFocus);
  onReturn.current = returnFocus;
  useLayoutEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    if (anchor) {
      const place = () => {
        const box = anchor.getBoundingClientRect();
        const width = dialog.offsetWidth, height = dialog.offsetHeight;
        dialog.style.left = `${Math.max(12, Math.min(box.right - width, window.innerWidth - width - 12))}px`;
        const below = box.bottom + 8;
        dialog.style.top = `${Math.max(12, Math.min(below + height <= window.innerHeight - 12 ? below : box.top - height - 8, window.innerHeight - height - 12))}px`;
      };
      place();
      window.addEventListener('resize', place);
      window.addEventListener('scroll', place, true);
      return () => { window.removeEventListener('resize', place); window.removeEventListener('scroll', place, true); dialog.close(); queueMicrotask(() => onReturn.current()); };
    }
    return () => { dialog.close(); queueMicrotask(() => onReturn.current()); };
  }, []);
  useLayoutEffect(() => {
    const dialog = ref.current!;
    (dialog.querySelector('[data-initial-focus]') as HTMLElement | null)?.focus();
  }, [focusKey]);
  return <dialog ref={ref} className={anchor ? 'dialog card-settings-dialog' : compact ? 'dialog compact-dialog' : 'dialog'} aria-labelledby="dialog-title" onKeyDown={event => {
    if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close(); return; }
    if (event.key !== 'Tab') return;
    const items = Array.from(event.currentTarget.querySelectorAll<HTMLElement>('button, input, select, textarea, a[href], [tabindex]')).filter(item => !item.matches(':disabled') && item.tabIndex >= 0 && item.getClientRects().length > 0);
    const first = items[0], last = items[items.length - 1];
    if (!first) { event.preventDefault(); return; }
    if (event.shiftKey && (document.activeElement === first || !items.includes(document.activeElement as HTMLElement))) { event.preventDefault(); last.focus(); }
    else if (!event.shiftKey && (document.activeElement === last || !items.includes(document.activeElement as HTMLElement))) { event.preventDefault(); first.focus(); }
  }} onCancel={event => { event.preventDefault(); close(); }} onClick={event => {
    if (event.target !== event.currentTarget) return;
    const box = event.currentTarget.getBoundingClientRect();
    if (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom) close();
  }}>
    <header className="dialog-header">{headerAction}<h2 id="dialog-title">{title}</h2><button className="icon-button" aria-label="Close" onClick={close}><Icon name="close" /></button></header>
    {children}
  </dialog>;
}

function ColumnForm({ column, busy, save, hide, remove, clear, close, subject = 'column' }: { column?: Column; busy: boolean; save: (title: string, appearance: ColumnAppearance | null) => void; hide?: () => void; remove?: () => void; clear?: () => void; close: () => void; subject?: 'column' | 'board' }) {
  const [title, setTitle] = useState(column?.title || '');
  const [appearance, setAppearance] = useState<ColumnAppearance | null>(column?.appearance || null);
  const editColumn = !!column && subject === 'column';
  return <form className={editColumn ? 'column-form' : undefined} onSubmit={event => { event.preventDefault(); if (title.trim()) save(title.trim(), appearance ? { type: appearance.type, value: appearance.value, color: appearance.color || null } : null); }}>
    <fieldset disabled={busy}>
      <label className="field">Name<input data-initial-focus value={title} onChange={event => setTitle(event.target.value)} placeholder={subject === 'board' ? 'For example, Development or Management' : 'For example, Review'} maxLength={60} required /></label>
      <AppearancePicker value={appearance} onChange={setAppearance} defaultPreview={editColumn && column ? <ColumnMark column={column} appearance={null} /> : undefined} />
    </fieldset>
    {subject === 'board' && <p className="subtle">Each board has its own cards and columns. Summary settings apply to all boards.</p>}
    {column?.kind && <p className="subtle column-role-note">Name and icon changes keep automatic movement.</p>}
    {editColumn && <div className="column-danger-actions" role="group" aria-label="Column Removal">
      <button type="button" className="column-action" disabled={busy} onClick={clear}><Icon name="trash" /><span><strong>Remove All Cards</strong><small>Remove all cards from this column. Keep source chats.</small></span><Icon name="arrow" /></button>
      <button type="button" className="column-action" disabled={busy} onClick={remove}><Icon name="trash" /><span><strong>Delete Column</strong><small>Move cards to another column.</small></span><Icon name="arrow" /></button>
    </div>}
    <footer className="dialog-actions">
      {editColumn && <button type="button" className="quiet-button column-hide" disabled={busy} onClick={hide}>Hide Column</button>}
      <button type="button" className="quiet-button" disabled={busy} onClick={close}>Cancel</button>
      <button className="primary" type="submit" disabled={busy || !title.trim() || (appearance !== null && !appearance.value.trim())}>{busy ? 'Saving…' : column ? 'Save' : 'Create'}</button>
    </footer>
  </form>;
}

function CardSettingsForm({ cards, busy, save }: { cards: Card[]; busy: boolean; save: (color: number) => void }) {
  const color = cards.every(card => card.color === cards[0].color) ? cards[0].color : null;
  return <div className="card-controls">
    <fieldset disabled={busy}>
      <h3 className="control-label">Card Color</h3>
      {cards.length > 1 && <p className="dialog-note">Apply color to {cards.length} selected cards.</p>}
      <div className="palette" role="group" aria-label="Card Color">{COLORS.map((name,index) => <button type="button" data-initial-focus={index === (color ?? 0) || undefined} className="swatch" data-color={index} key={name} aria-label={name} aria-pressed={color === index} title={name} onClick={() => { if (index !== color) save(index); }}>{color === index && <Icon name="check" />}</button>)}</div>
    </fieldset>
  </div>;
}


function ChatCard({ boardId, card, busy, refresh, selected, dropBefore, menu, select, open, dragStart, dragEnd, dragOver, drop }: { boardId: string; card: Card; busy: boolean; refresh: () => void; selected: boolean; dropBefore: boolean; menu: (button: HTMLButtonElement) => void; select: () => void; open: () => Promise<void>; dragStart: (transfer: DataTransfer) => void; dragEnd: () => void; dragOver: (event: React.DragEvent) => void; drop: (event: React.DragEvent) => void }) {
  const goal = card.goal.goal;
  const summary = card.summary && (!card.origin_idea_id || card.summary.source_turn_id || card.summary.source_has_context) ? card.summary : null;
  const context = summary?.context || (card.origin_idea_id ? card.initial_context : '') || '';
  const resultText = (summary?.source_turn_id ? summary.last_run : summary?.context) || context;
  const title = card.origin_idea_id && ['New Chat', 'Chat'].includes(card.title) ? '' : card.title;
  const [ack, setAck] = useState<string | null>(null);
  const attention = card.run.status === 'completed' && !!card.run.turn_id && (ack || card.seen_turn_id) !== card.run.turn_id;
  const openAndRead = async () => {
    try { await open(); if (card.run.turn_id) { await call('acknowledge_card', { board_id:boardId, thread_id:card.thread_id, turn_id:card.run.turn_id }); setAck(card.run.turn_id); } } catch { /* Keep attention when the host cannot open the chat. */ }
  };
  const mark = <ProjectMark appearance={card.project_appearance} />;
  const goalLabel = goal ? `Goal ${GOALS[goal.status] || 'unknown'}` : '';
  const showRun = ['in_progress', 'interrupted', 'failed', 'unknown'].includes(card.run.status);
  const controls = (target: EventTarget) => target instanceof Element && !!target.closest('button,summary,input,textarea,select,a,.summary-status');
  return <article className={`chat-card ${card.needs_input ? 'card-needs-input' : attention ? 'card-new-result' : ''} ${selected ? 'card-selected' : ''} ${dropBefore ? 'card-drop-before' : ''}`} data-card-stage={summary ? 'summary' : 'context'} data-thread={card.thread_id} data-color={Math.min(19, Math.max(0, card.color))} aria-label={title || 'Chat Card'} aria-current={selected ? 'true' : undefined} tabIndex={0} draggable={!busy} onClick={event => { if (!controls(event.target) && event.detail <= 1) select(); }} onDoubleClick={event => { if (!controls(event.target)) { event.preventDefault(); openAndRead(); } }} onKeyDown={event => { if (event.target !== event.currentTarget) return; if (event.key === 'Enter' && event.metaKey) { event.preventDefault(); openAndRead(); } else if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); select(); } }} onDragStart={event => {
    if (controls(event.target)) { event.preventDefault(); return; }
    event.dataTransfer.setData('application/x-webkanban-card', card.thread_id);
    event.dataTransfer.effectAllowed = 'move'; dragStart(event.dataTransfer);
  }} onDragEnd={dragEnd} onDragOver={dragOver} onDrop={drop}>
    <div className="card-top"><span data-card-part="project" className="project" title={card.project}>{card.project ? mark : null}<span>{card.project || 'No Project'}</span></span><div data-card-part="actions" className="card-top-actions">{card.pull_requests?.map(pr => {
      const number = pr.url.split('/').pop();
      const repository = pr.url.split('/').slice(3, 5).join('/');
      const label = `${repository} #${number}: ${pr.label}${pr.state === 'open' && pr.checks ? ', checks: ' + pr.checks : ''}`;
      return <a key={pr.url} className={`pr-status pr-${pr.checks || 'unknown'}`} href={pr.url} title={label} aria-label={label} onClick={event => { event.preventDefault(); void openChat(pr.url); }}><span className="pr-icon"><span className={`native-project-icon git-${pr.state}`}>{pr.svg ? <span dangerouslySetInnerHTML={{ __html:pr.svg }} /> : <Mark name={pr.state === 'merged' ? 'GitMerge' : pr.state === 'closed' ? 'GitPullRequestClosed' : pr.label.startsWith('Draft') ? 'GitPullRequestDraft' : 'GitPullRequest'} />}</span>{pr.state === 'open' && <span className="pr-check-dot" />}</span><span className="pr-number">#{number}</span></a>;
    })}{card.needs_input ? <span className="activity question"><Mark name="MessageCircleQuestion" />Input needed</span> : attention ? <span className="activity unread" title="New result">New</span> : null}
      {showRun && <span className="activity" data-run={card.run.status}><RunStatus status={card.run.status} />{!card.needs_input && <span aria-hidden="true">{card.run.status === 'in_progress' ? 'Running' : card.run.status === 'failed' ? 'Error' : card.run.status === 'interrupted' ? 'Stopped' : 'Unknown'}</span>}</span>}<SummaryStatus card={card} busy={busy} refresh={refresh} /><button id={`card-menu-${card.thread_id}`} className="icon-button card-menu" title="Card Settings" aria-label={`Card Options: ${card.title}`} aria-haspopup="dialog" disabled={busy} onClick={event => menu(event.currentTarget)}><Icon name="more" /></button></div></div>
    {title && <h3 data-card-part="title" className="card-title" tabIndex={0} aria-describedby={context ? `purpose-${card.thread_id}` : undefined} onKeyDown={event => { if (event.key === 'Escape') event.currentTarget.dataset.dismissed = 'true'; }} onMouseLeave={event => { if (!event.currentTarget.matches(':focus')) delete event.currentTarget.dataset.dismissed; }} onBlur={event => { delete event.currentTarget.dataset.dismissed; }}><span className="card-title-text">{title || 'Untitled Chat'}</span>{context && <span role="tooltip" id={`purpose-${card.thread_id}`} className="purpose-tooltip"><strong>Purpose</strong>{context}</span>}</h3>}
    {resultText && <p data-card-part="body" className="card-result" title={resultText}>{resultText}</p>}
    {!!card.attachments?.length && <div data-card-part="attachments" className="attachments">{card.attachments.map((file,index) => <div className="attachment" key={index}><AttachmentPreview file={file} /></div>)}</div>}
    {goal && <div data-card-part="goal" className="badges">{goal && <span className={`badge goal-badge goal-${goal.status}`} title={goal.objective || goalLabel}>{goalLabel}</span>}</div>}
    {card.error && <p className="inline-error" role="status" title={safeError(new Error(card.error))}>Cannot read this chat.</p>}
  </article>;
}

function BoardView() {
  const [projects, setProjects] = useState<ProjectChoice[]>([]);
  const [projectError, setProjectError] = useState('');
  const loadProjects = () => {
    void call<{ projects:ProjectChoice[] }>('list_projects').then(result => { setProjects(result.projects); setProjectError(''); }).catch(() => setProjectError('Cannot read Codex projects.'));
  };
  useEffect(loadProjects, []);
  const [board, setBoard] = useState<Board | null>(null);
  const selection = useRef<{ id?: string; version: number }>({ version:0 });
  const selectionVersion = selection.current.version;
  const [readError, setReadError] = useState('');
  const [actionError, setActionError] = useState('');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [overlay, setOverlay] = useState<Overlay | null>(null);
  const [selectedThread, setSelectedThread] = useState<string | null>(null);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const dragIds = useRef<string[]>([]);
  const marquee = useBoardSelection(!!board && !busy && !overlay, board?.board_id, ids => { setSelectedIds(previous => previous.length === ids.length && previous.every((id,i) => id === ids[i]) ? previous : ids); setSelectedThread(null); });
  const { selectionBox, ...selectionEvents } = marquee;
  useEffect(() => {
    if (!board) return;
    const resolve = (id: string) => board.cards.find(card => card.thread_id === id || card.origin_idea_id === id)?.thread_id;
    setSelectedIds(previous => { const next = previous.map(resolve).filter((id): id is string => !!id); return next.length === previous.length && next.every((id,i) => id === previous[i]) ? previous : next; });
    setSelectedThread(previous => previous ? resolve(previous) || null : null);
  }, [board]);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [ideaDrafts, setIdeaDrafts] = useState<Record<string, IdeaDraft>>({});
  const [newProjects, setNewProjects] = useState<Record<string, string | null>>({});
  const [attachments, setAttachments] = useState<Record<string, Attachment[]>>({});
  const [sending, setSending] = useState(false);
  const [pendingSends, setPendingSends] = useState<Record<string, PendingSend>>({});
  const resolvedSends = useRef(new Set<string>());
  const pendingCreates = useRef(new Map<string, string>());
  const createCard = async (boardId: string, columnId: string, text = '', projectId: string | null = null, files: Attachment[] = []) => {
    const key = JSON.stringify([boardId, columnId, text, projectId, files]);
    const creationId = pendingCreates.current.get(key) || newMessageId();
    pendingCreates.current.set(key, creationId);
    const next = await call<Board>('create_idea', { board_id:boardId, column_id:columnId, text, project_id:projectId, attachments:files, creation_id:creationId });
    if (next.board_id !== boardId || !next.created_idea_id) throw new Error('Cannot confirm the new card. Try the same request again.');
    pendingCreates.current.delete(key);
    return next;
  };
  const [openingThread, setOpeningThread] = useState<string | null>(null);
  const openController = useRef<AbortController | null>(null);
  const [workOptions, setWorkOptions] = useState<Record<string, WorkOptions>>({});
  const [cardDrop, setCardDrop] = useState<string | null>(null);
  const [deleteDestination, setDeleteDestination] = useState('');
  const [dragging, setDragging] = useState<string | null>(null);
  const [dropColumn, setDropColumn] = useState<string | null>(null);
  const [draggingColumn, setDraggingColumn] = useState<string | null>(null);
  const [columnDrop, setColumnDrop] = useState<{ id: string; after: boolean } | null>(null);
  const trigger = useRef<HTMLElement | null>(null);
  const returnCard = useRef<string | null>(null);
  const pendingRead = useRef<Promise<void> | null>(null);
  const pendingStatus = useRef<Promise<void> | null>(null);
  const latestStatus = useRef<RunStatuses | null>(null);
  const acting = useRef(false);
  const mounted = useRef(true);
  const main = useRef<HTMLElement>(null);
  useEffect(() => () => openController.current?.abort(), []);
  useEffect(() => { openController.current?.abort(); setOpeningThread(null); }, [board?.board_id]);
  useEffect(() => {
    mounted.current = true;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      if (!acting.current) {
        const scope = selection.current;
        const read = call<Board>('read_board', { ...(scope.id ? { board_id:scope.id } : {}) }).then(next => {
          if (!mounted.current || acting.current || selection.current !== scope || (scope.id && next.board_id !== scope.id)) return;
          if (!scope.id) selection.current = { ...scope, id:next.board_id };
          const status = latestStatus.current;
          setBoard(status && status.board_id === next.board_id && status.checked_at > next.checked_at ? applyRunStatuses(next, status) : next);
          setReadError('');
        }).catch(() => { if (mounted.current && selection.current === scope) setReadError('Cannot update the board. The connection will retry.'); });
        pendingRead.current = read;
        await read;
        pendingRead.current = null;
      }
      if (mounted.current) timer = setTimeout(poll, 3000);
    };
    void poll();
    return () => { mounted.current = false; clearTimeout(timer); };
  }, []);

  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      if (!acting.current && selection.current.id) {
        const scope = selection.current;
        const read = call<RunStatuses>('read_run_status', { board_id:scope.id }).then(status => {
          if (!active || acting.current || selection.current !== scope || status.board_id !== scope.id) return;
          latestStatus.current = status;
          setBoard(previous => previous && previous.board_id === status.board_id ? applyRunStatuses(previous, status) : previous);
        }).catch(() => { /* The full board poll reports connection errors. */ });
        pendingStatus.current = read;
        await read;
        pendingStatus.current = null;
      }
      if (active) timer = setTimeout(poll, 1000);
    };
    timer = setTimeout(poll, 1000);
    return () => { active = false; clearTimeout(timer); };
  }, []);

  const show = (next: Overlay, element: HTMLElement) => {
    trigger.current = element.closest('.toolbar-menu')?.querySelector('button') || element;
    returnCard.current = 'id' in next ? next.id : null;
    setActionError(''); setOverlay(next);
    if (next.kind === 'settings') loadProjects();
    if (next.kind === 'delete') setDeleteDestination(board?.columns.find(column => column.id !== next.column.id)?.id || '');
  };
  const close = () => { setOverlay(null); setActionError(''); };
  const restoreFocus = () => {
    const target = trigger.current?.isConnected ? trigger.current : returnCard.current ? document.getElementById(`card-menu-${returnCard.current}`) : null;
    (target || main.current)?.focus({ preventScroll: true });
  };
  const act = async (name: string, args: Record<string, unknown>, message: string, dismiss = true) => {
    if (acting.current) return;
    const scope = selection.current;
    const scopedArgs = { board_id:scope.id, ...args };
    acting.current = true; setBusy(true); setActionError('');
    try {
      if (name === 'move_card' || name === 'move_cards') {
        setBoard(previous => {
          if (!previous || previous.board_id !== scope.id) return previous;
          const ids = name === 'move_cards' ? args.thread_ids as string[] : [String(args.thread_id)];
          const moved = ids.map(id => previous.cards.find(item => item.thread_id === id)).filter((card): card is Card => !!card);
          if (!moved.length) return previous;
          const cards = previous.cards.filter(item => !ids.includes(item.thread_id));
          const before = cards.findIndex(item => item.thread_id === args.before_id);
          cards.splice(before < 0 ? cards.length : before, 0, ...moved.map(card => {
            const starting = card.idea && previous.columns.find(column => column.id === args.column_id)?.kind === 'in_progress';
            return { ...card, column_id:String(args.column_id), ...(starting ? { idea:{ ...card.idea!, state:'creating' } } : {}) };
          }));
          return { ...previous, cards };
        });
      }
      await pendingRead.current;
      await pendingStatus.current;
      if (name === 'settings.update') {
        const result = await call<{ values: Settings; auto_add: AutoAdd }>(name, scopedArgs);
        if (mounted.current) setBoard(previous => previous ? { ...previous, settings: result.values, auto_add:result.auto_add } : previous);
      } else {
        const next = name === 'create_idea' ? await createCard(scope.id!, String(args.column_id)) : await call<Board>(name, scopedArgs);
        if (selection.current !== scope) return;
        if (name === 'select_board' || name === 'create_board') selection.current = { id:next.board_id, version:scope.version + 1 };
        else if (next.board_id !== scope.id) throw new Error('The service returned another board. Read the board and try again.');
        if (mounted.current) { setBoard(next); setReadError(''); if (name === 'select_board' || name === 'create_board') { setSelectedThread(null); setSelectedIds([]); dragIds.current = []; setDragging(null); setDraggingColumn(null); setColumnDrop(null); setDropColumn(null); setCardDrop(null); } if (next.started_idea) setSelectedThread(next.started_idea.thread_id); if (next.addition?.unavailable) setActionError(`Cannot add ${next.addition.unavailable} chats. Their local history could not be read.`); }
      }
      if (mounted.current) { setNotice(message); if (dismiss) setOverlay(null); }
    } catch (error) {
      if (mounted.current) setActionError(`The action failed. ${safeError(error)}`);
      if (name === 'move_card' || name === 'move_cards') {
        try {
          const next = await call<Board>('read_board', { board_id:scope.id });
          if (mounted.current && selection.current === scope) setBoard(next);
        } catch { /* Keep the card in place until the next board read. */ }
      }
    }
    finally { acting.current = false; if (mounted.current) setBusy(false); }
  };
  const boards = board?.boards || [{ id: 'default', title: 'Standard' }];
  const currentBoard = boards.find(item => item.id === board?.board_id) || boards[0];
  const columns = board?.columns || DEFAULT_COLUMNS;
  const refreshing = board?.cards.some(card => card.generation.running || card.generation.queued) || false;
  const selectedCard = overlay && 'id' in overlay ? board?.cards.find(card => card.thread_id === overlay.id) : null;
  const settingsCards = selectedCard ? selectedIds.includes(selectedCard.thread_id) ? board!.cards.filter(card => selectedIds.includes(card.thread_id)) : [selectedCard] : [];
  const startDrag = (id: string, transfer: DataTransfer) => {
    const ids = selectedIds.includes(id) ? board?.cards.filter(card => selectedIds.includes(card.thread_id)).map(card => card.thread_id) || [id] : [id];
    dragIds.current = ids;
    transfer.setData('application/x-webkanban-cards', JSON.stringify({ board_id:board?.board_id, ids }));
    if (!selectedIds.includes(id)) { setSelectedIds([]); setSelectedThread(id); }
    setDragging(id);
  };
  const move = (id: string, column: Column, beforeId: string | null = null, transfer?: DataTransfer) => {
    let ids = dragIds.current.includes(id) ? [...dragIds.current] : selectedIds.includes(id) ? [...selectedIds] : [id];
    try {
      const data = transfer?.getData('application/x-webkanban-cards');
      if (data) {
        const group = JSON.parse(data);
        if (group.board_id !== board?.board_id || !Array.isArray(group.ids) || !group.ids.includes(id) || !group.ids.every((item: unknown) => typeof item === 'string')) throw new Error();
        ids = group.ids;
      }
    } catch { setActionError('Cannot read the selected cards. Select them again.'); return; }
    dragIds.current = [];
    if (beforeId && ids.includes(beforeId)) {
      if (board?.cards.filter(card => ids.includes(card.thread_id)).every(card => card.column_id === column.id)) return;
      beforeId = null;
    }
    if (ids.length > 1) {
      const ideas = Object.fromEntries((board?.cards || []).filter(card => ids.includes(card.thread_id) && card.idea).map(card => [card.thread_id, ideaDraft(card)]));
      return act('move_cards', { thread_ids:ids, column_id:column.id, before_id:beforeId, ideas }, `Cards moved to “${column.title}”.`);
    }
    let idea: unknown;
    try { const data = transfer?.getData('application/x-webkanban-idea'); if (data) idea = JSON.parse(data); }
    catch { setActionError('Cannot read the card text. Try the move again.'); return; }
    return act('move_card', { thread_id: id, column_id: column.id, before_id: beforeId, ...(idea ? { idea } : {}) }, `Card moved to “${column.title}”.`);
  };
  const activeCard = board?.cards.find(card => card.thread_id === selectedThread);
  const sendKey = JSON.stringify([board?.board_id, activeCard?.thread_id]);
  const pendingSend = pendingSends[sendKey] || (activeCard?.pending_send && !resolvedSends.current.has(activeCard.pending_send.id) ? activeCard.pending_send : undefined);
  const ideaKey = (card: Card) => `${board?.board_id}:${card.thread_id}`;
  const ideaDraft = (card: Card): IdeaDraft => ideaDrafts[ideaKey(card)] || { attachments:card.idea!.attachments, text:card.idea!.text, project_id:card.idea!.project_id, revision:card.idea!.revision };
  const changeIdea = (card: Card, action: React.SetStateAction<IdeaDraft>) => setIdeaDrafts(previous => {
    const key = ideaKey(card);
    const current = previous[key] || { attachments:card.idea!.attachments, text:card.idea!.text, project_id:card.idea!.project_id, revision:card.idea!.revision };
    return { ...previous, [key]:typeof action === 'function' ? action(current) : action };
  });
  const draftKey = activeCard?.thread_id || `new:${board?.board_id || 'default'}`;
  const selectedDraft = activeCard?.idea ? ideaDraft(activeCard).text : drafts[draftKey] || '';
  const newProject = activeCard?.idea ? ideaDraft(activeCard).project_id : newProjects[board?.board_id || 'default'] || null;
  const toggleCard = (id: string) => { setSelectedIds([]); setSelectedThread(current => selectedIds.length ? id : current === id ? null : id); };
  useEffect(() => {
    const remove = (event: KeyboardEvent) => {
      if (!['Delete','Backspace'].includes(event.key) || event.defaultPrevented || event.isComposing || event.metaKey || event.ctrlKey || event.altKey || busy || acting.current || overlay || dragging || draggingColumn) return;
      if (event.target instanceof Element && event.target.closest('input,textarea,select,[contenteditable]:not([contenteditable=\"false\"]),[role=\"textbox\"],dialog,button,a,[role=\"menu\"]')) return;
      const ids = selectedIds.length ? selectedIds : selectedThread ? [selectedThread] : [];
      if (!ids.length) return;
      event.preventDefault();
      trigger.current = document.activeElement as HTMLElement;
      setActionError(''); setOverlay({ kind:'remove-selected', ids:[...ids] });
    };
    window.addEventListener('keydown', remove);
    return () => window.removeEventListener('keydown', remove);
  }, [selectedIds, selectedThread, busy, overlay, dragging, draggingColumn]);
  const openSource = async (card: Card) => {
    openController.current?.abort();
    const controller = new AbortController();
    openController.current = controller;
    const threadId = card.idea?.source_thread_id || card.thread_id;
    const boardId = board?.board_id;
    setActionError('');
    setOpeningThread(null);
    const waitNotice = window.setTimeout(() => {
      if (openController.current === controller && !controller.signal.aborted) setOpeningThread(threadId);
    }, 350);
    try {
      while (!controller.signal.aborted) {
        const result = await call<{ ready:boolean; status:string }>('prepare_chat', { board_id:boardId, thread_id:threadId });
        if (controller.signal.aborted) throw new Error('Chat opening cancelled.');
        if (result.ready) { await openChat(card.url); return; }
        if (result.status === 'unknown') throw new Error('Cannot check chat ownership. Try again.');
        await new Promise(resolve => window.setTimeout(resolve, 1000));
      }
      throw new Error('Chat opening cancelled.');
    } catch (error) {
      if (!controller.signal.aborted) setActionError(safeError(error));
      throw error;
    } finally {
      window.clearTimeout(waitNotice);
      if (openController.current === controller) { openController.current = null; setOpeningThread(null); }
    }
  };
  const send = async () => {
    if (!board || sending || busy || acting.current) return;
    if (!pendingSend && !selectedDraft.trim() && !(activeCard?.idea ? ideaDraft(activeCard).attachments.length : attachments[activeCard?.thread_id || draftKey]?.length)) return;
    const scope = selection.current;
    const id = activeCard?.thread_id;
    const text = selectedDraft;
    const files = id ? attachments[id] || [] : [];
    let currentSend: PendingSend | undefined = pendingSend;
    const checking = !!pendingSend;
    const remember = (value?: PendingSend) => setPendingSends(previous => {
      const next = { ...previous };
      if (value) next[sendKey] = value; else delete next[sendKey];
      return next;
    });
    const receive = async (receipt: SendReceipt) => {
      if (!currentSend || receipt.id !== currentSend.id || receipt.thread_id !== id) throw new Error('The service returned another message.');
      if (receipt.state === 'queued') {
        await call('acknowledge_chat_message', { board_id:board.board_id, thread_id:id, submission_id:receipt.id });
        resolvedSends.current.add(receipt.id);
        const sameFiles = currentSend.files ? JSON.stringify(files) === JSON.stringify(currentSend.files) : await attachmentKey(files) === receipt.attachment_key;
        setDrafts(previous => previous[draftKey]?.trim() === receipt.text ? { ...previous, [draftKey]:'' } : previous);
        if (sameFiles && id) setAttachments(previous => previous[id] === files ? { ...previous, [id]:[] } : previous);
        setBoard(previous => previous?.board_id === board.board_id ? { ...previous, cards:previous.cards.map(card => card.pending_send?.id === receipt.id ? { ...card, pending_send:undefined } : card) } : previous);
        remember(); setActionError(''); setNotice('Message queued for the selected chat.');
      } else if (receipt.state === 'failed' || receipt.state === 'cancelled') {
        resolvedSends.current.add(receipt.id);
        remember();
        setBoard(previous => previous?.board_id === board.board_id ? { ...previous, cards:previous.cards.map(card => card.pending_send?.id === receipt.id ? { ...card, pending_send:undefined } : card) } : previous);
        setActionError(receipt.error || 'The message was not sent. Send it again.');
      } else {
        remember({ ...currentSend, ...receipt });
        setActionError(receipt.error || 'The send is unconfirmed. Select Check Send before you send again.');
      }
    };
    const check = async () => {
      const result = await call<{ board_id:string; submission:SendReceipt }>('check_chat_message', { board_id:board.board_id, thread_id:id, submission_id:currentSend!.id });
      if (result.board_id !== board.board_id) throw new Error('The service returned another board.');
      await receive(result.submission);
    };
    acting.current = true; setBusy(true); setSending(true); setActionError('');
    try {
      await pendingRead.current;
      await pendingStatus.current;
      if (checking) { await check(); return; }
      let next: Board;
      if (!activeCard) {
        const inbox = columns.find(column => column.id === board.settings.idea_column_id);
        if (!inbox) throw new Error('Select a column in Board Settings → Create Draft Cards in.');
        next = await createCard(board.board_id, inbox.id, text, newProject, attachments[draftKey] || []);
      } else if (activeCard.idea) {
        next = await call<Board>('update_idea', { board_id:board.board_id, thread_id:id, ...ideaDraft(activeCard) });
        const stored = next.cards.find(card => card.thread_id === id)?.idea;
        if (stored) changeIdea(activeCard, current => ({ ...current, revision:stored.revision }));
      } else {
        currentSend = { id:newMessageId(), thread_id:id!, text:text.trim(), attachment_key:'', queue_id:null, error:null, state:'prepared', files };
        remember(currentSend);
        const args = { board_id:board.board_id, thread_id:id, submission_id:currentSend.id, text:text.trim(), attachments:files, ...workOptions[id!] };
        const prepared = await call<{ board_id:string; submission:SendReceipt }>('prepare_chat_message', args);
        if (prepared.board_id !== board.board_id || prepared.submission.id !== currentSend.id) throw new Error('Cannot confirm the prepared message.');
        currentSend = { ...prepared.submission, files }; remember(currentSend);
        if (!mounted.current || selection.current !== scope) return;
        if (currentSend.state !== 'prepared') { await receive(currentSend); return; }
        next = await call<Board>('send_chat_message', args);
        if (next.board_id !== board.board_id || next.sent?.submission_id !== currentSend.id) throw new Error('Cannot confirm the message result.');
        if (mounted.current && selection.current === scope) setBoard(next);
        await receive({ ...currentSend, state:'queued', queue_id:next.sent.queue_id });
        return;
      }
      if (mounted.current && selection.current === scope && next.board_id === board.board_id) setBoard(next);
      if (!activeCard) setAttachments(previous => ({ ...previous, [draftKey]:[] }));
      if (!activeCard?.idea) setDrafts(previous => ({ ...previous, [draftKey]:previous[draftKey] === text ? '' : previous[draftKey] }));
      setNotice('');
    } catch (error) {
      setActionError(safeError(error));
      if (currentSend && !checking && mounted.current) {
        try { await check(); }
        catch { setActionError('Cannot confirm this send. Select Check Send before you send again.'); }
      }
    } finally { acting.current = false; setBusy(false); setSending(false); }
  };
  const columnsLocked = board?.columns_locked !== false;
  const reorder = (id: string, target: string, after: boolean) => {
    if (columnsLocked || busy || id === target) return;
    const ids = columns.map(column => column.id).filter(value => value !== id);
    const index = ids.indexOf(target);
    if (index < 0) return;
    ids.splice(index + (after ? 1 : 0), 0, id);
    if (ids.some((value,index) => value !== columns[index].id)) void act('reorder_columns', { column_ids: ids }, 'Column order saved.', false);
  };
  const overlayTitle = !overlay ? '' : overlay.kind === 'create-board' ? 'New Board' : overlay.kind === 'edit-board' ? 'Board Name and Icon' : overlay.kind === 'settings' ? 'Board Settings' : overlay.kind === 'add' ? 'Add Chats' : overlay.kind === 'create' ? 'New Column' : overlay.kind === 'column' ? 'Column Settings' : overlay.kind === 'remove-selected' ? 'Remove Selected Cards?' : overlay.kind === 'clear-column' ? 'Remove All Cards?' : overlay.kind === 'delete' ? 'Delete Column?' : overlay.kind === 'remove' ? 'Remove Card?' : 'Card Settings';

  return <main className="app-shell" ref={main} tabIndex={-1}>
    <header className="toolbar">
      <div className="board-title"><Icon name="board" /><h1 className="brand-name">Tidlane</h1><span className="brand-divider" aria-hidden="true">/</span><ToolbarMenu label="Switch Board" disabled={!board || busy} triggerContent={<><BoardMark board={currentBoard} /><span className="board-selector-title" title={currentBoard.title}>{currentBoard.title}</span></>}>
        <p className="menu-heading">Boards</p>
        {boards.map(item => <button role="menuitemradio" aria-checked={item.id === currentBoard.id} key={item.id} onClick={() => { if (item.id !== currentBoard.id) void act('select_board', { board_id: item.id }, `Opened board “${item.title}”.`, false); }}><BoardMark board={item} /><span className="menu-label">{item.title}</span>{item.id === currentBoard.id && <Icon name="check" />}</button>)}
        <div className="menu-separator" role="separator" />
        <button role="menuitem" onClick={event => show({ kind: 'create-board' }, event.currentTarget)}><Icon name="plus" /><span className="menu-label">New Board</span></button>
        <button role="menuitem" onClick={event => show({ kind: 'edit-board', board: currentBoard }, event.currentTarget)}><Icon name="gear" /><span className="menu-label">Name and Icon</span></button>
      </ToolbarMenu><span className="total-count"><span className="sr-only">Cards: </span>{board?.cards.length || 0}</span></div>
      <div className="toolbar-actions" role="group" aria-label="Board Controls">
    {selectedIds.length > 1 && <div className="selection-actions" role="toolbar" aria-label="Selected Cards"><span>{selectedIds.length} cards selected</span><button className="icon-button" aria-label="Remove Selected Cards" disabled={busy} onClick={event => show({ kind:'remove-selected', ids:[...selectedIds] }, event.currentTarget)}><Icon name="trash" /></button><button className="icon-button" aria-label="Clear Card Selection" onClick={() => { setSelectedIds([]); setSelectedThread(null); }}><Icon name="close" /></button></div>}
        <button className={`icon-button refresh-button ${refreshing ? 'is-refreshing' : ''}`} aria-label={refreshing ? 'Updating summaries' : 'Update Summaries'} disabled={!board || busy || refreshing || !board.cards.some(card => columns.find(column => column.id === card.column_id)?.kind !== 'closed')} title={refreshing ? 'Updating summaries' : 'Update summaries for open cards with the selected model'} onClick={() => { void act('refresh_all', {}, 'Summary updates queued for open cards.', false); }}><Icon name="refresh" /></button>
        <span className="toolbar-divider" aria-hidden="true" />
        <ToolbarMenu label="View Options" disabled={!board || busy} indicator={columns.some(column => column.hidden)}>
          <p className="menu-heading">Columns</p>
          <button role="menuitem" onClick={event => show({ kind: 'create' }, event.currentTarget)}><Icon name="plus" /><span className="menu-label">New Column</span></button>
          {columns.some(column => column.hidden) && <><p className="menu-heading">Hidden Columns</p>{columns.filter(column => column.hidden).map(column => <button role="menuitem" key={column.id} title={`Show column “${column.title}”`} onClick={() => { void act('set_column_hidden', { column_id: column.id, hidden: false }, 'Column shown.', false); }}><ColumnMark column={column} /><span className="menu-label">Show: {column.title}</span><span className="column-count">{board?.cards.filter(card => card.column_id === column.id).length || 0}</span></button>)}</>}
          <div className="menu-separator" role="separator" />
          <p className="menu-heading">Sort Cards</p>
          <button role="menuitem" title="Move active cards to the top. Keep other cards in order." onClick={() => { void act('sort_cards', { direction: 'active_first' }, 'Active cards moved to the top.', false); }}><span className="menu-label">Active First</span><span className="sort-arrow" aria-hidden="true">↑</span></button>
          <button role="menuitem" title="Sort once by run start. Manual movement remains available." onClick={() => { void act('sort_cards', { direction: 'newest_first' }, 'Newest runs are first.', false); }}><span className="menu-label">Newest First</span><span className="sort-arrow" aria-hidden="true">↑</span></button>
          <button role="menuitem" title="Sort once by run start. Manual movement remains available." onClick={() => { void act('sort_cards', { direction: 'newest_last' }, 'Oldest runs are first.', false); }}><span className="menu-label">Oldest First</span><span className="sort-arrow" aria-hidden="true">↓</span></button>
        </ToolbarMenu>
        <button className="icon-button column-lock" aria-label={columnsLocked ? 'Unlock Column Order' : 'Lock Column Order'} aria-pressed={columnsLocked} title={columnsLocked ? 'Column order is locked. Select to unlock.' : 'Drag a column title to move it. Select to lock.'} disabled={!board || busy} onClick={() => { setDraggingColumn(null); setColumnDrop(null); void act('set_column_lock', { locked: !columnsLocked }, columnsLocked ? 'Drag column titles to move columns.' : 'Column order locked.', false); }}><Icon name={columnsLocked ? 'lock' : 'unlock'} /></button>
        <button className="icon-button settings-button" aria-label="Board Settings" title="Board and summary settings" aria-haspopup="dialog" disabled={!board || busy} onClick={event => show({ kind: 'settings' }, event.currentTarget)}><Icon name="gear" /></button>
        <div className="add-group" role="group" aria-label="Add Chats">
          <button className="primary" disabled={!board || busy} aria-haspopup="dialog" onClick={event => show({ kind: 'add' }, event.currentTarget)}><Icon name="plus" />Add Chats</button>
          <ToolbarMenu label="Bulk Add Options" split disabled={!board || busy}>
            <p className="menu-heading">Add to This Board</p>
            <button role="menuitem" onClick={() => { void act('add_active_chats', {}, 'Active chats added to In Progress.', false); }}><span className="menu-label">Active Runs<small>Add current runs to In Progress</small></span></button>
            <button role="menuitem" onClick={() => { void act('smart_add_chats', {}, 'Recent chats added.', false); }}><span className="menu-label">Recent Chats<small>Runs started in the last 24 hours</small></span></button>
            <button role="menuitem" onClick={() => { void act('add_all_chats', {}, 'Chats added.', false); }}><span className="menu-label">All Local Chats<small>Exclude archived chats and duplicates</small></span></button>
          </ToolbarMenu>
        </div>
      </div>
    </header>
    {readError && <div className="banner" role="alert">{readError} {board ? 'The last data remains on screen.' : 'Data will appear when connected.'}</div>}
    {board?.auto_add?.error && !readError && <div className="banner" role="status">Automatic additions failed. The plugin will retry. {board.auto_add.error}</div>}
    {actionError && !overlay && <div className="banner" role="alert">{actionError}<button className="icon-button" aria-label="Dismiss Error" onClick={() => setActionError('')}><Icon name="close" /></button></div>}
    {openingThread && <div className="banner chat-opening-notice" role="status">Opening the chat.<button className="text-button" onClick={() => { openController.current?.abort(); setOpeningThread(null); }}>Cancel</button></div>}

    <div className="sr-only" role="status" aria-live="polite">{notice}</div>
    <CardMotion {...selectionEvents} board={board} busy={busy} key={board?.board_id || 'default'} className="board" aria-label="Kanban Board" tabIndex={0} aria-busy={!board && !readError} onDragOver={event => {
      if ((dragging || draggingColumn) && event.clientX > event.currentTarget.getBoundingClientRect().right - 60) event.currentTarget.scrollLeft += 12;
      else if ((dragging || draggingColumn) && event.clientX < event.currentTarget.getBoundingClientRect().left + 60) event.currentTarget.scrollLeft -= 12;
    }}>
      {columns.filter(column => !column.hidden).map(column => {
        const cards = board?.cards.filter(card => card.column_id === column.id) || [];
        return <section key={column.id} className={`column ${dropColumn === column.id ? 'drop-target' : ''} ${columnDrop?.id === column.id ? columnDrop.after ? 'column-drop-after' : 'column-drop-before' : ''}`} aria-labelledby={`column-${column.id}`} data-column={column.id} onDragOver={event => {
          if (draggingColumn && !columnsLocked && !busy) { event.preventDefault(); event.dataTransfer.dropEffect = 'move'; const rect = event.currentTarget.getBoundingClientRect(); setColumnDrop({ id: column.id, after: event.clientX > rect.left + rect.width / 2 }); return; }
          if (!dragging || busy) return; event.preventDefault(); event.dataTransfer.dropEffect = 'move'; setDropColumn(column.id);
        }} onDragLeave={event => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) { setDropColumn(null); setColumnDrop(null); } }} onDrop={event => {
          event.preventDefault(); const columnId = event.dataTransfer.getData('application/x-webkanban-column');
          if (columnId) { const rect = event.currentTarget.getBoundingClientRect(); reorder(columnId, column.id, event.clientX > rect.left + rect.width / 2); setDraggingColumn(null); setColumnDrop(null); return; }
          const id = event.dataTransfer.getData('application/x-webkanban-card'); setDropColumn(null); setDragging(null);
          setCardDrop(null); if (id) void move(id, column, null, event.dataTransfer);
        }}>
          <header className="column-header"><ColumnMark column={column} /><h2 id={`column-${column.id}`} title={columnsLocked ? column.title : 'Drag to move. Use Alt + Arrow keys for keyboard movement.'} className={columnsLocked ? '' : 'column-handle'} tabIndex={columnsLocked ? undefined : 0} draggable={!columnsLocked && !busy} onDragStart={event => {
            if (columnsLocked || busy) { event.preventDefault(); return; }
            event.stopPropagation(); event.dataTransfer.setData('application/x-webkanban-column', column.id); event.dataTransfer.effectAllowed = 'move'; setDraggingColumn(column.id);
          }} onDragEnd={() => { setDraggingColumn(null); setColumnDrop(null); }} onKeyDown={event => {
            if (columnsLocked || busy || !event.altKey || !['ArrowLeft','ArrowRight'].includes(event.key)) return;
            event.preventDefault(); const index = columns.findIndex(item => item.id === column.id); const next = columns[index + (event.key === 'ArrowLeft' ? -1 : 1)];
            if (next) reorder(column.id, next.id, event.key === 'ArrowRight');
          }}>{column.title}</h2><span className="column-count"><span className="sr-only">Cards: </span>{cards.length}</span>{column.id === board?.settings.idea_column_id && <button className="icon-button" aria-label="Add Card" title="Add an empty card" disabled={!board || busy} onClick={() => { loadProjects(); void act('create_idea', { column_id:column.id }, '', false); }}><Icon name="plus" /></button>}{<button className="icon-button" title={`Column Settings: ${column.title}`} aria-label={`Column Settings: ${column.title}`} aria-haspopup="dialog" disabled={busy} onClick={event => show({ kind: 'column', column }, event.currentTarget)}><Icon name="more" /></button>}</header>
          <div className="column-content">
            {!board && !readError ? <div className="skeleton" role="status" aria-label="Loading board"><div /><div /><div /></div> : cards.length ? cards.map(card => card.idea ? <IdeaCard key={card.thread_id} card={card} multiSelected={selectedIds.length > 0} open={() => openSource(card)} draft={ideaDraft(card)} setDraft={action => changeIdea(card, action)} selected={selectedThread === card.thread_id || selectedIds.includes(card.thread_id)} select={() => toggleCard(card.thread_id)} boardId={board!.board_id} projects={projects} projectError={projectError} reloadProjects={loadProjects} busy={busy} dropBefore={cardDrop === card.thread_id}
              saved={next => setBoard(previous => selection.current.version === selectionVersion && previous?.board_id === next.board_id && next.checked_at >= previous.checked_at ? next : previous)}
              menu={element => show({ kind:'card', id:card.thread_id }, element)}
              dragStart={transfer => startDrag(card.thread_id, transfer)} dragEnd={() => { setDragging(null); setDropColumn(null); setCardDrop(null); }}
              dragOver={event => { if (!dragging || busy || dragIds.current.includes(card.thread_id)) return; event.preventDefault(); event.stopPropagation(); event.dataTransfer.dropEffect = 'move'; setCardDrop(card.thread_id); setDropColumn(column.id); }}
              drop={event => { const id = event.dataTransfer.getData('application/x-webkanban-card'); if (!id) return; event.preventDefault(); event.stopPropagation(); setDragging(null); setDropColumn(null); setCardDrop(null); if (id !== card.thread_id) void move(id, column, card.thread_id, event.dataTransfer); }} /> : <ChatCard key={card.thread_id} boardId={board!.board_id} card={card} busy={busy} refresh={() => { void act('refresh_card', { thread_id: card.thread_id }, 'Card summary update queued.', false); }} selected={selectedThread === card.thread_id || selectedIds.includes(card.thread_id)} dropBefore={cardDrop === card.thread_id} select={() => toggleCard(card.thread_id)} menu={element => show({ kind: 'card', id: card.thread_id }, element)} open={() => openSource(card)} dragStart={transfer => startDrag(card.thread_id, transfer)} dragEnd={() => { setDragging(null); setDropColumn(null); setCardDrop(null); }} dragOver={event => { if (!dragging || busy || dragIds.current.includes(card.thread_id)) return; event.preventDefault(); event.stopPropagation(); event.dataTransfer.dropEffect = 'move'; setCardDrop(card.thread_id); setDropColumn(column.id); }} drop={event => { const id = event.dataTransfer.getData('application/x-webkanban-card'); if (!id) return; event.preventDefault(); event.stopPropagation(); setDragging(null); setDropColumn(null); setCardDrop(null); if (id !== card.thread_id) void move(id, column, card.thread_id, event.dataTransfer); }} />) : <div className="column-empty"><ColumnMark column={column} /><p>{!board ? 'Board unavailable' : EMPTY[column.kind || ''] || 'Move a card here'}</p>{column.kind === 'not_started' && board?.cards.length === 0 && <button className="text-button" disabled={busy} onClick={event => show({ kind: 'add' }, event.currentTarget)}>Add Your First Chat<Icon name="arrow" /></button>}</div>}
          </div>
        </section>;
      })}
    </CardMotion>
    {selectionBox}
    <WorkComposer draftColumn={columns.find(column => column.id === board?.settings.idea_column_id)} projects={projects} projectId={newProject} projectError={projectError} reloadProjects={loadProjects} setProject={id => { if (activeCard?.idea) changeIdea(activeCard, current => ({ ...current, project_id:id })); else setNewProjects(previous => ({ ...previous, [board?.board_id || 'default']:id })); }} attachments={activeCard?.idea ? ideaDraft(activeCard).attachments : attachments[selectedThread || draftKey] || []} setAttachments={items => { if (activeCard?.idea) changeIdea(activeCard, current => ({ ...current, attachments:items })); else setAttachments(previous => ({ ...previous, [selectedThread || draftKey]:items })); }} card={activeCard} text={selectedDraft} options={selectedThread ? workOptions[selectedThread] || {} : {}} busy={busy || !board} sending={sending}
      clear={() => { setSelectedThread(null); setSelectedIds([]); }} recovery={!!pendingSend} send={() => { void send(); }}
      setText={text => { if (activeCard?.idea) changeIdea(activeCard, current => ({ ...current, text })); else setDrafts(previous => ({ ...previous, [draftKey]:text })); }}
      setOptions={options => { if (selectedThread) setWorkOptions(previous => ({ ...previous, [selectedThread]: options })); }} />
    {overlay && <Dialog title={overlayTitle} close={close} returnFocus={restoreFocus} focusKey={overlay.kind} anchor={overlay.kind === 'card' || overlay.kind === 'remove' ? trigger.current : undefined} compact={overlay.kind === 'settings' || overlay.kind === 'card'} headerAction={overlay.kind === 'card' && selectedCard ? <button type="button" className="icon-button card-remove" aria-label="Remove from Board" title="Remove from Board" disabled={busy} onClick={() => { setActionError(''); setOverlay(selectedIds.includes(selectedCard.thread_id) && selectedIds.length > 1 ? { kind:'remove-selected', ids:[...selectedIds] } : { kind:'remove', id:selectedCard.thread_id }); }}><Icon name="trash" /></button> : undefined}>
      {actionError && <p className="inline-error dialog-error" role="alert">{actionError}</p>}
      {(overlay.kind === 'create-board' || overlay.kind === 'edit-board') && <ColumnForm close={close} subject="board" column={overlay.kind === 'edit-board' ? { ...overlay.board, kind: null } : undefined} busy={busy} save={(title, appearance) => { void act(overlay.kind === 'create-board' ? 'create_board' : 'update_board', { title, appearance }, overlay.kind === 'create-board' ? 'Board created. Add the chats you need.' : 'Board name and icon saved.'); }} />}
      {overlay.kind === 'settings' && <BoardSettings columns={columns} settings={board?.settings || DEFAULT_SETTINGS} config={board?.auto_add || { mode:'off', project_id:null }} projects={projects} projectError={projectError} reloadProjects={loadProjects} busy={busy} save={(value, autoAdd) => act('settings.update', { set:value, auto_add:autoAdd }, 'Settings saved.')} />}
      {overlay.kind === 'add' && <ChatPicker boardId={board!.board_id} selected={board?.cards.map(card => card.thread_id) || []} busy={busy} add={ids => { void act('add_chats', { thread_ids: ids }, 'Chats added to this board.'); }} />}
      {(overlay.kind === 'create' || overlay.kind === 'column') && <ColumnForm close={close} column={overlay.kind === 'column' ? overlay.column : undefined} busy={busy} save={(title, appearance) => { void act(overlay.kind === 'create' ? 'create_column' : 'update_column', overlay.kind === 'create' ? { title, appearance } : { column_id: overlay.column.id, title, appearance }, overlay.kind === 'create' ? 'Column created.' : 'Column saved.'); }} clear={overlay.kind === 'column' ? () => { setActionError(''); setOverlay({ kind:'clear-column', column:overlay.column }); } : undefined} hide={overlay.kind === 'column' ? () => { void act('set_column_hidden', { column_id: overlay.column.id, hidden: true }, 'Column hidden. Use View to show it again.'); } : undefined} remove={overlay.kind === 'column' ? () => { setDeleteDestination(columns.find(column => column.id !== overlay.column.id)?.id || ''); setActionError(''); setOverlay({ kind: 'delete', column: overlay.column }); } : undefined} />}
      {overlay.kind === 'card' && (selectedCard ? <CardSettingsForm key={selectedCard.thread_id} cards={settingsCards} busy={busy} save={color => { void act(settingsCards.length > 1 ? 'set_cards_color' : 'set_card_color', settingsCards.length > 1 ? { thread_ids:settingsCards.map(card => card.thread_id), color } : { thread_id:selectedCard.thread_id, color }, '', false); }} /> : <p className="dialog-note">This card is no longer on this board.</p>)}
      {overlay.kind === 'remove-selected' && <><p className="dialog-note">Remove {overlay.ids.length === 1 ? 'this card' : `${overlay.ids.length} selected cards`} from this board? Keep source chats and history in Codex. Draft cards will be deleted.</p><footer className="dialog-actions"><button data-initial-focus className="quiet-button" disabled={busy} onClick={close}>Cancel</button><button className="danger-button" disabled={busy} onClick={() => { void act('remove_cards', { thread_ids:overlay.ids }, 'Cards removed. Source chats kept.'); }}>{busy ? 'Removing…' : 'Remove Cards'}</button></footer></>}
      {overlay.kind === 'clear-column' && <><p className="dialog-note">Remove all cards from “{overlay.column.title}”? Keep source chats and history in Codex. You can add the chats again. Draft cards will be deleted.</p><footer className="dialog-actions"><button data-initial-focus className="quiet-button" disabled={busy} onClick={close}>Cancel</button><button className="danger-button" disabled={busy} onClick={() => { void act('clear_column', { column_id:overlay.column.id }, 'Cards removed. Source chats kept.'); }}>{busy ? 'Removing…' : 'Remove All Cards'}</button></footer></>}
      {(overlay.kind === 'remove' || overlay.kind === 'delete') && <><p className="dialog-note">{overlay.kind === 'remove' ? selectedCard?.idea ? 'Remove this draft card from this board?' : 'Remove this card from this board. Keep its source chat and history in Codex.' : `Column “${overlay.column.title}” will be deleted. Select a column for its cards.`}</p>{overlay.kind === 'delete' && <><label className="field">Move Cards to<select value={deleteDestination} onChange={event => setDeleteDestination(event.target.value)} disabled={busy}>{columns.filter(column => column.id !== overlay.column.id).map(column => <option value={column.id} key={column.id}>{column.title}</option>)}</select></label>{overlay.column.kind && <p className="dialog-note">Automatic movement to this status will stop. Other status columns remain active.</p>}{columns.length < 2 && <p className="inline-error">Keep at least one column. Create another column first.</p>}</>}<footer className="dialog-actions"><button data-initial-focus className="quiet-button" onClick={close}>Cancel</button><button className="danger-button" disabled={busy || (overlay.kind === 'delete' && !deleteDestination)} onClick={() => { if (overlay.kind === 'remove') void act('remove_chat', { thread_id: overlay.id }, 'Card removed.'); else void act('delete_column', { column_id: overlay.column.id, destination_id: deleteDestination }, 'Column deleted. Cards kept.'); }}>{busy ? 'Deleting…' : overlay.kind === 'remove' ? 'Remove Card' : 'Delete Column'}</button></footer></>}

    </Dialog>}
  </main>;
}
createRoot(document.getElementById('root')!).render(<BoardView />);
