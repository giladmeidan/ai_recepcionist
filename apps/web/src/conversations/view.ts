import type {
  HeldMessage,
  InboxDetail,
  InboxRow,
  InboxTurn,
  StaffReply,
} from "../api/conversations";
import { BLOCK_REASONS, type BlockReason } from "./constants";

// What the log holds in place of a message that was not text, and of one that came after the 24-hour window: the API's own
// fixed lines (`receptionist/whatsapp_texts.py`, `NON_TEXT_MARKER` and `WINDOW_CLOSED_MARKER`), in English, written for the
// model's history. The screen says them in its own words. Only the whole text counts: a customer who types these words is
// a customer who wrote them, and is shown as such.
export const NON_TEXT_MARKER = "[The customer sent a message that is not text.]";
export const WINDOW_CLOSED_MARKER = "[The customer's message arrived after the window closed.]";

export type Said = "text" | "non_text" | "late";

export function whatSaid(customerText: string): Said {
  if (customerText === NON_TEXT_MARKER) return "non_text";
  if (customerText === WINDOW_CLOSED_MARKER) return "late";
  return "text";
}

// The kinds the list names in place of a preview: `audio` and `image` have words, anything else is "not text".
export function kindWord(kind: string | null): "audio" | "image" | "other" {
  return kind === "audio" || kind === "image" ? kind : "other";
}

// Whether what was typed is a number of five digits or more (T367): an operator or a viewer is searched by the last
// four only, so it finds nobody by number for them. The API's own rule for what is a number (`number_terms`).
export function longNumber(typed: string): boolean {
  const kept = typed.replace(/[\s\p{Cf}]/gu, "");
  return /^[0-9+()-]*$/.test(kept) && kept.replace(/[^0-9]/g, "").length > 4;
}

// The customer as the owner reads her: the last four digits of her number, or nothing when she has none.
export const hasNumber = (phoneLast4: string | null): phoneLast4 is string =>
  phoneLast4 !== null && phoneLast4 !== "";

// One line of the transcript: a turn, something the team wrote, or (T321) a message she sent that nobody answered because
// she was blocked. Sorted by time; at the same instant the turn is first, then the team's, then the held one.
export type Entry =
  | { kind: "turn"; at: string; turn: InboxTurn }
  | { kind: "staff"; at: string; reply: StaffReply }
  | { kind: "held"; at: string; message: HeldMessage };

const RANK = { turn: 0, staff: 1, held: 2 } as const;

// What she sent while blocked has no chat of its own (the API keeps no chat on a message), so it is drawn in the chat of hers
// that is the newest and in no other: an older chat does not end with what she wrote days after it (T321, review R2).
export function timeline(
  detail: Pick<InboxDetail, "turns" | "staff_replies" | "held_messages" | "newest_chat">,
): Entry[] {
  const entries: Entry[] = [
    ...detail.turns.map((turn) => ({ kind: "turn", at: turn.at, turn }) as const),
    ...detail.staff_replies.map(
      (reply) => ({ kind: "staff", at: reply.created_at, reply }) as const,
    ),
    ...(detail.newest_chat
      ? detail.held_messages.map((message) => ({ kind: "held", at: message.at, message }) as const)
      : []),
  ];
  return entries
    .map((entry, index) => ({ entry, index }))
    .sort((a, b) => {
      const by = Date.parse(a.entry.at) - Date.parse(b.entry.at);
      if (by !== 0) return by;
      if (a.entry.kind !== b.entry.kind) return RANK[a.entry.kind] - RANK[b.entry.kind];
      return a.index - b.index;
    })
    .map(({ entry }) => entry);
}

