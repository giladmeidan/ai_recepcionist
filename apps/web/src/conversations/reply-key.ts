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
