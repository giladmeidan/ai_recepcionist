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
// The gift of a regular customer beside the appointments, by id (T373).
export type GiftDay = Schemas["GiftDay"];
export type GiftMarkView = Schemas["GiftMarkView"];
export type DiaryMode = Schemas["Mode"];
export type StaffFreeTimes = Schemas["StaffFreeTimes"];
export type DiarySettings = Required<Schemas["DiarySettings"]>;
export type BookingTemplates = Schemas["TemplateList"];

// What a write of the diary can end as, besides its own success.
export type DiaryFailure =
  | Exclude<WriteFailure, { status: "error" }>
  // 429.
  | { status: "too_many" }
  // 409 `diary_mode_refused`: our diary can be switched on in the local setup only.
  | { status: "mode_refused" }
  | { status: "error" };

// 409 `diary_draft_unchecked` (T351): the ids of the draft's items still to check.
export type Unchecked = { status: "unchecked"; items: string[] };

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

// The mode and every rule (T350).
export async function readDiarySettings(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; settings: DiarySettings } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const result = await read(`${base(businessId)}/settings`, accessToken, options, (body) =>
    isRecord(body) && typeof body.min_notice_minutes === "number" && Array.isArray(body.questions)
      ? (body as DiarySettings)
      : null,
  );
  return result.status === "ok" ? { status: "ok", settings: result.value } : result;
}

// The ready templates and the default rules (T350): fixed data of no business.
export async function readBookingTemplates(
  accessToken: string,
  options: Options = {},
): Promise<({ status: "ok" } & BookingTemplates) | ReadFailure> {
  const result = await read("/v1/diary/templates", accessToken, options, (body) =>
    isRecord(body) && Array.isArray(body.templates) && isRecord(body.defaults)
      ? (body as BookingTemplates)
      : null,
  );
  return result.status === "ok" ? { status: "ok", ...result.value } : result;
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
// given once; earliest first. `extra` is what else each answer holds.
async function readRange<T extends { id: string; starts_at: string }, E = undefined>(
  path: string,
  key: string,
  accessToken: string,
  businessId: string,
  from: Date,
  to: Date,
  options: Options,
  extra: (body: unknown) => E = () => undefined as E,
): Promise<{ status: "ok"; entries: T[]; extras: E[] } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const list = listOf<T>(key);
  const parse = (body: unknown) => {
    const found = list(body);
    return found === null ? null : { found, extra: extra(body) };
  };
  const parts = await Promise.all(
    windows(from, to).map(([start, end]) => {
      const query = new URLSearchParams({ from: start.toISOString(), to: end.toISOString() });
      return read(`${base(businessId)}/${path}?${query}`, accessToken, options, parse);
    }),
  );
  const entries = new Map<string, T>();
  const extras: E[] = [];
  for (const part of parts) {
    if (part.status !== "ok") return part;
    for (const entry of part.value.found) entries.set(entry.id, entry);
    extras.push(part.value.extra);
  }
  const sorted = [...entries.values()].sort(
    (a, b) => Date.parse(a.starts_at) - Date.parse(b.starts_at),
  );
  return { status: "ok", entries: sorted, extras };
}

export async function readTimeOff(
  accessToken: string,
  businessId: string,
  from: Date,
  to: Date,
  options: Options = {},
): Promise<{ status: "ok"; entries: TimeOffView[] } | ReadFailure> {
  const result = await readRange<TimeOffView>(
    "time-off",
    "time_off",
    accessToken,
    businessId,
    from,
    to,
    options,
  );
  return result.status === "ok" ? { status: "ok", entries: result.entries } : result;
}

// The gift of one answer; null while off, on Google, or in a shape this client cannot read: the day is drawn without it.
function giftOf(body: unknown): GiftDay | null {
  const gift = isRecord(body) ? body.gift : null;
  return isRecord(gift) &&
    typeof gift.visits === "number" &&
    typeof gift.gift === "string" &&
    typeof gift.due_today === "number" &&
    isRecord(gift.marks)
    ? (gift as GiftDay)
    : null;
}

// The marks of every call in one. `due_today` counts the customers of one call's appointments, so it holds only for a
// range read in one call (today's is): a longer range is cut into windows that need not fall on a midnight, and the
// largest count kept may miss some of today's.
function mergeGifts(parts: (GiftDay | null)[]): GiftDay | null {
  const found = parts.filter((part) => part !== null);
  if (found.length === 0) return null;
  return {
    ...found[0]!,
    marks: Object.assign({}, ...found.map((part) => part.marks)),
    due_today: Math.max(...found.map((part) => part.due_today)),
  };
}

