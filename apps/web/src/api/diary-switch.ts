import "server-only";
import type { components } from "@aibos/api-contracts";
import { UUID_PATTERN } from "../business/id";
import { isRecord, logShape, send, type WriteFailure } from "./call";
import type { Options } from "./request";

// The switch between Google Calendar and our own diary, and back (T354; `diary/switch_routes.py`). Types are the
// contract's; the guards are shallow, the API checked every field. Nothing here logs a body: it holds names, phones and
// the titles of the owner's own events.
type Schemas = components["schemas"];

export type SwitchList = Schemas["SwitchList"];
export type SwitchAppointment = Schemas["SwitchAppointment"];
export type SwitchEvent = Schemas["SwitchEvent"];
export type SwitchPress = Required<Schemas["SwitchPress"]>;
export type BackView = Schemas["BackView"];
export type BackAppointment = Schemas["BackAppointment"];
export type BackChoice = Schemas["BackChoice"];
export type BackStep = Schemas["BackStep"];
export type BackStay = Schemas["BackStay"];
export type BackFinish = Schemas["BackFinishRequest"];

// Every call may read Google (20 seconds), wait for a booking that is being made (10) and read again, or copy one batch
// (about 35). Shorter than this, and the answer of work that was done would be lost. Those are settings of the API
// (`diary_switch_*`), and a test of theirs holds their tops under this.
export const SWITCH_TIMEOUT_MS = 75_000;

// The reasons of a 409 `diary_switch_refused` (`SwitchReason`), as the details' `type`.
const REASONS = [
  "already_ours",
  "no_team",
  "google_unreadable",
  "too_many_events",
  "booking_in_progress",
  "unknown_choice",
  "person_missing",
  "person_not_active",
  "event_too_long",
  "same_hour",
  "already_google",
  "no_google",
  "not_paused",
  "not_confirmed",
  "google_connected",
] as const;
export type SwitchReason = (typeof REASONS)[number];

export type SwitchFailure =
  // `ids`: the appointments it is about, of the list or of our diary; empty when it is about none.
  | { status: "refused"; reason: SwitchReason; ids: string[] }
  // The draft's items still to check (T351).
  | { status: "unchecked"; items: string[] }
  | { status: "mode_refused" | "too_many" | "error" }
  // `unavailable`: no answer, so whether it was done is not known.
  | Extract<
      WriteFailure,
      { status: "forbidden" | "not_found" | "unauthenticated" | "unavailable" }
    >;

const base = (businessId: string) => `/v1/businesses/${businessId}/diary/switch`;

async function call<T>(
  method: "GET" | "POST",
  path: string,
  accessToken: string,
  businessId: string,
  options: Options,
  parse: (body: Record<string, unknown>) => T | null,
  body?: unknown,
): Promise<{ status: "ok"; value: T } | SwitchFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const route = `${base(businessId)}${path}`;
  const waits = { timeoutMs: SWITCH_TIMEOUT_MS, ...options };
  const result = await send(method, route, accessToken, waits, 200, body);
  switch (result.status) {
    case "ok": {
      const value = isRecord(result.body) ? parse(result.body) : null;
      if (value !== null) return { status: "ok", value };
      logShape(method, route, 200);
      // It did answer 200, so what it did is not known.
      return { status: method === "GET" ? "error" : "unavailable" };
    }
    case "refused": {
      const [code] = result.types;
      const ids = result.details.flatMap(({ loc }) => (typeof loc[2] === "string" ? [loc[2]] : []));
      if (code === "diary_mode_refused") return { status: "mode_refused" };
      if (code === "diary_draft_unchecked") return { status: "unchecked", items: ids };
      const reason = REASONS.find((one) => one === result.details[0]?.type);
      return reason === undefined ? { status: "error" } : { status: "refused", reason, ids };
    }
    case "error":
      return { status: result.tooMany ? "too_many" : "error" };
    case "invalid":
    case "duplicate":
    case "limit":
      return { status: "error" };
    default:
      return result;
  }
}

const list = (body: Record<string, unknown>) =>
  typeof body.fingerprint === "string" &&
  ["appointments", "events", "removed", "cancelled_here", "gone", "not_read"].every((name) =>
    Array.isArray(body[name]),
  )
    ? (body as SwitchList)
    : null;

const back = (body: Record<string, unknown>) =>
  typeof body.total === "number" &&
  typeof body.time_off === "number" &&
  typeof body.can_leave === "boolean" &&
  Array.isArray(body.conflicts) &&
  Array.isArray(body.removals)
    ? (body as BackView)
    : null;

// --- to our diary ---

export const readSwitchList = (accessToken: string, businessId: string, options: Options = {}) =>
  call("GET", "", accessToken, businessId, options, list);

// Null: it moved. A list: something changed since the one that was pressed on, and nothing was written.
export async function pressSwitch(
  accessToken: string,
  businessId: string,
  press: SwitchPress,
  options: Options = {},
): Promise<{ status: "ok"; changed: SwitchList | null } | SwitchFailure> {
  const result = await call(
    "POST",
    "",
    accessToken,
    businessId,
    options,
    (body) => {
      if (body.outcome === "switched") return { changed: null };
      const changed = isRecord(body.seen) ? list(body.seen) : null;
      return changed && { changed };
    },
    press,
  );
  return result.status === "ok" ? { status: "ok", ...result.value } : result;
}

// --- back to Google ---

export const readBack = (accessToken: string, businessId: string, options: Options = {}) =>
  call("GET", "/back", accessToken, businessId, options, back);

export const startBack = (accessToken: string, businessId: string, options: Options = {}) =>
  call("POST", "/back/start", accessToken, businessId, options, back);

export const copyBack = (
  accessToken: string,
  businessId: string,
  request: Pick<Schemas["BackCopyRequest"], "after" | "choices">,
  options: Options = {},
) =>
  call(
    "POST",
    "/back/copy",
    accessToken,
    businessId,
    options,
    (body) =>
      typeof body.copied === "number" && Array.isArray(body.failed) && Array.isArray(body.conflicts)
        ? (body as BackStep)
        : null,
    request,
  );

// Null: it changed. A view: what is still missing in Google, or would be removed there and is not in `removals`; the
// mode is as it was.
export async function finishBack(
  accessToken: string,
  businessId: string,
  request: BackFinish,
  options: Options = {},
): Promise<{ status: "ok"; incomplete: BackView | null } | SwitchFailure> {
  const result = await call(
    "POST",
    "/back/finish",
    accessToken,
    businessId,
    options,
    (body) => {
      if (body.outcome === "switched") return { incomplete: null };
      const incomplete = isRecord(body.view) ? back(body.view) : null;
      return incomplete && { incomplete };
    },
    request,
  );
  return result.status === "ok" ? { status: "ok", ...result.value } : result;
}

export const stayOnOwn = (accessToken: string, businessId: string, options: Options = {}) =>
  call("POST", "/back/stay", accessToken, businessId, options, (body) =>
    [body.left, body.edited, body.unknown].every(Array.isArray) ? (body as BackStay) : null,
  );

export const leaveOwn = (accessToken: string, businessId: string, options: Options = {}) =>
  call(
    "POST",
    "/back/leave",
    accessToken,
    businessId,
    options,
    (body) => (body.mode === "google" ? true : null),
    { confirmed: true },
  );
