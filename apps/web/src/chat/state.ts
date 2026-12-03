import type { ActionRecord, ChatEvent, TurnView } from "./sse";
import type { FailureCode, RefusalKind } from "./failure";

// What the playground page holds about one chat, as a pure reducer: every step of a send, a broken stream
// and a reload ends in one of these actions, so the whole behaviour is testable with no browser.
export type Chat = { id: string; version: number; greeting: string };

// A message the browser has sent and not yet seen the end of. `key` is its idempotency key.
// `before` is how many turns the chat had when it was sent, to tell later whether it was stored.
export type Pending = {
  key: string;
  text: string;
  partial: string;
  actions: ActionRecord[];
  before: number;
};

export type Notice =
  // The send was refused before anything was stored (`refusal.*`).
  | { kind: "refusal"; refusal: RefusalKind }
  // The stream ended without its `done` or `failed` (the connection broke). The turn is stored by the API
  // whatever happens, so the page reads the chat again until it is there.
  | { kind: "lost" }
  // A read of the chat failed.
  | { kind: "readFailed" }
  // A turn that is still running after the page's patience ran out.
  | { kind: "stillRunning" };

// What a screen reader is told, once, when something is complete. `n` makes two equal announcements two.
export type Announcement =
  | { n: number; kind: "reply"; text: string }
  | { n: number; kind: "failed"; code: FailureCode | null };

export type State = {
  chat: Chat | null;
  turns: TurnView[];
  pending: Pending | null;
  notice: Notice | null;
  announcement: Announcement | null;
  // The composer's text.
  draft: string;
};

export const INITIAL: State = {
  chat: null,
  turns: [],
  pending: null,
  notice: null,
  announcement: null,
  draft: "",
};

export type Action =
  | { type: "open"; chat: Chat; turns: TurnView[] }
  | { type: "type"; text: string }
  | { type: "send"; key: string; text: string }
  | { type: "event"; event: ChatEvent }
  | { type: "refused"; refusal: RefusalKind }
  | { type: "broken" }
  | { type: "read"; turns: TurnView[] }
  | { type: "readFailed" }
  | { type: "giveUp" };

export const isRunning = (state: State): boolean =>
  state.pending !== null || state.turns.some((turn) => turn.state === "running");

function upsert(turns: TurnView[], turn: TurnView): TurnView[] {
  const others = turns.filter((other) => other.turn !== turn.turn);
  return [...others, turn].sort((a, b) => a.turn - b.turn);
}

function replyText(turn: TurnView): string {
  return (turn.reply?.parts ?? [])
    .flatMap((part) => (part.type === "text" ? [part.text] : []))
    .join("\n");
}

// A turn ended: tell the reader once, and give a failed turn's text back to an empty composer.
function ended(state: State, turn: TurnView, sent: string | null): State {
  const n = (state.announcement?.n ?? 0) + 1;
  const announcement: Announcement =
    turn.state === "replied"
      ? { n, kind: "reply", text: replyText(turn) }
      : { n, kind: "failed", code: turn.failure_code ?? null };
  const draft = turn.state === "failed" && state.draft === "" && sent ? sent : state.draft;
  return { ...state, pending: null, notice: null, announcement, draft };
}

export function reduce(state: State, action: Action): State {
  switch (action.type) {
    case "open":
      return { ...INITIAL, chat: action.chat, turns: action.turns };
    case "type":
      return { ...state, draft: action.text };
    case "send":
      return {
        ...state,
        pending: {
          key: action.key,
          text: action.text,
          partial: "",
          actions: [],
          before: state.turns.length,
        },
        notice: null,
        // The composer empties when what it holds is what was sent. A choice button or "try again" sends
        // other text, and what the person is typing stays.
        draft: state.draft.trim() === action.text ? "" : state.draft,
      };
    case "event": {
      const { event } = action;
      if (state.pending === null) return state;
      if (event.type === "partial") {
        return { ...state, pending: { ...state.pending, partial: event.text } };
      }
      if (event.type === "action") {
        return {
          ...state,
          pending: { ...state.pending, actions: [...state.pending.actions, event.action] },
        };
      }
      return ended(
        { ...state, turns: upsert(state.turns, event.turn) },
        event.turn,
        state.pending.text,
      );
    }
    case "refused": {
      if (state.pending === null) return state;
      const draft = state.draft === "" ? state.pending.text : state.draft;
      return {
        ...state,
        pending: null,
        draft,
        notice: { kind: "refusal", refusal: action.refusal },
      };
    }
    case "broken":
      return { ...state, notice: { kind: "lost" } };
    case "read": {
      const last = action.turns.at(-1);
      const next = { ...state, turns: action.turns };
      if (last?.state === "running") return next;
      const sent = state.pending?.text;
      // A message that never reached the API (the chat has no more turns than before it) goes back to the
      // composer.
      if (sent !== undefined && action.turns.length <= state.pending!.before) {
        return refusedLike(next, sent);
      }
      const waited = sent !== undefined || state.turns.some((turn) => turn.state === "running");
      if (last === undefined || !waited) return { ...next, pending: null, notice: null };
      return ended(next, last, sent ?? null);
    }
    case "readFailed":
      return { ...state, notice: { kind: "readFailed" } };
    case "giveUp":
      return { ...state, notice: { kind: "stillRunning" } };
  }
}

// The message was never stored: its text returns to an empty composer, and the page says it was not sent.
function refusedLike(state: State, text: string): State {
  return {
    ...state,
    pending: null,
    draft: state.draft === "" ? text : state.draft,
    notice: { kind: "refusal", refusal: "unavailable" },
  };
}