// Cancelled ones and no-shows too, and the gift's marks beside them (null: no gift to show).
export async function readAppointments(
  accessToken: string,
  businessId: string,
  from: Date,
  to: Date,
  options: Options = {},
): Promise<{ status: "ok"; entries: AppointmentView[]; gift: GiftDay | null } | ReadFailure> {
  const result = await readRange<AppointmentView, GiftDay | null>(
    "appointments",
    "appointments",
    accessToken,
    businessId,
    from,
    to,
    options,
    giftOf,
  );
  return result.status === "ok"
    ? { status: "ok", entries: result.entries, gift: mergeGifts(result.extras) }
    : result;
}

export async function writeDiary(
  method: Exclude<Method, "GET">,
  route: string,
  accessToken: string,
  options: Options,
  expected: number | number[],
  body?: unknown,
): Promise<{ status: "ok"; body: unknown } | DiaryFailure | Unchecked> {
  const result = await send(method, route, accessToken, options, expected, body);
  if (result.status === "error") return { status: result.tooMany ? "too_many" : "error" };
  if (result.status !== "refused") return result;
  const [code] = result.types;
  if (code === "diary_draft_unchecked") {
    const items = result.details.flatMap(({ loc }) => (typeof loc[2] === "string" ? [loc[2]] : []));
    return { status: "unchecked", items };
  }
  return { status: code === "diary_mode_refused" ? "mode_refused" : "error" };
}

// Only the switch and the draft's confirm can be refused for unchecked items.
async function write(...args: Parameters<typeof writeDiary>) {
  const result = await writeDiary(...args);
  return result.status === "unchecked" ? ({ status: "error" } as const) : result;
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

// Every rule replaces what is stored; the mode stays.
export async function saveDiaryRules(
  accessToken: string,
  businessId: string,
  rules: Schemas["Rules"],
  options: Options = {},
): Promise<{ status: "ok" } | DiaryFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const route = `${base(businessId)}/settings`;
  const result = await write("PUT", route, accessToken, options, 200, rules);
  return result.status === "ok" ? { status: "ok" } : result;
}

// The switch reads Google, and may wait for a booking that is being made.
const SWITCH_MS = 40_000;
type SwitchChanged = Schemas["SwitchChanged"];
const TO_DECIDE = [
  "appointments",
  "events",
  "removed",
  "cancelled_here",
  "gone",
  "not_read",
] as const;

// Until the switch has its page (T354), the card's button moves only a business with nothing to decide on: with an
// appointment or an event ahead, in either direction, it changes nothing and is an error.
export async function setDiaryMode(
  accessToken: string,
  businessId: string,
  mode: DiaryMode,
  options: Options = {},
): Promise<{ status: "ok" } | DiaryFailure | Unchecked> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const route = `${base(businessId)}/switch`;
  const waits = { timeoutMs: SWITCH_MS, ...options };
  if (mode === "google") {
    const ahead = await read(`${route}/back`, accessToken, waits, (body) =>
      isRecord(body) && typeof body.total === "number" ? { total: body.total } : null,
    );
    if (ahead.status !== "ok") return ahead;
    if (ahead.value.total > 0) return { status: "error" };
    const body = { confirmed: true };
    const left = await writeDiary("POST", `${route}/back/leave`, accessToken, waits, 200, body);
    return left.status === "ok" ? { status: "ok" } : left;
  }
  const press = async (seen_at: string, fingerprint: string) => {
    const result = await writeDiary("POST", route, accessToken, waits, 200, {
      seen_at,
      fingerprint,
    });
    return result.status === "ok"
      ? { status: "ok" as const, answer: result.body as Schemas["SwitchDone"] | SwitchChanged }
      : result;
  };
  // Pressed on no list at all: a refusal, or the list as it is now.
  const first = await press(new Date().toISOString(), "0".repeat(64));
  if (first.status !== "ok") return first;
  if (first.answer.outcome !== "changed") return { status: "error" };
  const { seen } = first.answer;
  if (TO_DECIDE.some((name) => seen[name].length > 0)) return { status: "error" };
  const second = await press(seen.seen_at, seen.fingerprint);
  if (second.status !== "ok") return second;
  return { status: second.answer.outcome === "switched" ? "ok" : "error" };
}

