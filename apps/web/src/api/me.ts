import "server-only";
import type { paths } from "@aibos/api-contracts";
import { getApiBaseUrl } from "../config/server-env";

// The response of `GET /v1/me`, from the generated contract: never a hand-written type.
type MeResponse = paths["/v1/me"]["get"]["responses"]["200"]["content"]["application/json"];

export type MeResult =
  | { status: "ok"; me: MeResponse }
  // The API refused the token (401). The caller sends the user to sign-in.
  | { status: "unauthenticated" }
  // Anything else: the API is down or answered something this page cannot use.
  | { status: "error" };

const TIMEOUT_MS = 8000;

type Options = { fetch?: typeof fetch; env?: Record<string, string | undefined> };

function isMeResponse(body: unknown): body is MeResponse {
  if (typeof body !== "object" || body === null) return false;
  const { id, email } = body as Record<string, unknown>;
  return typeof id === "string" && (email === null || typeof email === "string");
}

// The error code and request id of the API's error envelope, for the server log.
function describeEnvelope(body: unknown): string {
  const error = (body as { error?: { code?: unknown; request_id?: unknown } } | null)?.error;
  const code = typeof error?.code === "string" ? error.code.slice(0, 64) : "-";
  const requestId = typeof error?.request_id === "string" ? error.request_id.slice(0, 64) : "-";
  return `code=${code} request_id=${requestId}`;
}

// Asks the API who the access token belongs to. The API checks the token again; this page decides
// nothing from the answer except what to show. Every failure becomes a result, never a throw, and
// the log line holds a status, an error code and a request id: never the token.
export async function fetchMe(accessToken: string, options: Options = {}): Promise<MeResult> {
  const baseUrl = getApiBaseUrl(options.env);
  if (!baseUrl) return { status: "error" };
  const doFetch = options.fetch ?? fetch;

  let response: Response;
  try {
    response = await doFetch(`${baseUrl}/v1/me`, {
      headers: { authorization: `Bearer ${accessToken}`, accept: "application/json" },
      cache: "no-store",
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
  } catch (error) {
    const kind = error instanceof Error ? error.name : "unknown";
    console.error(`[web] GET /v1/me did not answer: ${kind}`);
    return { status: "error" };
  }

  const body: unknown = await response.json().catch(() => null);
  if (response.status === 401) return { status: "unauthenticated" };
  if (response.status === 200 && isMeResponse(body)) {
    return { status: "ok", me: { id: body.id, email: body.email } };
  }
  console.error(`[web] GET /v1/me failed: status=${response.status} ${describeEnvelope(body)}`);
  return { status: "error" };
}
