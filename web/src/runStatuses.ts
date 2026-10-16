import type { Board, RunStatuses } from './types';

export function applyRunStatuses(board: Board, status: RunStatuses): Board {
  if (board.board_id !== status.board_id) return board;
  const updates = new Map(status.cards.map(card => [card.thread_id, card]));
  const cards = board.cards.map(card => ({ ...card, ...updates.get(card.thread_id) }));
  if (status.card_order) {
    const order = new Map(status.card_order.map((id, index) => [id, index]));
    cards.sort((a, b) => (order.get(a.thread_id) ?? order.size) - (order.get(b.thread_id) ?? order.size));
  }
  return { ...board, cards };
}
