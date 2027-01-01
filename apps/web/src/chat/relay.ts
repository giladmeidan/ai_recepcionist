import "server-only";
import { hasLocale } from "next-intl";
import { describeEnvelope } from "../api/envelope";
import { logRoute } from "../api/request";
import { AuthUnavailableError, currentSession, type Session } from "../auth/session";
import { getApiBaseUrl } from "../config/server-env";
import { parseBusinessId, UUID_PATTERN } from "../business/id";
import { routing } from "../i18n/routing";
import type { ApiErrorCode, RelayErrorCode } from "./failure";

// The one place a message reaches the API, for a page that cannot hold the API token: the browser posts
// here with its session cookie, this handler reads the session on the server, calls the API with the user's
// token and passes the event stream on, chunk by chunk, as it arrives. (T105 criterion 13.)
//
// What it decides, in order, and why:
//  1. THE ORIGIN. A cookie is sent with a post from any page, so the post must come from this one: `Origin`
//     must be present and name this host (the host a proxy forwarded, else `Host`, as the framework's own
//     check for server actions does), and `Sec-Fetch-Site`, when the browser sends it, must be
//     `same-origin`. A missing `Origin` is refused too: every browser sends one on a POST, so what has none
//     is not this page, and failing closed costs nothing. The answer is a plain 403, before the session, the
//     body or the API are looked at.
//  2. THE ADDRESS: the locale, the business id and the chat id are checked, so nothing but two UUIDs reaches
//     the API's path.
//  3. THE BODY: `application/json`, at most 16 KB (counted as it is read, not only by its length), valid
//     UTF-8, an object with exactly `message_key` (a UUID) and `text` (a string); on the setup agent's route
//     only, also `after_turn` (T235: an integer, the newest turn the page shows). The API checks the text's
//     length and characters; what is sent on is rebuilt from the fields, never the bytes received.
//  4. THE SESSION, read on the server (`currentSession`): none is a 401 the page can act on, not a redirect.
//  5. THE CALL: only `authorization`, `accept` and `content-type` go to the API; never the cookie, the origin,
//     the referer or the client's address. A redirect is refused. The browser leaving aborts the call
//     (the API's turn goes on and is stored, T105 decision 4). Headers that take over 15 s are an error; the
//     stream itself is not timed here.
//  6. THE ANSWER: an event stream passes through unbuffered (`no-store, no-transform`, no proxy buffering);
//     anything else becomes `{error: {code, request_id}}` and the API's own words never leave this server.
// A log line holds a reason, a status and an error code: never the text, an id, the token or the API's message.
const MAX_BODY_BYTES = 16 * 1024;
const MAX_ERROR_BYTES = 8 * 1024;
const HEADERS_TIMEOUT_MS = 15_000;
// The body is read before the session is looked at, so anyone with a matching `Origin` could hold a request
// open by sending one byte of a longer body. Past this the read is cancelled and the answer is a 400.
const BODY_TIMEOUT_MS = 10_000;

export type RelayParams = { locale: string; id: string; conversationId: string };
export type RelayDeps = {
  fetch?: typeof fetch;
  env?: Record<string, string | undefined>;
  session?: () => Promise<Session | null>;
  bodyTimeoutMs?: number;
};

const SAFE_TOKEN = /^[A-Za-z0-9._-]{1,64}$/;
const plain = (value: unknown): string | undefined =>
  typeof value === "string" && SAFE_TOKEN.test(value) ? value : undefined;

export function fail(status: number, code: string, requestId?: string): Response {
  return Response.json(
    { error: requestId === undefined ? { code } : { code, request_id: requestId } },
    { status, headers: { "cache-control": "no-store" } },
  );
}

function refuse(reason: string, status: number, code: RelayErrorCode | ApiErrorCode): Response {
  console.error(`[web] chat send refused: ${reason}`);
  return fail(status, code);
}

function firstOf(value: string | null): string | null {
  const first = value?.split(",")[0]?.trim();
  return first ? first : null;
}

