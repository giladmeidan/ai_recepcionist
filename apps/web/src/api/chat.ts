import "server-only";
import type { components } from "@aibos/api-contracts";
import { UUID_PATTERN } from "../business/id";
import { apiRequest, errorDetails, logFailure, logRoute, type Options } from "./request";

// The playground's three plain calls to the API: the versions to pick from, starting a chat and reading
// one. (The send, which streams, is `chat/relay.ts`.) Types come from the contract; the guards are shallow:
// the API checked every field.
type Schemas = components["schemas"];
export type VersionChoice = Schemas["SnapshotVersion"];
// `version` is null for a chat on the draft (T368); a body with no version at all is still refused.
export type ChatStart = Schemas["ConversationStart"];
export type ChatView = Schemas["ConversationView"];
// What the next chat runs on: the live version (null), a numbered one, or the draft.
export type StartOn = number | "draft" | null;
const isVersion = (value: unknown) => value === null || Number.isInteger(value);

export type ReadFailure =
  { status: "unauthenticated" } | { status: "not_found" } | { status: "error" };

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function logShape(method: string, route: string, status: number): void {
  console.error(
    `[web] ${method} ${logRoute(route)} answered ${status} with a body that is not in the contract's shape`,
  );
}

function toVersions(body: unknown): { versions: VersionChoice[]; truncated: boolean } | null {
  if (!isRecord(body) || !Array.isArray(body.versions) || typeof body.truncated !== "boolean") {
    return null;
  }
  const versions = body.versions.map((item) => {
    if (!isRecord(item)) return null;
    const { version, is_live, published_at } = item;
    return Number.isInteger(version) &&
      typeof is_live === "boolean" &&
      typeof published_at === "string"
      ? ({ version, is_live, published_at } as VersionChoice)
      : null;
  });
  if (versions.some((item) => item === null)) return null;
  return { versions: versions as VersionChoice[], truncated: body.truncated };
}

// The versions a chat can start on, the newest first, and whether older ones are left out. The live one is
// never left out; none is live when nothing was ever published.
export async function readVersions(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; versions: VersionChoice[]; truncated: boolean } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const route = `/v1/businesses/${businessId}/snapshots`;
  const answer = await apiRequest("GET", route, accessToken, options);
  if (answer.kind !== "answer") return { status: "error" };
  if (answer.status === 401) return { status: "unauthenticated" };
  if (answer.status === 404) return { status: "not_found" };
  if (answer.status !== 200) {
    logFailure("GET", route, answer);
    return { status: "error" };
  }
  const found = toVersions(answer.body);
  if (found === null) {
    logShape("GET", route, 200);
    return { status: "error" };
  }
  return { status: "ok", ...found };
}

function toStart(body: unknown): ChatStart | null {
  if (!isRecord(body)) return null;
  const { conversation_id, version, greeting } = body;
  if (typeof conversation_id !== "string" || !UUID_PATTERN.test(conversation_id)) return null;
  if (!isVersion(version) || typeof greeting !== "string") return null;
  return { conversation_id, version, greeting, channel: "playground" } as ChatStart;
}

export type StartResult =
  | { status: "ok"; chat: ChatStart }
  // 409 `not_published`: nothing is live to chat with.
  | { status: "not_published" }
  // 404: no such version (or business).
  | { status: "not_found" }
  // 403: only an owner or administrator tries the draft.
  | { status: "forbidden" }
  // 429: too many starts on the draft.
  | { status: "too_many" }
  // 409 `draft_not_ready`: the codes of the `document` gate's items.
  | { status: "draft_not_ready"; blockers: string[] }
  | { status: "unauthenticated" }
  | { status: "unavailable" }
  | { status: "error" };

// Starts a chat on the live version (`version` null), the one named or the draft as it is now, for good.
export async function startChat(
  accessToken: string,
  businessId: string,
  version: StartOn,
  options: Options = {},
): Promise<StartResult> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const route = `/v1/businesses/${businessId}/conversations`;
  const body = version === "draft" ? { draft: true } : { version };
  const answer = await apiRequest("POST", route, accessToken, options, body);
  if (answer.kind === "none") return { status: "unavailable" };
  if (answer.kind === "redirect") return { status: "error" };
  if (answer.status === 201) {
    const chat = toStart(answer.body);
    if (chat !== null) return { status: "ok", chat };
    logShape("POST", route, 201);
    return { status: "error" };
  }
  if (answer.status === 401) return { status: "unauthenticated" };
  logFailure("POST", route, answer);
  if (answer.status === 403) return { status: "forbidden" };
  if (answer.status === 404) return { status: "not_found" };
  if (answer.status === 429) return { status: "too_many" };
  if (answer.status === 503) return { status: "unavailable" };
  const code = (answer.body as { error?: { code?: unknown } } | null)?.error?.code;
  if (answer.status === 409 && code === "not_published") return { status: "not_published" };
  if (answer.status === 409 && code === "draft_not_ready") {
    const blockers = errorDetails(answer.body).flatMap(({ type }) =>
      typeof type === "string" ? [type] : [],
    );
    return { status: "draft_not_ready", blockers };
  }
  return { status: "error" };
}

function toView(body: unknown, conversationId: string): ChatView | null {
  if (!isRecord(body) || body.conversation_id !== conversationId) return null;
  const { version, greeting, running, turns } = body;
  if (!isVersion(version) || typeof greeting !== "string" || typeof running !== "boolean") {
    return null;
  }
  if (!Array.isArray(turns)) return null;
  const sound = turns.every(
    (turn) =>
      isRecord(turn) &&
      Number.isInteger(turn.turn) &&
      typeof turn.customer_text === "string" &&
      (turn.state === "running" || turn.state === "replied" || turn.state === "failed"),
  );
  return sound ? (body as ChatView) : null;
}

// One chat as a page (re)loads it: its turns with the reply, the facts and actions of each, or the failure
// code, and whether a turn is running. A chat of another business and one that does not exist are the same
// 404.
export async function readChat(
  accessToken: string,
  businessId: string,
  conversationId: string,
  options: Options = {},
): Promise<{ status: "ok"; chat: ChatView } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId) || !UUID_PATTERN.test(conversationId)) {
    return { status: "not_found" };
  }
  const route = `/v1/businesses/${businessId}/conversations/${conversationId}`;
  const answer = await apiRequest("GET", route, accessToken, options);
  if (answer.kind !== "answer") return { status: "error" };
  if (answer.status === 401) return { status: "unauthenticated" };
  if (answer.status === 404) return { status: "not_found" };
  if (answer.status !== 200) {
    logFailure("GET", route, answer);
    return { status: "error" };
  }
  const chat = toView(answer.body, conversationId);
  if (chat === null) {
    logShape("GET", route, 200);
    return { status: "error" };
  }
  return { status: "ok", chat };
}
