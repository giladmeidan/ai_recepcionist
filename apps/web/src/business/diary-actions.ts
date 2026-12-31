"use server";

import { refresh } from "next/cache";
import {
  addTimeOff,
  readAppointments,
  readDiaryStaff,
  removeTimeOff,
  saveDiaryStaff,
  setDiaryMode,
  type AppointmentView,
  type DiaryFailure,
  type DiaryMode,
  type StaffRequest,
  type StaffView,
} from "../api/diary";
import { readDraftStatus } from "../api/diary-draft";
import { redirectToSignIn } from "../auth/session";
import { openAction, type ActionContext } from "./action-context";
import { openNames, type OpenName } from "./diary-draft";
import { draftFromForm, staffRequest } from "./diary-form";
import { parseBusinessId } from "./id";
import { integrationsPath, staffPath } from "./sections";

// The staff screen's actions (T348) and the switch to our diary. Each form holds `locale` and `business`; the API
// decides who may and answers for the user's own token. Nothing here logs: the forms and the answers hold names.

export type DiaryProblem =
  "limit" | "too_many" | "forbidden" | "gone" | "unavailable" | "mode_refused" | "error";

// One appointment as the screen lists it. The phone stays on the server.
export type Affected = {
  id: string;
  staffId: string;
  serviceName: string;
  startsAt: string;
  customerName: string;
};

// Whom (null: everyone) and when a review looked at. The screen says and saves these, not what its fields hold.
export type Asked = { staffId: string | null; startsAt: string; endsAt: string };

export type DiaryState =
  | { status: "idle" }
  | { status: "saved"; staffId: string }
  | { status: "invalid"; fields: string[] }
  | { status: "review"; appointments: Affected[]; asked: Asked }
  | { status: "added"; affected: Affected[] }
  | { status: "removed" }
  | { status: "switched"; mode: DiaryMode }
  // The switch waits for the draft's items (T351): they are named.
  | { status: "unchecked"; items: OpenName[] }
  | { status: DiaryProblem };

type Context = Extract<ActionContext, { status: "ok" }>;

const text = (form: FormData, name: string) => {
  const value = form.get(name);
  return typeof value === "string" ? value : "";
};

async function failed(context: Context, result: DiaryFailure): Promise<DiaryState> {
  switch (result.status) {
    case "unauthenticated":
      return redirectToSignIn(context.locale, context.path);
    case "not_found":
      // What the page shows is no longer there: draw it again.
      refresh();
      return { status: "gone" };
    case "invalid":
      return result;
    case "duplicate":
      return { status: "error" };
    default:
      return { status: result.status };
  }
}

async function save(context: Context, staffId: string | null, request: StaffRequest) {
  const result = await saveDiaryStaff(context.accessToken, context.businessId, staffId, request);
  if (result.status !== "ok") {
    // A ticked treatment is no longer in the Brain: the treatments are drawn again. The form keeps what was typed.
    if (result.status === "invalid" && result.fields.some((one) => one.startsWith("service_ids"))) {
      refresh();
    }
    return failed(context, result);
  }
  refresh();
  return { status: "saved", staffId: result.person.id } as const;
}

