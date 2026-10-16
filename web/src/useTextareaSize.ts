import { useLayoutEffect, type RefObject } from 'react';

export function useTextareaSize(ref: RefObject<HTMLTextAreaElement | null>, text: string, minimum: number, maximum = Infinity, active = true) {
  useLayoutEffect(() => {
    const input = ref.current;
    if (!input) return;
    const resize = () => {
      input.style.height = '0px';
      input.style.height = `${text ? Math.min(maximum, Math.max(minimum, input.scrollHeight)) : minimum}px`;
    };
    resize();
    let width = input.getBoundingClientRect().width;
    const observer = new ResizeObserver(() => {
      const next = input.getBoundingClientRect().width;
      if (next === width) return;
      width = next;
      resize();
    });
    observer.observe(input);
    let active = true;
    void document.fonts.ready.then(() => { if (active) resize(); });
    return () => { active = false; observer.disconnect(); };
  }, [ref, text, minimum, maximum, active]);
}