export function sameOrigin(request: Request): boolean {
  const site = request.headers.get("sec-fetch-site");
  if (site !== null && site !== "same-origin") return false;
  const origin = request.headers.get("origin");
  if (origin === null) return false;
  const host =
    firstOf(request.headers.get("x-forwarded-host")) ?? firstOf(request.headers.get("host"));
  if (host === null) return false;
  try {
    return new URL(origin).host === host;
  } catch {
    return false;
  }
}

// The request's body as text, or the status to refuse it with. Counts what arrives, and gives up on a body
// that stops coming or breaks (a status of 400, never a throw).
export async function readBody(
  request: Request,
  timeoutMs: number,
): Promise<{ text: string } | { status: 400 | 413 }> {
  const declared = Number(request.headers.get("content-length"));
  if (Number.isFinite(declared) && declared > MAX_BODY_BYTES) return { status: 413 };
  const reader = request.body?.getReader();
  if (reader === undefined) return { status: 400 };
  const chunks: Uint8Array[] = [];
  let size = 0;
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    void reader.cancel().catch(() => undefined);
  }, timeoutMs);
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > MAX_BODY_BYTES) {
        await reader.cancel().catch(() => undefined);
        return { status: 413 };
      }
      chunks.push(value);
    }
  } catch {
    return { status: 400 };
  } finally {
    clearTimeout(timer);
  }
  if (timedOut) return { status: 400 };
  const bytes = new Uint8Array(size);
  let at = 0;
  for (const chunk of chunks) {
    bytes.set(chunk, at);
    at += chunk.byteLength;
  }
  try {
    return { text: new TextDecoder("utf-8", { fatal: true }).decode(bytes) };
  } catch {
    return { status: 400 };
  }
}

// The most the API accepts for `after_turn` (`InterviewMessage`).
const MAX_AFTER_TURN = 1_000_000;
type Message = { message_key: string; text: string; after_turn?: number };

function parseMessage(text: string, allowAfterTurn: boolean): Message | null {
  let value: unknown;
  try {
    value = JSON.parse(text);
  } catch {
    return null;
  }
  if (typeof value !== "object" || value === null || Array.isArray(value)) return null;
  const keys = Object.keys(value).sort();
  const required = keys.filter((key) => key === "message_key" || key === "text");
  const extra = keys.filter((key) => key !== "message_key" && key !== "text");
  if (required.length !== 2) return null;
  if (extra.length > 1 || (extra.length === 1 && !(allowAfterTurn && extra[0] === "after_turn"))) {
    return null;
  }
  const { message_key, text: message, after_turn } = value as Record<string, unknown>;
  if (typeof message_key !== "string" || !UUID_PATTERN.test(message_key.toLowerCase())) return null;
  if (typeof message !== "string") return null;
  const out: Message = { message_key: message_key.toLowerCase(), text: message };
  if (extra.length === 1) {
    if (
      typeof after_turn !== "number" ||
      !Number.isInteger(after_turn) ||
      after_turn < 0 ||
      after_turn > MAX_AFTER_TURN
    ) {
      return null;
    }
    out.after_turn = after_turn;
  }
  return out;
}

// What the API answered when it did not start a stream, as the code and request id and nothing else.
export async function refusal(upstream: Response, route: string): Promise<Response> {
  let envelope: unknown;
  try {
    const text = await upstream.text();
    envelope = text.length <= MAX_ERROR_BYTES ? JSON.parse(text) : null;
  } catch {
    envelope = null;
  }
  const error = (envelope as { error?: { code?: unknown; request_id?: unknown } } | null)?.error;
  const code = plain(error?.code);
  const status = upstream.status >= 400 && upstream.status < 600 ? upstream.status : 502;
  console.error(
    `[web] POST ${logRoute(route)} failed: status=${upstream.status} ${describeEnvelope(envelope)}`,
  );
  return code === undefined
    ? fail(status >= 500 ? 502 : status, "upstream_error")
    : fail(status, code, plain(error?.request_id));
}

