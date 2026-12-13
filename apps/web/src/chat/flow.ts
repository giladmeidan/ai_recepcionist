import type { SendOutcome, StreamOptions } from "./client";
import { isUnclear, refusalOf, type RefusalKind } from "./failure";
import type { ChatEvent, TurnView } from "./sse";

// The two long-running things the playground does besides drawing: sending a message (a stream, then a
// reading of the chat again when the stream broke) and following a turn that is running (after a reload,
// another tab's turn). They are plain functions of their inputs: the dispatch, the read, the stream and the
// clock are handed in, so every path is tested with a fake clock and no browser (the repo has no jsdom).
// All they do to the page is `dispatch`, and the reducer drops what no longer belongs to the chat or the send.
export type ReadResult<T = TurnView> =
  | { status: "ok"; turns: T[]; running: boolean }
  | { status: "not_found" | "unavailable" | "error" };

// What the two flows tell the page. `chat` names the chat (the setup agent's interview: the business), `key` the
// send; the page's reducer drops what no longer belongs to it. `T` is a stored turn, `E` an event of the stream.
export type FlowAction<T = TurnView, E = ChatEvent> =
  | { type: "send"; chat: string; key: string; text: string }
  | { type: "event"; chat: string; key: string; event: E }
  | { type: "refused"; chat: string; key: string | null; refusal: RefusalKind; reuse: boolean }
  | { type: "broken"; chat: string; key: string }
  | { type: "read"; chat: string; key: string | null; turns: T[] }
  | { type: "readFailed"; chat: string; key: string | null }
  | { type: "giveUp"; chat: string; key: string | null };

export type Clock = {
  now: () => number;
  // Resolves after `ms`, or at once when the signal is aborted.
  sleep: (ms: number, signal: AbortSignal) => Promise<void>;
};

export type FlowDeps<T = TurnView, E = ChatEvent> = {
  dispatch: (action: FlowAction<T, E>) => void;
  read: (chat: string) => Promise<ReadResult<T>>;
  stream: (options: StreamOptions<E> & { signal: AbortSignal }) => Promise<SendOutcome>;
  clock: Clock;
};

// A turn the API cannot finish reads as `interrupted` after 120 s, so the page's patience is longer.
export const FIRST_READ_MS = 800;
export const READ_EVERY_MS = 1500;
export const FOLLOW_LIMIT_MS = 150_000;

// Reads the chat until the turn is stored. A failed read is not the end: the connection that broke the
// stream often breaks the first read too. The loop stops when the chat is not found (it is gone), when the
// turn is no longer running, at the limit (and says which: reads that failed, or a turn that did not end),
// and when the signal is aborted. `key` is the send it belongs to, or null when none is ours.
export async function followChat<T, E>(
  deps: FlowDeps<T, E>,
  options: { chat: string; key: string | null; signal: AbortSignal; firstMs?: number },
): Promise<void> {
  const { chat, key, signal } = options;
  const { dispatch, clock } = deps;
  const started = clock.now();
  let failing = false;
  for (let attempt = 0; ; attempt++) {
    await clock.sleep(attempt === 0 ? (options.firstMs ?? FIRST_READ_MS) : READ_EVERY_MS, signal);
    if (signal.aborted) return;
    if (clock.now() - started > FOLLOW_LIMIT_MS) {
      dispatch(failing ? { type: "readFailed", chat, key } : { type: "giveUp", chat, key });
      return;
    }
    let result: ReadResult<T>;
    try {
      result = await deps.read(chat);
    } catch {
      result = { status: "error" };
    }
    if (signal.aborted) return;
    if (result.status === "not_found") {
      dispatch({ type: "refused", chat, key, refusal: "gone", reuse: false });
      return;
    }
    if (result.status !== "ok") {
      failing = true;
      continue;
    }
    failing = false;
    dispatch({ type: "read", chat, key, turns: result.turns });
    if (!result.running) return;
  }
}

// One send, from the click to the stored turn or the refusal that keeps the message.
export async function sendMessage<T, E>(
  deps: FlowDeps<T, E>,
  options: {
    chat: string;
    key: string;
    text: string;
    url: string;
    signal: AbortSignal;
    // The newest turn the page shows (setup only, T235); see `StreamOptions.afterTurn`.
    afterTurn?: number;
  },
): Promise<void> {
  const { chat, key, text, url, signal, afterTurn } = options;
  const { dispatch } = deps;
  dispatch({ type: "send", chat, key, text });
  const outcome: SendOutcome = await deps.stream({
    url,
    key,
    text,
    signal,
    ...(afterTurn === undefined ? {} : { afterTurn }),
    onEvent: (event) => dispatch({ type: "event", chat, key, event }),
  });
  if (signal.aborted || outcome.kind === "ended") return;
  if (outcome.kind === "broken") {
    dispatch({ type: "broken", chat, key });
    await followChat(deps, { chat, key, signal });
    return;
  }
  const refusal = refusalOf(outcome.code);
  dispatch({ type: "refused", chat, key, refusal, reuse: isUnclear(outcome.code) });
  // Another turn of this chat is running (another tab): show it, and wait for it.
  if (refusal === "busy") await followChat(deps, { chat, key: null, signal, firstMs: 0 });
}

// The real clock: `sleep` ends early when the signal is aborted, so a left page does not wait it out.
export const browserClock: Clock = {
  now: () => Date.now(),
  sleep: (ms, signal) =>
    new Promise((resolve) => {
      if (signal.aborted) return resolve();
      const done = () => {
        clearTimeout(timer);
        signal.removeEventListener("abort", done);
        resolve();
      };
      const timer = setTimeout(done, ms);
      signal.addEventListener("abort", done, { once: true });
    }),
};
