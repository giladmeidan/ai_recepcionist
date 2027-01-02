import "server-only";
import {
  apiRequest,
  errorDetails,
  logFailure,
  logRoute,
  type Method,
  type Options,
} from "./request";

// What the clients of the Brain (`brain.ts`) and of its changes (`proposals.ts`) share: one read and one write,
// each ending as one status. The routes and the bodies are theirs.

// What reading gives when it gives nothing to show.
export type ReadFailure =
  | { status: "unauthenticated" }
  // Another user's business and one that does not exist look the same, by design.
  | { status: "not_found" }
  | { status: "error" };

// What every write can end as, besides its own success.
export type WriteFailure =
  // 422: the places the API refused, as paths in the body that was sent: `name`, `days.2.opens_at`,
  // `days.2` for one day's cross-field rule, and `""` for the body's own (a service's price, a day's
  // times). Empty when it named no place this client can read.
  | { status: "invalid"; fields: string[] }
  // 409: the name, date or weekday is taken. The same kind of path, `""` when none was named.
  | { status: "duplicate"; field: string }
  // 409: the list is full.
  | { status: "limit" }
  // 403: the role may not do this (it may have changed since the page was drawn).
  | { status: "forbidden" }
  | { status: "not_found" }
  | { status: "unauthenticated" }
  // 503, no answer, or the timeout. Whether it was saved is not known, so the input is kept and a
  // retry is the person's to make.
  | { status: "unavailable" }
  // `tooMany` is a 429: too many requests in a short time, nothing written. A screen with no words of its own for it
  // reads the status and says what it says for any error.
  | { status: "error"; tooMany?: true };

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function logShape(method: string, route: string, status: number): void {
  console.error(
    `[web] ${method} ${logRoute(route)} answered ${status} with a body that is not this business's, or not in the contract's shape`,
  );
}

export async function read<T>(
  route: string,
  accessToken: string,
  options: Options,
  parse: (body: unknown) => T | null,
): Promise<{ status: "ok"; value: T } | ReadFailure> {
  const answer = await apiRequest("GET", route, accessToken, options);
  if (answer.kind !== "answer") return { status: "error" };
  if (answer.status === 401) return { status: "unauthenticated" };
  if (answer.status === 404) return { status: "not_found" };
  if (answer.status !== 200) {
    logFailure("GET", route, answer);
    return { status: "error" };
  }
  const value = parse(answer.body);
  if (value !== null) return { status: "ok", value };
  logShape("GET", route, 200);
  return { status: "error" };
}

// `["body", "days", 2, "opens_at"]` -> `days.2.opens_at`. Null for a place that is not in the body.
function bodyPath(loc: unknown[]): string | null {
  if (loc[0] !== "body") return null;
  const path = loc.slice(1);
  const plain = path.every(
    (part) => Number.isInteger(part) || (typeof part === "string" && /^[a-z_]+$/.test(part)),
  );
  return plain ? path.join(".") : null;
}

function bodyPaths(body: unknown): string[] {
  const paths = errorDetails(body).map(({ loc }) => bodyPath(loc));
  return [...new Set(paths.filter((path) => path !== null))];
}

const codeOf = (body: unknown) => (body as { error?: { code?: unknown } } | null)?.error?.code;

// Sends one write. On success it gives the answer's body; everything else is already a result. Never a
// throw and never a retry (there is no idempotency key), so the caller sends it once per click.
export async function send(
  // A GET only where a refusal has to be told apart (the switch of diaries, T354): `read` has none.
  method: Method,
  route: string,
  accessToken: string,
  options: Options,
  // The status of success, or the several a route has.
  expected: number | number[],
  body?: unknown,
): Promise<
  | { status: "ok"; body: unknown }
  // `details` are the API's, as `{loc, type}`: a refusal can say what stopped it in `loc` (T307's gates).
  | { status: "refused"; types: unknown[]; details: { loc: unknown[]; type: unknown }[] }
  | WriteFailure
> {
  const answer = await apiRequest(method, route, accessToken, options, body);
  if (answer.kind === "none") return { status: "unavailable" };
  if (answer.kind === "redirect") return { status: "error" };
  if ([expected].flat().includes(answer.status)) return { status: "ok", body: answer.body };
  if (answer.status === 401) return { status: "unauthenticated" };
  logFailure(method, route, answer);
  switch (answer.status) {
    case 403:
      return { status: "forbidden" };
    case 404:
      return { status: "not_found" };
    case 422:
      return { status: "invalid", fields: bodyPaths(answer.body) };
    case 429:
      return { status: "error", tooMany: true };
    case 503:
      return { status: "unavailable" };
    case 409:
      switch (codeOf(answer.body)) {
        case "duplicate_entry":
          return { status: "duplicate", field: bodyPaths(answer.body)[0] ?? "" };
        case "entry_limit_reached":
          return { status: "limit" };
        case "publish_refused":
        case "undo_refused":
          return {
            status: "refused",
            types: errorDetails(answer.body).map(({ type }) => type),
            details: errorDetails(answer.body),
          };
        // Our diary's (T349): the code says what stopped it, and for `appointment_state` the detail's type which.
        // The draft's (T351) has one detail per item still to check, its id in `loc`.
        case "diary_off":
        case "time_taken":
        case "time_not_free":
        case "appointment_state":
        case "diary_draft_unchecked":
        case "diary_switch_refused": // T354: a detail's type is the reason, and its `loc` names a row by id
          return {
            status: "refused",
            types: [codeOf(answer.body)],
            details: errorDetails(answer.body),
          };
        // The code itself is the reason.
        case "diary_mode_refused":
        case "diary_paused":
        case "waitlist_off": // T394
        case "waitlist_gone":
        case "proposal_decided":
        case "proposal_changed":
        case "proposal_incomplete":
          return { status: "refused", types: [codeOf(answer.body)], details: [] };
      }
  }
  return { status: "error" };
}