// The words key of a reply's delivery: its status, or for a reply the worker did not send because the window closed
// meanwhile, its own line. Any other error code is one of the provider's: the status says it, the code is never shown.
export function deliveryWord(
  reply: Pick<StaffReply, "delivery_status" | "delivery_error_code">,
):
  | "queued"
  | "pending"
  | "sent"
  | "delivered"
  | "read"
  | "failed"
  | "windowClosedAtSend"
  | "contactBlockedAtSend"
  | "unknown" {
  if (reply.delivery_status === "failed" && reply.delivery_error_code === "window_closed_at_send") {
    return "windowClosedAtSend";
  }
  // T321: written before she was blocked and not sent after it.
  if (
    reply.delivery_status === "failed" &&
    reply.delivery_error_code === "contact_blocked_at_send"
  ) {
    return "contactBlockedAtSend";
  }
  return reply.delivery_status;
}

// How a delivery looks: a reply that did not go out is the danger tone; one still on its way, the neutral one.
export function deliveryTone(
  word: ReturnType<typeof deliveryWord>,
): "neutral" | "brand" | "danger" | "warning" {
  switch (word) {
    case "failed":
    case "windowClosedAtSend":
    case "contactBlockedAtSend":
      return "danger";
    case "unknown":
      return "warning";
    case "delivered":
    case "read":
      return "brand";
    default:
      return "neutral";
  }
}

// Which controls the person is offered on a chat: only a member who may write (owner and administrator) is offered
// any, and what is offered follows the chat's state. The API decides again on every press.
export type Controls = {
  reply: boolean;
  windowClosedNotice: boolean;
  blockedNotice: boolean;
  resume: boolean;
  takeOver: boolean;
};

// A blocked contact (T321) is written to by no one: no box, no take-over, and the notice of the box says so
// (`blockedNotice`, with the way to unblock, for a person who may). Being blocked is the one thing the chat says about
// itself: a pause she was in is said again when the block is lifted, so "החזרת השיחה למזכירה" waits for then too (the
// API would still accept it; it would change nothing the owner could see while she is blocked).
export function controlsOf(
  detail: Pick<InboxDetail, "paused" | "window_open" | "live" | "blocked">,
  manage: boolean,
): Controls {
  if (!manage) {
    return {
      reply: false,
      windowClosedNotice: false,
      blockedNotice: false,
      resume: false,
      takeOver: false,
    };
  }
  const free = !detail.blocked;
  return {
    reply: free && detail.paused && detail.window_open,
    windowClosedNotice: free && detail.paused && !detail.window_open,
    blockedNotice: !free,
    resume: free && detail.paused,
    takeOver: free && !detail.paused && detail.live && detail.window_open,
  };
}

// The reasons of a handoff the screen has words for; any other is "other".
export const HANDOFF_REASONS = [
  "customer_requested",
  "complaint",
  "cannot_answer",
  "other",
  "contact_limit",
  "owner_took_over",
  "receptionist_failed",
] as const;
export const reasonWord = (reason: string): (typeof HANDOFF_REASONS)[number] =>
  HANDOFF_REASONS.find((known) => known === reason) ?? "other";

export type CountKey = keyof InboxRow["counts"];

// ---- the details panel (T325) -----------------------------------------------------------------------------------
// What the panel beside the chat reads out of the chat the API already returned: no call of its own.

// The newest moment in the chat: her last turn or the team's last reply, else when it started.
export function lastActivity(
  detail: Pick<InboxDetail, "turns" | "staff_replies" | "started_at">,
): string {
  let latest = detail.started_at;
  for (const at of [
    ...detail.turns.map((turn) => turn.at),
    ...detail.staff_replies.map((reply) => reply.created_at),
  ]) {
    if (Date.parse(at) > Date.parse(latest)) latest = at;
  }
  return latest;
}

const unique = (words: readonly string[]) => [
  ...new Set(words.map((word) => word.trim()).filter((word) => word !== "")),
];

// The names the customer gave when she booked, left a message or a lead: only what she wrote, never a guess. First the
// header's, the newest over all her chats (T367): the messages and leads here are this chat's only.
export function namesGiven(
  detail: Pick<InboxDetail, "customer_name" | "bookings" | "messages_taken" | "leads">,
): string[] {
  return unique([
    detail.customer_name ?? "",
    ...detail.bookings.map((booking) => booking.customer_name),
    ...detail.messages_taken.map((taken) => taken.customer_name),
    ...detail.leads.map((lead) => lead.customer_name),
  ]);
}

