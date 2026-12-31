// What "סקירה" works out from what it read (T366). Plain functions: no React, no server code.
import type { AppointmentView, DiaryMode } from "../api/diary";
import type { IntegrationsView } from "../api/integrations";
import type { Overview } from "../api/overview";
import type { WhatsappView } from "../api/whatsapp";
import { addDays, localDay } from "./diary-time";

// ---- is she working ---------------------------------------------------------------------------------------------

export type WhatsappState = "connected" | "simulator" | "needs_reconnect" | "not_connected";

export function whatsappState({
  whatsapp,
  simulator,
}: Pick<WhatsappView, "whatsapp" | "simulator">): WhatsappState {
  if (whatsapp?.status === "connected") return "connected";
  if (simulator) return "simulator";
  return whatsapp == null ? "not_connected" : "needs_reconnect";
}

export type Status = "live" | "notPublished" | "whatsappNone" | "whatsappReconnect" | "unknown";

// Live, or the first thing missing. A null is a read that failed: when the answer hangs on it, the status says it could
// not check, never "live" nor "missing".
export function secretaryStatus(published: boolean | null, whatsapp: WhatsappState | null): Status {
  if (published === false) return "notPublished";
  if (published === null || whatsapp === null) return "unknown";
  if (whatsapp === "not_connected") return "whatsappNone";
  return whatsapp === "needs_reconnect" ? "whatsappReconnect" : "live";
}

export type CalendarState = "google" | "google_reconnect" | "google_none" | "own";

// The calendar she books in. Null: it could not be checked.
export function calendarState(
  mode: DiaryMode | null,
  integrations: Pick<IntegrationsView, "google_calendar"> | null,
): CalendarState | null {
  if (mode === "own") return "own";
  if (mode === null || integrations === null) return null;
  const card = integrations.google_calendar;
  if (card == null) return "google_none";
  return card.status === "connected" ? "google" : "google_reconnect";
}

// ---- what waits -------------------------------------------------------------------------------------------------

// "Nothing waits" only when every read came and said so: a null is never nothing. Suggestions and unpublished changes
// count only for who decides on them.
export function nothingWaiting(
  data: {
    waiting: { total: number } | null;
    suggestions: number | null;
    unpublished: { version: number } | false | null;
  },
  decides: boolean,
): boolean {
  return (
    data.waiting?.total === 0 &&
    (!decides || (data.suggestions === 0 && data.unpublished === false))
  );
}

// ---- the last 7 days --------------------------------------------------------------------------------------------

// A change from fewer than this is noise ("+200%" for one more customer): the two numbers alone.
export const MIN_PREVIOUS_FOR_PERCENT = 5;

// The change from the week before in whole per cent, or null when there is too little to compare with.
export function percentChange(current: number, previous: number): number | null {
  if (previous < MIN_PREVIOUS_FOR_PERCENT) return null;
  // `|| 0`: a rounded -0 is no change.
  return Math.round(((current - previous) / previous) * 100) || 0;
}

export type Metric = "customers" | "bookings" | "handoffs" | "unanswered";
export type Tone = "good" | "warning" | "neutral";

// What the change means for the owner. More customers and bookings is good and fewer is only said; fewer unanswered
// questions is good and more is a warning; a handoff is neither.
export function changeTone(metric: Metric, percent: number): Tone {
  if (percent === 0 || metric === "handoffs") return "neutral";
  if (metric === "unanswered") return percent > 0 ? "warning" : "good";
  return percent > 0 ? "good" : "neutral";
}

// ---- today ------------------------------------------------------------------------------------------------------

export type TodayEntry = {
  id: string;
  starts_at: string;
  // Null for a booking made through Google: the overview holds its start only.
  ends_at: string | null;
  customer_name: string;
  service_name: string;
};

export type TodayList = { items: TodayEntry[]; total: number; tomorrow: number };

// Today's list. With our own diary it is the diary's booked appointments (what the desk added too); with Google it is
// what she booked, from the overview. Null: the read it needs did not come.
export function todayList(
  mode: DiaryMode | null,
  overview: Overview | null,
  appointments: AppointmentView[] | null,
  today: string,
  timeZone: string,
): TodayList | null {
  if (mode === "google" && overview !== null) {
    const items = overview.today.items.map((booking) => ({ ...booking, ends_at: null }));
    return { items, total: overview.today.total, tomorrow: overview.tomorrow };
  }
  if (mode !== "own" || appointments === null) return null;
  const booked = appointments.filter((one) => one.status === "booked");
  const on = (day: string) => booked.filter((one) => localDay(one.starts_at, timeZone) === day);
  const items = on(today);
  return { items, total: items.length, tomorrow: on(addDays(today, 1)).length };
}
