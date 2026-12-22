import { Mark } from './Marks';
import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { ProjectMark } from './ProjectMark';
import { createPortal } from 'react-dom';
import type { ProjectChoice } from './types';

export function ProjectPicker({ label, value, projects, disabled, onChange }: {
  label: string; value: string | null; projects: ProjectChoice[]; disabled: boolean; onChange: (id: string | null) => void;
}) {
  const id = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const popup = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [position, setPosition] = useState<{ left:number; top?:number; bottom?:number; width:number; maxHeight:number }>({ left:0, top:0, width:0, maxHeight:300 });
  const search = useRef({ text:'', time:0 });
  const options = [{ id:'', name:'No Project' }, ...(value && !projects.some(project => project.id === value) ? [{ id:value, name:'Project Unavailable' }] : []), ...projects];
  const selected = Math.max(0, options.findIndex(option => option.id === (value || '')));
  const show = () => { setActive(selected); setOpen(true); };
  const close = () => { setOpen(false); trigger.current?.focus(); };
  const choose = (index: number) => { onChange(options[index].id || null); close(); };
  useEffect(() => { if (disabled) setOpen(false); }, [disabled]);
  useLayoutEffect(() => {
    if (!open || !trigger.current) return;
    const rect = trigger.current.getBoundingClientRect();
    const below = window.innerHeight - rect.bottom - 12;
    const above = rect.top - 12;
    const height = Math.min(300, Math.max(below, above));
    const down = below >= Math.min(300, options.length * 36 + 12) || below >= above;
    const width = Math.min(Math.max(rect.width, 220), window.innerWidth - 16);
    setPosition({ left:Math.max(8, Math.min(rect.left, window.innerWidth - width - 8)), ...(down ? { top:rect.bottom + 4 } : { bottom:window.innerHeight - rect.top + 4 }), width, maxHeight:down ? Math.min(300, below) : height });
    const dismiss = (event: Event) => {
      if (event.target instanceof Node && (popup.current?.contains(event.target) || trigger.current?.contains(event.target))) return;
      setOpen(false);
    };
    const resize = () => setOpen(false);
    document.addEventListener('pointerdown', dismiss, true);
    document.addEventListener('focusin', dismiss);
    document.addEventListener('scroll', dismiss, true);
    window.addEventListener('resize', resize);
    return () => {
      document.removeEventListener('pointerdown', dismiss, true);
      document.removeEventListener('focusin', dismiss);
      document.removeEventListener('scroll', dismiss, true);
      window.removeEventListener('resize', resize);
    };
  }, [open, options.length]);
  useEffect(() => {
    const menu = popup.current;
    const item = menu?.querySelector<HTMLElement>(`[data-index="${active}"]`);
    if (open && menu && item) {
      if (item.offsetTop < menu.scrollTop) menu.scrollTop = item.offsetTop;
      else if (item.offsetTop + item.offsetHeight > menu.scrollTop + menu.clientHeight) menu.scrollTop = item.offsetTop + item.offsetHeight - menu.clientHeight;
    }
  }, [active, open, position]);
  return <>
    <button ref={trigger} type="button" className="project-picker-trigger" role="combobox" aria-label={label} aria-haspopup="listbox" aria-expanded={open} aria-controls={open ? id : undefined} aria-activedescendant={open ? `${id}-${active}` : undefined} disabled={disabled} onClick={() => open ? setOpen(false) : show()} onKeyDown={event => {
      if (['ArrowDown','ArrowUp','Home','End'].includes(event.key)) {
        event.preventDefault();
        if (!open) show();
        else setActive(index => event.key === 'Home' ? 0 : event.key === 'End' ? options.length - 1 : Math.max(0, Math.min(options.length - 1, index + (event.key === 'ArrowDown' ? 1 : -1))));
      } else if (event.key === 'Escape' && open) { event.preventDefault(); event.stopPropagation(); close(); }
      else if (['Enter',' '].includes(event.key)) { event.preventDefault(); if (open) choose(active); else show(); }
      else if (event.key === 'Tab') setOpen(false);
      else if (event.key.length === 1 && !event.metaKey && !event.ctrlKey && !event.altKey) {
        event.preventDefault();
        const now = Date.now();
        search.current = { text:(now - search.current.time < 700 ? search.current.text : '') + event.key.toLowerCase(), time:now };
        const match = options.findIndex(option => option.name.toLowerCase().startsWith(search.current.text));
        if (!open) show();
        if (match >= 0) setActive(match);
      }
    }}><span>{options[selected].name}</span><svg width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.4" aria-hidden="true"><path d="m2 4 4 4 4-4" /></svg></button>
    {open && createPortal(<div ref={popup} id={id} className="project-picker-popup" role="listbox" aria-label={label} style={position} onClick={event => event.stopPropagation()} onPointerDown={event => { if (event.target instanceof Element && event.target.closest('[role="option"]')) event.preventDefault(); }}>
      {options.map((option,index) => <div key={option.id} id={`${id}-${index}`} data-index={index} role="option" aria-selected={index === selected} className={`project-picker-option ${index === active ? 'is-active' : ''}`} onPointerMove={() => setActive(index)} onClick={() => choose(index)}>{option.id && <ProjectMark appearance={projects.find(p => p.id === option.id)?.appearance} />}<span>{option.name}</span>{index === selected && <Mark name="Check" />}</div>)}
    </div>, document.body)}
  </>;
}
