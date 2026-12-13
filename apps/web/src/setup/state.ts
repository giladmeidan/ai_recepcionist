import type { components } from "@aibos/api-contracts";
import type { FlowAction } from "../chat/flow";
import type { RefusalKind } from "../chat/failure";

// What the setup screen holds about the interview (T203), as a pure reducer in the playground's pattern
// (`chat/state.ts`): every step of a send, a broken stream and a reload ends in one of these actions, so the whole
// behaviour is testable with no browser. The flows that dispatch them are the playground's (`chat/flow.ts`); the
// interview has one "chat" per business, so its id is the business's.
type Schemas = components["schemas"];
export type InterviewTurn = Schemas["InterviewTurn"];
export type InterviewEvent = Schemas["InterviewEvent"];

export type Recorded = Schemas["InterviewRecorded"];

// `recorded`: what the answer wrote, once its write committed (T224); null until then. It moves the bubble's stage and
// ends nothing.
export type Pending = {
  key: string;
  text: string;
  partial: string;
  before: number;
  recorded: Recorded | null;
};

// The details the screen says it wrote ("רשמתי N פרטים"): the changes and the "has none" notes, as the finished turn's
// own announcement counts them.
export const recordedCount = (recorded: Recorded): number => recorded.changes + recorded.nones;

// Which line the stage shows (`Setup.chapters.stage`): what was recorded; else, when a bare "yes" approved the waiting
// suggestion code offered (T235), that; else that nothing was found. `confirmations` is left out of the wire at 0.
// `afterOffer` (T235 U1): the message answers an offer. A bare "no", or a "yes" that code refused (a stale tab, a value that
// changed), records nothing and is not "nothing found to record": it says no recorded line at all (`none`) and the reply
// says what happened.
export function stageOf(
  recorded: Recorded,
  afterOffer = false,
): {
  key: "recorded" | "confirmed" | "nothing" | "none";
  count: number;
} {
  const count = recordedCount(recorded);
  if (count > 0) return { key: "recorded", count };
  if ((recorded.confirmations ?? 0) > 0) return { key: "confirmed", count };
  return { key: afterOffer ? "none" : "nothing", count };
}

// A message that was not answered and not stored: its text and key stay ("try again" sends this text, with this
// key when `reuse`), and its text goes back into an empty composer.
export type Refused = {
  kind: "refusal";
  refusal: RefusalKind;
  text: string;
  key: string;
  reuse: boolean;
  restored: boolean;
};

export type Notice = Refused | { kind: "lost" } | { kind: "readFailed" } | { kind: "stillRunning" };

// What a screen reader is told, once, when a turn is complete. `n` makes two equal announcements two.
export type Announcement = { n: number; turn: InterviewTurn };

export type State = {
  chat: string;
  turns: InterviewTurn[];
  pending: Pending | null;
  notice: Notice | null;
  announcement: Announcement | null;
  draft: string;
};

// `refreshed`: the turns read again after an undo, a skip or a move, outside a send's flow. It never ends or refuses a
// send: while one runs the reducer keeps its own turns (the flow reads them when the send is over).
export type Action =
  | FlowAction<InterviewTurn, InterviewEvent>
  | { type: "type"; text: string }
  | { type: "checking" }
  | { type: "refreshed"; turns: InterviewTurn[] };

export function initial(chat: string, turns: InterviewTurn[]): State {
  return { chat, turns, pending: null, notice: null, announcement: null, draft: "" };
}

export const isRunning = (state: State): boolean =>
  state.pending !== null || state.turns.some((turn) => turn.state === "running");

export function keyFor(state: State, text: string, fresh: () => string): string {
  const notice = state.notice;
  return notice?.kind === "refusal" && notice.reuse && notice.key !== "" && notice.text === text
    ? notice.key
    : fresh();
}

function mine(state: State, chat: string, key: string | null): boolean {
  if (state.chat !== chat) return false;
  return key === null || state.pending?.key === key;
}

function upsert(turns: InterviewTurn[], turn: InterviewTurn): InterviewTurn[] {
  return [...turns.filter((other) => other.turn !== turn.turn), turn].sort(
    (a, b) => a.turn - b.turn,
  );
}

