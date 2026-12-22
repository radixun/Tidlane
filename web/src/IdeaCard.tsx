import { Mark } from './Marks';
import React, { useEffect, useRef, useState } from 'react';
import { call } from './bridge';
import { ProjectPicker } from './ProjectPicker';
import { ProjectMark } from './ProjectMark';
import { RunStatus } from './RunStatus';
import { AttachmentPreview } from './AttachmentPreview';
import { useTextareaSize } from './useTextareaSize';
import type { Board, Card, IdeaDraft, ProjectChoice } from './types';

export function IdeaCard({ card, open, draft, setDraft, selected, multiSelected = false, select, boardId, projects, projectError, reloadProjects, busy, dropBefore, saved, menu, dragStart, dragEnd, dragOver, drop }: {
  open: () => Promise<void>; draft: IdeaDraft; setDraft: React.Dispatch<React.SetStateAction<IdeaDraft>>; selected: boolean; multiSelected?: boolean; select: () => void;
  card: Card; boardId: string; projects: ProjectChoice[]; projectError: string; reloadProjects: () => void;
  busy: boolean; dropBefore: boolean; saved: (board: Board) => void;
  menu: (button: HTMLButtonElement) => void; dragStart: (transfer: DataTransfer) => void; dragEnd: () => void;
  dragOver: (event: React.DragEvent) => void; drop: (event: React.DragEvent) => void;
}) {
  const idea = card.idea!;
  const latest = useRef(draft); latest.current = draft;
  const baseline = useRef({ text:idea.text, attachments:idea.attachments, project_id:idea.project_id });
  const [saving, setSaving] = useState(false);
  const [editing, setEditing] = useState(!idea.text && !idea.attachments.length);
  const [finishRequested, setFinishRequested] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState('');
  const failed = useRef('');
  const editable = idea.state === 'draft';
  const dirty = JSON.stringify(draft.attachments) !== JSON.stringify(idea.attachments) || draft.text !== idea.text || draft.project_id !== idea.project_id;
  const project = projects.find(p => p.id === draft.project_id);
  const input = useRef<HTMLTextAreaElement>(null);
  const root = useRef<HTMLElement>(null);
  const saveActive = useRef(false);
  useTextareaSize(input, draft.text, 40, Infinity, editing);
  useEffect(() => { if (editing) input.current?.focus(); }, [editing]);
  useEffect(() => {
    if (finishRequested && !dirty && !saving) {
      setEditing(false); setFinishRequested(false);
    }
  }, [finishRequested, dirty, saving]);
  useEffect(() => {
    const current = latest.current;
    const clean = JSON.stringify(current.attachments) === JSON.stringify(baseline.current.attachments) && current.text === baseline.current.text && current.project_id === baseline.current.project_id;
    const matches = JSON.stringify(current.attachments) === JSON.stringify(idea.attachments) && current.text === idea.text && current.project_id === idea.project_id;
    if ((clean || matches) && !saving && idea.revision >= current.revision) {
      setDraft({ text:idea.text, attachments:idea.attachments, project_id:idea.project_id, revision:idea.revision });
    }
    baseline.current = { text:idea.text, attachments:idea.attachments, project_id:idea.project_id };
  }, [idea.text, idea.project_id, idea.revision, JSON.stringify(idea.attachments)]);
  const save = async () => {
    if (saveActive.current || busy || !editable || !dirty) return;
    saveActive.current = true;
    const submitted = latest.current;
    setSaving(true); setError('');
    try {
      const next = await call<Board>('update_idea', { board_id:boardId, thread_id:card.thread_id, ...submitted });
      const stored = next.cards.find(c => c.thread_id === card.thread_id)?.idea;
      if (stored) setDraft(current => ({ ...current, revision:stored.revision }));
      failed.current = '';
      saved(next);
    } catch (error) {
      failed.current = JSON.stringify(submitted);
      setFinishRequested(false);
      setError(error instanceof Error ? error.message : 'Cannot save this card.');
    } finally { saveActive.current = false; setSaving(false); }
  };
  useEffect(() => {
    if (!dirty || saving || busy || dragging || !editable || failed.current === JSON.stringify(draft)) return;
    const timer = window.setTimeout(() => { void save(); }, finishRequested ? 0 : 800);
    return () => window.clearTimeout(timer);
  }, [draft, dirty, saving, busy, dragging, editable, finishRequested]);
  const finishEditing = () => { setFinishRequested(true); void save(); };
  useEffect(() => {
    if (!editing || !editable) return;
    const leave = (event: Event) => {
      const target = event.target;
      if (!(target instanceof Node) || root.current?.contains(target)) return;
      const menuId = root.current?.querySelector('[role="combobox"]')?.getAttribute('aria-controls');
      if (menuId && document.getElementById(menuId)?.contains(target)) return;
      finishEditing();
    };
    document.addEventListener('pointerdown', leave, true);
    document.addEventListener('focusin', leave);
    return () => {
      document.removeEventListener('pointerdown', leave, true);
      document.removeEventListener('focusin', leave);
    };
  }, [editing, editable, draft, dirty, busy]);
  const check = async () => {
    setSaving(true); setError('');
    try { saved(await call<Board>('check_idea', { board_id:boardId, thread_id:card.thread_id })); }
    catch (error) { setError(error instanceof Error ? error.message : 'Cannot check this start.'); }
    finally { setSaving(false); }
  };
  return <article ref={root} data-card-stage={busy ? "starting" : "draft"} className={`chat-card idea-card ${editing ? 'idea-editing' : ''} ${selected ? 'card-selected' : ''} ${dropBefore ? 'card-drop-before' : ''}`} data-thread={card.thread_id} data-color={card.color} aria-label="Draft Card" aria-current={selected ? 'true' : undefined} tabIndex={0} onClick={event => { if (!(event.target instanceof Element && event.target.closest('textarea,select,button,a,.attachments')) && (!(event.target instanceof Element && event.target.closest('.idea-text')) || multiSelected)) select(); }} onKeyDown={event => { if (event.target === event.currentTarget && ['Enter',' '].includes(event.key)) { event.preventDefault(); select(); } }} draggable={!editing && !busy && !saving && ['draft','ready'].includes(idea.state)} onDragStart={event => {
    if (event.target instanceof Element && event.target.closest('textarea,select,button,a')) { event.preventDefault(); return; }
    event.stopPropagation();
    event.dataTransfer.setData('application/x-webkanban-card', card.thread_id);
    event.dataTransfer.setData('application/x-webkanban-idea', JSON.stringify(latest.current));
    event.dataTransfer.effectAllowed = 'move'; setDragging(true); dragStart(event.dataTransfer);
  }} onDragEnd={() => { setDragging(false); dragEnd(); }} onDragOver={dragOver} onDrop={drop}>
    <div className="card-top"><div data-card-part="project" className="idea-project">{project ? <ProjectMark appearance={project.appearance} /> : null}<ProjectPicker label="Card Project" value={draft.project_id} projects={projects} disabled={busy || !editable} onChange={project_id => { failed.current = ''; setDraft(current => ({ ...current, project_id })); }} /></div><div data-card-part="actions" className="card-top-actions idea-actions">{!editable ? <RunStatus status={busy ? "in_progress" : "unknown"} /> : <button className="icon-button" aria-label={editing ? 'Save Card Text' : 'Edit Card Text'} title={editing ? 'Save Card Text' : 'Edit Card Text'} aria-pressed={editing} disabled={busy || !editable} onClick={() => { if (editing) finishEditing(); else setEditing(true); }}><Mark name={editing ? 'Check' : 'Pencil'} /></button>}<button id={`card-menu-${card.thread_id}`} className="icon-button card-menu" title="Card Settings" aria-label={`Card Options: ${card.title}`} aria-haspopup="dialog" disabled={busy || saving || ['creating','sending','uncertain'].includes(idea.state)} onClick={event => menu(event.currentTarget)}><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true"><circle cx="5" cy="12" r="1" /><circle cx="12" cy="12" r="1" /><circle cx="19" cy="12" r="1" /></svg></button></div></div>
    {editing && editable ? <textarea ref={input} aria-label="Card Text" placeholder="Describe the task…" maxLength={32000} rows={2} value={draft.text} disabled={busy} onKeyDown={event => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); finishEditing(); } }} onPaste={event => { const files = Array.from(event.clipboardData.files); if (!files.length) return; event.preventDefault(); void import('./readAttachments').then(async ({ readAttachments }) => { try { const added = await readAttachments(files, latest.current.attachments); setFinishRequested(false); setDraft(current => ({ ...current, attachments:[...current.attachments, ...added] })); } catch (error) { setError(String(error)); } }); }} onChange={event => { failed.current = ''; setFinishRequested(false); setDraft(current => ({ ...current, text:event.target.value })); }} /> : <p data-card-part="body" className="idea-text">{draft.text || 'Describe the task…'}</p>}
     {editing && editable && <div className="edit-help"><span>Enter to save</span><span>Shift + Enter for a new line</span></div>}
    {draft.attachments.length > 0 && <div data-card-part="attachments" className="attachments">{draft.attachments.map((file,index) => <div className="attachment" key={index}><AttachmentPreview file={file} />{editing && <button disabled={busy || !editable} aria-label={`Remove attachment: ${file.name}`} onClick={() => { setFinishRequested(false); setDraft(current => ({ ...current, attachments:current.attachments.filter((_,i) => i !== index) })); }}>×</button>}</div>)}</div>}
    
    {projectError && <p className="inline-error">{projectError} <button className="text-button" disabled={busy} onClick={reloadProjects}>Reload Projects</button></p>}
    {(error || idea.error) && <p className="inline-error" role="alert">{error || idea.error}{editable && dirty && <button className="text-button" onClick={() => { setDraft({ text:idea.text, attachments:idea.attachments, project_id:idea.project_id, revision:idea.revision }); failed.current = ''; setError(''); }}>Use Saved Text</button>}</p>}
    {!busy && !editable && <div className="idea-recovery"><button className="text-button" disabled={busy || saving} onClick={() => { void check(); }}>Check Start</button>{card.url && <button className="text-button" onClick={() => { void open().catch(error => setError(String(error))); }}>Open Chat</button>}</div>}
  </article>;
}
