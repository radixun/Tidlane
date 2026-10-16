import { useEffect, useState } from 'react';
import { call } from './bridge';
import { ProjectMark } from './ProjectMark';
import type { ChatChoice } from './types';

export function ChatPicker({ boardId, selected, busy, add }: { boardId: string; selected: string[]; busy: boolean; add: (ids: string[]) => void }) {
  const [chats, setChats] = useState<ChatChoice[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);
  const [retry, setRetry] = useState(0);
  const [search, setSearch] = useState('');
  const [project, setProject] = useState('');
  const [limit, setLimit] = useState(100);
  const [chosen, setChosen] = useState<string[]>([]);
  useEffect(() => {
    let active = true;
    setLoading(true); setError(false);
    void call<{ chats: ChatChoice[] }>('list_chats', { board_id:boardId }).then(result => {
      if (active) setChats(result.chats);
    }).catch(() => { if (active) setError(true); }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [retry, boardId]);
  const projects = Array.from(new Map(chats.map(chat => [chat.project_id, chat])).values()).sort((a,b) => a.project.localeCompare(b.project, 'ru'));
  const query = search.trim().toLocaleLowerCase('ru');
  const filtered = chats.filter(chat => (!project || chat.project_id === project) && (!query || `${chat.title} ${chat.project}`.toLocaleLowerCase('ru').includes(query)));
  const visible = filtered.slice(0, limit);
  const groups = Array.from(new Set(visible.map(chat => chat.project_id)));
  const chosenIds = chosen.filter(id => !selected.includes(id));
  return <div className="chat-picker">
    <div className="picker-filters"><label className="field">Search<input data-initial-focus type="search" placeholder="Search chats or projects" value={search} onChange={event => { setSearch(event.target.value); setLimit(100); }} /></label><label className="field">Project<select value={project} onChange={event => { setProject(event.target.value); setLimit(100); }}><option value="">All Projects</option>{projects.map(item => <option key={item.project_id} value={item.project_id}>{item.project}</option>)}</select></label></div>
    {loading ? <p className="picker-state" role="status">Loading chats…</p> : error ? <div className="picker-state" role="alert"><p>Cannot load chats.</p><button className="quiet-button" onClick={() => setRetry(value => value + 1)}>Retry</button></div> : filtered.length === 0 ? <p className="picker-state" role="status">{chats.length ? 'No matching chats. Change the search or project.' : 'No local chats are available.'}</p> : <>
      <div className="picker-list" role="region" aria-label="Codex Chats" tabIndex={0}>{groups.map(id => {
        const items = visible.filter(chat => chat.project_id === id);
        return <section className="picker-group" key={id} aria-labelledby={`picker-project-${id}`}><h3 id={`picker-project-${id}`}><ProjectMark appearance={items[0].project_appearance} />{items[0].project}</h3>{items.map(chat => {
          const added = selected.includes(chat.thread_id);
          return <label className={`picker-chat ${added ? 'picker-chat-added' : ''}`} key={chat.thread_id}><input type="checkbox" disabled={busy || added} checked={added || chosenIds.includes(chat.thread_id)} onChange={event => setChosen(previous => event.target.checked ? [...previous,chat.thread_id] : previous.filter(id => id !== chat.thread_id))} /><span>{chat.title}</span>{added && <small>On This Board</small>}</label>;
        })}</section>;
      })}</div>
      <div className="picker-selection"><span>Found: {filtered.length}</span><button className="text-button" disabled={busy} onClick={() => setChosen(previous => Array.from(new Set([...previous,...filtered.filter(chat => !selected.includes(chat.thread_id)).map(chat => chat.thread_id)])))}>Select All Results</button>{filtered.length > limit && <button className="text-button" onClick={() => setLimit(value => value + 100)}>Show More</button>}</div>
    </>}
    <footer className="picker-footer"><span aria-live="polite">Selected: {chosenIds.length}</span><div className="picker-submit">{chosenIds.length > 0 && <button className="text-button" disabled={busy} onClick={() => setChosen([])}>Clear Selection</button>}<button className="primary" disabled={busy || loading || error || chosenIds.length === 0} onClick={() => add(chosenIds)}>{busy ? 'Adding…' : `Add Selected (${chosenIds.length})`}</button></div></footer>
  </div>;
}
