import React, { useEffect, useState } from 'react';
import { call } from './bridge';
import { ColumnMark } from './ColumnMark';
import type { ColumnAppearance, ColumnIconCatalog } from './types';

const LABELS: Record<string, string> = { folder: 'Folder', 'currency-dollar': 'Finance', 'graduation-cap': 'Learning', edit: 'Edit', writing: 'Writing', function: 'Code', terminal: 'Terminal', music: 'Music', popcorn: 'Media', customize: 'Tools', palette: 'Design', stethoscope: 'Medicine', health: 'Health', lotus: 'Focus', suitcase: 'Business', 'bar-chart': 'Reports', kettlebell: 'Training', dumbbell: 'Fitness', logs: 'Notes', scale: 'Balance', 'desk-globe': 'Travel', globe: 'World', wrench: 'Maintenance', paw: 'Animals', flask: 'Research', brain: 'Ideas', heart: 'Care', plant: 'Growth', book: 'Book', plane: 'Flight' };
const EMOJI = [['💻','Development'],['📊','Reports'],['📋','Planning'],['💼','Management'],['🎨','Design'],['🧪','Testing'],['🔧','Maintenance'],['📚','Learning'],['📝','Writing'],['💡','Ideas'],['🎯','Goals'],['🚀','Release'],['📌','Pinned'],['📁','Files'],['🔍','Research'],['⚙️','Settings'],['✅','Done'],['🗓️','Schedule'],['🤝','Team'],['💬','Chat'],['🌍','World'],['🏠','Home'],['⭐','Priority'],['🔒','Security']];
const COLORS = [['black','Default'],['blue','Blue'],['green','Green'],['orange','Orange'],['pink','Pink'],['purple','Purple'],['red','Red'],['yellow','Yellow']];
const PREVIEW = { id: 'preview', title: '', kind: null };
export function AppearancePicker({ value, onChange, resetLabel = 'Use Default Icon', defaultPreview }: { value: ColumnAppearance | null; onChange: (value: ColumnAppearance | null) => void; resetLabel?: string; defaultPreview?: React.ReactNode }) {
  const [tab, setTab] = useState<'icon' | 'emoji' | 'git'>(value?.type || 'icon');
  const [query, setQuery] = useState('');
  const [catalog, setCatalog] = useState<ColumnIconCatalog>({ icons: [], git: [] });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true; setLoading(true); setError(false);
    void call<ColumnIconCatalog>('list_column_icons').then(result => { if (active) setCatalog(result); }).catch(() => { if (active) setError(true); }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [attempt]);
  const search = query.trim().toLowerCase();
  const color = value?.color || 'black';
  const icons = catalog.icons.filter(icon => `${LABELS[icon.id] || icon.id} ${icon.id}`.toLowerCase().includes(search));
  const emoji = EMOJI.filter(([symbol, label]) => `${symbol} ${label}`.toLowerCase().includes(search));
  const git = catalog.git.filter(icon => `${icon.label} ${icon.id}`.toLowerCase().includes(search));
  return <section className="appearance-picker" aria-label="Icon Picker">
    <div className="appearance-heading"><span className="control-label">Icon</span><div className="appearance-current" aria-label="Current Icon">{!value && defaultPreview ? defaultPreview : <ColumnMark column={PREVIEW} appearance={value} />}</div><button type="button" className="text-button" onClick={() => onChange(null)} disabled={!value}>{resetLabel}</button></div>
    <div className="appearance-tabs" role="group" aria-label="Icon Category">{([['icon','Icons'],['emoji','Emoji'],['git','Git']] as const).map(([id,label]) => <button type="button" key={id} aria-pressed={tab === id} onClick={() => { setTab(id); setQuery(''); }}>{label}</button>)}</div>
    <label className="field icon-search"><span className="sr-only">Search Icons</span><input type="search" value={query} onChange={event => setQuery(event.target.value)} placeholder="Search icons" /></label>
    {tab !== 'emoji' && loading ? <p className="picker-state" role="status">Loading icons…</p> : tab !== 'emoji' && error ? <div className="picker-state" role="status">Icons are unavailable. <button type="button" className="text-button" onClick={() => setAttempt(n => n + 1)}>Retry</button></div> : <div className={`appearance-grid ${tab === 'git' ? 'appearance-git' : ''}`} role="group" aria-label={`${tab === 'icon' ? 'Codex' : tab === 'emoji' ? 'Emoji' : 'Git'} Icons`}>
      {tab === 'icon' && icons.map(icon => <button type="button" key={icon.id} title={LABELS[icon.id] || icon.id} aria-label={LABELS[icon.id] || icon.id} aria-pressed={value?.type === 'icon' && value.value === icon.id} onClick={() => onChange({ type: 'icon', value: icon.id, color, svg: icon.svg })}><ColumnMark column={PREVIEW} appearance={{ type: 'icon', value: icon.id, color, svg: icon.svg }} /></button>)}
      {tab === 'emoji' && emoji.map(([symbol,label]) => <button type="button" key={symbol} title={label} aria-label={label} aria-pressed={value?.type === 'emoji' && value.value === symbol} onClick={() => onChange({ type: 'emoji', value: symbol })}><span aria-hidden="true">{symbol}</span></button>)}
      {tab === 'git' && git.map(icon => <button type="button" key={icon.id} aria-pressed={value?.type === 'git' && value.value === icon.id} onClick={() => onChange({ type: 'git', value: icon.id, color: icon.color })}><ColumnMark column={PREVIEW} appearance={{ type:'git',value:icon.id,color:icon.color }} /><span>{icon.label}</span></button>)}
      {!(tab === 'icon' ? icons : tab === 'emoji' ? emoji : git).length && <p className="subtle">No matching icons.</p>}
    </div>}
    {tab === 'emoji' && <label className="field custom-emoji">Custom Emoji<input aria-label="Custom Emoji" maxLength={32} placeholder="Paste an emoji" value={value?.type === 'emoji' ? value.value : ''} onChange={event => onChange(event.target.value ? { type:'emoji',value:event.target.value } : null)} /></label>}
    {value?.type === 'icon' && <div className="appearance-colors" role="group" aria-label="Icon Color">{COLORS.map(([id,label]) => <button type="button" key={id} className={`icon-color icon-color-${id}`} title={label} aria-label={label} aria-pressed={color === id} onClick={() => onChange({ ...value, color: id })}><span /></button>)}</div>}
  </section>;
}
