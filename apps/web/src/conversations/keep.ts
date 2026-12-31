import type { InboxDetail } from "../api/conversations";

// The open inbox draws itself again by itself (T360), so one read that fails must not take away what is on the screen, the
// half-written reply with it. This keeps the last draw of the same view and marks it as not current. A view that has nothing
// to keep (the first load, another filter or chat) shows its error as it always did.

export type Drawable = {
  chosen: string | null;
  detail: InboxDetail | null;
  detailProblem: "gone" | "error" | null;
};

export type Shown<P> = { view: string; props: P; stale: boolean };

// `view` names what the address asks for; `next` is null when the list could not be read.
export function keepLast<P extends Drawable>(
  previous: Shown<P> | null,
  view: string,
  next: P | null,
): Shown<P> | null {
  if (next === null) {
    return previous?.view === view ? { ...previous, stale: true } : null;
  }
  const last = previous?.props;
  // Only the chat could not be read, and it is the one on the screen: the newer list, the chat as it was.
  if (next.detailProblem === "error" && last?.chosen === next.chosen && last.detail !== null) {
    return { view, props: { ...next, detail: last.detail, detailProblem: null }, stale: true };
  }
  return { view, props: next, stale: false };
}
