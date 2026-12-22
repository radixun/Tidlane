import React, { Component, createRef } from 'react';
import type { Board } from './types';

type Props = React.ComponentPropsWithoutRef<'section'> & { board: Board | null; busy: boolean };
type Box = { left: number; top: number; right: number; bottom: number; width: number; height: number };
type Part = { box: Box; html: string; node: HTMLElement };
type Position = { box: Box; column: string; parts: Map<string, Part> };
type Focus = { element: HTMLElement; id: string; path: number[]; start?: number | null; end?: number | null };
type Snapshot = { positions: Map<string, Position>; viewport: Box; left: number; top: number; focus: Focus | null };
type Flight = { animation: Animation; element: HTMLElement; zIndex: string; cleanup?: () => void };
type Drop = { id: string; left: number; top: number };

const selector = '.chat-card[data-thread]';
const easing = 'cubic-bezier(0.2, 0, 0, 1)';
const structure = (board: Board | null) => board ? JSON.stringify([board.board_id, board.compact_cards, board.columns.map(c => [c.id, !!c.hidden])]) : '';
const presentation = (board: Board | null) => board ? JSON.stringify(board.cards.map(card => [card.thread_id, card.column_id, card.title, card.project, card.project_appearance, card.summary, card.initial_context, card.goal, card.attachments, card.run.status, card.needs_input, card.pull_requests, card.generation, card.idea?.state, card.idea?.text, card.idea?.attachments])) : '';
const duration = 320;
const visible = (box: Box, viewport: Box) => box.width > 0 && box.height > 0 && box.right > viewport.left && box.left < viewport.right && box.bottom > viewport.top && box.top < viewport.bottom;

// Capture the old DOM before React moves cards to different column parents.
export class CardMotion extends Component<Props, Record<string, never>, Snapshot | null> {
  private root = createRef<HTMLElement>();
  private flights = new Map<string, Flight>();
  private media: MediaQueryList | null = null;
  private drag: { id: string; x: number; y: number } | null = null;
  private drop: Drop | null = null;

  componentDidMount() {
    this.media = window.matchMedia('(prefers-reduced-motion: reduce)');
    this.media.addEventListener('change', this.cancel);
    this.root.current?.addEventListener('scroll', this.cancel, { passive: true });
    window.addEventListener('resize', this.cancel);
    document.addEventListener('visibilitychange', this.cancel);
  }

  componentWillUnmount() {
    this.cancel();
    this.media?.removeEventListener('change', this.cancel);
    this.root.current?.removeEventListener('scroll', this.cancel);
    window.removeEventListener('resize', this.cancel);
    document.removeEventListener('visibilitychange', this.cancel);
  }

  private cards = () => Array.from(this.root.current?.querySelectorAll<HTMLElement>(selector) || []);

  private focusSnapshot(): Focus | null {
    const element = document.activeElement;
    if (!(element instanceof HTMLElement)) return null;
    const card = element.closest<HTMLElement>(selector);
    if (!card || !this.root.current?.contains(card)) return null;
    const path: number[] = [];
    let child: Element = element;
    while (child !== card && child.parentElement) {
      path.unshift(Array.from(child.parentElement.children).indexOf(child));
      child = child.parentElement;
    }
    const range = element instanceof HTMLTextAreaElement || element instanceof HTMLInputElement ? { start: element.selectionStart, end: element.selectionEnd } : {};
    return { element, id: card.dataset.thread!, path, ...range };
  }

  getSnapshotBeforeUpdate(previous: Props): Snapshot | null {
    if (!previous.board || !this.props.board || structure(previous.board) !== structure(this.props.board) || this.drag || presentation(previous.board) === presentation(this.props.board)) return null;
    const root = this.root.current!;
    return {
      positions: new Map(this.cards().map(element => [element.dataset.thread!, { box: element.getBoundingClientRect(), column: element.closest<HTMLElement>('[data-column]')!.dataset.column!, parts: new Map(Array.from(element.querySelectorAll<HTMLElement>('[data-card-part]')).map(part => [part.dataset.cardPart!, { box:part.getBoundingClientRect(), html:part.innerHTML, node:part.cloneNode(true) as HTMLElement }])) }])),
      viewport: root.getBoundingClientRect(), left: root.scrollLeft, top: root.scrollTop, focus: this.focusSnapshot(),
    };
  }

