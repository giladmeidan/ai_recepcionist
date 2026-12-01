import "server-only";
import type { components, paths } from "@aibos/api-contracts";
import { getApiBaseUrl } from "../config/server-env";
import { UUID_PATTERN } from "../business/id";
import { CATEGORY_CODES, type Category } from "../business/rules";
import { describeEnvelope } from "./envelope";

// What `GET /v1/businesses` and `GET /v1/businesses/{id}` answer, from the generated contract:
// never a hand-written type.
export type BusinessList =
  paths["/v1/businesses"]["get"]["responses"]["200"]["content"]["application/json"];
export type BusinessView =
  paths["/v1/businesses/{business_id}"]["get"]["responses"]["200"]["content"]["application/json"];
export type CreateBusinessBody = components["schemas"]["CreateBusinessRequest"];
export type { Category };
export type Role = components["schemas"]["Role"];

// The category codes are `CATEGORY_CODES` in `business/rules.ts`, which fails `tsc` when the contract
// gains a code, so the shape guard cannot fall behind it. The same goes for the roles.
const ROLE_CODES = {
  owner: true,
  administrator: true,
  operator: true,
  viewer: true,
} satisfies Record<Role, true>;

export type ListResult =
  | { status: "ok"; businesses: BusinessView[] }
  // The API refused the token (401). The caller sends the user to sign-in.
  | { status: "unauthenticated" }
  // Anything else: the API is down or answered something this page cannot use.
  | { status: "error" };

export type GetResult =
  | { status: "ok"; business: BusinessView }
  | { status: "unauthenticated" }
  // 404: another user's business and an id that does not exist look the same, by design.
  | { status: "not_found" }
  | { status: "error" };

// The fields of the create form that the API can say are wrong, as the names of its request body.
export const CREATE_FIELDS = { name: true, time_zone: true, category: true } as const;
export type CreateField = keyof typeof CREATE_FIELDS;

export type CreateResult =
  // 201, and the body is a business in the contract's shape.
  | { status: "ok"; business: BusinessView }
  // 422: which of the three fields the API refused, in the form's order (empty when it named none
  // that this client knows). Never the API's own text.
  | { status: "invalid"; fields: CreateField[] }
  | { status: "unauthenticated" }
  // 503, no answer, or the timeout. Whether the create happened is not known, which is why the
  // person's input is kept and a retry is theirs to make.
  | { status: "unavailable" }
  // Anything else, including a 3xx and a 201 whose body is not a business.
  | { status: "error" };

const TIMEOUT_MS = 8000;

type Options = { fetch?: typeof fetch; env?: Record<string, string | undefined> };

function isOwn<T extends object>(table: T, key: unknown): key is keyof T {
  return typeof key === "string" && Object.hasOwn(table, key);
}

// Checks every field of `BusinessView`, so a contract drift becomes the error state, never a wrong
// label or a crash. Returns a copy with those fields only.
function toBusinessView(value: unknown): BusinessView | null {
  if (typeof value !== "object" || value === null) return null;
  const v = value as Record<string, unknown>;
  const { id, name, time_zone, category, role, created_at } = v;
  if (typeof id !== "string" || !UUID_PATTERN.test(id)) return null;
  if (typeof name !== "string" || typeof time_zone !== "string") return null;
  if (typeof created_at !== "string") return null;
  if (!isOwn(CATEGORY_CODES, category) || !isOwn(ROLE_CODES, role)) return null;
  return { id, name, time_zone, category, role, created_at };
}

function toBusinessList(value: unknown): BusinessList | null {
  if (typeof value !== "object" || value === null) return null;
  const list = (value as { businesses?: unknown }).businesses;
  if (!Array.isArray(list)) return null;
  const businesses: BusinessView[] = [];
  for (const item of list) {
    const business = toBusinessView(item);
    if (business === null) return null;
    businesses.push(business);
  }
  return { businesses };
}

// What one call came to. `none`: no answer at all (no usable `API_BASE_URL`, a refused connection or
// the timeout), logged by error class only. `redirect`: a 3xx, which is refused and logged with no
// location.
type Answer =
  { kind: "answer"; status: number; body: unknown } | { kind: "redirect" } | { kind: "none" };

type Method = "GET" | "POST";

