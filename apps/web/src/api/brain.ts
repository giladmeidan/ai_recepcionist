import "server-only";
import type { components } from "@aibos/api-contracts";
import { UUID_PATTERN } from "../business/id";
import { isRecord, logShape, read, send, type ReadFailure, type WriteFailure } from "./call";
import type { Options } from "./request";

// The Business Brain and its published versions. Types come from the generated contract; the guards
// are shallow on purpose (the right business, lists are lists): the API checked every field.
type Schemas = components["schemas"];

export type Brain = Required<Schemas["BrainView"]>;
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
  configuration: Schemas["ConfigurationData"];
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

function toBrain(value: unknown, businessId: string): Brain | null {
  if (!isRecord(value) || value.business_id !== businessId) return null;
  const { services, employees, faqs, hours, policies } = value;
  if (![services, employees, faqs, hours, policies].every(Array.isArray)) return null;
  const location = value.location ?? null;
  const preferences = value.preferences ?? null;
  const configuration = value.configuration ?? null;
  // What is behind booking (T301). Anything but "demo" is no calendar: an older API says nothing.
  const calendar = value.calendar === "demo" ? "demo" : "none";
  if (location !== null && !(isRecord(location) && typeof location.city === "string")) return null;
  if (preferences !== null && !isRecord(preferences)) return null;
  if (configuration !== null && !isRecord(configuration)) return null;
  return { ...value, location, preferences, configuration, calendar } as Brain;
}

function toLiveVersion(value: unknown): LiveVersion | null {
  if (!isRecord(value)) return null;
  const { version, created_at } = value;
  if (!Number.isInteger(version) || typeof created_at !== "string") return null;
  return { version: version as number, created_at };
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
