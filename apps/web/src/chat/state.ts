import type { ActionRecord, ChatEvent, TurnView } from "./sse";
import type { FailureCode, RefusalKind } from "./failure";

// What the playground page holds about one chat, as a pure reducer: every step of a send, a broken stream
// and a reload ends in one of these actions, so the whole behaviour is testable with no browser.
//
// Every send has its key. Whatever arrives later from a send (an event, a break, a refusal, a read) carries
// the chat's id and that key, and is dropped when the page is no longer on that chat or that send: a stream
// that was left behind by "new chat" can never write into the new one. A read that follows no send of ours
// (a reload in the middle of a turn, another tab's turn) carries `key: null` and only the chat's id counts.
// `version` is null for a chat on the draft (T368). `sameAsDraft` is a chat asked for on the draft that opened on a
// published version, which is the same; it is known only when the chat is opened.
export type Chat = { id: string; version: number | null; greeting: string; sameAsDraft?: boolean };

// A message the browser has sent and not yet seen the end of. `key` is its idempotency key.
// `before` is how many turns the chat had when it was sent, to tell later whether it was stored.
export type Pending = {
  key: string;
  text: string;
  partial: string;
  actions: ActionRecord[];
  before: number;
};

// A message that was not answered and not stored as a turn. It keeps its own text and key: "try again"
// sends exactly this text, with this key when `reuse` (it is not known that the API did not get it, and the
// same key makes a second try the same message and never a second answer).
export type RefusedMessage = {
  kind: "refusal";
  refusal: RefusalKind;
  text: string;
  key: string;
  reuse: boolean;
  // The text went back into the composer (it was empty). Otherwise the person had typed something else,
  // which stays, and the text is only on the notice.
  restored: boolean;
};

export type Notice =
  | RefusedMessage
  // The stream ended without its `done` or `failed` (the connection broke). The turn is stored by the API
  // whatever happens, so the page reads the chat again until it is there. Calm: it usually repairs itself.
  | { kind: "lost" }
  // The reads kept failing until the page's patience ran out. The person can ask again.
  | { kind: "readFailed" }
  // The reads worked and the turn is still running after the page's patience ran out.
  | { kind: "stillRunning" };

// What a screen reader is told, once, when something is complete: the actions first (a message taken is the
// important outcome), then the reply. `n` makes two equal announcements two.
export type Announcement =
  | { n: number; kind: "reply"; text: string; actions: string[] }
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
  // Keeps what is typed: "new chat" from a full chat must not lose the text that did not fit.
  | { type: "open"; chat: Chat; turns: TurnView[] }
  | { type: "type"; text: string }
  | { type: "send"; chat: string; key: string; text: string }
  | { type: "event"; chat: string; key: string; event: ChatEvent }
  // `key` is null for a refusal that has no send of ours (a chat that is gone, found by a read).
  | {
      type: "refused";
      chat: string;
      key: string | null;
      refusal: RefusalKind;
      reuse: boolean;
    }
  | { type: "broken"; chat: string; key: string }
  | { type: "read"; chat: string; key: string | null; turns: TurnView[] }
  | { type: "readFailed"; chat: string; key: string | null }
  | { type: "giveUp"; chat: string; key: string | null }
  // "Check again" was pressed: the notice that offered it goes while the page reads.
  | { type: "checking"; chat: string };

export const isRunning = (state: State): boolean =>
  state.pending !== null || state.turns.some((turn) => turn.state === "running");

// The chat cannot take another message (it is full, or gone): the only thing to do is a new chat.
export const isClosed = (state: State): boolean =>
  state.notice?.kind === "refusal" &&
  (state.notice.refusal === "full" || state.notice.refusal === "gone");

// The key a send of `text` uses: the key of the refused message when it is the same text and the API may have
// got it, else a new one.
export function keyFor(state: State, text: string, fresh: () => string): string {
  const notice = state.notice;
  return notice?.kind === "refusal" && notice.reuse && notice.key !== "" && notice.text === text
    ? notice.key
    : fresh();
}

// Does an answer that names `chat` and `key` belong to what the page is doing now?
function mine(state: State, chat: string, key: string | null): boolean {
  if (state.chat?.id !== chat) return false;
  return key === null || state.pending?.key === key;
}