  componentDidUpdate(previous: Props, _state: Record<string, never>, snapshot: Snapshot | null) {
    if (structure(previous.board) !== structure(this.props.board)) {
      this.cancel(); this.drop = null;
      return;
    }
    if (!snapshot) {
      if (previous.busy && !this.props.busy) this.drop = null;
      return;
    }
    // Old rectangles include any unfinished animation. Start the next move there.
    this.cancel();
    const root = this.root.current!;
    const viewport = root.getBoundingClientRect();
    const started = this.props.board?.started_idea;
    const previousId = (id: string) => {
      if (snapshot.positions.has(id)) return id;
      return this.props.board?.cards.find(card => card.thread_id === id)?.origin_idea_id || (started?.thread_id === id ? started.idea_id : id);
    };
    const cards = this.cards();
    const focus = snapshot.focus;
    if (focus && !focus.element.isConnected && document.activeElement === document.body) {
      const card = cards.find(element => previousId(element.dataset.thread!) === focus.id);
      if (card) {
        let target: Element | undefined = card;
        for (const index of focus.path) target = target?.children[index];
        const sameControl = target instanceof HTMLElement && target.tagName === focus.element.tagName && target.getAttribute('aria-label') === focus.element.getAttribute('aria-label');
        const destination = sameControl ? target as HTMLElement : card;
        destination.focus({ preventScroll: true });
        if (sameControl && (destination instanceof HTMLTextAreaElement || destination instanceof HTMLInputElement) && focus.start != null && focus.end != null) destination.setSelectionRange(focus.start, focus.end);
      }
    }
    // The editor can change height when a draft becomes a chat.
    // Keep the transition if the board origin and column widths stay fixed.
    if (this.media?.matches || document.hidden || typeof root.animate !== 'function' || root.scrollLeft !== snapshot.left || root.scrollTop !== snapshot.top || Math.abs(viewport.width - snapshot.viewport.width) > 1 || Math.abs(viewport.top - snapshot.viewport.top) > 1 || Math.abs(viewport.left - snapshot.viewport.left) > 1) {
      this.drop = null;
      return;
    }
    const drop = this.drop;
    this.drop = null;
    const heightChanges = cards.some(element => {
      const old = snapshot.positions.get(previousId(element.dataset.thread!));
      return old && Math.abs(old.box.height - element.getBoundingClientRect().height) > 0.5;
    });
    const sameColumns = cards.every(element => {
      const old = snapshot.positions.get(previousId(element.dataset.thread!));
      return !old || old.column === element.closest<HTMLElement>('[data-column]')!.dataset.column;
    });
    for (const element of cards) {
      const id = element.dataset.thread!;
      const old = snapshot.positions.get(previousId(id));
      if (!old) continue;
      const box = element.getBoundingClientRect();
      if (visible(old.box, snapshot.viewport) && visible(box, viewport)) {
        const parts = new Map(Array.from(element.querySelectorAll<HTMLElement>('[data-card-part]')).map(part => [part.dataset.cardPart!, part]));
        const changed = Array.from(new Set([...old.parts.keys(), ...parts.keys()])).filter(key => old.parts.get(key)?.html !== parts.get(key)?.innerHTML);
        if (changed.length) {
          for (const key of changed) {
            const before = old.parts.get(key), after = parts.get(key);
            if (before) {
              const layer = before.node;
              layer.removeAttribute('data-card-part');
              layer.setAttribute('aria-hidden', 'true');
              layer.inert = true;
              for (const node of [layer, ...Array.from(layer.querySelectorAll('[id]'))]) node.removeAttribute('id');
              layer.classList.add('card-change-layer');
              Object.assign(layer.style, { left:`${before.box.left - old.box.left - element.clientLeft}px`, top:`${before.box.top - old.box.top - element.clientTop}px`, width:`${before.box.width}px`, height:`${before.box.height}px` });
              element.appendChild(layer);
              this.play(`${id}:${key}:old`, layer, [{ opacity:1 }, { opacity:0 }], duration, () => layer.remove());
            }
            if (after) {
              const target = after.getBoundingClientRect();
              const x = before ? before.box.left - old.box.left - (target.left - box.left) : 0;
              const y = before ? before.box.top - old.box.top - (target.top - box.top) : 0;
              this.play(`${id}:${key}:new`, after, [{ opacity:0, transform:`translate(${x}px, ${y}px)` }, { opacity:1, transform:'translate(0, 0)' }], duration);
            }
          }
          if (Math.abs(old.box.height - box.height) > 0.5) this.play(`${id}:height`, element, [
            { height:`${old.box.height}px`, overflow:'hidden' },
            { height:`${box.height}px`, overflow:'hidden' },
          ], duration);
        }
      }
      const column = element.closest<HTMLElement>('[data-column]')!.dataset.column!;
      const manual = drop?.id === previousId(id);
      if (manual || (heightChanges && sameColumns)) continue;
      const from = manual ? { left: drop.left, top: drop.top, right: drop.left + box.width, bottom: drop.top + box.height, width: box.width, height: box.height } : old.box;
      if (!visible(from, snapshot.viewport) || !visible(box, viewport)) continue;
      const x = from.left - box.left, y = from.top - box.top;
      if (Math.abs(x) < 0.5 && Math.abs(y) < 0.5) continue;
      const crossing = old.column !== column;
      const zIndex = element.style.zIndex;
      if (crossing || manual) element.style.zIndex = '7';
      const animation = element.animate([
        { transform: `translate(${x}px, ${y}px)` },
        { transform: 'translate(0, 0)' },
      ], { duration: manual ? 160 : crossing ? 260 : 190, easing });
      const flight = { animation, element, zIndex };
      this.flights.set(id, flight);
      const finish = () => {
        if (this.flights.get(id) !== flight) return;
        element.style.zIndex = zIndex;
        this.flights.delete(id);
      };
      animation.onfinish = finish;
      animation.oncancel = finish;
    }
  }

