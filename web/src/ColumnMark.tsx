import { Mark } from './Marks';
import { ProjectMark } from './ProjectMark';
import type { Column, ColumnAppearance } from './types';

export function ColumnMark({ column, appearance = column.appearance }: { column: Column; appearance?: ColumnAppearance | null }) {
  if (!appearance) return <span className={`stage stage-${column.kind || 'custom'}`} aria-hidden="true"><Mark name={column.kind === 'completed' ? 'CircleCheck' : column.kind === 'closed' ? 'Archive' : column.kind === 'in_progress' ? 'CircleDot' : 'CircleDashed'} /></span>;
  if (appearance.type !== 'git') return <ProjectMark appearance={{ color: appearance.color || null, marker: appearance.type === 'emoji' ? { kind: 'emoji', emoji: appearance.value } : { kind: 'icon', icon: appearance.value }, svg: appearance.svg }} />;
  const state = appearance.value || 'open';
  const merged = state.includes('merged');
  const closed = state.includes('closed') || state.includes('rejected');
  const draft = state.includes('draft');
  const frozen = state.includes('frozen');
  if (state === 'issue' || state === 'commit' || state === 'branch') return <span className={`column-git git-${state}`} aria-hidden="true"><svg viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round">{state === 'issue' ? <><circle cx="8" cy="8" r="6" /><path d="M8 4.5v4m0 2.5v.1" /></> : state === 'commit' ? <><circle cx="8" cy="8" r="3" /><path d="M1 8h4m6 0h4" /></> : <><circle cx="4" cy="3" r="1.6" /><circle cx="4" cy="13" r="1.6" /><circle cx="12" cy="3" r="1.6" /><path d="M4 4.6v6.8M12 4.6v1c0 3-8 1-8 5.8" /></>}</svg></span>;
  return <span className={`column-git git-${merged ? 'merged' : closed ? 'closed' : draft ? 'draft' : frozen ? 'frozen' : 'open'}`} aria-hidden="true"><svg viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round"><circle cx="4" cy="3" r="1.6" /><circle cx="4" cy="13" r="1.6" /><path d="M4 4.6v6.8" />{merged ? <><circle cx="12" cy="3" r="1.6" /><path d="M12 4.6v1.8c0 3.6-8 2-8 5" /></> : closed ? <path d="m9 2 5 5m0-5L9 7M12 8v5" /> : frozen ? <><path d="M12 2v6m-3-4.5L15 6.5m0-3L9 6.5M12 9v4" /></> : <><circle cx="12" cy="13" r="1.6" /><path strokeDasharray={draft ? '1.5 2' : undefined} d="M12 11.4V6a3 3 0 0 0-3-3H8m2-2L8 3l2 2" /></>}</svg></span>;
}
