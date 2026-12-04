import "server-only";
import { getApiBaseUrl } from "../config/server-env";
import { describeEnvelope } from "./envelope";

// One call to our API, shared by `businesses.ts`, `brain.ts` and `proposals.ts`. Nothing here knows a route: the
// clients build the path, read the status and check the body.

const TIMEOUT_MS = 8000;

export type Options = {
  fetch?: typeof fetch;
  env?: Record<string, string | undefined>;
  // For what a page can do without: less than the usual wait.
  timeoutMs?: number;
};

export type Method = "GET" | "POST" | "PUT" | "DELETE";

// What one call came to. `none`: no answer at all (no usable `API_BASE_URL`, a refused connection or
// the timeout), logged by error class only. `redirect`: a 3xx, which is refused and logged with no
// location.
export type Answer =
  { kind: "answer"; status: number; body: unknown } | { kind: "redirect" } | { kind: "none" };

// One call to the API with the user's token, with a JSON body when there is one. A log line holds a
// method, a route, a status, an error code and a request id: never the token, and never a business
// name or any other input, which only a body holds. An answer with no body (204) has `body: null`.
export async function apiRequest(
  method: Method,
  route: string,
  accessToken: string,
  options: Options,
  body?: unknown,
): Promise<Answer> {
  const baseUrl = getApiBaseUrl(options.env);
  if (!baseUrl) return { kind: "none" };
  const doFetch = options.fetch ?? fetch;
  try {
    const response = await doFetch(`${baseUrl}${route}`, {
      method,
      headers: {
        authorization: `Bearer ${accessToken}`,
        accept: "application/json",
        ...(body === undefined ? {} : { "content-type": "application/json" }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: "no-store",
      // The API never redirects. A 3xx (something in the way) is not an answer: it is the error state,
      // and the user's token is not sent on to wherever it points.
      redirect: "manual",
      signal: AbortSignal.timeout(options.timeoutMs ?? TIMEOUT_MS),
    });
    if (response.status >= 300 && response.status < 400) {
      console.error(
        `[web] ${method} ${logRoute(route)} failed: status=${response.status} redirect refused`,
      );
      return { kind: "redirect" };
    }
    const parsed: unknown = await response.json().catch(() => null);
    return { kind: "answer", status: response.status, body: parsed };
  } catch (error) {
    const kind = error instanceof Error ? error.name : "unknown";
    console.error(`[web] ${method} ${logRoute(route)} did not answer: ${kind}`);
    return { kind: "none" };
  }
}

const UUIDS = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/gi;

// The route as it appears in the log: every id is replaced, the business's and an entry's, so a line
// names neither.
export function logRoute(route: string): string {
  return route.replace(UUIDS, "{id}");
}

export function logFailure(
  method: Method,
  route: string,
  answer: { status: number; body: unknown },
): void {
  console.error(
    `[web] ${method} ${logRoute(route)} failed: status=${answer.status} ${describeEnvelope(answer.body)}`,
  );
}

// `error.details[]` of the API's error envelope, without its text: `msg` is never read, so it cannot
// reach the page or a log. Anything odd is left out.
export function errorDetails(body: unknown): { loc: unknown[]; type: unknown }[] {
  const details = (body as { error?: { details?: unknown } } | null)?.error?.details;
  if (!Array.isArray(details)) return [];
  return details.flatMap((item) => {
    const { loc, type } = (item ?? {}) as { loc?: unknown; type?: unknown };
    return Array.isArray(loc) ? [{ loc, type }] : [];
  });
}
