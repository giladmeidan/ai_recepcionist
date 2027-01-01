import "server-only";
import type { components } from "@aibos/api-contracts";
import { UUID_PATTERN } from "../business/id";
import type { BlockReason, InboxFilter } from "../conversations/constants";
import { isRecord, logShape, read, type ReadFailure } from "./call";
import { apiRequest, logFailure, type Options } from "./request";

// "שיחות" (T309): the customers who wrote on WhatsApp, one chat read in full, and the three things an owner or an
// administrator does with a chat (write to the customer, give it back, take it over). Types are the contract's; the
// guards are shallow, the API checked every field. Nothing here logs a body: a customer's words and a reply are text
// the owner and the customer wrote, and a log line holds a method, a route with its ids replaced, a status and a code.
type Schemas = components["schemas"];

export type BlockView = Schemas["BlockView"];
export type HeldMessage = Schemas["HeldMessageView"];
export type InboxPage = Schemas["InboxPage"];
export type InboxRow = Schemas["InboxRow"];
export type InboxDetail = Schemas["InboxDetail"];
export type InboxTurn = Schemas["InboxTurn"];
export type InboxOutcome = InboxRow["outcome"];
export type StaffReply = Schemas["StaffReplyView"];
export type DeliveryStatus = StaffReply["delivery_status"];

export type { InboxFilter };

const base = (businessId: string) => `/v1/businesses/${businessId}/conversations`;

function toPage(body: unknown): InboxPage | null {
  if (!isRecord(body) || !Array.isArray(body.rows) || !isRecord(body.totals)) return null;
  for (const row of body.rows) {
    if (
      !isRecord(row) ||
      typeof row.conversation_id !== "string" ||
      typeof row.contact_id !== "string" ||
      typeof row.paused !== "boolean" ||
      typeof row.outcome !== "string" ||
      !isRecord(row.counts)
    ) {
      return null;
    }
  }
  return { ...body, next_cursor: body.next_cursor ?? null } as InboxPage;
}

function toDetail(body: unknown): InboxDetail | null {
  if (!isRecord(body) || typeof body.conversation_id !== "string") return null;
  if (typeof body.paused !== "boolean" || typeof body.window_open !== "boolean") return null;
  if (typeof body.blocked !== "boolean") return null;
  for (const list of [
    body.turns,
    body.staff_replies,
    body.handoffs,
    body.messages_taken,
    body.leads,
    body.bookings,
    body.other_chats,
    body.block_history,
    body.held_messages,
  ]) {
    if (!Array.isArray(list)) return null;
  }
  return body as InboxDetail;
}

// The list: paused contacts first, then the newest. `cursor` is the API's own, from the page before. Any member.
export async function readInbox(
  accessToken: string,
  businessId: string,
  query: { filter: InboxFilter; cursor: string | null },
  options: Options = {},
): Promise<{ status: "ok"; page: InboxPage } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const params = new URLSearchParams({ filter: query.filter });
  if (query.cursor !== null) params.set("cursor", query.cursor);
  const result = await read(`${base(businessId)}?${params}`, accessToken, options, toPage);
  return result.status === "ok" ? { status: "ok", page: result.value } : result;
}

// How many customers wait for a person (T380): the number the list's `totals.waiting` says, without the list. Any member.
export async function countWaitingChats(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; waiting: number } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const result = await read(`${base(businessId)}/waiting/count`, accessToken, options, (body) =>
    isRecord(body) && Number.isInteger(body.waiting) ? { waiting: body.waiting as number } : null,
  );
  return result.status === "ok" ? { status: "ok", waiting: result.value.waiting } : result;
}

// One chat as the owner reads it. Any member.
export async function readChat(
  accessToken: string,
  businessId: string,
  conversationId: string,
  options: Options = {},
): Promise<{ status: "ok"; detail: InboxDetail } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId) || !UUID_PATTERN.test(conversationId)) {
    return { status: "error" };
  }
  const result = await read(
    `${base(businessId)}/${conversationId}/inbox`,
    accessToken,
    options,
    toDetail,
  );
  return result.status === "ok" ? { status: "ok", detail: result.value } : result;
}