// The services that came up: those she booked and those a lead names.
export function servicesNamed(detail: Pick<InboxDetail, "bookings" | "leads">): string[] {
  return unique([
    ...detail.bookings.map((booking) => booking.service_name),
    ...detail.leads.flatMap((lead) => (lead.service_name === null ? [] : [lead.service_name])),
  ]);
}

// The customer's counts: the list's own when her row is on this page, else what this chat's detail holds (her bookings,
// messages, leads and other chats are hers; the handoffs and the failures are this chat's).
export function countsOf(
  detail: Pick<
    InboxDetail,
    "contact_id" | "bookings" | "messages_taken" | "leads" | "handoffs" | "other_chats" | "turns"
  >,
  rows: readonly InboxRow[],
): InboxRow["counts"] {
  const row = rows.find((one) => one.contact_id === detail.contact_id);
  if (row !== undefined) return row.counts;
  return {
    chats: Math.max(detail.other_chats.length, 1),
    bookings: detail.bookings.length,
    messages_taken: detail.messages_taken.length,
    leads: detail.leads.length,
    handoffs: detail.handoffs.length,
    unanswered: 0,
    failed_turns: detail.turns.filter(
      (turn) => turn.state === "failed" && turn.failure_code !== "paused",
    ).length,
    refused_tools: 0,
  };
}

// The newest handoff of the chat (the reason it waits), or none.
export function latestHandoff<T extends { created_at: string }>(handoffs: readonly T[]): T | null {
  let latest: T | null = null;
  for (const handoff of handoffs) {
    if (latest === null || Date.parse(handoff.created_at) >= Date.parse(latest.created_at)) {
      latest = handoff;
    }
  }
  return latest;
}

// Whether a paused chat still waits for a person (T360): once the team has answered her the API says `staff_answered`, and
// the chat stays paused.
export const isWaiting = (chat: Pick<InboxDetail, "paused" | "outcome">): boolean =>
  chat.paused && chat.outcome !== "staff_answered";

// What the person can do next with the chat, as a key of `Conversations.details.next`: the one control in the chat's
// header says the same; a viewer is told only what is going on.
export type NextStep =
  | "answerThenResume"
  | "answered"
  | "answeredViewer"
  | "windowClosedResume"
  | "waitingForTeam"
  | "canTakeOver"
  | "receptionistAnswers"
  | "resumed"
  | "over";

export function nextStep(
  detail: Pick<InboxDetail, "paused" | "window_open" | "live" | "resumed" | "outcome">,
  manage: boolean,
): NextStep {
  if (detail.paused) {
    if (!manage) return isWaiting(detail) ? "waitingForTeam" : "answeredViewer";
    if (!detail.window_open) return "windowClosedResume";
    return isWaiting(detail) ? "answerThenResume" : "answered";
  }
  if (detail.resumed) return "resumed";
  if (!detail.live) return "over";
  return manage && detail.window_open ? "canTakeOver" : "receptionistAnswers";
}

// The one control of the chat's header: give it back when paused, take it over when it may be, else none.
export function headerControl(controls: Controls): "resume" | "takeOver" | null {
  if (controls.resume) return "resume";
  if (controls.takeOver) return "takeOver";
  return null;
}

// ---- a blocked contact (T321) ------------------------------------------------------------------------------------

// The reasons of a block the screen has words for; any other (or none) is no reason said.
export const blockReasonWord = (reason: string | null): BlockReason | null =>
  BLOCK_REASONS.find((known) => known === reason) ?? null;

// A period of the block history as the screen says it: who (`you`, or another user of the business: no names exist) and
// whether it is still open. The newest first, as the API sends them.
export const blockWho = (byYou: boolean | null): "you" | "other" =>
  byYou === true ? "you" : "other";

// Whether the chat says it is paused: a blocked contact's pause is not said (T321): the block is what the owner reads.
export const pausedShown = (detail: Pick<InboxDetail, "paused" | "blocked">): boolean =>
  detail.paused && !detail.blocked;
