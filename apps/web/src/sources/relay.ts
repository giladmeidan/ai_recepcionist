import "server-only";
import { hasLocale } from "next-intl";
import { logRoute } from "../api/request";
import { AuthUnavailableError, currentSession, type Session } from "../auth/session";
import { fail, refusal, sameOrigin, type RelayDeps } from "../chat/relay";
import { getApiBaseUrl } from "../config/server-env";
import { parseBusinessId } from "../business/id";
import { routing } from "../i18n/routing";
import { MAX_FILE_BYTES, MAX_NAME_CHARS } from "./limits";

// The one place a document reaches the API (T206): the browser posts the file here, as the body itself with its
// name in the query, with its session cookie. The handler reads the session on the server and gives the API the same
// bytes with the user's token (`POST /v1/businesses/{id}/sources/files`, which takes the raw body: a server action
// takes 1 MB, and the API has no multipart parser). The checks are the chat relay's, in the same order, where they
// apply:
//  1. THE ORIGIN: present and this host's (`chat/relay.ts`), and `Sec-Fetch-Site` same-origin when sent. A plain 403
//     before anything else is looked at.
//  2. THE ADDRESS: the locale and the business id; a `name` of at most 1000 characters (the API cleans it).
//  3. THE SESSION, read on the server before a byte of the body is: none is a 401 the page can act on, and a client
//     with no account cannot make this server hold 10 MB (the API asks the role before it reads, too).
//  4. THE BODY: not a form (the API would read a form as a file), at most 10 MB, counted as it is read and not only
//     by its length, and given up on when it stops coming. Nothing of it is logged, and it is never parsed here: the
//     API reads the type from the bytes.
//  5. THE CALL: only `authorization`, `accept` and `content-type` go on; never the cookie, the origin or the file's
//     type as the browser named it. A redirect is refused. The API reads and parses for up to 40 s, so the headers
//     may take that long.
//  6. THE ANSWER: the API's JSON with its status when it took the file; otherwise `{error: {code, request_id}}`,
//     never the API's own words.
const BODY_TIMEOUT_MS = 30_000;
const HEADERS_TIMEOUT_MS = 60_000;
const FORMS = ["multipart/", "application/x-www-form-urlencoded"];

export type UploadRelayParams = { locale: string; id: string };

function refuse(reason: string, status: number, code: string): Response {
  console.error(`[web] document upload refused: ${reason}`);
  return fail(status, code);
}

// The body, at most `MAX_FILE_BYTES`, or the status to refuse it with.
async function readFile(
  request: Request,
  timeoutMs: number,
): Promise<{ bytes: Uint8Array } | { status: 400 | 413 }> {
  const declared = Number(request.headers.get("content-length"));
  if (Number.isFinite(declared) && declared > MAX_FILE_BYTES) return { status: 413 };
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
      if (size > MAX_FILE_BYTES) {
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
  return { bytes };
}

export async function relayUpload(
  request: Request,
  params: UploadRelayParams,
  deps: RelayDeps = {},
): Promise<Response> {
  if (!sameOrigin(request)) return refuse("origin", 403, "forbidden_origin");

  const businessId = parseBusinessId(params.id);
  if (!hasLocale(routing.locales, params.locale) || businessId === null) {
    return refuse("address", 404, "not_found");
  }
  const name = new URL(request.url).searchParams.get("name");
  if (name === null || name === "" || name.length > MAX_NAME_CHARS) {
    return refuse("name", 400, "bad_request");
  }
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

  const type = request.headers.get("content-type")?.toLowerCase() ?? "";
  if (FORMS.some((form) => type.startsWith(form))) {
    return refuse("content type", 415, "unsupported_media_type");
  }
  const body = await readFile(request, deps.bodyTimeoutMs ?? BODY_TIMEOUT_MS);
  if ("status" in body) {
    return body.status === 413
      ? refuse("body too large", 413, "payload_too_large")
      : refuse("body", 400, "bad_request");
  }

  const base = getApiBaseUrl(deps.env);
  if (base === null) return fail(503, "api_unreachable");

  const route = `/v1/businesses/${businessId}/sources/files`;
  const call = new AbortController();
  const timer = setTimeout(() => call.abort(), HEADERS_TIMEOUT_MS);
  let upstream: Response;
  try {
    upstream = await (deps.fetch ?? fetch)(`${base}${route}?${new URLSearchParams({ name })}`, {
      method: "POST",
      headers: {
        authorization: `Bearer ${session.accessToken}`,
        accept: "application/json",
        "content-type": "application/octet-stream",
      },
      body: body.bytes as BodyInit,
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

  if (upstream.status !== 200 && upstream.status !== 201) return refusal(upstream, route);
  const taken: unknown = await upstream.json().catch(() => null);
  const source = (taken as { source?: unknown } | null)?.source;
  if (typeof source !== "object" || source === null) {
    console.error(`[web] POST ${logRoute(route)} answered with a body that is not ours`);
    return fail(502, "upstream_error");
  }
  return Response.json(taken, {
    status: upstream.status,
    headers: { "cache-control": "no-store" },
  });
}