// One call to the API with the user's token: a GET, or a POST with a JSON body. A log line holds a
// method, a route, a status, an error code and a request id: never the token, and never a business
// name or any other input, which only a body holds.
async function apiRequest(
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
      signal: AbortSignal.timeout(TIMEOUT_MS),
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

// The route as it appears in the log: the id of one business is replaced, so a line does not name it.
function logRoute(route: string): string {
  return route.startsWith("/v1/businesses/") ? "/v1/businesses/{id}" : route;
}

function logFailure(
  method: Method,
  route: string,
  answer: { status: number; body: unknown },
): void {
  console.error(
    `[web] ${method} ${logRoute(route)} failed: status=${answer.status} ${describeEnvelope(answer.body)}`,
  );
}

// The caller's businesses, oldest first, as the API orders them. Every failure becomes a result,
// never a throw. The page decides nothing from the answer except what to show.
export async function listBusinesses(
  accessToken: string,
  options: Options = {},
): Promise<ListResult> {
  const route = "/v1/businesses";
  const answer = await apiRequest("GET", route, accessToken, options);
  if (answer.kind !== "answer") return { status: "error" };
  if (answer.status === 401) return { status: "unauthenticated" };
  if (answer.status === 200) {
    const list = toBusinessList(answer.body);
    if (list) return { status: "ok", businesses: list.businesses };
    console.error(
      `[web] GET ${route} answered 200 with a body that is not in the contract's shape`,
    );
    return { status: "error" };
  }
  logFailure("GET", route, answer);
  return { status: "error" };
}

// One business. A 404 means another user's business or an id that does not exist: the API answers
// the same for both, and so does this client. The id must already be a checked UUID; anything else
// is refused here too, because it becomes part of the URL.
export async function getBusiness(
  accessToken: string,
  id: string,
  options: Options = {},
): Promise<GetResult> {
  if (!UUID_PATTERN.test(id)) return { status: "error" };
  const route = `/v1/businesses/${id}`;
  const answer = await apiRequest("GET", route, accessToken, options);
  if (answer.kind !== "answer") return { status: "error" };
  if (answer.status === 401) return { status: "unauthenticated" };
  if (answer.status === 404) return { status: "not_found" };
  if (answer.status === 200) {
    const business = toBusinessView(answer.body);
    // The answer must be for the business that was asked for, never another one (`id` is the checked,
    // lower-case id, and the API answers ids in lower case).
    if (business && business.id === id) {
      return { status: "ok", business };
    }
    console.error(
      `[web] GET ${logRoute(route)} answered 200 with a body that is not this business, or not in the contract's shape`,
    );
    return { status: "error" };
  }
  logFailure("GET", route, answer);
  return { status: "error" };
}

// The fields a 422 names, from `error.details[].loc` (`["body", "name"]`...). The API's own text
// (`msg`) is never read, so it cannot reach the page or a log. Anything odd gives an empty list.
function invalidFields(body: unknown): CreateField[] {
  const details = (body as { error?: { details?: unknown } } | null)?.error?.details;
  if (!Array.isArray(details)) return [];
  const named = new Set<string>();
  for (const item of details) {
    const loc = (item as { loc?: unknown } | null)?.loc;
    if (Array.isArray(loc) && loc[0] === "body" && isOwn(CREATE_FIELDS, loc[1])) named.add(loc[1]);
  }
  return (Object.keys(CREATE_FIELDS) as CreateField[]).filter((field) => named.has(field));
}

// Creates a business for the signed-in user. `body` must already be checked and built from checked
// values only (the action does that): this sends exactly what it is given. Every failure is a
// result, never a throw. No retry and no idempotency key (T008 Q3), so the caller must not send it
// twice for one click.
export async function createBusiness(
  accessToken: string,
  body: CreateBusinessBody,
  options: Options = {},
): Promise<CreateResult> {
  const route = "/v1/businesses";
  const answer = await apiRequest("POST", route, accessToken, options, body);
  if (answer.kind === "none") return { status: "unavailable" };
  if (answer.kind === "redirect") return { status: "error" };
  if (answer.status === 201) {
    const business = toBusinessView(answer.body);
    if (business) return { status: "ok", business };
    console.error(
      `[web] POST ${route} answered 201 with a body that is not in the contract's shape`,
    );
    return { status: "error" };
  }
  logFailure("POST", route, answer);
  if (answer.status === 401) return { status: "unauthenticated" };
  if (answer.status === 422) return { status: "invalid", fields: invalidFields(answer.body) };
  if (answer.status === 503) return { status: "unavailable" };
  return { status: "error" };
}
