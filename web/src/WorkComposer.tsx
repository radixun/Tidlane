import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { call } from './bridge';
import { ProjectPicker } from './ProjectPicker';
import { ProjectMark } from './ProjectMark';
import { AttachmentPreview } from './AttachmentPreview';
import { useTextareaSize } from './useTextareaSize';
import type { Card, Column, Model, ProjectChoice } from './types';

export type Attachment = { name:string; type:string; data:string };

export type WorkOptions = { model?: string; effort?: string; fast?: boolean };

type Props = {
  projects: ProjectChoice[]; projectId: string | null; setProject: (id: string | null) => void; projectError: string; reloadProjects: () => void;
  attachments: Attachment[]; setAttachments: (items: Attachment[]) => void;
  card?: Card; text: string; options: WorkOptions; busy: boolean; sending: boolean;
  setText: (text: string) => void; setOptions: (options: WorkOptions) => void;
  clear: () => void; send: () => void; recovery: boolean;
  draftColumn?: Column;
};

export function WorkComposer({ projects, projectId, setProject, projectError, reloadProjects, attachments, setAttachments, card, text, options, busy, sending, setText, setOptions, clear, send, recovery, draftColumn }: Props) {
  const fileInput = useRef<HTMLInputElement>(null);
  const [fileError, setFileError] = useState('');
  const [reading, setReading] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const expandButton = useRef<HTMLButtonElement>(null);
  const collapseButton = useRef<HTMLButtonElement>(null);
  const previousCollapsed = useRef(collapsed);
  useLayoutEffect(() => {
    if (previousCollapsed.current === collapsed) return;
    previousCollapsed.current = collapsed;
    if (collapsed) expandButton.current?.focus();
    else collapseButton.current?.focus();
  }, [collapsed]);
  const readFiles = async (files: File[]) => {
    if ((card?.idea && card.idea.state !== 'draft') || busy || sending || reading || !files.length) return;
    setFileError('');
    if (attachments.length + files.length > 8 || files.some(file => file.size > 5 * 1024 * 1024) || files.reduce((sum,file) => sum + file.size, attachments.reduce((sum,file) => sum + file.data.length * .75, 0)) > 10 * 1024 * 1024) { setFileError('Attach at most 8 files, 5 MB per file, and 10 MB in total.'); return; }
    setReading(true);
    try {
      const added = await Promise.all(files.map(file => new Promise<Attachment>((resolve,reject) => { const reader = new FileReader(); reader.onload = () => resolve({ name:file.name, type:file.type, data:String(reader.result).split(',')[1] }); reader.onerror = () => reject(new Error('Cannot read this file.')); reader.readAsDataURL(file); })));
      setAttachments([...attachments, ...added]);
    } catch { setFileError('Cannot read the selected files.'); }
    finally { setReading(false); }
  };
  const form = useRef<HTMLFormElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const [models, setModels] = useState<Model[]>([]);
  const [catalogError, setCatalogError] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let disposed = false;
    setCatalogError(false);
    void call<{ models: Model[] }>('list_models').then(result => { if (!disposed) setModels(result.models); }).catch(() => { if (!disposed) setCatalogError(true); });
    return () => { disposed = true; };
  }, [attempt]);
  useLayoutEffect(() => {
    const element = form.current;
    if (!element) return;
    const observer = new ResizeObserver(() => element.parentElement?.style.setProperty('--composer-height', `${element.getBoundingClientRect().height}px`));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  const ideaMode = !card || !!card.idea;
  useTextareaSize(input, text, 50, ideaMode ? 50 : 160);
  const modelId = options.model || card?.work_settings?.model || '';
  const model = models.find(item => item.id === modelId);
  const effort = options.effort || (options.model ? model?.defaultReasoningEffort : card?.work_settings?.effort) || model?.defaultReasoningEffort || '';
  const fast = options.fast ?? ['priority', 'fast'].includes(card?.work_settings?.service_tier || '');
  const fastAvailable = model?.serviceTiers?.some(tier => tier.id === 'priority');
  const project = projects.find(item => item.id === projectId);
  const active = !ideaMode && card?.run.status === 'in_progress';
  const disabled = busy || sending || reading || !!(card?.idea && card.idea.state !== 'draft');
  const settingsDisabled = disabled || active;
  return <form ref={form} className={`work-composer${collapsed ? ' is-collapsed' : ''}`} aria-label="Chat Message" onDragOver={event => { if (event.dataTransfer.types.includes('Files')) event.preventDefault(); }} onDrop={event => { if (event.dataTransfer.files.length) { event.preventDefault(); void readFiles(Array.from(event.dataTransfer.files)); } }} onSubmit={event => { event.preventDefault(); if (!reading) send(); }}>
    <button ref={expandButton} type="button" className="composer-expand icon-button" hidden={!collapsed} aria-label="Show Input" title="Show Input" aria-expanded={!collapsed} onClick={() => setCollapsed(false)}><svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.7" aria-hidden="true"><path d="M5 5h14v11H9l-4 4V5Z" /><path d="M8 9h8M8 12h5" /></svg></button>
    <div className="composer-chat">{card ? <>{!ideaMode && card.project && <ProjectMark appearance={card.project_appearance} />}<strong title={card.title}>{card.idea ? 'Edit Card' : card.title}</strong></> : <strong>New Card</strong>}<div className="composer-header-actions"><button ref={collapseButton} type="button" className="icon-button" aria-label="Hide Input" title="Hide Input" aria-expanded={!collapsed} onClick={() => setCollapsed(true)}><svg viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true"><path d="M4 8h8" /></svg></button>{card && <button type="button" className="icon-button" aria-label="Clear Chat Selection" onClick={clear}>×</button>}</div></div>
    {ideaMode && <div className="composer-project">{project && <ProjectMark appearance={project.appearance} />}<ProjectPicker label="New Card Project" value={projectId} projects={projects} disabled={disabled} onChange={setProject} /></div>}
    <div className="composer-input"><textarea onPaste={event => { const files = Array.from(event.clipboardData.files); if (files.length) { event.preventDefault(); void readFiles(files); } }} ref={input} aria-label="Message" placeholder={ideaMode ? 'Describe the task…' : 'Write a message…'} value={text} disabled={disabled} rows={2} maxLength={32000} onChange={event => setText(event.target.value)} onKeyDown={event => { if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) { event.preventDefault(); if (!reading) send(); } }} /></div>
    {attachments.length > 0 && <div className="attachments" aria-label="Attachments">{attachments.map((file,index) => <div className="attachment" key={index}><AttachmentPreview file={file} /><button type="button" disabled={disabled} aria-label={`Remove attachment: ${file.name}`} onClick={() => setAttachments(attachments.filter((_,i) => i !== index))}>×</button></div>)}</div>}
    {fileError && <p className="inline-error" role="alert">{fileError}</p>}
    <input ref={fileInput} type="file" multiple hidden onChange={event => { void readFiles(Array.from(event.target.files || [])); event.target.value = ''; }} />
    <div className="composer-footer">
      {ideaMode && <button type="button" className="icon-button attach-button" disabled={disabled} aria-label="Attach Files" onClick={() => fileInput.current?.click()}>＋</button>}
      {!ideaMode && <div className="composer-options" role="group" aria-label="Message Settings">
        <button type="button" className="icon-button attach-button" aria-label="Attach Files" title="Attach files or paste a screenshot" disabled={disabled} onClick={() => fileInput.current?.click()}><svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" strokeWidth="1.6"><path d="m8 12 7-7a4 4 0 0 1 6 6L10 22a6 6 0 0 1-8-8L13 3m-8 14 10-10a1.5 1.5 0 0 1 2 2L7 19" /></svg></button>
        <label title="Model"><span className="sr-only">Message Model</span><select aria-label="Message Model" disabled={settingsDisabled || !models.length} value={modelId} onChange={event => { const next = models.find(item => item.id === event.target.value); if (next) setOptions({ ...options, model:next.id, effort:next.defaultReasoningEffort, ...(next.serviceTiers?.some(tier => tier.id === 'priority') ? {} : { fast:false }) }); }}>
          {!modelId && <option value="">Model</option>}{modelId && !model && <option value={modelId}>{modelId}</option>}
          {models.map(item => <option key={item.id} value={item.id}>{item.displayName}</option>)}
        </select></label>
        <label title="Reasoning"><span className="sr-only">Message Reasoning</span><select aria-label="Message Reasoning" disabled={settingsDisabled || !model} value={effort} onChange={event => setOptions({ ...options, effort:event.target.value })}>
          {!effort && <option value="">Reasoning</option>}{effort && !model?.supportedReasoningEfforts.some(item => item.reasoningEffort === effort) && <option value={effort}>{effort}</option>}
          {model?.supportedReasoningEfforts.map(item => <option key={item.reasoningEffort} value={item.reasoningEffort}>{item.reasoningEffort.charAt(0).toUpperCase() + item.reasoningEffort.slice(1)}</option>)}
        </select></label>
        <label title="Speed"><span className="sr-only">Message Speed</span><select aria-label="Message Speed" disabled={settingsDisabled || !model} value={fast ? 'fast' : 'standard'} onChange={event => setOptions({ ...options, fast:event.target.value === 'fast' })}>
          <option value="standard">Standard</option>{(fastAvailable || fast) && <option value="fast" disabled={!fastAvailable}>Fast</option>}
        </select></label>
        {Object.keys(options).length > 0 && <button type="button" className="text-button reset-work-settings" disabled={disabled} title="Restore the current chat settings" onClick={() => setOptions({})}>Reset</button>}
      </div>}
      {ideaMode && (card || !draftColumn) && <span className="subtle">{card ? 'Changes save automatically.' : 'Select a draft card column in Board Settings.'}</span>}
      <button className="primary composer-send" type="submit" disabled={disabled || (!recovery && !text.trim() && !attachments.length)} title={recovery ? 'Check the previous send. Do not send it again.' : ideaMode ? 'Save card: Command + Enter' : active ? 'Queue message after the current run: Command + Enter' : 'Send message: Command + Enter'} aria-label={sending ? 'Sending…' : recovery ? 'Check Send' : ideaMode ? card ? 'Save Card' : 'Create Card' : active ? 'Queue Message' : 'Send Message'}><span aria-hidden="true">{recovery ? '↻' : '↑'}</span></button>
    </div>
    {ideaMode && projectError && <p className="inline-error" role="alert">{projectError} <button className="text-button" type="button" onClick={reloadProjects}>Reload Projects</button></p>}
    {!ideaMode && catalogError && <button className="subtle catalog-retry" type="button" onClick={() => setAttempt(value => value + 1)}>Models unavailable · Retry</button>}
    {recovery && <p className="subtle" role="status">Check the previous send before you send another message.</p>}
  </form>;
}
