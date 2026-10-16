import React, { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';

type Point = { x: number; y: number };
type Gesture = { root: HTMLElement; id: number; start: Point; pointer: Point; moved: boolean };

export function useBoardSelection(enabled: boolean, scope: string | undefined, select: (ids: string[]) => void) {
  const gesture = useRef<Gesture | null>(null);
  const callback = useRef(select); callback.current = select;
  const suppressClick = useRef(false);
  const [box, setBox] = useState<{ left: number; top: number; width: number; height: number } | null>(null);
  const update = () => {
    const g = gesture.current;
    if (!g) return;
    const bounds = g.root.getBoundingClientRect();
    const x = Math.max(bounds.left, Math.min(bounds.left + g.root.clientWidth, g.pointer.x));
    const y = Math.max(bounds.top, Math.min(bounds.top + g.root.clientHeight, g.pointer.y));
    const end = { x:x - bounds.left + g.root.scrollLeft, y:y - bounds.top + g.root.scrollTop };
    if (!g.moved && Math.hypot(end.x - g.start.x, end.y - g.start.y) < 5) return;
    g.moved = true;
    const left = Math.min(g.start.x, end.x), top = Math.min(g.start.y, end.y);
    const right = Math.max(g.start.x, end.x), bottom = Math.max(g.start.y, end.y);
    const screenLeft = left + bounds.left - g.root.scrollLeft;
    const screenTop = top + bounds.top - g.root.scrollTop;
    const clipLeft = Math.max(screenLeft, bounds.left), clipTop = Math.max(screenTop, bounds.top);
    setBox({ left:clipLeft, top:clipTop, width:Math.max(0, Math.min(right + bounds.left - g.root.scrollLeft, bounds.right) - clipLeft), height:Math.max(0, Math.min(bottom + bounds.top - g.root.scrollTop, bounds.bottom) - clipTop) });
    const ids = Array.from(g.root.querySelectorAll<HTMLElement>('[data-thread]')).filter(card => {
      const rect = card.getBoundingClientRect();
      const cardLeft = rect.left - bounds.left + g.root.scrollLeft;
      const cardTop = rect.top - bounds.top + g.root.scrollTop;
      return rect.width > 0 && rect.height > 0 && cardLeft < right && cardLeft + rect.width > left && cardTop < bottom && cardTop + rect.height > top;
    }).map(card => card.dataset.thread!);
    callback.current(ids);
  };
  const end = () => {
    const g = gesture.current;
    gesture.current = null;
    if (g?.root.hasPointerCapture(g.id)) g.root.releasePointerCapture(g.id);
    if (g) g.root.classList.remove('board-selecting');
    setBox(null);
  };
  useEffect(() => {
    let frame = 0;
    const tick = () => {
      const g = gesture.current;
      if (g?.moved) {
        const bounds = g.root.getBoundingClientRect();
        const speed = (p: number, low: number, high: number) => p < low + 28 ? -10 : p > high - 28 ? 10 : 0;
        g.root.scrollBy(speed(g.pointer.x, bounds.left, bounds.right), speed(g.pointer.y, bounds.top, bounds.bottom));
        update();
      }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape' && gesture.current) { event.preventDefault(); callback.current([]); end(); } };
    const cancel = () => { if (gesture.current) { callback.current([]); end(); } };
    window.addEventListener('keydown', escape);
    window.addEventListener('blur', cancel);
    return () => { cancelAnimationFrame(frame); window.removeEventListener('keydown', escape); window.removeEventListener('blur', cancel); end(); };
  }, [scope, enabled]);
  return {
    selectionBox:box ? createPortal(<div className="board-selection-box" aria-hidden="true" style={box} />, document.body) : null,
    onPointerDown:(event: React.PointerEvent<HTMLElement>) => {
      if (!enabled || event.button !== 0 || !event.isPrimary || !(event.target instanceof Element) || event.target.closest('.chat-card,.column-header,button,a,input,textarea,select,[contenteditable],dialog')) return;
      // Portal events can reach the board from controls outside its DOM.
      if (!event.currentTarget.contains(event.target)) return;
      const root = event.currentTarget, bounds = root.getBoundingClientRect();
      if (event.clientX >= bounds.left + root.clientWidth || event.clientY >= bounds.top + root.clientHeight) return;
      suppressClick.current = false;
      callback.current([]);
      event.preventDefault(); root.focus({ preventScroll:true }); root.setPointerCapture(event.pointerId);
      root.classList.add('board-selecting');
      gesture.current = { root, id:event.pointerId, start:{ x:event.clientX - bounds.left + root.scrollLeft, y:event.clientY - bounds.top + root.scrollTop }, pointer:{ x:event.clientX, y:event.clientY }, moved:false };
    },
    onPointerMove:(event: React.PointerEvent<HTMLElement>) => { if (gesture.current?.id === event.pointerId) { gesture.current.pointer = { x:event.clientX, y:event.clientY }; update(); } },
    onPointerUp:(event: React.PointerEvent<HTMLElement>) => { if (gesture.current?.id === event.pointerId) { update(); suppressClick.current = gesture.current.moved; end(); } },
    onPointerCancel:() => { if (gesture.current) { callback.current([]); end(); } },
    onLostPointerCapture:() => { if (gesture.current) end(); },
    onClickCapture:(event: React.MouseEvent<HTMLElement>) => { if (suppressClick.current) { suppressClick.current = false; event.preventDefault(); event.stopPropagation(); } },
  };
}
