// On a phone (below `lg`) "שיחות" shows the list or one chat, never both, and it is the window that scrolls (T362). What
// is done with the window is here, so that it can be tested with fakes. From `lg` up the panels scroll on their own and
// none of this does anything: the document does not scroll there, and "at the end" of it would always be true.
import { WIDE } from "../simulation/reveal";

// How close to the end still counts as reading the end, of the transcript's box or of the window.
export const AT_END_PX = 40;

export const atEnd = (box: { scrollHeight: number; scrollTop: number; clientHeight: number }) =>
  box.scrollHeight - box.scrollTop - box.clientHeight <= AT_END_PX;

export type PhoneWindow = {
  matchMedia: (query: string) => { matches: boolean };
  scrollY: number;
  innerHeight: number;
  // "instant": a place is put back, not travelled to.
  scrollTo: (options: ScrollToOptions) => void;
  document: { documentElement: { scrollHeight: number } };
};

type Focusable = Pick<HTMLElement, "focus">;
type List = Focusable & { querySelector: (selector: string) => Focusable | null };

export const onPhone = (win: PhoneWindow) => !win.matchMedia(WIDE).matches;

export const windowAtEnd = (win: PhoneWindow) =>
  atEnd({
    scrollHeight: win.document.documentElement.scrollHeight,
    scrollTop: win.scrollY,
    clientHeight: win.innerHeight,
  });

const scrollWindow = (win: PhoneWindow, top: number) => win.scrollTo({ top, behavior: "instant" });

// The newest line and the box are at the end of the page.
export function showEnd(win: PhoneWindow): void {
  if (onPhone(win)) scrollWindow(win, win.document.documentElement.scrollHeight);
}

// The focus goes to the chat panel and not into the box: no keyboard jumps up.
export function openChat(win: PhoneWindow, panel: Focusable | null): void {
  if (!onPhone(win)) return;
  panel?.focus({ preventScroll: true });
  showEnd(win);
}

// Back where they were: the list's scroll position (`top`; null when the list was never shown, as when the page was
// opened by a chat's address) and the focus on that customer's row, or on the list when the row is not there.
export function returnToList(
  win: PhoneWindow,
  list: List | null,
  came: { top: number | null; contactId: string | null; chatId: string },
): void {
  if (list === null || !onPhone(win)) return;
  scrollWindow(win, came.top ?? 0);
  const row =
    (came.contactId === null ? null : list.querySelector(`[data-contact="${came.contactId}"]`)) ??
    list.querySelector(`[data-chat="${came.chatId}"]`);
  (row ?? list).focus({ preventScroll: came.top !== null });
}
