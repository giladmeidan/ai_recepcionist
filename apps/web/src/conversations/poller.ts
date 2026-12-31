// The one poller of "how many customers wait" (T360): the sidebar's badge and the open "שיחות" each ask their own page's
// route through it. Never two calls of one poller at once; stopping it aborts the call in flight. Pressing sign-out stops
// every one at once: an answer that arrives after sign-out's could set a new session cookie (BEFORE_PILOT T086). No React,
// so one test proves the timing.

// A call with no answer is given up after this, so a hung one does not end the polling.
export const CALL_TIMEOUT_MS = 10_000;
// The mark of the sign-out form (`sign-out-button.tsx`): its submit is what stops the pollers.
export const SIGN_OUT_ATTRIBUTE = "data-sign-out";

export type WaitingPoll = {
  url: string;
  intervalMs: number;
  // Ask in a hidden tab too (the badge). False (the open inbox): not while hidden, and at once when seen again.
  whileHidden: boolean;
  onWaiting: (waiting: number) => void;
  onFailed?: () => void;
};

type Deps = { fetch?: typeof fetch; page?: Document };

const count = (body: unknown): number | null => {
  const waiting = (body as { waiting?: unknown } | null)?.waiting;
  return typeof waiting === "number" && Number.isInteger(waiting) && waiting >= 0 ? waiting : null;
};

export function pollWaiting(poll: WaitingPoll, deps: Deps = {}): () => void {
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
    poll.onFailed?.();
    // Signed out (in another tab, or the session ended): asking again changes nothing.
    if (status === 401) stop();
  }

  const onVisible = () => {
    if (!poll.whileHidden && !page.hidden) void ask();
  };
  const onSubmit = (event: Event) => {
    if ((event.target as Element | null)?.hasAttribute?.(SIGN_OUT_ATTRIBUTE)) stop();
  };
  const timer = setInterval(() => void ask(), poll.intervalMs);
  page.addEventListener("visibilitychange", onVisible);
  page.addEventListener("submit", onSubmit, true);

  function stop() {
    stopped = true;
    clearInterval(timer);
    inFlight?.abort();
    page.removeEventListener("visibilitychange", onVisible);
    page.removeEventListener("submit", onSubmit, true);
  }
  return stop;
}
