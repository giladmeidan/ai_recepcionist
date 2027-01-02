"use server";

import { refresh } from "next/cache";
import {
  addAppointment,
  cancelAppointment,
  markNoShow,
  moveAppointment,
  readAppointments,
  readFreeTimes,
  type AppointmentFailure,
  type AppointmentView,
} from "../api/diary";
import { pressGift, type PressFailure } from "../api/diary-gift";
import { redirectToSignIn } from "../auth/session";
import { openAction, type ActionContext } from "./action-context";
import { freeChoices, isDay, type FreeChoice } from "./diary-day";
import { parseBusinessId } from "./id";
import { diaryPath, waitlistPath } from "./sections";

// The diary's server actions (T349). Each form holds `locale` and `business`; the API decides who may and answers for
// the user's own token. Nothing here logs: the forms and the answers hold names and phones. None of them tells the
// customer anything, and the screen says so.

export type AppointmentProblem =
  | "too_many"
  | "forbidden"
  | "gone"
  | "unavailable"
  // The appointments are being copied back to Google (T354).
  | "paused"
  | "diary_off"
  | "time_taken"
  | "time_not_free"
  | "was_cancelled"
  | "was_no_show"
  | "not_started"
  | "key_used"
  // A no-show mark that cannot be taken back: the time was booked again meanwhile.
  | "mark_kept"
  // The gift's press (T373): off by now, not due by now, or before the appointment's day.
  | "gift_off"
  | "gift_not_due"
  | "gift_not_started"
  // The waiting request it was to be saved from ended meanwhile (T394).
  | "waitlist_gone"
  // The form's own words, after a lost answer: the time may be taken by what it just sent.
  | "maybe_saved"
  | "error";

export type AppointmentState =
  | { status: "idle" }
  | { status: "added" | "moved" | "cancel_done" | "marked"; appointment: AppointmentView }
  | { status: "times"; times: FreeChoice[] }
  | { status: "gift_pressed"; given: boolean }
  | { status: "invalid"; fields: string[] }
  | { status: AppointmentProblem };

type Context = Extract<ActionContext, { status: "ok" }>;

const text = (form: FormData, name: string) => {
  const value = form.get(name);
  return typeof value === "string" ? value : "";
};

// What these answers make stale: the day is drawn again. A lost answer is not among them: the form stays as it is.
const STALE = [
  "time_taken",
  "time_not_free",
  "was_cancelled",
  "was_no_show",
  "not_started",
  "key_used",
  "diary_off",
  "paused",
  "gift_off",
  "gift_not_due",
  "gift_not_started",
  "waitlist_gone",
];

// An add or a move saved from a row of the waiting list (T394) names its request, and is made on the list's page.
const pathOf = (form: FormData) => (text(form, "waitlist_id") === "" ? diaryPath : waitlistPath);
const waitlistOf = (form: FormData) => {
  const waitlistId = parseBusinessId(form.get("waitlist_id"));
  return waitlistId === null ? {} : { waitlist_id: waitlistId };
};

async function failed(
  context: Context,
  result: AppointmentFailure | PressFailure,
): Promise<AppointmentState> {
  switch (result.status) {
    case "unauthenticated":
      return redirectToSignIn(context.locale, context.path);
    case "not_found":
      refresh();
      return { status: "gone" };
    case "invalid":
      return result;
    case "duplicate":
    case "limit":
    case "mode_refused":
      return { status: "error" };
    default:
      if (STALE.includes(result.status)) refresh();
      return { status: result.status };
  }
}

