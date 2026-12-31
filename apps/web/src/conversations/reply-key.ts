// The idempotency key of an owner's reply (T309): ONE key per reply the person sends. It is made at the first press of
// "send" and the SAME key goes with every retry of that reply (a press after a failure, a refused or lost answer), so the
// API stores it once and the customer is written to once; it is dropped once the API has stored the reply, so the next
// reply is another reply with another key. Pure functions, so a test proves each rule; the box calls them.
export function keyForPress(current: string | null, make: () => string): string {
  return current ?? make();
}

export function keyAfter(state: { status: string }, current: string | null): string | null {
  return state.status === "sent" ? null : current;
}

// What the box holds of one chat until it is stored: the words and the key of the reply they are.
export type Draft = { text: string; key: string | null };
export const NO_DRAFT: Draft = { text: "", key: null };

// After an answer to "send": stored, the box is empty and the next reply is another one; anything else keeps both.
export function afterSend(state: { status: string }, draft: Draft): Draft {
  return state.status === "sent" ? NO_DRAFT : { text: draft.text, key: keyAfter(state, draft.key) };
}