// The person as stored now, not as the page was drawn: it may have changed since. Or what to say instead.
async function storedPerson(
  context: Context,
  staffId: string | null,
): Promise<{ status: "ok"; person: StaffView } | DiaryState> {
  const read = await readDiaryStaff(context.accessToken, context.businessId);
  if (read.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  if (read.status !== "ok") return { status: "unavailable" };
  const person = read.staff.find((one) => one.id === staffId);
  if (person !== undefined) return { status: "ok", person };
  refresh();
  return { status: "gone" };
}

// A new person, or the whole of one as the form holds it (`staff_id`).
export async function saveStaffAction(_previous: DiaryState, form: FormData): Promise<DiaryState> {
  const context = await openAction(form, staffPath);
  if (context.status !== "ok") return context;
  const staffId = parseBusinessId(form.get("staff_id"));
  if (staffId === null) return save(context, null, staffRequest(draftFromForm(form), null));
  // The form does not show the state or the link to the Brain's employee: both stay as they are.
  const stored = await storedPerson(context, staffId);
  if (stored.status !== "ok") return stored;
  return save(context, staffId, staffRequest(draftFromForm(form), stored.person));
}

// Inactive, or active again: the person as stored now, with only that changed.
export async function setStaffActiveAction(
  _previous: DiaryState,
  form: FormData,
): Promise<DiaryState> {
  const context = await openAction(form, staffPath);
  if (context.status !== "ok") return context;
  const stored = await storedPerson(context, parseBusinessId(form.get("staff_id")));
  if (stored.status !== "ok") return stored;
  const { person } = stored;
  return save(context, person.id, {
    name: person.name,
    is_active: text(form, "is_active") !== "false",
    employee_id: person.employee_id,
    service_ids: person.service_ids,
    hours: person.hours,
  });
}

const listed = (appointment: AppointmentView): Affected => ({
  id: appointment.id,
  staffId: appointment.staff_id,
  serviceName: appointment.service_name,
  startsAt: appointment.starts_at,
  customerName: appointment.customer_name,
});

// The API's own limit on one time off.
const LONGEST_MS = 366 * 86_400_000;

// The instants the form made from the local days, or null when they are no range.
function range(form: FormData) {
  const [from, to] = [new Date(text(form, "starts_at")), new Date(text(form, "ends_at"))];
  const length = to.getTime() - from.getTime();
  return length > 0 && length < LONGEST_MS ? { from, to } : null;
}

// Before anything is saved: the booked appointments inside the time off.
export async function reviewTimeOffAction(
  _previous: DiaryState,
  form: FormData,
): Promise<DiaryState> {
  const context = await openAction(form, staffPath);
  if (context.status !== "ok") return context;
  const asked = range(form);
  if (asked === null) return { status: "error" };
  const staffId = parseBusinessId(form.get("staff_id"));
  const read = await readAppointments(
    context.accessToken,
    context.businessId,
    asked.from,
    asked.to,
  );
  if (read.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  if (read.status !== "ok") return { status: "unavailable" };
  const booked = read.entries.filter(
    (one) => one.status === "booked" && (staffId === null || one.staff_id === staffId),
  );
  return {
    status: "review",
    appointments: booked.map(listed),
    asked: { staffId, startsAt: asked.from.toISOString(), endsAt: asked.to.toISOString() },
  };
}

export async function addTimeOffAction(_previous: DiaryState, form: FormData): Promise<DiaryState> {
  const context = await openAction(form, staffPath);
  if (context.status !== "ok") return context;
  const asked = range(form);
  if (asked === null) return { status: "error" };
  const result = await addTimeOff(context.accessToken, context.businessId, {
    staff_id: parseBusinessId(form.get("staff_id")),
    starts_at: asked.from.toISOString(),
    ends_at: asked.to.toISOString(),
  });
  if (result.status !== "ok") {
    // It has ended: the page was left past midnight. Drawn again, its date fields start at the right day.
    if (result.status === "invalid" && result.fields.includes("ends_at")) refresh();
    return failed(context, result);
  }
  refresh();
  return { status: "added", affected: result.added.affected.map(listed) };
}

export async function removeTimeOffAction(
  _previous: DiaryState,
  form: FormData,
): Promise<DiaryState> {
  const context = await openAction(form, staffPath);
  if (context.status !== "ok") return context;
  const timeOffId = parseBusinessId(form.get("time_off_id"));
  if (timeOffId === null) return { status: "error" };
  const result = await removeTimeOff(context.accessToken, context.businessId, timeOffId);
  if (result.status !== "ok") return failed(context, result);
  refresh();
  return { status: "removed" };
}

// Google or our diary (on "חיבורים"). No appointment is moved or cancelled by it.
export async function setDiaryModeAction(
  _previous: DiaryState,
  form: FormData,
): Promise<DiaryState> {
  const context = await openAction(form, integrationsPath);
  if (context.status !== "ok") return context;
  const mode = text(form, "mode");
  if (mode !== "google" && mode !== "own") return { status: "error" };
  const result = await setDiaryMode(context.accessToken, context.businessId, mode);
  if (result.status === "unchecked") {
    const read = await readDraftStatus(context.accessToken, context.businessId);
    if (read.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
    const view = read.status === "ok" ? read.draft.draft : null;
    // With no draft to read, the card still says that something waits, and links to it.
    return { status: "unchecked", items: view ? openNames(view, result.items) : [] };
  }
  if (result.status !== "ok") return failed(context, result);
  refresh();
  return { status: "switched", mode };
}
