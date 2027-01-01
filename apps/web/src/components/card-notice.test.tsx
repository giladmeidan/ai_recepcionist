// The notice "חיוב" shows after a card page (T460): when the page is drawn again, when that ends, and what it offers.
// The app has no DOM test environment: React's state, effects and ref are stand-ins that the test drives.
import type * as React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { catalogues, esc, html } from "../test-support/businesses";
import type { CardNoticeKind } from "../business/card-setup";

const react = vi.hoisted(() => ({
  asked: 0,
  effects: [] as (() => void | (() => void))[],
  box: { current: null as null | { focus: () => void } },
}));
const refresh = vi.hoisted(() => vi.fn());
vi.mock("react", async (original) => ({
  ...(await original<typeof import("react")>()),
  useState: () => [react.asked, (next: (n: number) => number) => (react.asked = next(react.asked))],
  useEffect: (effect: () => void | (() => void)) => react.effects.push(effect),
  useRef: () => react.box,
}));
vi.mock("next/navigation", async (original) => ({
  ...(await original<typeof import("next/navigation")>()),
  useRouter: () => ({ refresh }),
}));

import { CardNotice } from "./card-notice";

const focus = vi.fn();

beforeEach(() => {
  vi.useFakeTimers();
  vi.clearAllMocks();
  react.asked = 0;
  react.box.current = { focus };
});
afterEach(() => vi.useRealTimers());

describe.each(["he", "en"] as const)("the card notice in %s", (locale) => {
  const m = catalogues[locale].Billing.cardNotice;
  // One drawing of the page: the markup, then its effects, as React would run them.
  const draw = (kind: CardNoticeKind | null, settling = false) => {
    react.effects.length = 0;
    const out = html(locale, <CardNotice kind={kind} settling={settling} />);
    const ends = react.effects.map((effect) => effect());
    return { out, end: () => ends.forEach((stop) => stop?.()) };
  };
  // Draw and wait, until the page stops asking.
  const drawsUntilQuiet = (kind: CardNoticeKind | null, settling = false) => {
    for (let times = 0; times < 100; times += 1) {
      const { end } = draw(kind, settling);
      const before = refresh.mock.calls.length;
      vi.advanceTimersByTime(2000);
      end();
      if (refresh.mock.calls.length === before) return before;
    }
    return 100;
  };

  it("while saving it draws the page again every two seconds, then says it is slow", () => {
    const first = draw("saving");
    expect(first.out).toContain(esc(m.saving.text));
    vi.advanceTimersByTime(1999);
    expect(refresh).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(refresh).toHaveBeenCalledTimes(1);
    first.end();

    expect(drawsUntilQuiet("saving")).toBe(30);
    const last = draw("saving").out;
    expect(last).toContain(esc(m.saving.slow));
    expect(last).not.toContain(esc(m.saving.text));
  });

  it("asks no more once it is drawn away", () => {
    draw("saving").end();
    vi.advanceTimersByTime(10_000);
    expect(refresh).not.toHaveBeenCalled();
  });

  it("draws the page again while a payment is to settle, also with no notice to show", () => {
    expect(draw(null, true).out).toBe("");
    expect(drawsUntilQuiet(null, true)).toBe(30);
    react.asked = 0;
    refresh.mockClear();
    expect(drawsUntilQuiet("saved", true)).toBe(30);
  });

  it.each(["saved", "superseded", "failed", "cancelled", "closed"] as const)(
    "%s is said once, takes the focus and asks for nothing",
    (kind) => {
      const { out } = draw(kind);
      expect(out).toContain(`data-card-notice="${kind}"`);
      expect(out).toContain('tabindex="-1"');
      expect(out).toContain(esc(m[kind].title));
      expect(out).toContain(esc(m[kind].text));
      expect(out).not.toContain("href=");
      expect(focus).toHaveBeenCalledTimes(1);
      vi.advanceTimersByTime(10_000);
      expect(refresh).not.toHaveBeenCalled();
    },
  );

  it("with no answer it offers to try again, by a plain link nothing fetches ahead", () => {
    const prefix = locale === "he" ? "" : "/en";
    const { out } = draw("unanswered");
    expect(out).toContain(`href="${prefix}/auth/billing-card"`);
    expect(out).toContain(esc(m.unanswered.retry));
  });
});
