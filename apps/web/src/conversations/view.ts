import type { InboxDetail, InboxRow, InboxTurn, StaffReply } from "../api/conversations";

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

// The customer as the owner reads her: the last four digits of her number, or nothing when she has none.
export const hasNumber = (phoneLast4: string | null): phoneLast4 is string =>
  phoneLast4 !== null && phoneLast4 !== "";

// One line of the transcript: a turn, or something the team wrote. Sorted by time; at the same instant the turn is first.
export type Entry =
  { kind: "turn"; at: string; turn: InboxTurn } | { kind: "staff"; at: string; reply: StaffReply };

export function timeline(detail: Pick<InboxDetail, "turns" | "staff_replies">): Entry[] {
  const entries: Entry[] = [
    ...detail.turns.map((turn) => ({ kind: "turn", at: turn.at, turn }) as const),
    ...detail.staff_replies.map(
      (reply) => ({ kind: "staff", at: reply.created_at, reply }) as const,
    ),
  ];
  return entries
    .map((entry, index) => ({ entry, index }))
    .sort((a, b) => {
      const by = Date.parse(a.entry.at) - Date.parse(b.entry.at);
      if (by !== 0) return by;
      if (a.entry.kind !== b.entry.kind) return a.entry.kind === "turn" ? -1 : 1;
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
  | "unknown" {
  if (reply.delivery_status === "failed" && reply.delivery_error_code === "window_closed_at_send") {
    return "windowClosedAtSend";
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
  resume: boolean;
  takeOver: boolean;
};

export function controlsOf(
  detail: Pick<InboxDetail, "paused" | "window_open" | "live">,
  manage: boolean,
): Controls {
  if (!manage) return { reply: false, windowClosedNotice: false, resume: false, takeOver: false };
  return {
    reply: detail.paused && detail.window_open,
    windowClosedNotice: detail.paused && !detail.window_open,
    resume: detail.paused,
    takeOver: !detail.paused && detail.live && detail.window_open,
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
] as const;
export const reasonWord = (reason: string): (typeof HANDOFF_REASONS)[number] =>
  HANDOFF_REASONS.find((known) => known === reason) ?? "other";

export type CountKey = keyof InboxRow["counts"];
