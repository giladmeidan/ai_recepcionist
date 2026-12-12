import "server-only";
import type { components } from "@aibos/api-contracts";
import { UUID_PATTERN } from "../business/id";
import { isRecord, logShape, read, send, type ReadFailure, type WriteFailure } from "./call";
import { apiRequest, logFailure, type Options } from "./request";

// "חיבורים" (T303): the business's Google Calendar connection, and the four things the owner does with it. Types are
// the contract's; the guards are shallow, the API checked every field. Nothing here ever logs or returns a code, a
// state or a token: what Google sent back goes to the API in a body, and the answer holds none of it.
type Schemas = components["schemas"];

export type IntegrationsView = Schemas["IntegrationsView"];
export type CalendarCard = Schemas["GoogleCalendarCard"];
export type CallbackOutcome = Schemas["CallbackResult"]["outcome"];
export type CheckCode = Schemas["CheckResult"]["code"];

// Where the browser may be sent to connect: Google's own authorization page, and nowhere else.
export const GOOGLE_AUTHORIZATION = "https://accounts.google.com/";

export function isGoogleAuthorization(url: unknown): url is string {
  if (typeof url !== "string" || !url.startsWith(GOOGLE_AUTHORIZATION)) return false;
  try {
    const parsed = new URL(url);
    return parsed.origin === "https://accounts.google.com" && parsed.username === "";
  } catch {
    return false;
  }
}

const STATUSES: readonly string[] = ["connected", "needs_reconnect"];
const OUTCOMES: readonly string[] = [
  "connected",
  "reconnected",
  "not_set_up",
  "unknown_state",
  "other_user",
  "used",
  "expired",
  "not_allowed",
  "cancelled",
  "google_error",
  "token_failed",
  "missing_scope",
  "no_refresh_token",
] satisfies CallbackOutcome[];
const CHECK_CODES: readonly string[] = [
  "ok",
  "invalid_grant",
  "unreadable",
  "unavailable",
] satisfies CheckCode[];

function toView(body: unknown): IntegrationsView | null {
  if (!isRecord(body) || typeof body.configured !== "boolean") return null;
  const card = body.google_calendar ?? null;
  if (card === null) return { configured: body.configured, google_calendar: null };
  if (!isRecord(card) || !STATUSES.includes(card.status as string)) return null;
  if (!Array.isArray(card.capabilities) || typeof card.connected_at !== "string") return null;
  return { configured: body.configured, google_calendar: card as CalendarCard };
}

const base = (businessId: string) => `/v1/businesses/${businessId}/integrations`;

// The card: whether connecting works on this machine and the connection, if any. Any member.
export async function readIntegrations(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; view: IntegrationsView } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const result = await read(base(businessId), accessToken, options, toView);
  return result.status === "ok" ? { status: "ok", view: result.value } : result;
}

// Starts a connect: Google's authorization address, checked to be Google's.
export async function startCalendarConnect(
  accessToken: string,
  businessId: string,
  locale: "he" | "en",
  options: Options = {},
): Promise<{ status: "ok"; url: string } | WriteFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const route = `${base(businessId)}/google-calendar/connect`;
  const result = await send("POST", route, accessToken, options, 200, { locale });
  if (result.status === "refused") return { status: "error" };
  if (result.status !== "ok") return result;
  const url = isRecord(result.body) ? result.body.authorization_url : undefined;
  if (isGoogleAuthorization(url)) return { status: "ok", url };
  logShape("POST", route, 200);
  return { status: "error" };
}

export type Landing = {
  outcome: CallbackOutcome;
  businessId: string | null;
  locale: "he" | "en" | null;
};

// Finishes a connect with what Google sent back. A refusal is an outcome, not a failure. The body is never logged.
export async function finishCalendarConnect(
  accessToken: string,
  back: { state: string; code: string | null; error: string | null },
  options: Options = {},
): Promise<
  { status: "ok"; landing: Landing } | { status: "unauthenticated" | "unavailable" | "error" }
> {
  const route = "/v1/integrations/google-calendar/callback";
  const body: Record<string, string> = { state: back.state };
  if (back.code !== null) body.code = back.code;
  if (back.error !== null) body.error = back.error;
  const answer = await apiRequest("POST", route, accessToken, options, body);
  if (answer.kind === "none") return { status: "unavailable" };
  if (answer.kind === "redirect") return { status: "error" };
  if (answer.status === 401) return { status: "unauthenticated" };
  if (answer.status !== 200) {
    logFailure("POST", route, answer);
    return { status: answer.status === 503 ? "unavailable" : "error" };
  }
  const found = answer.body;
  if (isRecord(found) && OUTCOMES.includes(found.outcome as string)) {
    const id = found.business_id;
    const locale = found.locale;
    return {
      status: "ok",
      landing: {
        outcome: found.outcome as CallbackOutcome,
        businessId: typeof id === "string" && UUID_PATTERN.test(id) ? id : null,
        locale: locale === "he" || locale === "en" ? locale : null,
      },
    };
  }
  logShape("POST", route, 200);
  return { status: "error" };
}

// "בדיקת חיבור": the status after it and what it found.
export async function checkCalendar(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; code: CheckCode } | WriteFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const route = `${base(businessId)}/google-calendar/check`;
  const result = await send("POST", route, accessToken, options, 200);
  if (result.status === "refused") return { status: "error" };
  if (result.status !== "ok") return result;
  const code = isRecord(result.body) ? result.body.code : undefined;
  if (CHECK_CODES.includes(code as string)) return { status: "ok", code: code as CheckCode };
  logShape("POST", route, 200);
  return { status: "error" };
}

// "ניתוק": the secret is deleted; `revoked` says whether Google confirmed the revoke.
export async function disconnectCalendar(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; revoked: boolean } | WriteFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const route = `${base(businessId)}/google-calendar`;
  const result = await send("DELETE", route, accessToken, options, 200);
  if (result.status === "refused") return { status: "error" };
  if (result.status !== "ok") return result;
  const revoked = isRecord(result.body) ? result.body.revoked : undefined;
  if (typeof revoked === "boolean") return { status: "ok", revoked };
  logShape("DELETE", route, 200);
  return { status: "error" };
}
