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
} from "../api/diary";
import { redirectToSignIn } from "../auth/session";
import { openAction, type ActionContext } from "./action-context";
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

export type DiaryState =
  | { status: "idle" }
  | { status: "saved"; staffId: string }
  | { status: "invalid"; fields: string[] }
  | { status: "review"; appointments: Affected[] }
  | { status: "added"; affected: Affected[] }
  | { status: "removed" }
  | { status: "switched"; mode: DiaryMode }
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
  if (result.status !== "ok") return failed(context, result);
  refresh();
  return { status: "saved", staffId: result.person.id } as const;
}

// A new person, or the whole of one as the form holds it (`staff_id`).
export async function saveStaffAction(_previous: DiaryState, form: FormData): Promise<DiaryState> {
  const context = await openAction(form, staffPath);
  if (context.status !== "ok") return context;
  const staffId = parseBusinessId(form.get("staff_id"));
  const kept = {
    is_active: text(form, "is_active") !== "false",
    employee_id: parseBusinessId(form.get("employee_id")),
  };
  return save(context, staffId, staffRequest(draftFromForm(form), staffId === null ? null : kept));
}

// Inactive, or active again: the person as stored now, with only that changed.
export async function setStaffActiveAction(
  _previous: DiaryState,
  form: FormData,
): Promise<DiaryState> {
  const context = await openAction(form, staffPath);
  if (context.status !== "ok") return context;
  const staffId = parseBusinessId(form.get("staff_id"));
  const read = await readDiaryStaff(context.accessToken, context.businessId);
  if (read.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  if (read.status !== "ok") return { status: "unavailable" };
  const person = read.staff.find((one) => one.id === staffId);
  if (person === undefined) {
    refresh();
    return { status: "gone" };
  }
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
  return { status: "review", appointments: booked.map(listed) };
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
  if (result.status !== "ok") return failed(context, result);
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
  if (result.status !== "ok") return failed(context, result);
  refresh();
  return { status: "switched", mode };
}
