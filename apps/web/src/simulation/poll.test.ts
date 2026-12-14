import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { RunDetail } from "../api/simulation";
import { watchRun } from "./poll";

const detail = (state: "running" | "finished" | "stalled") => ({
  detail: { run: { state }, scenarios: [] } as unknown as RunDetail,
});

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

// The poll of a running simulation (T306): the timing is here, with no React, so one test proves it.
describe("watchRun", () => {
  it("reads every 3 seconds while the run goes on and stops itself when it finishes", async () => {
    const reads = [detail("running"), detail("running"), detail("finished"), detail("finished")];
    const read = vi.fn(async () => reads.shift() ?? null);
    const seen = vi.fn();
    watchRun({ read, onRead: seen });
    await vi.advanceTimersByTimeAsync(2999);
    expect(read).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1);
    expect(read).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(6000);
    expect(read).toHaveBeenCalledTimes(3);
    expect(seen).toHaveBeenCalledTimes(3);
    // Finished: nothing more is asked.
    await vi.advanceTimersByTimeAsync(30_000);
    expect(read).toHaveBeenCalledTimes(3);
  });

  it("stops on a stalled run too, and on the stop function (the screen going away)", async () => {
    const stalled = vi.fn(async () => detail("stalled"));
    watchRun({ read: stalled, onRead: vi.fn() });
    await vi.advanceTimersByTimeAsync(10_000);
    expect(stalled).toHaveBeenCalledTimes(1);

    const going = vi.fn(async () => detail("running"));
    const stop = watchRun({ read: going, onRead: vi.fn() });
    await vi.advanceTimersByTimeAsync(3000);
    stop();
    await vi.advanceTimersByTimeAsync(30_000);
    expect(going).toHaveBeenCalledTimes(1);
  });

  it("does not ask over a slow answer, and keeps asking after one it could not read", async () => {
    type Read = ReturnType<typeof detail> | null;
    let release: (value: Read) => void = () => {};
    const read = vi
      .fn<() => Promise<Read>>()
      .mockImplementationOnce(() => new Promise<Read>((resolve) => (release = resolve)))
      .mockResolvedValue(detail("running"));
    const onRead = vi.fn();
    const onUnread = vi.fn();
    watchRun({ read, onRead, onUnread });
    await vi.advanceTimersByTimeAsync(9000);
    expect(read).toHaveBeenCalledTimes(1);
    release(null);
    await vi.advanceTimersByTimeAsync(0);
    expect(onUnread).toHaveBeenCalledTimes(1);
    expect(onRead).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(3000);
    expect(onRead).toHaveBeenCalledTimes(1);
  });

  it("drops an answer that arrives after the stop", async () => {
    let release: (value: ReturnType<typeof detail>) => void = () => {};
    const onRead = vi.fn();
    const stop = watchRun({
      read: () => new Promise<ReturnType<typeof detail>>((resolve) => (release = resolve)),
      onRead,
    });
    await vi.advanceTimersByTimeAsync(3000);
    stop();
    release(detail("running"));
    await vi.advanceTimersByTimeAsync(0);
    expect(onRead).not.toHaveBeenCalled();
  });
});