  private play(key: string, element: HTMLElement, frames: Keyframe[], time: number, cleanup?: () => void) {
    const animation = element.animate(frames, { duration:time, easing });
    const flight = { animation, element, zIndex:element.style.zIndex, cleanup };
    this.flights.set(key, flight);
    const finish = () => {
      if (this.flights.get(key) !== flight) return;
      cleanup?.();
      this.flights.delete(key);
    };
    animation.onfinish = finish;
    animation.oncancel = finish;
  }

  private cancel = () => {
    for (const { animation, element, zIndex, cleanup } of this.flights.values()) {
      animation.onfinish = null;
      animation.oncancel = null;
      animation.cancel();
      cleanup?.();
      element.style.zIndex = zIndex;
    }
    this.flights.clear();
  };

  private dragStart = (event: React.DragEvent<HTMLElement>) => {
    this.cancel(); this.drop = null;
    const card = event.target instanceof Element ? event.target.closest<HTMLElement>(selector) : null;
    if (card && !(event.target instanceof Element && event.target.closest('button,summary,input,textarea,select,a,.summary-status'))) {
      const box = card.getBoundingClientRect();
      this.drag = { id: card.dataset.thread!, x: event.clientX - box.left, y: event.clientY - box.top };
    }
    this.props.onDragStartCapture?.(event);
  };

  private dropped = (event: React.DragEvent<HTMLElement>) => {
    if (this.drag && event.dataTransfer.getData('application/x-webkanban-card') === this.drag.id) this.drop = { id: this.drag.id, left: event.clientX - this.drag.x, top: event.clientY - this.drag.y };
    this.drag = null;
    this.props.onDropCapture?.(event);
  };

  render() {
    const { board: _board, busy: _busy, children, onDragStartCapture: _start, onDropCapture: _drop, onDragEndCapture: _end, ...props } = this.props;
    return <section {...props} ref={this.root} onDragStartCapture={this.dragStart} onDropCapture={this.dropped} onDragEndCapture={event => { this.drag = null; this.props.onDragEndCapture?.(event); }}>{children}</section>;
  }
}
