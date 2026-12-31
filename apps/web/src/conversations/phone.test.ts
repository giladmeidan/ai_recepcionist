// T362: what "שיחות" does with the window on a phone, with a fake window (the real browser is
// `tests/e2e/conversations-phone.spec.ts`).
import { describe, expect, it, vi } from "vitest";
import { WIDE } from "../simulation/reveal";
import { atEnd, AT_END_PX, openChat, returnToList, showEnd, windowAtEnd } from "./phone";

function fake({ phone = true, scrollY = 0 } = {}) {
  const asked: string[] = [];
  return {
    asked,
    scrollY,
    innerHeight: 600,
    scrollTo: vi.fn(),
    matchMedia: (query: string) => (asked.push(query), { matches: !phone }),
    document: { documentElement: { scrollHeight: 2000 } },
  };
}

const panel = () => ({ focus: vi.fn() });

// The list panel: its rows by the selector that finds them.
function list(rows: Record<string, ReturnType<typeof panel>> = {}) {
  return { focus: vi.fn(), querySelector: (selector: string) => rows[selector] ?? null };
}

describe("the end", () => {
  it("is the end within a few pixels, of a box and of the window", () => {
    const box = (scrollTop: number) => ({ scrollHeight: 1000, clientHeight: 400, scrollTop });
    expect(atEnd(box(600 - AT_END_PX))).toBe(true);
    expect(atEnd(box(600 - AT_END_PX - 1))).toBe(false);
    expect(windowAtEnd(fake({ scrollY: 1400 }))).toBe(true);
    expect(windowAtEnd(fake({ scrollY: 900 }))).toBe(false);
  });

  it("is shown by scrolling the window on a phone, and never from lg up", () => {
    const phone = fake();
    showEnd(phone);
    expect(phone.asked).toEqual([WIDE]);
    expect(phone.scrollTo).toHaveBeenCalledWith({ top: 2000, behavior: "instant" });
    const wide = fake({ phone: false });
    showEnd(wide);
    expect(wide.scrollTo).not.toHaveBeenCalled();
  });
});

describe("opening a chat", () => {
  it("on a phone puts the focus on the chat panel, without moving to it, and shows its end", () => {
    const window = fake();
    const chat = panel();
    openChat(window, chat);
    expect(chat.focus).toHaveBeenCalledWith({ preventScroll: true });
    expect(window.scrollTo).toHaveBeenCalledWith({ top: 2000, behavior: "instant" });
  });

  it("does nothing from lg up", () => {
    const window = fake({ phone: false });
    const chat = panel();
    openChat(window, chat);
    expect(chat.focus).not.toHaveBeenCalled();
    expect(window.scrollTo).not.toHaveBeenCalled();
  });
});

describe("back to the list", () => {
  const came = { top: 420, contactId: "c1", chatId: "h1" };

  it("scrolls where the list was and focuses that customer's row", () => {
    const window = fake();
    const row = panel();
    const shown = list({ '[data-contact="c1"]': row });
    returnToList(window, shown, came);
    expect(window.scrollTo).toHaveBeenCalledWith({ top: 420, behavior: "instant" });
    expect(row.focus).toHaveBeenCalledWith({ preventScroll: true });
    expect(shown.focus).not.toHaveBeenCalled();
  });

  it("finds the row by the chat when the customer is not known (a chat that was gone)", () => {
    const row = panel();
    returnToList(fake(), list({ '[data-chat="h1"]': row }), { ...came, contactId: null });
    expect(row.focus).toHaveBeenCalled();
  });

  it("focuses the list panel when the row is not there", () => {
    const shown = list();
    returnToList(fake(), shown, came);
    expect(shown.focus).toHaveBeenCalledWith({ preventScroll: true });
  });

  it("with no place remembered starts at the top and lets the focus bring the row into view", () => {
    const window = fake();
    const row = panel();
    returnToList(window, list({ '[data-contact="c1"]': row }), { ...came, top: null });
    expect(window.scrollTo).toHaveBeenCalledWith({ top: 0, behavior: "instant" });
    expect(row.focus).toHaveBeenCalledWith({ preventScroll: false });
  });

  it("does nothing from lg up", () => {
    const window = fake({ phone: false });
    const row = panel();
    returnToList(window, list({ '[data-contact="c1"]': row }), came);
    expect(window.scrollTo).not.toHaveBeenCalled();
    expect(row.focus).not.toHaveBeenCalled();
  });
});