function afterEnd(notice: Notice | null): Notice | null {
  if (notice?.kind !== "refusal") return null;
  return notice.refusal === "busy" ? { ...notice, refusal: "unavailable", reuse: false } : notice;
}

function ended(state: State, turn: InterviewTurn): State {
  const n = (state.announcement?.n ?? 0) + 1;
  return { ...state, pending: null, notice: afterEnd(state.notice), announcement: { n, turn } };
}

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
    case "type":
      return { ...state, draft: action.text };
    case "send":
      if (state.chat !== action.chat) return state;
      return {
        ...state,
        pending: {
          key: action.key,
          text: action.text,
          partial: "",
          before: state.turns.length,
          recorded: null,
        },
        notice: null,
        draft: state.draft.trim() === action.text ? "" : state.draft,
      };
    case "event": {
      if (state.pending === null || !mine(state, action.chat, action.key)) return state;
      const { event } = action;
      if (event.type === "recorded") {
        return { ...state, pending: { ...state.pending, recorded: event } };
      }
      if (event.type === "partial") {
        return { ...state, pending: { ...state.pending, partial: event.text } };
      }
      return ended({ ...state, turns: upsert(state.turns, event.turn) }, event.turn);
    }
    case "refused":
      if (!mine(state, action.chat, action.key)) return state;
      return refuse(state, action.refusal, action.reuse, state.pending);
    case "broken":
      if (state.pending === null || !mine(state, action.chat, action.key)) return state;
      return { ...state, notice: { kind: "lost" } };
    case "read": {
      if (!mine(state, action.chat, action.key)) return state;
      const last = action.turns.at(-1);
      const next = { ...state, turns: action.turns };
      if (last?.state === "running") return next;
      const sent = state.pending;
      if (sent !== null && action.turns.length <= sent.before) {
        return refuse(next, "unavailable", true, sent);
      }
      const waited = sent !== null || state.turns.some((turn) => turn.state === "running");
      if (last === undefined || !waited) {
        return { ...next, pending: null, notice: afterEnd(state.notice) };
      }
      return ended(next, last);
    }
    case "readFailed":
      if (!mine(state, action.chat, action.key)) return state;
      return { ...state, notice: { kind: "readFailed" } };
    case "giveUp":
      if (!mine(state, action.chat, action.key)) return state;
      return { ...state, notice: { kind: "stillRunning" } };
    case "refreshed":
      return isRunning(state) ? state : { ...state, turns: action.turns };
    case "checking":
      return state.notice?.kind === "readFailed" || state.notice?.kind === "stillRunning"
        ? { ...state, notice: null }
        : state;
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isCount(value: unknown): boolean {
  return typeof value === "number" && Number.isInteger(value) && value >= 0;
}

function isTurn(value: unknown): value is InterviewTurn {
  return (
    isRecord(value) &&
    Number.isInteger(value.turn) &&
    typeof value.owner_text === "string" &&
    (value.state === "running" || value.state === "replied" || value.state === "failed")
  );
}

// One event of the interview's stream as the contract has it, or null (an event this page does not know, or one
// whose shape is not the contract's). Shallow on purpose: the API wrote it.
export function parseInterviewEvent(event: string, data: string): InterviewEvent | null {
  let value: unknown;
  try {
    value = JSON.parse(data);
  } catch {
    return null;
  }
  if (!isRecord(value) || value.type !== event) return null;
  switch (event) {
    case "partial":
      return typeof value.text === "string" ? (value as InterviewEvent) : null;
    case "recorded":
      // `confirmations` (T235) is left out of the wire when 0: absent is fine, present must be a count.
      return ["changes", "nones", "suggestions", "refused"].every((name) => isCount(value[name])) &&
        (value.confirmations === undefined || isCount(value.confirmations))
        ? (value as InterviewEvent)
        : null;
    case "done":
    case "failed":
      return isTurn(value.turn) ? (value as InterviewEvent) : null;
    default:
      return null;
  }
}
