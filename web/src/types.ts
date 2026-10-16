export type ColumnKind = 'not_started' | 'in_progress' | 'completed' | 'closed';
export type ColumnAppearance = { type: 'icon' | 'emoji' | 'git'; value: string; color?: string | null; svg?: string };
export type Column = { id: string; title: string; kind: ColumnKind | null; appearance?: ColumnAppearance | null; hidden?: boolean };
export type ColumnIconCatalog = { icons: { id: string; svg: string }[]; git: { id: string; label: string; color: string }[] };
export type Settings = { draft_model?: string; draft_effort?: string; model: string; effort: string; auto_move: boolean; fast: boolean; language?: string; idea_column_id?: string | null; running_column_id?: string | null; completed_column_id?: string | null };
export type RunStatuses = { board_id: string; checked_at: string; card_order?: string[]; cards: Pick<Card, 'thread_id' | 'run' | 'needs_input' | 'column_id'>[] };
export type Model = {
  id: string;
  displayName: string;
  serviceTiers?: { id: string; name: string }[];
  defaultReasoningEffort: string;
  supportedReasoningEfforts: { reasoningEffort: string; description?: string }[];
};
export type Card = {
  origin_idea_id?: string;
  initial_context?: string;
  attachments?: import('./WorkComposer').Attachment[];
  idea?: Idea;
  pending_send?: SendReceipt;
  thread_id: string;
  title: string;
  appearance?: ColumnAppearance | null;
  project: string;
  seen_turn_id?: string | null;
  needs_input?: boolean;
  pull_requests?: { url:string; state:string; checks:string; label:string; svg?:string }[];
  work_settings?: { model?: string; effort?: string; service_tier?: string };
  project_appearance?: { color: string | null; marker: { kind: 'icon' | 'emoji'; icon?: string; emoji?: string }; svg?: string } | null;
  url: string;
  column_id: string;
  color: number;
  run: { status: string; turn_id: string | null; observed_at: string | null; started_at?: string | null; source: string; live_verified: boolean };
  goal: { available: boolean; goal: null | { status: string; objective: string; [key: string]: unknown } };
  summary: null | { context: string; last_run: string; model: string; effort: string; created_at: string; source_turn_id: string | null; source_has_context?: boolean };
  generation: { running: boolean; queued?: boolean; current?: boolean; error: string | null };
  error?: string | null;
};
export type Idea = { attachments: import('./WorkComposer').Attachment[]; id: string; text: string; project_id: string | null; revision: number; state: string; source_thread_id: string | null; error: string | null };
export type SendReceipt = { id: string; thread_id: string; state: 'prepared' | 'preparing' | 'sending' | 'uncertain' | 'queued' | 'failed' | 'cancelled'; text: string; attachment_key: string; queue_id: string | null; error: string | null };
export type IdeaDraft = Pick<Idea, 'text' | 'project_id' | 'revision' | 'attachments'>;
export type ProjectChoice = { id: string; name: string; roots: string[]; appearance: Card['project_appearance'] };
export type BoardInfo = { id: string; title: string; appearance?: ColumnAppearance | null };
export type AutoAdd = { mode: 'off' | 'project' | 'all'; project_id: string | null; error?: string | null };
export type Board = { board_id: string; boards: BoardInfo[]; cards: Card[]; columns: Column[]; columns_locked?: boolean; compact_cards?: boolean; auto_add?: AutoAdd; settings: Settings; checked_at: string; created_idea_id?: string; started_idea?: { idea_id:string; thread_id:string; queue_id?:string; needs_open?:boolean }; addition?: { added: number; existing: number; unavailable: number }; sent?: { submission_id: string; thread_id: string; queue_id: string | null; status: 'queued'; needs_open: boolean } };
export type ChatChoice = Pick<Card, 'thread_id' | 'title' | 'project' | 'project_appearance'> & { project_id: string; selected: boolean };
export const DEFAULT_SETTINGS: Settings = { model: 'gpt-6-luna', effort: 'low', auto_move: true, fast: true };
export const DEFAULT_COLUMNS: Column[] = [
  { id: 'not_started', title: 'Inbox', kind: 'not_started' },
  { id: 'in_progress', title: 'In Progress', kind: 'in_progress' },
  { id: 'completed', title: 'Done', kind: 'completed' },
  { id: 'closed', title: 'Closed', kind: 'closed' },
];
