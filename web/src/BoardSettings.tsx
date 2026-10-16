import { useEffect, useState } from 'react';
import { APP_VERSION, call } from './bridge';
import type { AutoAdd, Column, Model, ProjectChoice, Settings } from './types';

export function BoardSettings({ settings, columns, config, projects, projectError, reloadProjects, busy, save }: {
  settings: Settings; columns: Column[]; config: AutoAdd; projects: ProjectChoice[];
  projectError: string; reloadProjects: () => void; busy: boolean;
  save: (settings: Settings, autoAdd: AutoAdd) => Promise<void>;
}) {
  const [tab, setTab] = useState<'board' | 'summaries'>('board');
  const [draft, setDraft] = useState(settings);
  const [autoAdd, setAutoAdd] = useState(config);
  const [models, setModels] = useState<Model[]>([]);
  const [catalogState, setCatalogState] = useState<'loading' | 'ready' | 'error'>('loading');
  useEffect(() => {
    let active = true;
    void call<{ models: Model[] }>('list_models').then(value => { if (active) { setModels(value.models); setCatalogState('ready'); } }).catch(() => { if (active) setCatalogState('error'); });
    return () => { active = false; };
  }, []);
  const currentModel = models.find(item => item.id === draft.model);
  const draftModel = models.find(item => item.id === draft.draft_model);
  const draftEfforts = draftModel?.supportedReasoningEfforts.map(item => item.reasoningEffort) ?? [];
  const efforts = currentModel?.supportedReasoningEfforts.map(item => item.reasoningEffort) ?? [draft.effort];
  return <form className="board-settings" onSubmit={event => { event.preventDefault(); void save(draft, { mode:autoAdd.mode, project_id:autoAdd.mode === 'project' ? autoAdd.project_id : null }); }}>
    <div className="settings-tabs" role="group" aria-label="Settings Sections">
      <button type="button" data-initial-focus aria-pressed={tab === 'board'} onClick={() => setTab('board')}>This Board</button>
      <button type="button" aria-pressed={tab === 'summaries'} onClick={() => setTab('summaries')}>Summaries</button>
    </div>
    <fieldset disabled={busy} className="settings-panel">
      {tab === 'board' ? <>
        <label className="field">Draft Chat Model<select value={draft.draft_model || ''} onChange={event => {
          const next = models.find(item => item.id === event.target.value);
          setDraft({ ...draft, draft_model:next?.id || '', draft_effort:next?.defaultReasoningEffort || '' });
        }}>
          <option value="">Codex Default</option>
          {draft.draft_model && !draftModel && <option value={draft.draft_model}>{draft.draft_model} (Unavailable)</option>}
          {models.map(item => <option key={item.id} value={item.id}>{item.displayName || item.id}</option>)}
        </select></label>
        {draft.draft_model && <label className="field">Draft Chat Reasoning<select value={draft.draft_effort || ''} onChange={event => setDraft({ ...draft, draft_effort:event.target.value })}>
          {Array.from(new Set([...draftEfforts, draft.draft_effort || ''])).map(item => <option key={item} value={item}>{item}</option>)}
        </select></label>}
        <p className="subtle">Use these settings when a draft card moves to In Progress and starts a new chat. This setting applies to this board.</p>
        {catalogState === 'loading' && <p className="subtle">Loading models…</p>}
        {catalogState === 'error' && <p className="inline-error" role="status">Models are unavailable. Saved settings remain in use.</p>}

        <label className="field">Add New Chats<select value={autoAdd.mode} onChange={event => setAutoAdd({ ...autoAdd, mode:event.target.value as AutoAdd['mode'] })}>
          <option value="off">Off</option><option value="project">From One Project</option><option value="all">All New Local Chats</option>
        </select></label>
        {autoAdd.mode === 'project' && <label className="field">Project<select value={autoAdd.project_id || ''} onChange={event => setAutoAdd({ ...autoAdd, project_id:event.target.value || null })} required>
          <option value="">Select a Project</option>
          {autoAdd.project_id && !projects.some(project => project.id === autoAdd.project_id) && <option value={autoAdd.project_id}>Saved Project (Unavailable)</option>}
          {projects.map(project => <option key={project.id} value={project.id}>{project.name}</option>)}
        </select></label>}
        {autoAdd.mode === 'project' && projectError && <p className="inline-error" role="status">{projectError} <button type="button" className="text-button" onClick={reloadProjects}>Retry</button></p>}
        <p className="subtle">Add only new local chats created after this setting is saved. Existing chats and removed cards stay unchanged.</p>
        {config.error && <p className="inline-error" role="status">Automatic additions failed. The plugin will retry. {config.error}</p>}
        <label className="toggle-row"><span><strong>Move Cards by Run Status</strong><small>Enable movement on all boards. Destinations below apply to this board.</small></span><input type="checkbox" role="switch" checked={draft.auto_move} onChange={event => setDraft({ ...draft, auto_move:event.target.checked })} /></label>
        <div className="movement-fields">
          {([['running_column_id','When Work Starts, Move to'],['completed_column_id','When Work Finishes, Move to']] as const).map(([key,label]) => <label className="field" key={key}>{label}<select disabled={!draft.auto_move} value={draft[key] || ''} onChange={event => setDraft({ ...draft, [key]:event.target.value || null })}><option value="">Do Not Move</option>{columns.map(column => <option key={column.id} value={column.id}>{column.title}{column.hidden ? ' (hidden)' : ''}</option>)}</select></label>)}
        <label className="field">Create Draft Cards in<select value={draft.idea_column_id || ''} onChange={event => setDraft({ ...draft, idea_column_id:event.target.value || null })}>
          <option value="">Do Not Create</option>
          {columns.map(column => <option key={column.id} value={column.id}>{column.title}{column.hidden ? ' (hidden)' : ''}</option>)}
        </select></label>
        <p className="subtle draft-column-help">Show Add Card in this column. Save new plans here from the work input.</p>
        </div>
      </> : <>
        <p className="dialog-note">Summary settings apply to all boards.</p>
        <label className="field">Model<select value={draft.model} onChange={event => {
          const next = models.find(item => item.id === event.target.value);
          if (!next) return;
          const supported = next.supportedReasoningEfforts.map(item => item.reasoningEffort);
          setDraft({ ...draft, model:next.id, effort:supported.includes(draft.effort) ? draft.effort : supported.includes('low') ? 'low' : next.defaultReasoningEffort });
        }}>
          {!currentModel && <option value={draft.model}>{draft.model}</option>}
          {models.map(item => <option key={item.id} value={item.id}>{item.displayName || item.id}</option>)}
        </select></label>
        <label className="field">Summary Language<select value={draft.language || 'en'} onChange={event => setDraft({ ...draft, language:event.target.value })}>{[['en','English'],['ru','Russian'],['de','German'],['fr','French'],['es','Spanish'],['it','Italian'],['pt','Portuguese'],['zh','Chinese'],['ja','Japanese']].map(([id,name]) => <option key={id} value={id}>{name}</option>)}</select></label>
        <label className="field">Reasoning<select value={draft.effort} onChange={event => setDraft({ ...draft, effort:event.target.value })}>
          {Array.from(new Set([...efforts, draft.effort])).map(item => <option key={item} value={item}>{item}</option>)}
        </select></label>
        {catalogState === 'loading' && <p className="subtle">Loading models…</p>}
        {catalogState === 'error' && <p className="inline-error" role="status">Models are unavailable. Saved settings remain in use.</p>}
        <label className="toggle-row"><span><strong>Fast Summaries</strong><small>Faster summaries use more account allowance.</small></span><input type="checkbox" role="switch" checked={draft.fast !== false} onChange={event => setDraft({ ...draft, fast:event.target.checked })} /></label>
      </>}
    </fieldset>
    <footer className="dialog-actions"><span className="settings-version">Version {APP_VERSION}</span><button className="primary" disabled={busy || (autoAdd.mode === 'project' && !autoAdd.project_id)} type="submit">{busy ? 'Saving…' : 'Save Settings'}</button></footer>
  </form>;
}