// The free starts of one treatment on one day, as the desk sees them: only the past is left out. `staffId` null:
// everyone who does it. `moving` names the appointment being moved: its own time counts as free and the starts are for
// its own length.
export async function readFreeTimes(
  accessToken: string,
  businessId: string,
  {
    serviceId,
    day,
    staffId,
    moving = null,
  }: { serviceId: string; day: string; staffId: string | null; moving?: string | null },
  options: Options = {},
): Promise<{ status: "ok"; minutes: number | null; free: StaffFreeTimes[] } | ReadFailure> {
  const ids = [businessId, serviceId, staffId, moving].filter((id) => id !== null);
  if (!ids.every((id) => UUID_PATTERN.test(id))) return { status: "error" };
  const query = new URLSearchParams({
    service_id: serviceId,
    first_day: day,
    last_day: day,
    for_customer: "false",
    ...(staffId === null ? {} : { staff_id: staffId }),
    ...(moving === null ? {} : { moving }),
  });
  const route = `${base(businessId)}/free-times?${query}`;
  // `minutes` is the treatment's length the starts are for; with none, there are no starts.
  const result = await read(route, accessToken, options, (body) => {
    const free = listOf<StaffFreeTimes>("staff")(body);
    if (free === null || !isRecord(body)) return null;
    const minutes = typeof body.duration_minutes === "number" ? body.duration_minutes : null;
    return { minutes, free };
  });
  return result.status === "ok" ? { status: "ok", ...result.value } : result;
}

// What a change of an appointment can end as, besides its own success.
export type AppointmentFailure =
  | DiaryFailure
  // 409: the business books through Google now; another appointment holds the time; the time is not free by the rules.
  | { status: "diary_off" | "time_taken" | "time_not_free" }
  // 409 `appointment_state`: what the appointment is by now, or a key that made another booking.
  | { status: "was_cancelled" | "was_no_show" | "not_started" | "key_used" };

const STATES = {
  cancelled: "was_cancelled",
  no_show: "was_no_show",
  not_started: "not_started",
  key_used: "key_used",
} as const;

// One write to `appointments<path>`. The body holds a name and a phone: nothing of it is logged.
async function change(
  accessToken: string,
  businessId: string,
  path: string,
  options: Options,
  expected: number[],
  body?: unknown,
): Promise<{ status: "ok"; appointment: AppointmentView } | AppointmentFailure> {
  const route = `${base(businessId)}/appointments${path}`;
  const result = await send("POST", route, accessToken, options, expected, body);
  if (result.status === "error") return { status: result.tooMany ? "too_many" : "error" };
  if (result.status === "refused") {
    const [code] = result.types;
    if (code === "diary_off" || code === "time_taken" || code === "time_not_free") {
      return { status: code };
    }
    const state = result.details[0]?.type;
    return code === "appointment_state" && typeof state === "string" && state in STATES
      ? { status: STATES[state as keyof typeof STATES] }
      : { status: "error" };
  }
  if (result.status !== "ok") return result;
  if (isRecord(result.body) && typeof result.body.id === "string") {
    return { status: "ok", appointment: result.body as AppointmentView };
  }
  logShape("POST", route, expected[0]!);
  return { status: "error" };
}

const known = (...ids: string[]) => ids.every((id) => UUID_PATTERN.test(id));

// 200 is the same key again: the appointment it made.
export async function addAppointment(
  accessToken: string,
  businessId: string,
  request: Schemas["AppointmentRequest"],
  options: Options = {},
) {
  if (!known(businessId)) return { status: "error" } as const;
  return change(accessToken, businessId, "", options, [201, 200], request);
}

export async function moveAppointment(
  accessToken: string,
  businessId: string,
  appointmentId: string,
  request: Schemas["MoveRequest"],
  options: Options = {},
) {
  if (!known(businessId, appointmentId)) return { status: "error" } as const;
  return change(accessToken, businessId, `/${appointmentId}/move`, options, [200], request);
}

export async function cancelAppointment(
  accessToken: string,
  businessId: string,
  appointmentId: string,
  options: Options = {},
) {
  if (!known(businessId, appointmentId)) return { status: "error" } as const;
  return change(accessToken, businessId, `/${appointmentId}/cancel`, options, [200]);
}

// False takes the mark back.
export async function markNoShow(
  accessToken: string,
  businessId: string,
  appointmentId: string,
  noShow: boolean,
  options: Options = {},
) {
  if (!known(businessId, appointmentId)) return { status: "error" } as const;
  const path = `/${appointmentId}/no-show`;
  return change(accessToken, businessId, path, options, [200], { no_show: noShow });
}