// The customers `query` matches (T367), in the list's order, pages and filters. A POST, so that the words reach no
// address and no access log; a log line here holds the route and the answer's code, never the body. Any member.
export async function searchInbox(
  accessToken: string,
  businessId: string,
  asked: { query: string; filter: InboxFilter; cursor: string | null },
  options: Options = {},
): Promise<{ status: "ok"; page: InboxPage } | ReadFailure | { status: "invalid" }> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const route = `${base(businessId)}/search`;
  const answer = await apiRequest("POST", route, accessToken, options, asked);
  if (answer.kind !== "answer") return { status: "error" };
  if (answer.status === 401) return { status: "unauthenticated" };
  if (answer.status === 404) return { status: "not_found" };
  if (answer.status !== 200) {
    logFailure("POST", route, answer);
    return { status: answer.status === 422 ? "invalid" : "error" };
  }
  const page = toPage(answer.body);
  if (page !== null) return { status: "ok", page };
  logShape("POST", route, 200);
  return { status: "error" };
}

// A customer's full WhatsApp number, one chat at a time (T367; owner and administrator). The API records each one it
// answers. The number is never logged: a line holds the route and the answer's code.
export type PhoneResult =
  | { status: "ok"; phone: string }
  // The customer has no number.
  | { status: "no_phone" | "forbidden" | "not_found" | "unauthenticated" | "error" };

export async function revealPhone(
  accessToken: string,
  businessId: string,
  conversationId: string,
  options: Options = {},
): Promise<PhoneResult> {
  if (!UUID_PATTERN.test(businessId) || !UUID_PATTERN.test(conversationId)) {
    return { status: "error" };
  }
  const route = `${base(businessId)}/${conversationId}/phone`;
  const answer = await apiRequest("POST", route, accessToken, options);
  if (answer.kind !== "answer") return { status: "error" };
  if (answer.status === 200) {
    const phone = (answer.body as { phone?: unknown } | null)?.phone;
    // Digits with an optional "+": it becomes a `tel:` address.
    if (typeof phone === "string" && /^\+?[0-9]{3,20}$/.test(phone)) return { status: "ok", phone };
    logShape("POST", route, 200);
    return { status: "error" };
  }
  if (answer.status === 401) return { status: "unauthenticated" };
  logFailure("POST", route, answer);
  if (answer.status === 403) return { status: "forbidden" };
  if (answer.status !== 404) return { status: "error" };
  const code = (answer.body as { error?: { code?: unknown } } | null)?.error?.code;
  return { status: code === "no_phone" ? "no_phone" : "not_found" };
}

// What a write to a chat ends as. `refused` is a 409 whose code the screen words: nothing was stored (the chat is not
// paused, the window is closed, it is paused already, it is over, the customer is blocked).
export type RefusalCode =
  "not_paused" | "window_closed" | "already_paused" | "chat_over" | "contact_blocked";
const REFUSALS: readonly string[] = [
  "not_paused",
  "window_closed",
  "already_paused",
  "chat_over",
  "contact_blocked",
] satisfies RefusalCode[];

type Failure =
  | { status: "refused"; code: RefusalCode }
  // 422: the text is empty, too long or has a control character.
  | { status: "invalid" }
  | { status: "forbidden" | "not_found" | "unauthenticated" | "unavailable" | "error" };

async function post(
  route: string,
  accessToken: string,
  options: Options,
  expected: readonly number[],
  body?: unknown,
): Promise<{ status: "ok"; body: unknown; status_code: number } | Failure> {
  const answer = await apiRequest("POST", route, accessToken, options, body);
  if (answer.kind === "none") return { status: "unavailable" };
  if (answer.kind === "redirect") return { status: "error" };
  if (expected.includes(answer.status)) {
    return { status: "ok", body: answer.body, status_code: answer.status };
  }
  if (answer.status === 401) return { status: "unauthenticated" };
  logFailure("POST", route, answer);
  const code = (answer.body as { error?: { code?: unknown } } | null)?.error?.code;
  if (answer.status === 409 && typeof code === "string" && REFUSALS.includes(code)) {
    return { status: "refused", code: code as RefusalCode };
  }
  switch (answer.status) {
    case 403:
      return { status: "forbidden" };
    case 404:
      return { status: "not_found" };
    case 422:
      return { status: "invalid" };
    case 503:
      return { status: "unavailable" };
    default:
      return { status: "error" };
  }
}

