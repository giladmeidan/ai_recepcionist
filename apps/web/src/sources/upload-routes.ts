import "server-only";
import { hasLocale } from "next-intl";
import { finishUpload, startUpload, type UploadCall } from "../api/sources";
import { AuthUnavailableError, currentSession, type Session } from "../auth/session";
import { parseBusinessId } from "../business/id";
import { fail, readBody, sameOrigin, type RelayDeps } from "../chat/relay";
import { routing } from "../i18n/routing";
import { MAX_NAME_CHARS } from "./limits";

// The two calls of an upload that the browser cannot make itself, because it does not hold the API token (T378). The
// file does NOT come here: the browser puts it straight into storage with the address the first call answers.
//
// Route handlers and not server actions: a server action whose page is left while it runs never answers (the router
// drops it), and an upload goes on while the owner moves between pages (`upload.ts`).
//
// The checks are the chat relay's, in the same order: the origin, the address, the body (small JSON, for the start;
// none for "finished"), the session read on the server. Then the API (`api/sources.ts`) with the user's token, and its
// answer, or `{error: {code, request_id}}` and never the API's own words. THE SIGNED ADDRESS is passed on once, not
// cached, and is in no log line here.
const BODY_TIMEOUT_MS = 10_000;

export type UploadParams = { locale: string; id: string };
export type FinishParams = UploadParams & { sourceId: string };

function refuse(reason: string, status: number, code: string): Response {
  console.error(`[web] document upload refused: ${reason}`);
  return fail(status, code);
}

// The business of an address that is ours, or null.
function businessOf(params: UploadParams): string | null {
  return hasLocale(routing.locales, params.locale) ? parseBusinessId(params.id) : null;
}

// Runs `call` with the session's token, and turns what it came to into the browser's answer.
async function asUser<T>(
  deps: RelayDeps,
  status: number,
  call: (accessToken: string) => Promise<UploadCall<T>>,
): Promise<Response> {
  let session: Session | null;
  try {
    session = await (deps.session ?? currentSession)();
  } catch (error) {
    if (error instanceof AuthUnavailableError) {
      console.error("[web] document upload: Auth is unavailable");
      return fail(503, "auth_unavailable");
    }
    throw error;
  }
  if (session === null) return fail(401, "unauthenticated");
  const result = await call(session.accessToken);
  return result.status === "ok"
    ? Response.json(result.value, { status, headers: { "cache-control": "no-store" } })
    : fail(result.httpStatus, result.code, result.requestId);
}

function parseStart(text: string): { name: string; size: number } | null {
  let value: unknown;
  try {
    value = JSON.parse(text);
  } catch {
    return null;
  }
  if (typeof value !== "object" || value === null || Array.isArray(value)) return null;
  const { name, size, ...rest } = value as Record<string, unknown>;
  if (Object.keys(rest).length > 0) return null;
  if (typeof name !== "string" || name === "" || name.length > MAX_NAME_CHARS) return null;
  if (typeof size !== "number" || !Number.isSafeInteger(size) || size < 0) return null;
  return { name, size };
}

export async function startUploadRoute(
  request: Request,
  params: UploadParams,
  deps: RelayDeps = {},
): Promise<Response> {
  if (!sameOrigin(request)) return refuse("origin", 403, "forbidden_origin");
  const businessId = businessOf(params);
  if (businessId === null) return refuse("address", 404, "not_found");
  const type = request.headers.get("content-type")?.split(";")[0]?.trim().toLowerCase();
  if (type !== "application/json") return refuse("content type", 415, "unsupported_media_type");
  const body = await readBody(request, deps.bodyTimeoutMs ?? BODY_TIMEOUT_MS);
  if ("status" in body) {
    return body.status === 413
      ? refuse("body too large", 413, "payload_too_large")
      : refuse("body", 400, "bad_request");
  }
  const file = parseStart(body.text);
  if (file === null) return refuse("body", 400, "bad_request");
  return asUser(deps, 201, (token) => startUpload(token, businessId, file, deps));
}

export async function finishUploadRoute(
  request: Request,
  params: FinishParams,
  deps: RelayDeps = {},
): Promise<Response> {
  if (!sameOrigin(request)) return refuse("origin", 403, "forbidden_origin");
  const businessId = businessOf(params);
  const sourceId = parseBusinessId(params.sourceId);
  if (businessId === null || sourceId === null) return refuse("address", 404, "not_found");
  return asUser(deps, 200, (token) => finishUpload(token, businessId, sourceId, deps));
}
