// The full number on the screen (T367): held for the open chat only; a late answer for another opening is dropped.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CALL_TIMEOUT_MS } from "./poller";
import { answered, forChat, hidden, numberAnswer } from "./reveal";

const shown = { status: "shown", phone: "+972500000123" } as const;

describe("the number held on the screen", () => {
  it("is kept while the same chat is open and gone when another is, even on the way back", () => {
    const a = forChat(hidden(null), "a");
    const opened = answered(a, a.ticket, shown);
    expect(forChat(opened, "a")).toBe(opened);
    expect(forChat(opened, "b").reveal).toEqual({ status: "hidden" });
    expect(forChat(forChat(opened, "b"), "a").reveal).toEqual({ status: "hidden" });
    expect(forChat(opened, null).reveal).toEqual({ status: "hidden" });
  });

  it("drops an answer that arrives after its chat was left", () => {
    const a = forChat(hidden(null), "a");
    const b = forChat(a, "b");
    expect(answered(b, a.ticket, shown)).toBe(b);
    const back = forChat(b, "a");
    expect(answered(back, a.ticket, shown)).toBe(back);
  });
});

describe("numberAnswer", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it("is the server's answer, and a failure when none comes", async () => {
    await expect(numberAnswer(Promise.resolve(shown))).resolves.toEqual(shown);
    const never = numberAnswer(new Promise(() => {}));
    await vi.advanceTimersByTimeAsync(CALL_TIMEOUT_MS);
    await expect(never).resolves.toEqual({ status: "failed" });
  });

  it("passes on what the call throws", async () => {
    await expect(numberAnswer(Promise.reject(new Error("redirect")))).rejects.toThrow("redirect");
  });
});
