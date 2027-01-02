// One question a page asks a route of its own, once, after it is drawn: the sidebar's numbers (T371) and how many wait on
// the waiting list (T394). No React, so a test proves the timing.
import { CALL_TIMEOUT_MS, onSignOut } from "./poller";

export type AskDeps = { fetch?: typeof fetch; page?: Document; Channel?: typeof BroadcastChannel };

// Hands over what `parse` makes of a good answer, and null for any other, or none. The returned function aborts it, and so
// does sign-out in any tab: a late answer could sign the browser in again. An aborted one says nothing.
export function askOnce<T>(
  url: string,
  parse: (body: unknown) => T | null,
  onAnswer: (answer: T | null) => void,
  deps: AskDeps = {},
): () => void {
  const call = new AbortController();
  let over = false;
  const stop = () => {
    over = true;
    call.abort();
  };
  const timer = setTimeout(() => call.abort(), CALL_TIMEOUT_MS);
  const forget = onSignOut(stop, deps);
  void (async () => {
    let answer: T | null = null;
    try {
      const response = await (deps.fetch ?? fetch)(url, {
        cache: "no-store",
        redirect: "manual",
        signal: call.signal,
      });
      if (response.status === 200) answer = parse(await response.json());
    } catch {
      // No answer.
    } finally {
      clearTimeout(timer);
      forget();
    }
    if (!over) onAnswer(call.signal.aborted ? null : answer);
  })();
  return stop;
}
