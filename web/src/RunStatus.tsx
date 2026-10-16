const RUNS: Record<string, string> = { not_started: 'Inbox', in_progress: 'In Progress', completed: 'Done', interrupted: 'Stopped', failed: 'Error', unknown: 'Unknown' };


export function RunStatus({ status }: { status: string }) {
  return <span className={`run-status run-${status}`} role="img" aria-label={RUNS[status] || 'Unknown'} title={RUNS[status] || 'Unknown'} tabIndex={0}>
    <svg className={status === 'in_progress' ? 'run-spinner' : undefined} width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.4" aria-hidden="true">
      <circle cx="10" cy="10" r="7.4" opacity={status === 'in_progress' ? 0.2 : 1} />
      {status === 'in_progress' ? <path d="M10 2.6a7.4 7.4 0 0 1 7.4 7.4" strokeWidth="2" strokeLinecap="round" /> : status === 'interrupted' ? <path d="M8 6.5v7m4-7v7" /> : status === 'failed' ? <path d="M10 5.5v5.5m0 2v1" /> : <path d="M7.5 7a2.5 2.5 0 0 1 5 0c0 2-2.5 2-2.5 4m0 2v1" />}
    </svg>
  </span>;
}

