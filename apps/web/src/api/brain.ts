import "server-only";
import type { components } from "@aibos/api-contracts";
import { UUID_PATTERN } from "../business/id";
import { apiRequest, errorDetails, logFailure, logRoute, type Options } from "./request";

// The Business Brain and its published versions. Types come from the generated contract; the guards
// are shallow on purpose (the right business, lists are lists): the API checked every field.
type Schemas = components["schemas"];

export type Brain = Required<Schemas["Brain"]>;
// Of a version the screens show its number and when it was published, and nothing else of it leaves
// the server.
export type LiveVersion = Pick<Schemas["SnapshotSummary"], "version" | "created_at">;
export type PublishRefusal = "no_services" | "no_weekly_hours" | "document_too_large";

// The lists, whose entries are added, replaced and deleted one by one, and the sections that are saved
// whole. The keys are the API's own path segments.
export type ListBodies = {
  services: Schemas["ServiceData"];
  employees: Schemas["EmployeeData"];
  faqs: Schemas["FaqData"];
  hours: Schemas["HoursData"];
};
type SectionBodies = {
  location: Schemas["LocationData"];
  preferences: Schemas["PreferencesData"];
  "weekly-hours": Schemas["WeeklyHoursData"];
  policies: Schemas["PoliciesData"];
};
export type BrainList = keyof ListBodies;

// One write. The body's type follows from the list or the section.
export type BrainWrite =
  | { [L in BrainList]: { method: "POST"; list: L; body: ListBodies[L] } }[BrainList]
  | {
      [L in BrainList]: { method: "PUT"; list: L; entryId: string; body: ListBodies[L] };
    }[BrainList]
  | { method: "DELETE"; list: BrainList; entryId: string }
  | {
      [S in keyof SectionBodies]: { method: "PUT"; section: S; body: SectionBodies[S] };
    }[keyof SectionBodies];

// What reading gives when it gives nothing to show.
type ReadFailure =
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
  | { status: "error" };

export type SaveResult = { status: "ok" } | WriteFailure;
export type PublishResult =
  // `created` is false when nothing changed since `version` was published.
  | { status: "ok"; created: boolean; version: number }
  // 409: the Brain cannot be published as it is. Never empty.
  | { status: "refused"; reasons: PublishRefusal[] }
  | WriteFailure;

const REFUSALS = {
  no_services: true,
  no_weekly_hours: true,
  document_too_large: true,
} satisfies Record<PublishRefusal, true>;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function toBrain(value: unknown, businessId: string): Brain | null {
  if (!isRecord(value) || value.business_id !== businessId) return null;
  const { services, employees, faqs, hours, policies } = value;
  if (![services, employees, faqs, hours, policies].every(Array.isArray)) return null;
  const location = value.location ?? null;
  const preferences = value.preferences ?? null;
  if (location !== null && !(isRecord(location) && typeof location.city === "string")) return null;
  if (preferences !== null && !isRecord(preferences)) return null;
  return { ...value, location, preferences } as Brain;
}

function toLiveVersion(value: unknown): LiveVersion | null {
  if (!isRecord(value)) return null;
  const { version, created_at } = value;
  if (!Number.isInteger(version) || typeof created_at !== "string") return null;
  return { version: version as number, created_at };
}

function logShape(method: string, route: string, status: number): void {
  console.error(
    `[web] ${method} ${logRoute(route)} answered ${status} with a body that is not this business's, or not in the contract's shape`,
  );
}

async function read<T>(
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

// The whole Brain. `null` in it is "not known".
export async function readBrain(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; brain: Brain } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const result = await read(`/v1/businesses/${businessId}/brain`, accessToken, options, (body) =>
    toBrain(body, businessId),
  );
  return result.status === "ok" ? { status: "ok", brain: result.value } : result;
}

// The version customers are answered from, or `null`: never published.
export async function readLiveVersion(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; live: LiveVersion | null } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const result = await read(
    `/v1/businesses/${businessId}/snapshots/live`,
    accessToken,
    options,
    (body) => {
      if (!isRecord(body)) return null;
      if (body.live === null) return { live: null };
      const live = toLiveVersion(body.live);
      return live && { live };
    },
  );
  return result.status === "ok" ? { status: "ok", live: result.value.live } : result;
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
async function send(
  method: "POST" | "PUT" | "DELETE",
  route: string,
  accessToken: string,
  options: Options,
  expected: number,
  body?: unknown,
): Promise<
  { status: "ok"; body: unknown } | { status: "refused"; types: unknown[] } | WriteFailure
> {
  const answer = await apiRequest(method, route, accessToken, options, body);
  if (answer.kind === "none") return { status: "unavailable" };
  if (answer.kind === "redirect") return { status: "error" };
  if (answer.status === expected) return { status: "ok", body: answer.body };
  if (answer.status === 401) return { status: "unauthenticated" };
  logFailure(method, route, answer);
  switch (answer.status) {
    case 403:
      return { status: "forbidden" };
    case 404:
      return { status: "not_found" };
    case 422:
      return { status: "invalid", fields: bodyPaths(answer.body) };
    case 503:
      return { status: "unavailable" };
    case 409:
      switch (codeOf(answer.body)) {
        case "duplicate_entry":
          return { status: "duplicate", field: bodyPaths(answer.body)[0] ?? "" };
        case "entry_limit_reached":
          return { status: "limit" };
        case "publish_refused":
          return { status: "refused", types: errorDetails(answer.body).map(({ type }) => type) };
      }
  }
  return { status: "error" };
}

// Adds, replaces or deletes one entry of a list, or saves a whole section. `write.body` goes as it is:
// the caller builds it from the fields it knows, with `null` for "not known".
export async function saveBrain(
  accessToken: string,
  businessId: string,
  write: BrainWrite,
  options: Options = {},
): Promise<SaveResult> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  let route = `/v1/businesses/${businessId}/brain/`;
  if ("section" in write) {
    route += write.section;
  } else {
    route += write.list;
    if (write.method !== "POST") {
      if (!UUID_PATTERN.test(write.entryId)) return { status: "not_found" };
      route += `/${write.entryId}`;
    }
  }
  const expected = { POST: 201, PUT: 200, DELETE: 204 }[write.method];
  const body = write.method === "DELETE" ? undefined : write.body;
  const result = await send(write.method, route, accessToken, options, expected, body);
  if (result.status === "ok") return { status: "ok" };
  return result.status === "refused" ? { status: "error" } : result;
}

// Publishes the Brain as it is now.
export async function publishBrain(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<PublishResult> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const route = `/v1/businesses/${businessId}/snapshots`;
  const result = await send("POST", route, accessToken, options, 200);
  if (result.status === "refused") {
    const reasons = (Object.keys(REFUSALS) as PublishRefusal[]).filter((reason) =>
      result.types.includes(reason),
    );
    return reasons.length > 0 ? { status: "refused", reasons } : { status: "error" };
  }
  if (result.status !== "ok") return result;
  const answer = isRecord(result.body) ? result.body : {};
  const snapshot = toLiveVersion(answer.snapshot);
  if (snapshot && typeof answer.created === "boolean") {
    return { status: "ok", created: answer.created, version: snapshot.version };
  }
  logShape("POST", route, 200);
  return { status: "error" };
}
