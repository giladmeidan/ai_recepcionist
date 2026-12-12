"use server";

import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { refresh } from "next/cache";
import {
  checkCalendar,
  disconnectCalendar,
  isGoogleAuthorization,
  startCalendarConnect,
  type CheckCode,
} from "../api/integrations";
import { redirectToSignIn } from "../auth/session";
import { openAction } from "./action-context";
import {
  CALENDAR_RETURN_COOKIE,
  CALENDAR_RETURN_SECONDS,
  calendarReturnValue,
} from "./calendar-return";
import { integrationsPath } from "./sections";

// The three buttons of the Google Calendar card (T303). Each form holds `locale` and `business`; the API decides
// who may (owner and administrator) and answers for the user's own token.

export type CalendarActionState =
  | { status: "idle" }
  | { status: "checked"; code: CheckCode }
  | { status: "disconnected"; revoked: boolean }
  | { status: "forbidden" | "gone" | "unavailable" | "error" };

type Failure = { status: string };

function failed(result: Failure): CalendarActionState {
  switch (result.status) {
    case "forbidden":
    case "unavailable":
      return { status: result.status };
    case "not_found":
      return { status: "gone" };
    default:
      return { status: "error" };
  }
}

// "חיבור ל-Google" and "חיבור מחדש": the API stores an attempt and answers Google's address; the browser is sent
// there (a 303) and to nowhere else. The return cookie says where to land if the API cannot.
export async function connectCalendarAction(
  _previous: CalendarActionState,
  formData: FormData,
): Promise<CalendarActionState> {
  const context = await openAction(formData, integrationsPath);
  if (context.status !== "ok") return context;
  const result = await startCalendarConnect(
    context.accessToken,
    context.businessId,
    context.locale,
  );
  if (result.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  if (result.status !== "ok") return failed(result);
  if (!isGoogleAuthorization(result.url)) return { status: "error" };
  (await cookies()).set(
    CALENDAR_RETURN_COOKIE,
    calendarReturnValue({ businessId: context.businessId, locale: context.locale }),
    { httpOnly: true, sameSite: "lax", path: "/", maxAge: CALENDAR_RETURN_SECONDS },
  );
  // Outside any try: `redirect` works by throwing. A server action's redirect is a 303.
  return redirect(result.url);
}

// "בדיקת חיבור": a live check at Google; the page is drawn again with the status it left.
export async function checkCalendarAction(
  _previous: CalendarActionState,
  formData: FormData,
): Promise<CalendarActionState> {
  const context = await openAction(formData, integrationsPath);
  if (context.status !== "ok") return context;
  const result = await checkCalendar(context.accessToken, context.businessId);
  if (result.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  if (result.status !== "ok") return failed(result);
  refresh();
  return { status: "checked", code: result.code };
}

// "ניתוק", after the dialog: the secret is deleted and the access revoked at Google, best effort.
export async function disconnectCalendarAction(
  _previous: CalendarActionState,
  formData: FormData,
): Promise<CalendarActionState> {
  const context = await openAction(formData, integrationsPath);
  if (context.status !== "ok") return context;
  const result = await disconnectCalendar(context.accessToken, context.businessId);
  if (result.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  if (result.status !== "ok") return failed(result);
  refresh();
  return { status: "disconnected", revoked: result.revoked };
}