export async function relayMessage(
  request: Request,
  params: RelayParams,
  deps: RelayDeps = {},
): Promise<Response> {
  if (!sameOrigin(request)) return refuse("origin", 403, "forbidden_origin");

  const businessId = parseBusinessId(params.id);
  const chatId = parseBusinessId(params.conversationId);
  if (!hasLocale(routing.locales, params.locale) || businessId === null || chatId === null) {
    return refuse("address", 404, "not_found");
  }
  return relayStream(
    request,
    `/v1/businesses/${businessId}/conversations/${chatId}/messages`,
    deps,
    false,
  );
}

export type InterviewRelayParams = { locale: string; id: string };

// The setup agent's send (T203): the same checks and the same passing on, to the interview's route. Its
// address has only the business's id.
export async function relayInterview(
  request: Request,
  params: InterviewRelayParams,
  deps: RelayDeps = {},
): Promise<Response> {
  if (!sameOrigin(request)) return refuse("origin", 403, "forbidden_origin");
  const businessId = parseBusinessId(params.id);
  if (!hasLocale(routing.locales, params.locale) || businessId === null) {
    return refuse("address", 404, "not_found");
  }
  return relayStream(request, `/v1/businesses/${businessId}/onboarding/messages`, deps, true);
}

// Steps 3 to 6 above, for a route made of checked ids only. `allowAfterTurn`: the setup agent's route (T235); the
// playground's body stays exactly two keys.
async function relayStream(
  request: Request,
  route: string,
  deps: RelayDeps,
  allowAfterTurn: boolean,
): Promise<Response> {
  const type = request.headers.get("content-type")?.split(";")[0]?.trim().toLowerCase();
  if (type !== "application/json") return refuse("content type", 415, "unsupported_media_type");
  const body = await readBody(request, deps.bodyTimeoutMs ?? BODY_TIMEOUT_MS);
  if ("status" in body) {
    return body.status === 413
      ? refuse("body too large", 413, "payload_too_large")
      : refuse("body", 400, "bad_request");
  }
  const message = parseMessage(body.text, allowAfterTurn);
  if (message === null) return refuse("body", 400, "bad_request");

  let session: Session | null;
  try {
    session = await (deps.session ?? currentSession)();
  } catch (error) {
    if (error instanceof AuthUnavailableError) {
      console.error("[web] chat send: Auth is unavailable");
      return fail(503, "auth_unavailable");
    }
    throw error;
  }
  if (session === null) return fail(401, "unauthenticated");

  const base = getApiBaseUrl(deps.env);
  if (base === null) return fail(503, "api_unreachable");

  const call = new AbortController();
  const timer = setTimeout(() => call.abort(), HEADERS_TIMEOUT_MS);
  const leave = () => call.abort();
  if (request.signal.aborted) call.abort();
  else request.signal.addEventListener("abort", leave, { once: true });
  let upstream: Response;
  try {
    upstream = await (deps.fetch ?? fetch)(`${base}${route}`, {
      method: "POST",
      headers: {
        authorization: `Bearer ${session.accessToken}`,
        accept: "text/event-stream",
        "content-type": "application/json",
      },
      body: JSON.stringify(message),
      cache: "no-store",
      redirect: "manual",
      signal: call.signal,
    });
  } catch (error) {
    // The class only: the text of a connection error can name a host.
    console.error(
      `[web] POST ${logRoute(route)} did not answer: ${error instanceof Error ? error.name : "unknown"}`,
    );
    return fail(503, "api_unreachable");
  } finally {
    clearTimeout(timer);
  }

  const isStream =
    upstream.status === 200 &&
    upstream.body !== null &&
    (upstream.headers.get("content-type") ?? "").toLowerCase().startsWith("text/event-stream");
  if (!isStream) return refusal(upstream, route);
  return new Response(upstream.body, {
    status: 200,
    headers: {
      "content-type": "text/event-stream; charset=utf-8",
      "cache-control": "no-store, no-transform",
      "x-accel-buffering": "no",
      "x-content-type-options": "nosniff",
    },
  });
}
