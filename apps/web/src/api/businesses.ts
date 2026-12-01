import "server-only";
import type { components, paths } from "@aibos/api-contracts";
import { getApiBaseUrl } from "../config/server-env";
import { UUID_PATTERN } from "../business/id";
import { describeEnvelope } from "./envelope";

// What `GET /v1/businesses` and `GET /v1/businesses/{id}` answer, from the generated contract:
// never a hand-written type.
export type BusinessList =
  paths["/v1/businesses"]["get"]["responses"]["200"]["content"]["application/json"];
export type BusinessView =
  paths["/v1/businesses/{business_id}"]["get"]["responses"]["200"]["content"]["application/json"];
export type Category = components["schemas"]["Category"];
export type Role = components["schemas"]["Role"];

// The codes the contract knows. `Record<..., true>` makes `tsc` fail when the contract gains a code
// that is not listed here, so the shape guard cannot fall behind it.
const CATEGORY_CODES = {
  hair_salon: true,
  barbershop: true,
  nail_studio: true,
  beauty_salon: true,
  other: true,
} satisfies Record<Category, true>;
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

type Answer = { status: number; body: unknown } | null;

// One GET to the API with the user's token. Null means the call itself failed (no answer, or no
// usable `API_BASE_URL`); it is logged here by error class only. A log line holds a status, an error
// code and a request id: never the token, and never a business name, which only the body holds.
async function apiGet(route: string, accessToken: string, options: Options): Promise<Answer> {
  const baseUrl = getApiBaseUrl(options.env);
  if (!baseUrl) return null;
  const doFetch = options.fetch ?? fetch;
  try {
    const response = await doFetch(`${baseUrl}${route}`, {
      headers: { authorization: `Bearer ${accessToken}`, accept: "application/json" },
      cache: "no-store",
      // The API never redirects. A 3xx (something in the way) is not an answer: it is the error state,
      // and the user's token is not sent on to wherever it points.
      redirect: "manual",
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    if (response.status >= 300 && response.status < 400) {
      console.error(
        `[web] GET ${logRoute(route)} failed: status=${response.status} redirect refused`,
      );
      return null;
    }
    const body: unknown = await response.json().catch(() => null);
    return { status: response.status, body };
  } catch (error) {
    const kind = error instanceof Error ? error.name : "unknown";
    console.error(`[web] GET ${logRoute(route)} did not answer: ${kind}`);
    return null;
  }
}

// The route as it appears in the log: the id of one business is replaced, so a line does not name it.
function logRoute(route: string): string {
  return route.startsWith("/v1/businesses/") ? "/v1/businesses/{id}" : route;
}

function logFailure(route: string, answer: { status: number; body: unknown }, why = ""): void {
  console.error(
    `[web] GET ${logRoute(route)} failed: status=${answer.status} ${describeEnvelope(answer.body)}${why}`,
  );
}

// The caller's businesses, oldest first, as the API orders them. Every failure becomes a result,
// never a throw. The page decides nothing from the answer except what to show.
export async function listBusinesses(
  accessToken: string,
  options: Options = {},
): Promise<ListResult> {
  const route = "/v1/businesses";
  const answer = await apiGet(route, accessToken, options);
  if (answer === null) return { status: "error" };
  if (answer.status === 401) return { status: "unauthenticated" };
  if (answer.status === 200) {
    const list = toBusinessList(answer.body);
    if (list) return { status: "ok", businesses: list.businesses };
    console.error(
      `[web] GET ${route} answered 200 with a body that is not in the contract's shape`,
    );
    return { status: "error" };
  }
  logFailure(route, answer);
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
  const answer = await apiGet(route, accessToken, options);
  if (answer === null) return { status: "error" };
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
  logFailure(route, answer);
  return { status: "error" };
}
