import { FILTERS, type InboxFilter } from "./constants";
import { parseBusinessId } from "../business/id";

// What the address of "שיחות" holds: `?filter=` (paused or unanswered; nothing is everything), `?cursor=` (the API's own,
// from the page before) and `?chat=` (the chat opened). The address is untrusted, so each is checked here before it is
// sent to the API or drawn into a link; a value that is not one of these is as if it were not there.
export const FILTER_PARAM = "filter";
export const CURSOR_PARAM = "cursor";
export const CHAT_PARAM = "chat";

export type InboxQuery = { filter: InboxFilter; cursor: string | null; chat: string | null };

export const parseFilter = (value: unknown): InboxFilter =>
  FILTERS.find((filter) => filter === value) ?? "all";

// The API's cursor is URL-safe base64 of a short JSON list (at most 300 characters, its own limit).
const CURSOR = /^[A-Za-z0-9_-]{1,300}$/;
export const parseCursor = (value: unknown): string | null =>
  typeof value === "string" && CURSOR.test(value) ? value : null;

export const parseChat = (value: unknown): string | null => parseBusinessId(value);

export function parseQuery(search: Record<string, string | string[] | undefined>): InboxQuery {
  return {
    filter: parseFilter(search[FILTER_PARAM]),
    cursor: parseCursor(search[CURSOR_PARAM]),
    chat: parseChat(search[CHAT_PARAM]),
  };
}

// The page of "שיחות" with no locale, with the parts of the query that are not the defaults.
export function conversationsPath(businessId: string, query: Partial<InboxQuery> = {}): string {
  const params = new URLSearchParams();
  if (query.filter !== undefined && query.filter !== "all") params.set(FILTER_PARAM, query.filter);
  if (query.cursor != null) params.set(CURSOR_PARAM, query.cursor);
  if (query.chat != null) params.set(CHAT_PARAM, query.chat);
  const text = params.toString();
  return `/businesses/${businessId}/conversations${text === "" ? "" : `?${text}`}`;
}

// The chat shown: the one the address names, else the first row (a paused one comes first).
export function chosenChat(
  rows: readonly { conversation_id: string }[],
  wanted: string | null,
): string | null {
  return wanted ?? rows[0]?.conversation_id ?? null;
}
