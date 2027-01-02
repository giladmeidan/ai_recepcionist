"use server";

import { refresh } from "next/cache";
import type { WaitlistRow } from "../api/diary-waitlist";
import {
  addToWaitlist,
  markCalled,
  removeFromWaitlist,
  switchWaitlist,
  type WaitlistFailure,
} from "../api/diary-waitlist";
import { redirectToSignIn } from "../auth/session";
import { openAction, type ActionContext } from "./action-context";
import { requestOf } from "./diary-waitlist";
import { parseBusinessId } from "./id";
import { diarySettingsPath, waitlistPath } from "./sections";

// The waiting list's server actions (T394). Each form holds `locale` and `business`; the API decides who may. Nothing
// here logs: the forms and the answers hold names and phones. None of them tells the customer anything.

export type WaitlistState =
  | { status: "idle" }
  // The request as it is stored: its days may be fewer than were asked.
  | { status: "listed"; row: WaitlistRow; replaced: boolean }
  | { status: "called" | "uncalled" | "unlisted" | "switched" }
  | { status: "invalid"; fields: string[] }
  | {
      status:
        | "limit"
        | "too_many"
        | "forbidden"
        | "gone"
        | "unavailable"
        | "paused"
        | "diary_off"
        | "waitlist_off"
        | "error";
    };

type Context = Extract<ActionContext, { status: "ok" }>;

const text = (form: FormData, name: string) => {
  const value = form.get(name);
  return typeof value === "string" ? value : "";
};

async function failed(context: Context, result: WaitlistFailure): Promise<WaitlistState> {
  switch (result.status) {
    case "unauthenticated":
      return redirectToSignIn(context.locale, context.path);
    case "not_found":
      refresh();
      return { status: "gone" };
    case "paused":
    case "diary_off":
    case "waitlist_off":
      refresh();
      return { status: result.status };
    case "duplicate":
    case "mode_refused":
      return { status: "error" };
    default:
      return result;
  }
}

export async function addToWaitlistAction(
  _previous: WaitlistState,
  form: FormData,
): Promise<WaitlistState> {
  const context = await openAction(form, waitlistPath);
  if (context.status !== "ok") return context;
  const serviceId = parseBusinessId(form.get("service_id"));
  if (serviceId === null) return { status: "error" };
  const weekdays = form.getAll("weekday").map(Number);
  const request = requestOf({
    name: text(form, "customer_name"),
    phone: text(form, "phone"),
    serviceId,
    staffId: text(form, "staff_id"),
    anyTime: text(form, "any_time") === "true",
    first: text(form, "first_day"),
    last: text(form, "last_day"),
    from: text(form, "from_time"),
    until: text(form, "until_time"),
    weekdays,
  });
  const result = await addToWaitlist(context.accessToken, context.businessId, request);
  if (result.status !== "ok") return failed(context, result);
  refresh();
  return { status: "listed", ...result.added };
}

// `called` "false" takes the mark back.
export async function markCalledAction(
  _previous: WaitlistState,
  form: FormData,
): Promise<WaitlistState> {
  const context = await openAction(form, waitlistPath);
  if (context.status !== "ok") return context;
  const waitlistId = parseBusinessId(form.get("waitlist_id"));
  if (waitlistId === null) return { status: "error" };
  const called = text(form, "called") !== "false";
  const result = await markCalled(context.accessToken, context.businessId, waitlistId, {
    starts_at: text(form, "starts_at"),
    called,
  });
  if (result.status !== "ok") return failed(context, result);
  refresh();
  return { status: called ? "called" : "uncalled" };
}

export async function removeFromWaitlistAction(
  _previous: WaitlistState,
  form: FormData,
): Promise<WaitlistState> {
  const context = await openAction(form, waitlistPath);
  if (context.status !== "ok") return context;
  const waitlistId = parseBusinessId(form.get("waitlist_id"));
  if (waitlistId === null) return { status: "error" };
  const result = await removeFromWaitlist(context.accessToken, context.businessId, waitlistId);
  if (result.status !== "ok") return failed(context, result);
  refresh();
  return { status: "unlisted" };
}

// The switch in "הגדרת התורים", saved by itself.
export async function switchWaitlistAction(
  _previous: WaitlistState,
  form: FormData,
): Promise<WaitlistState> {
  const context = await openAction(form, diarySettingsPath);
  if (context.status !== "ok") return context;
  const on = text(form, "on") === "true";
  const result = await switchWaitlist(context.accessToken, context.businessId, on);
  if (result.status !== "ok") return failed(context, result);
  refresh();
  return { status: "switched" };
}
