import React, { useEffect, useRef, useState } from 'react';

export function ToolbarMenu({ label, children, disabled = false, split = false, indicator = false, triggerContent }: { label: string; children: React.ReactNode; disabled?: boolean; split?: boolean; indicator?: boolean; triggerContent?: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const items = () => Array.from(root.current?.querySelectorAll<HTMLButtonElement>('[role^="menuitem"]:not(:disabled)') || []);
  useEffect(() => {
    if (!open) return;
    items()[0]?.focus();
    const outside = (event: PointerEvent) => { if (!root.current?.contains(event.target as Node)) setOpen(false); };
    const focus = (event: FocusEvent) => { if (!root.current?.contains(event.target as Node)) setOpen(false); };
    document.addEventListener('pointerdown', outside);
    document.addEventListener('focusin', focus);
    return () => { document.removeEventListener('pointerdown', outside); document.removeEventListener('focusin', focus); };
  }, [open]);
  useEffect(() => { if (disabled) setOpen(false); }, [disabled]);
  return <div className="toolbar-menu" ref={root}>
    <button ref={trigger} className={split ? 'primary split-trigger' : 'view-trigger'} aria-label={label} aria-haspopup="menu" aria-expanded={open} disabled={disabled} onClick={() => setOpen(value => !value)} onKeyDown={event => {
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') { event.preventDefault(); if (!open) setOpen(true); else items()[event.key === 'ArrowDown' ? 0 : items().length - 1]?.focus(); }
    }}>
      {!split && (triggerContent || <><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" aria-hidden="true"><path d="M4 6h16M4 12h16M4 18h16M9 4v4M15 10v4M11 16v4" /></svg><span>View</span>{indicator && <span className="menu-indicator" />}</>)}
      <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true"><path d="m4 6 4 4 4-4" /></svg>
    </button>
    {open && <div className="toolbar-popover" role="menu" aria-label={label} onClick={event => {
      if (!(event.target instanceof Element) || !event.target.closest('[role^="menuitem"]:not(:disabled)')) return;
      // Return focus before an action opens a dialog.
      trigger.current?.focus(); setOpen(false);
    }} onKeyDown={event => {
      if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); setOpen(false); trigger.current?.focus(); return; }
      const list = items(); const index = list.indexOf(document.activeElement as HTMLButtonElement);
      if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) {
        event.preventDefault(); const next = event.key === 'Home' ? 0 : event.key === 'End' ? list.length - 1 : (index + (event.key === 'ArrowDown' ? 1 : -1) + list.length) % list.length;
        list[next]?.focus();
      }
      if (event.key === 'Tab') { setOpen(false); trigger.current?.focus(); }
    }}>{children}</div>}
  </div>;
}
