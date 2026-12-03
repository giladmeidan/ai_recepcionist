import type { components } from "@aibos/api-contracts";

// The reading end of the receptionist's event stream (`text/event-stream`, T105). Two small pieces:
// `createSseParser` turns bytes into events (name and data), whatever the chunks cut through, and
// `parseChatEvent` checks one event against the contract. Nothing here knows fetch, React or a page.
type Schemas = components["schemas"];
export type ChatEvent = Schemas["ChatEvent"];
export type TurnView = Schemas["TurnView"];
export type ActionRecord = Schemas["ActionRecord"];

export type RawEvent = { event: string; data: string };

// More than this without the end of an event is not our API: stop listening.
export const MAX_EVENT_BYTES = 1_000_000;

export class SseTooLarge extends Error {
  override name = "SseTooLarge";
}

// A parser over chunks of bytes. The decoder streams, so a Hebrew letter whose two bytes arrive in two
// chunks is one letter; lines are cut on LF, CR or CRLF (a CR at the end of a chunk waits for the next
// chunk, which may begin with its LF). A line starting with `:` is a comment (the API's ping) and is
// dropped; an event with no `data` is dropped; one with no name is `message` (the standard's default).
export function createSseParser(limit: number = MAX_EVENT_BYTES) {
  const decoder = new TextDecoder("utf-8");
  let buffer = "";
  let name = "";
  let data: string[] = [];
  let hasData = false;

  function line(text: string, out: RawEvent[]): void {
    if (text === "") {
      if (hasData) out.push({ event: name === "" ? "message" : name, data: data.join("\n") });
      name = "";
      data = [];
      hasData = false;
      return;
    }
    if (text.startsWith(":")) return;
    const colon = text.indexOf(":");
    const field = colon === -1 ? text : text.slice(0, colon);
    let value = colon === -1 ? "" : text.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") name = value;
    else if (field === "data") {
      data.push(value);
      hasData = true;
    }
  }

  return {
    push(chunk: Uint8Array): RawEvent[] {
      buffer += decoder.decode(chunk, { stream: true });
      const out: RawEvent[] = [];
      let start = 0;
      for (let i = 0; i < buffer.length; i++) {
        const char = buffer[i];
        if (char !== "\n" && char !== "\r") continue;
        if (char === "\r" && i === buffer.length - 1) break; // maybe a CRLF: wait for its LF
        line(buffer.slice(start, i), out);
        if (char === "\r" && buffer[i + 1] === "\n") i++;
        start = i + 1;
      }
      buffer = buffer.slice(start);
      if (buffer.length + data.reduce((n, d) => n + d.length, 0) > limit) throw new SseTooLarge();
      return out;
    },
  };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isTurn(value: unknown): value is TurnView {
  return (
    isRecord(value) &&
    Number.isInteger(value.turn) &&
    typeof value.customer_text === "string" &&
    (value.state === "running" || value.state === "replied" || value.state === "failed")
  );
}

// One event as the contract has it, or null: an event this page does not know (a newer API may add
// some), or one whose shape is not the contract's. The check is shallow on purpose; the API wrote it.
export function parseChatEvent(event: string, data: string): ChatEvent | null {
  let value: unknown;
  try {
    value = JSON.parse(data);
  } catch {
    return null;
  }
  if (!isRecord(value) || value.type !== event) return null;
  switch (event) {
    case "partial":
      return typeof value.text === "string" ? (value as ChatEvent) : null;
    case "action":
      return isRecord(value.action) && typeof value.action.tool === "string"
        ? (value as ChatEvent)
        : null;
    case "done":
    case "failed":
      return isTurn(value.turn) ? (value as ChatEvent) : null;
    default:
      return null;
  }
}
