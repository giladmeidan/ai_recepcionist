// What the sidebar shows of the business's state, asked once after a move between its pages (T371): the layout, which
// first gave it, does not run again then. No React, so a test proves the timing.
import { CALL_TIMEOUT_MS, onSignOut } from "./poller";

export type MenuNumbers = {
  // Suggestions that wait for a decision, and customers who wait for a person. Null is "not known"; 0 is also for who gets no badge.
  suggestions: number | null;
  chats: number | null;
  // Whether the business books in our own diary. Null is "not known".
  diary: boolean | null;
};

function numbers(body: unknown): MenuNumbers | null {
  if (typeof body !== "object" || body === null) return null;
  const { suggestions, chats, diary } = body as Record<string, unknown>;
  const count = (value: unknown) =>
    typeof value === "number" && Number.isInteger(value) && value >= 0 ? value : null;
  return {
    suggestions: count(suggestions),
    chats: count(chats),
    diary: typeof diary === "boolean" ? diary : null,
  };
}

type Deps = { fetch?: typeof fetch; page?: Document; Channel?: typeof BroadcastChannel };

// Asks the route once and hands over a good answer; any other says nothing, and the sidebar keeps what it shows. The
// returned function aborts it, and so does sign-out in any tab: a late answer could sign the browser in again.
export function askMenu(
  url: string,
  onAnswer: (answer: MenuNumbers) => void,
  deps: Deps = {},
): () => void {
  const call = new AbortController();
  const timer = setTimeout(() => call.abort(), CALL_TIMEOUT_MS);
  const forget = onSignOut(() => call.abort(), deps);
  void (async () => {
    try {
      const response = await (deps.fetch ?? fetch)(url, {
        cache: "no-store",
        redirect: "manual",
        signal: call.signal,
      });
      const answer = response.status === 200 ? numbers(await response.json()) : null;
      if (answer !== null && !call.signal.aborted) onAnswer(answer);
    } catch {
      // No answer.
    } finally {
      clearTimeout(timer);
      forget();
    }
  })();
  return () => call.abort();
}