export type ReplyResult = { status: "ok"; reply: StaffReply; repeat: boolean } | Failure;

// Writes to the customer of a paused chat. `clientKey` is one per reply the person sends and the SAME for a retry: the
// API answers a key it has already stored with the reply it stored (200), and sends nothing more. Sent once per call,
// never retried here.
export async function sendReply(
  accessToken: string,
  businessId: string,
  conversationId: string,
  reply: { text: string; clientKey: string },
  options: Options = {},
): Promise<ReplyResult> {
  if (!UUID_PATTERN.test(businessId) || !UUID_PATTERN.test(conversationId)) {
    return { status: "error" };
  }
  const result = await post(
    `${base(businessId)}/${conversationId}/replies`,
    accessToken,
    options,
    [200, 201],
    { text: reply.text, client_key: reply.clientKey },
  );
  if (result.status !== "ok") return result;
  const stored = result.body;
  if (
    !isRecord(stored) ||
    typeof stored.id !== "string" ||
    typeof stored.delivery_status !== "string"
  ) {
    return { status: "error" };
  }
  return { status: "ok", reply: stored as StaffReply, repeat: result.status_code === 200 };
}

export type ResumeResult = { status: "ok"; repeat: boolean } | Failure;

// Gives the chat back to the receptionist; the customer's next message starts a new chat. A second one is a 200 with
// `repeat` and changes nothing.
export async function resumeChat(
  accessToken: string,
  businessId: string,
  conversationId: string,
  options: Options = {},
): Promise<ResumeResult> {
  if (!UUID_PATTERN.test(businessId) || !UUID_PATTERN.test(conversationId)) {
    return { status: "error" };
  }
  const result = await post(
    `${base(businessId)}/${conversationId}/resume`,
    accessToken,
    options,
    [200],
  );
  if (result.status !== "ok") return result;
  const view = result.body;
  return isRecord(view) ? { status: "ok", repeat: view.repeat === true } : { status: "error" };
}

export type TakeOverResult = { status: "ok" } | Failure;

// Pauses the receptionist on a chat whose window is open ("השתלטות").
export async function takeOverChat(
  accessToken: string,
  businessId: string,
  conversationId: string,
  options: Options = {},
): Promise<TakeOverResult> {
  if (!UUID_PATTERN.test(businessId) || !UUID_PATTERN.test(conversationId)) {
    return { status: "error" };
  }
  const result = await post(
    `${base(businessId)}/${conversationId}/take-over`,
    accessToken,
    options,
    [201],
  );
  return result.status === "ok" ? { status: "ok" } : result;
}

export type BlockOutcome = { status: "ok"; repeat: boolean } | Failure;

async function blockCall(
  action: "block" | "unblock",
  accessToken: string,
  businessId: string,
  conversationId: string,
  body: unknown,
  options: Options,
): Promise<BlockOutcome> {
  if (!UUID_PATTERN.test(businessId) || !UUID_PATTERN.test(conversationId)) {
    return { status: "error" };
  }
  const result = await post(
    `${base(businessId)}/${conversationId}/${action}`,
    accessToken,
    options,
    [200],
    body,
  );
  if (result.status !== "ok") return result;
  const view = result.body;
  return isRecord(view) ? { status: "ok", repeat: view.repeat === true } : { status: "error" };
}

// Blocks the customer of this chat (T321; owner and administrator). The reason is one of four codes or none. A second
// block of a blocked contact is a 200 with `repeat` and changes nothing.
export function blockContact(
  accessToken: string,
  businessId: string,
  conversationId: string,
  reason: BlockReason | null,
  options: Options = {},
): Promise<BlockOutcome> {
  return blockCall(
    "block",
    accessToken,
    businessId,
    conversationId,
    reason === null ? {} : { reason },
    options,
  );
}

// Lifts the block. No reason, no confirmation; a contact that was not blocked is a 200 with `repeat`.
export function unblockContact(
  accessToken: string,
  businessId: string,
  conversationId: string,
  options: Options = {},
): Promise<BlockOutcome> {
  return blockCall("unblock", accessToken, businessId, conversationId, undefined, options);
}
