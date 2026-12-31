// The one poller of "how many customers wait" (T360): the sidebar's badge and the open "שיחות" each ask their own page's
// route through it. Never two calls of one poller at once; stopping it aborts the call in flight. Pressing sign-out stops
// every one at once, in this tab and in the others: an answer that arrives after sign-out's could set a new session cookie
// (BEFORE_PILOT T086). No React, so one test proves the timing.

// A call with no answer is given up after this, so a hung one does not end the polling.
export const CALL_TIMEOUT_MS = 10_000;
// The name of the event (this tab) and of the channel (the other tabs) that say sign-out was pressed.
export const SIGN_OUT = "aibos-sign-out";

type ChannelMaker = typeof BroadcastChannel | undefined;

// Called by the sign-out button. A browser with no `BroadcastChannel` tells only its own tab; the others stop at the 401.
export function announceSignOut(
  page: Document = document,
  Channel: ChannelMaker = globalThis.BroadcastChannel,
): void {
  page.dispatchEvent(new Event(SIGN_OUT));
  if (Channel === undefined) return;
  const channel = new Channel(SIGN_OUT);
  channel.postMessage(null);
  channel.close();
}

export type WaitingPoll = {
  url: string;
  intervalMs: number;
  // Ask in a hidden tab too (the badge). False (the open inbox): not while hidden, and at once when seen again.
  whileHidden: boolean;
  onWaiting: (waiting: number) => void;
  // `signedOut`: the answer was 401, and nothing more will be asked.
  onFailed?: (signedOut: boolean) => void;
};

export type Poller = {
  // Ask now, under the same rules (the reply's own watch, `watch.ts`).
  ask: () => Promise<void>;
  stop: () => void;
};

type Deps = { fetch?: typeof fetch; page?: Document; Channel?: ChannelMaker };

// Calls `stop` when sign-out is pressed in this tab or another one; the returned function stops listening.
export function onSignOut(stop: () => void, deps: Omit<Deps, "fetch"> = {}): () => void {
  const page = deps.page ?? document;
  const Channel = "Channel" in deps ? deps.Channel : globalThis.BroadcastChannel;
  page.addEventListener(SIGN_OUT, stop);
  const channel = Channel === undefined ? null : new Channel(SIGN_OUT);
  if (channel !== null) channel.onmessage = stop;
  return () => {
    page.removeEventListener(SIGN_OUT, stop);
    channel?.close();
  };
}

const count = (body: unknown): number | null => {
  const waiting = (body as { waiting?: unknown } | null)?.waiting;
  return typeof waiting === "number" && Number.isInteger(waiting) && waiting >= 0 ? waiting : null;
};

export function pollWaiting(poll: WaitingPoll, deps: Deps = {}): Poller {
  const page = deps.page ?? document;
  let inFlight: AbortController | null = null;
  let stopped = false;

  async function ask() {
    if (stopped || inFlight !== null || (!poll.whileHidden && page.hidden)) return;
    const call = new AbortController();
    inFlight = call;
    const timer = setTimeout(() => call.abort(), CALL_TIMEOUT_MS);
    let status = 0;
    let waiting: number | null = null;
    try {
      const response = await (deps.fetch ?? fetch)(poll.url, {
        cache: "no-store",
        redirect: "manual",
        signal: call.signal,
      });
      status = response.status;
      if (status === 200) waiting = count(await response.json());
    } catch {
      // No answer: a failed call.
    } finally {
      clearTimeout(timer);
      inFlight = null;
    }
    if (stopped) return;
    if (waiting !== null) return poll.onWaiting(waiting);
    poll.onFailed?.(status === 401);
    // Signed out (in another tab, or the session ended): asking again changes nothing.
    if (status === 401) stop();
  }

  const onVisible = () => {
    if (!poll.whileHidden && !page.hidden) void ask();
  };
  const timer = setInterval(() => void ask(), poll.intervalMs);
  page.addEventListener("visibilitychange", onVisible);
  const forgetSignOut = onSignOut(stop, deps);

  function stop() {
    if (stopped) return;
    stopped = true;
    clearInterval(timer);
    inFlight?.abort();
    page.removeEventListener("visibilitychange", onVisible);
    forgetSignOut();
  }
  return { ask, stop };
}
