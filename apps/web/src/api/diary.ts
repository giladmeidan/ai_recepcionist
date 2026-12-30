import "server-only";
import type { components } from "@aibos/api-contracts";
import { UUID_PATTERN } from "../business/id";
import { windows } from "../business/diary-time";
import { isRecord, logShape, read, send, type ReadFailure, type WriteFailure } from "./call";
import type { Method, Options } from "./request";

// Our own booking diary (T347's API; T348's staff screen, T349's diary). Types are the contract's; the guards are
// shallow, the API checked every field. Nothing here logs a body: it holds names and phones.
type Schemas = components["schemas"];

export type StaffView = Schemas["StaffView"];
export type StaffRequest = Schemas["StaffRequest"];
export type TimeOffView = Schemas["TimeOffView"];
export type AppointmentView = Schemas["AppointmentView"];
export type DiaryMode = Schemas["Mode"];

// What a write of the diary can end as, besides its own success.
export type DiaryFailure =
  | Exclude<WriteFailure, { status: "error" }>
  // 429.
  | { status: "too_many" }
  // 409 `diary_mode_refused`: our diary can be switched on in the local setup only.
  | { status: "mode_refused" }
  | { status: "error" };

const base = (businessId: string) => `/v1/businesses/${businessId}/diary`;

export async function readDiaryMode(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; mode: DiaryMode } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const result = await read(`${base(businessId)}/settings`, accessToken, options, (body) =>
    isRecord(body) && (body.mode === "google" || body.mode === "own")
      ? (body.mode as DiaryMode)
      : null,
  );
  return result.status === "ok" ? { status: "ok", mode: result.value } : result;
}

// A list under `key`, or null for a body that is not in the contract's shape.
const listOf =
  <T>(key: string) =>
  (body: unknown): T[] | null =>
    isRecord(body) && Array.isArray(body[key]) ? (body[key] as T[]) : null;

// Everyone, active first.
export async function readDiaryStaff(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; staff: StaffView[] } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const route = `${base(businessId)}/staff`;
  const result = await read(route, accessToken, options, listOf<StaffView>("staff"));
  return result.status === "ok" ? { status: "ok", staff: result.value } : result;
}

// What overlaps `[from, to)`, in as many calls as the API's 62 days take. An entry that lies across two of them is
// given once; earliest first.
async function readRange<T extends { id: string; starts_at: string }>(
  path: string,
  key: string,
  accessToken: string,
  businessId: string,
  from: Date,
  to: Date,
  options: Options,
): Promise<{ status: "ok"; entries: T[] } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const parts = await Promise.all(
    windows(from, to).map(([start, end]) => {
      const query = new URLSearchParams({ from: start.toISOString(), to: end.toISOString() });
      return read(`${base(businessId)}/${path}?${query}`, accessToken, options, listOf<T>(key));
    }),
  );
  const entries = new Map<string, T>();
  for (const part of parts) {
    if (part.status !== "ok") return part;
    for (const entry of part.value) entries.set(entry.id, entry);
  }
  const sorted = [...entries.values()].sort(
    (a, b) => Date.parse(a.starts_at) - Date.parse(b.starts_at),
  );
  return { status: "ok", entries: sorted };
}

export const readTimeOff = (
  accessToken: string,
  businessId: string,
  from: Date,
  to: Date,
  options: Options = {},
) => readRange<TimeOffView>("time-off", "time_off", accessToken, businessId, from, to, options);

// Cancelled ones and no-shows too.
export const readAppointments = (
  accessToken: string,
  businessId: string,
  from: Date,
  to: Date,
  options: Options = {},
) =>
  readRange<AppointmentView>(
    "appointments",
    "appointments",
    accessToken,
    businessId,
    from,
    to,
    options,
  );

async function write(
  method: Exclude<Method, "GET">,
  route: string,
  accessToken: string,
  options: Options,
  expected: number,
  body?: unknown,
): Promise<{ status: "ok"; body: unknown } | DiaryFailure> {
  const result = await send(method, route, accessToken, options, expected, body);
  if (result.status === "error") return { status: result.tooMany ? "too_many" : "error" };
  if (result.status !== "refused") return result;
  return { status: result.types.includes("diary_mode_refused") ? "mode_refused" : "error" };
}

// A new person (`staffId` null) or the whole of one.
export async function saveDiaryStaff(
  accessToken: string,
  businessId: string,
  staffId: string | null,
  request: StaffRequest,
  options: Options = {},
): Promise<{ status: "ok"; person: StaffView } | DiaryFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  if (staffId !== null && !UUID_PATTERN.test(staffId)) return { status: "error" };
  const route = `${base(businessId)}/staff${staffId === null ? "" : `/${staffId}`}`;
  const method = staffId === null ? "POST" : "PUT";
  const expected = staffId === null ? 201 : 200;
  const result = await write(method, route, accessToken, options, expected, request);
  if (result.status !== "ok") return result;
  if (isRecord(result.body) && typeof result.body.id === "string") {
    return { status: "ok", person: result.body as StaffView };
  }
  logShape(method, route, expected);
  return { status: "error" };
}

export async function addTimeOff(
  accessToken: string,
  businessId: string,
  request: Schemas["TimeOffRequest"],
  options: Options = {},
): Promise<{ status: "ok"; added: Schemas["TimeOffAdded"] } | DiaryFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const route = `${base(businessId)}/time-off`;
  const result = await write("POST", route, accessToken, options, 201, request);
  if (result.status !== "ok") return result;
  const body = result.body;
  if (isRecord(body) && isRecord(body.time_off) && Array.isArray(body.affected)) {
    return { status: "ok", added: body as Schemas["TimeOffAdded"] };
  }
  logShape("POST", route, 201);
  return { status: "error" };
}

export async function removeTimeOff(
  accessToken: string,
  businessId: string,
  timeOffId: string,
  options: Options = {},
): Promise<{ status: "ok" } | DiaryFailure> {
  if (!UUID_PATTERN.test(businessId) || !UUID_PATTERN.test(timeOffId)) return { status: "error" };
  const route = `${base(businessId)}/time-off/${timeOffId}`;
  const result = await write("DELETE", route, accessToken, options, 204);
  return result.status === "ok" ? { status: "ok" } : result;
}

export async function setDiaryMode(
  accessToken: string,
  businessId: string,
  mode: DiaryMode,
  options: Options = {},
): Promise<{ status: "ok" } | DiaryFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const route = `${base(businessId)}/mode`;
  const result = await write("PUT", route, accessToken, options, 200, { mode });
  return result.status === "ok" ? { status: "ok" } : result;
}
