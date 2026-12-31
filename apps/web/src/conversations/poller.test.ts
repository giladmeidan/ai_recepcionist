// The one poller of "how many wait" (T360): the badge's (every 30 s, hidden or not) and the open inbox's (every 15 s, only
// while seen). Fake timers, a fake page and a fake fetch: no overlap, a stop aborts, 401 ends it, sign-out ends it.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { announceSignOut, CALL_TIMEOUT_MS, pollWaiting } from "./poller";

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

function fakePage() {
  const listeners = new Map<string, (event: unknown) => void>();
  return {
    hidden: false,
    addEventListener: (type: string, listener: (event: unknown) => void) => {
      listeners.set(type, listener);
    },
    removeEventListener: (type: string) => {
      listeners.delete(type);
    },
    emit: (type: string, event: unknown = {}) => listeners.get(type)?.(event),
    dispatchEvent: (event: Event) => {
      listeners.get(event.type)?.(event);
      return true;
    },
    listeners,
  };
}
// The tabs of one browser: what one channel posts reaches every other open one.
function browser() {
  const open = new Set<Channel>();
  class Channel {
    onmessage: (() => void) | null = null;
    constructor() {
      open.add(this);
    }
    postMessage() {
      for (const other of open) if (other !== this) other.onmessage?.();
    }
    close() {
      open.delete(this);
    }
  }
  return { Channel: Channel as unknown as typeof BroadcastChannel, open };
}
const answer = (status: number, body: unknown = {}) =>
  Promise.resolve(new Response(JSON.stringify(body), { status }));

function start(
  reply: (call: number, signal: AbortSignal) => Promise<Response>,
  { whileHidden = true, Channel = undefined as typeof BroadcastChannel | undefined } = {},
) {
  const page = fakePage();
  let calls = 0;
  const signals: AbortSignal[] = [];
  const fetcher = vi.fn((_url: string, init: RequestInit) => {
    signals.push(init.signal!);
    return reply(++calls, init.signal!);
  });
  const onWaiting = vi.fn();
  const onFailed = vi.fn();
  const { ask, stop } = pollWaiting(
    { url: "/waiting", intervalMs: 30_000, whileHidden, onWaiting, onFailed },
    { fetch: fetcher as unknown as typeof fetch, page: page as unknown as Document, Channel },
  );
  return { page, fetcher, onWaiting, onFailed, ask, stop, signals };
}
// A call that never answers, until it is aborted.
const hang = (_call: number, signal: AbortSignal) =>
  new Promise<Response>((_resolve, reject) => {
    signal.addEventListener("abort", () => reject(new Error("aborted")));
  });
const tick = (ms: number) => vi.advanceTimersByTimeAsync(ms);

describe("pollWaiting", () => {
  it("asks at every interval, with no cache and no redirect followed, and hands over the number", async () => {
    const poll = start(() => answer(200, { waiting: 2 }));
    expect(poll.fetcher).not.toHaveBeenCalled();
    await tick(30_000);
    await tick(30_000);
    expect(poll.fetcher).toHaveBeenCalledTimes(2);
    expect(poll.fetcher).toHaveBeenCalledWith(
      "/waiting",
      expect.objectContaining({ cache: "no-store", redirect: "manual" }),
    );
    expect(poll.onWaiting.mock.calls).toEqual([[2], [2]]);
    poll.stop();
  });

  it("never makes a second call while one is in flight, and gives one up after its time", async () => {
    const poll = start(hang);
    await tick(30_000);
    await tick(CALL_TIMEOUT_MS - 1);
    expect(poll.fetcher).toHaveBeenCalledTimes(1);
    expect(poll.onFailed).not.toHaveBeenCalled();
    await tick(1);
    expect(poll.signals[0]!.aborted).toBe(true);
    expect(poll.onFailed).toHaveBeenCalledTimes(1);
    poll.stop();
  });

  it("keeps a slow answer alone: the next tick does not overlap it", async () => {
    const slow = start(() => new Promise<Response>(() => undefined));
    await tick(30_000);
    slow.page.emit("visibilitychange");
    await tick(1_000);
    expect(slow.fetcher).toHaveBeenCalledTimes(1);
    slow.stop();
  });

  it("says a failed call failed and keeps asking: an error, a redirect, a body with no number", async () => {
    const replies = [
      () => answer(503),
      () => Promise.reject(new Error("offline")),
      () => answer(200, { waiting: "3" }),
      () => answer(200, { waiting: 1 }),
    ];
    const poll = start((call) => replies[call - 1]!());
    for (let i = 0; i < 4; i++) await tick(30_000);
    expect(poll.onFailed).toHaveBeenCalledTimes(3);
    expect(poll.onWaiting.mock.calls).toEqual([[1]]);
    poll.stop();
  });

  it("asks when told to, between the intervals, and never beside a call in flight", async () => {
    const poll = start(hang);
    void poll.ask();
    void poll.ask();
    await tick(0);
    expect(poll.fetcher).toHaveBeenCalledTimes(1);
    poll.stop();
    void poll.ask();
    expect(poll.fetcher).toHaveBeenCalledTimes(1);
  });

  it("ends at a 401, and says that is why it failed", async () => {
    const poll = start(() => answer(401));
    await tick(90_000);
    expect(poll.fetcher).toHaveBeenCalledTimes(1);
    expect(poll.onFailed.mock.calls).toEqual([[true]]);
    expect(poll.page.listeners.size).toBe(0);
  });

  it("aborts the call in flight when stopped, and says nothing about it", async () => {
    const poll = start(hang);
    await tick(30_000);
    poll.stop();
    await tick(90_000);
    expect(poll.signals[0]!.aborted).toBe(true);
    expect(poll.fetcher).toHaveBeenCalledTimes(1);
    expect(poll.onFailed).not.toHaveBeenCalled();
    expect(poll.onWaiting).not.toHaveBeenCalled();
  });

  it("stops at once when sign-out is pressed, in this tab and in every other", async () => {
    const tabs = browser();
    const here = start(hang, { Channel: tabs.Channel });
    const there = start(hang, { Channel: tabs.Channel });
    await tick(30_000);
    announceSignOut(here.page as unknown as Document, tabs.Channel);
    expect([here.signals[0]!.aborted, there.signals[0]!.aborted]).toEqual([true, true]);
    await tick(90_000);
    expect([here.fetcher.mock.calls.length, there.fetcher.mock.calls.length]).toEqual([1, 1]);
    expect(tabs.open.size).toBe(0);
  });

  it("stops its own tab in a browser with no BroadcastChannel", async () => {
    const poll = start(hang);
    await tick(30_000);
    announceSignOut(poll.page as unknown as Document, undefined);
    expect(poll.signals[0]!.aborted).toBe(true);
  });

  it("asks in a hidden tab when told to", async () => {
    const poll = start(() => answer(200, { waiting: 1 }));
    poll.page.hidden = true;
    await tick(30_000);
    expect(poll.fetcher).toHaveBeenCalledTimes(1);
    poll.stop();
  });

  it("otherwise waits while hidden, and asks at once when seen again", async () => {
    const poll = start(() => answer(200, { waiting: 1 }), { whileHidden: false });
    poll.page.hidden = true;
    await tick(90_000);
    expect(poll.fetcher).not.toHaveBeenCalled();
    poll.page.emit("visibilitychange");
    expect(poll.fetcher).not.toHaveBeenCalled();
    poll.page.hidden = false;
    poll.page.emit("visibilitychange");
    await tick(0);
    expect(poll.fetcher).toHaveBeenCalledTimes(1);
    poll.stop();
  });
});