export async function freeTimesAction(
  _previous: AppointmentState,
  form: FormData,
): Promise<AppointmentState> {
  const context = await openAction(form, diaryPath);
  if (context.status !== "ok") return context;
  const serviceId = parseBusinessId(form.get("service_id"));
  const staffId = parseBusinessId(form.get("staff_id"));
  // Set for a move: the appointment, and the start to leave out (where it stands now, with this person).
  const moving = parseBusinessId(form.get("moving"));
  const skip = Date.parse(text(form, "skip"));
  const day = text(form, "day");
  const [from, to] = [new Date(text(form, "from")), new Date(text(form, "to"))];
  if (serviceId === null || !isDay(day) || !(from < to)) return { status: "error" };
  const read = await readFreeTimes(context.accessToken, context.businessId, {
    serviceId,
    day,
    staffId,
    ...(moving === null ? {} : { moving }),
  });
  if (read.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  if (read.status === "not_found") {
    // The treatment is no longer in the Brain.
    refresh();
    return { status: "gone" };
  }
  if (read.status !== "ok") return { status: "unavailable" };
  // "Whoever is free" is named: that needs how busy each one is that day.
  let booked: AppointmentView[] = [];
  if (staffId === null) {
    const day = await readAppointments(context.accessToken, context.businessId, from, to);
    if (day.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
    if (day.status !== "ok") return { status: "unavailable" };
    booked = day.entries;
  }
  const free = read.free.map((one) => ({
    ...one,
    starts: one.starts.filter((start) => Date.parse(start) !== skip),
  }));
  const order = free.map((one) => one.staff_id);
  return { status: "times", times: freeChoices(free, booked, order) };
}

export async function addAppointmentAction(
  _previous: AppointmentState,
  form: FormData,
): Promise<AppointmentState> {
  const context = await openAction(form, pathOf(form));
  if (context.status !== "ok") return context;
  const requestKey = parseBusinessId(form.get("request_key"));
  const staffId = parseBusinessId(form.get("staff_id"));
  const serviceId = parseBusinessId(form.get("service_id"));
  if (requestKey === null || staffId === null || serviceId === null) return { status: "error" };
  const result = await addAppointment(context.accessToken, context.businessId, {
    request_key: requestKey,
    staff_id: staffId,
    service_id: serviceId,
    starts_at: text(form, "starts_at"),
    customer_name: text(form, "customer_name"),
    phone: text(form, "phone"),
    outside_rules: false,
    ...waitlistOf(form),
  });
  if (result.status !== "ok") return failed(context, result);
  refresh();
  return { status: "added", appointment: result.appointment };
}

export async function moveAppointmentAction(
  _previous: AppointmentState,
  form: FormData,
): Promise<AppointmentState> {
  const context = await openAction(form, pathOf(form));
  if (context.status !== "ok") return context;
  const appointmentId = parseBusinessId(form.get("appointment_id"));
  const staffId = parseBusinessId(form.get("staff_id"));
  if (appointmentId === null || staffId === null) return { status: "error" };
  const result = await moveAppointment(context.accessToken, context.businessId, appointmentId, {
    staff_id: staffId,
    starts_at: text(form, "starts_at"),
    outside_rules: false,
    ...waitlistOf(form),
  });
  if (result.status !== "ok") return failed(context, result);
  refresh();
  return { status: "moved", appointment: result.appointment };
}

export async function cancelAppointmentAction(
  _previous: AppointmentState,
  form: FormData,
): Promise<AppointmentState> {
  const context = await openAction(form, diaryPath);
  if (context.status !== "ok") return context;
  const appointmentId = parseBusinessId(form.get("appointment_id"));
  if (appointmentId === null) return { status: "error" };
  const result = await cancelAppointment(context.accessToken, context.businessId, appointmentId);
  if (result.status !== "ok") return failed(context, result);
  refresh();
  return { status: "cancel_done", appointment: result.appointment };
}

// `no_show` "false" takes a mark back.
export async function noShowAction(
  _previous: AppointmentState,
  form: FormData,
): Promise<AppointmentState> {
  const context = await openAction(form, diaryPath);
  if (context.status !== "ok") return context;
  const appointmentId = parseBusinessId(form.get("appointment_id"));
  if (appointmentId === null) return { status: "error" };
  const noShow = text(form, "no_show") !== "false";
  const result = await markNoShow(context.accessToken, context.businessId, appointmentId, noShow);
  if (result.status !== "ok") {
    const state = await failed(context, result);
    // "Choose another time" is no answer here: there is nothing to choose.
    return !noShow && state.status === "time_taken" ? { status: "mark_kept" } : state;
  }
  refresh();
  return { status: "marked", appointment: result.appointment };
}

// "Given" (`given` "true") or its undo ("false") on one appointment (T373). The day is read again: it says what the
// appointment, and any other of that phone on that day, shows now.
export async function giftPressAction(
  _previous: AppointmentState,
  form: FormData,
): Promise<AppointmentState> {
  const context = await openAction(form, diaryPath);
  if (context.status !== "ok") return context;
  const appointmentId = parseBusinessId(form.get("appointment_id"));
  const asked = text(form, "given");
  if (appointmentId === null || (asked !== "true" && asked !== "false")) {
    return { status: "error" };
  }
  const given = asked === "true";
  const result = await pressGift(context.accessToken, context.businessId, appointmentId, given);
  if (result.status !== "ok") return failed(context, result);
  refresh();
  return { status: "gift_pressed", given };
}
