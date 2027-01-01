import { createSseParser, parseChatEvent, type ChatEvent } from "./sse";

// The browser's end of a send: one POST to the relay and the reading of its event stream. No React in
// here; `playground.tsx` gives it the events' destination.
export type SendOutcome =
  // The stream ended with its `done` or `failed`: the turn is stored and was given to `onEvent`.
  | { kind: "ended" }
  // The relay or the API answered with an error before any stream. `code` is the envelope's, when there was
  // one. Mostly nothing was stored, but not for `api_unreachable` and `upstream_error` (the relay's: the call
  // went out and nothing usable came back, so the API may have stored it) nor `database_unavailable`:
  // `isUnclear` (`failure.ts`) says which, and the page then sends the same message again with the same key.
  | { kind: "refused"; code: string | null }
  // The call or the stream broke before its end: the turn may well be stored, so the page reads the chat.
  | { kind: "broken" };

export type StreamOptions<E> = {
  url: string;
  key: string;
  text: string;
  onEvent: (event: E) => void;
  signal?: AbortSignal;
  fetcher?: typeof fetch;
  // The number of the newest turn the page shows (the setup agent's only, T235): a bare "yes" is read against
  // THAT reply, so a page that is behind approves nothing. Absent: the body is the playground's two keys.
  afterTurn?: number;
};

export function streamMessage(options: StreamOptions<ChatEvent>): Promise<SendOutcome> {
  return streamEvents(options, parseChatEvent);
}

// The same for any stream whose last event is `done` or `failed` (the setup agent's, T203): `parse` checks one event
// against its contract.
export async function streamEvents<E extends { type: string }>(
  options: StreamOptions<E>,
  parse: (event: string, data: string) => E | null,
): Promise<SendOutcome> {
  const { url, key, text, onEvent, signal } = options;
  let response: Response;
  try {
    response = await (options.fetcher ?? fetch)(url, {
      method: "POST",
      headers: { "content-type": "application/json", accept: "text/event-stream" },
      body: JSON.stringify(
        options.afterTurn === undefined
          ? { message_key: key, text }
          : { message_key: key, text, after_turn: options.afterTurn },
      ),
      cache: "no-store",
      credentials: "same-origin",
      signal,
    });
  } catch {
    return { kind: "broken" };
  }
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null);
    const code = (body as { error?: { code?: unknown } } | null)?.error?.code;
    return { kind: "refused", code: typeof code === "string" ? code : null };
  }
  const reader = response.body?.getReader();
  if (reader === undefined) return { kind: "broken" };
  const parser = createSseParser();
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) return { kind: "broken" };
      for (const raw of parser.push(value)) {
        const event = parse(raw.event, raw.data);
        if (event === null) continue;
        onEvent(event);
        if (event.type === "done" || event.type === "failed") {
          await reader.cancel().catch(() => undefined);
          return { kind: "ended" };
        }
      }
    }
  } catch {
    return { kind: "broken" };
  }
}