function upsert(turns: TurnView[], turn: TurnView): TurnView[] {
  const others = turns.filter((other) => other.turn !== turn.turn);
  return [...others, turn].sort((a, b) => a.turn - b.turn);
}

function replyText(turn: TurnView): string {
  return (turn.reply?.parts ?? [])
    .flatMap((part) => (part.type === "text" ? [part.text] : []))
    .join("\n");
}

// What the notice becomes when the turn that was running ends: the transient ones go, a message that was
// refused stays (the person may still want to send it), and "she is still answering" is no longer true.
function afterEnd(notice: Notice | null): Notice | null {
  if (notice?.kind !== "refusal") return null;
  return notice.refusal === "busy" ? { ...notice, refusal: "unavailable", reuse: false } : notice;
}

// A turn ended: tell the reader once.
function ended(state: State, turn: TurnView): State {
  const n = (state.announcement?.n ?? 0) + 1;
  const announcement: Announcement =
    turn.state === "replied"
      ? {
          n,
          kind: "reply",
          text: replyText(turn),
          actions: (turn.actions ?? []).map((action) => action.result),
        }
      : { n, kind: "failed", code: turn.failure_code ?? null };
  return { ...state, pending: null, notice: afterEnd(state.notice), announcement };
}

// The message was not answered and is not a turn: it keeps its text and key on the notice, and its text goes
// back into an empty composer.
function refuse(
  state: State,
  refusal: RefusalKind,
  reuse: boolean,
  message: { text: string; key: string } | null,
): State {
  const text = message?.text ?? "";
  const restored = text !== "" && state.draft === "";
  return {
    ...state,
    pending: null,
    draft: restored ? text : state.draft,
    notice: { kind: "refusal", refusal, text, key: message?.key ?? "", reuse, restored },
  };
}

export function reduce(state: State, action: Action): State {
  switch (action.type) {
    case "open":
      return { ...INITIAL, chat: action.chat, turns: action.turns, draft: state.draft };
    case "type":
      return { ...state, draft: action.text };
    case "send":
      if (state.chat?.id !== action.chat) return state;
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
      if (state.pending === null || !mine(state, action.chat, action.key)) return state;
      const { event } = action;
      if (event.type === "partial") {
        return { ...state, pending: { ...state.pending, partial: event.text } };
      }
      if (event.type === "action") {
        return {
          ...state,
          pending: { ...state.pending, actions: [...state.pending.actions, event.action] },
        };
      }
      return ended({ ...state, turns: upsert(state.turns, event.turn) }, event.turn);
    }
    case "refused": {
      if (!mine(state, action.chat, action.key)) return state;
      return refuse(state, action.refusal, action.reuse, state.pending);
    }
    case "broken":
      if (state.pending === null || !mine(state, action.chat, action.key)) return state;
      return { ...state, notice: { kind: "lost" } };
    case "read": {
      if (!mine(state, action.chat, action.key)) return state;
      const last = action.turns.at(-1);
      const next = { ...state, turns: action.turns };
      // Still running: the page goes on waiting, and the text shown so far stays until the reply replaces it.
      if (last?.state === "running") return next;
      const sent = state.pending;
      // A message that never reached the API (the chat has no more turns than before it). It may still have
      // been on its way when the connection broke, so the same key goes with a second try.
      if (sent !== null && action.turns.length <= sent.before) {
        return refuse(next, "unavailable", true, sent);
      }
      const waited = sent !== null || state.turns.some((turn) => turn.state === "running");
      if (last === undefined || !waited)
        return { ...next, pending: null, notice: afterEnd(state.notice) };
      return ended(next, last);
    }
    case "readFailed":
      if (!mine(state, action.chat, action.key)) return state;
      return { ...state, notice: { kind: "readFailed" } };
    case "giveUp":
      if (!mine(state, action.chat, action.key)) return state;
      return { ...state, notice: { kind: "stillRunning" } };
    case "checking":
      if (state.chat?.id !== action.chat) return state;
      return state.notice?.kind === "readFailed" || state.notice?.kind === "stillRunning"
        ? { ...state, notice: null }
        : state;
  }
}
