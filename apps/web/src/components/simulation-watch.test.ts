// How "פרסום" follows a running simulation (T363). The timing is `watchRun`'s (`simulation/poll.test.ts`); here is
// what the screen is told. The real browser is in `tests/e2e/publish.spec.ts`.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { RunDetail } from "../api/simulation";
import { MISSES_BEFORE_SAYING, POLL_MS } from "../simulation/poll";

vi.mock("../simulation/actions", () => ({ readRunAction: vi.fn() }));

import { followRun } from "./simulation-watch";

const read = (state: "running" | "finished" | "stalled") => ({
  detail: { run: { state }, scenarios: [] } as unknown as RunDetail,
});
const watch = (answers: (ReturnType<typeof read> | null)[]) => {
  const next = vi.fn(async () => (answers.length > 1 ? answers.shift()! : answers[0]!));
  const onEnded = vi.fn();
  const onFailing = vi.fn();
  const stop = followRun({ read: next, onEnded, onFailing });
  return { next, onEnded, onFailing, stop };
};
const ticks = (count: number) => vi.advanceTimersByTimeAsync(POLL_MS * count);

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

describe("followRun", () => {
  it.each(["finished", "stalled"] as const)(
    "a run that ends %s is told once, as that, and is asked for no more",
    async (state) => {
      const { next, onEnded } = watch([read("running"), read(state)]);
      await ticks(1);
      expect(onEnded).not.toHaveBeenCalled();
      await ticks(10);
      expect(onEnded.mock.calls).toEqual([[state]]);
      expect(next).toHaveBeenCalledTimes(2);
    },
  );

  it("says it cannot read only after a few misses in a row, and takes it back at the next read", async () => {
    const { onFailing } = watch([...Array<null>(MISSES_BEFORE_SAYING).fill(null), read("running")]);
    await ticks(MISSES_BEFORE_SAYING - 1);
    expect(onFailing).not.toHaveBeenCalledWith(true);
    await ticks(1);
    expect(onFailing).toHaveBeenLastCalledWith(true);
    await ticks(1);
    expect(onFailing).toHaveBeenLastCalledWith(false);
  });

  it("stops asking when the page is left", async () => {
    const { next, onEnded, stop } = watch([read("running")]);
    await ticks(1);
    stop();
    await ticks(10);
    expect(next).toHaveBeenCalledTimes(1);
    expect(onEnded).not.toHaveBeenCalled();
  });
});
