// The waiting list's days (T394), in one place: what "this week", "next week" and "the next month" are, how a stored
// range is read back, and what the form of an addition sends. Plain functions, used by the server and the browser. A day
// is the salon's local date, YYYY-MM-DD; `today` comes from `localDay` with the salon's time zone.
import type { StaffView } from "../api/diary";
import type { WaitlistRequest, WaitlistRow } from "../api/diary-waitlist";
import { isDay, weekdayOf } from "./diary-day";
import { addDays, localDay } from "./diary-time";

// A request ends at most this many days after today (`waitlist.py`, `WAIT_DAYS`).
export const WAIT_DAYS = 30;
const SATURDAY = 6;

export type Range = { first: string; last: string };
export const PRESETS = ["thisWeek", "nextWeek", "nextMonth"] as const;
export type Preset = (typeof PRESETS)[number];

// The week ends on Saturday, in any salon: this is how the week is spoken of in Israel.
const saturdayOf = (day: string) => addDays(day, SATURDAY - weekdayOf(day));

const RANGES: Record<Preset, (today: string) => Range> = {
  thisWeek: (today) => ({ first: today, last: saturdayOf(today) }),
  nextWeek: (today) => {
    const sunday = addDays(saturdayOf(today), 1);
    return { first: sunday, last: addDays(sunday, 6) };
  },
  nextMonth: (today) => ({ first: today, last: addDays(today, WAIT_DAYS) }),
};
export const rangeOf = (preset: Preset, today: string): Range => RANGES[preset](today);

// Whether one of these people works on one of the range's weekdays. Time off is not looked at: it may still be removed.
function anybodyWorks({ first, last }: Range, people: Pick<StaffView, "hours">[]): boolean {
  const works = new Set(people.flatMap(({ hours }) => hours.map(({ weekday }) => weekday)));
  for (let day = first; day <= last; day = addDays(day, 1)) {
    if (works.has(weekdayOf(day) as never)) return true;
  }
  return false;
}

// The presses to offer: "this week" only while a working day is left in it.
export const presetsFor = (today: string, people: Pick<StaffView, "hours">[]): Preset[] =>
  PRESETS.filter((one) => one !== "thisWeek" || anybodyWorks(rangeOf(one, today), people));

// How a stored range is said. A first day that came is not news any more: only the last one is said.
export type Said =
  | { kind: "any" | "thisWeek" | "nextWeek" | "until" | "range"; first: string; last: string }
  | { kind: "day" | "anyBefore"; day: string };

export function daysOf(
  row: Pick<WaitlistRow, "any_time" | "first_day" | "last_day" | "appointment">,
  today: string,
  timeZone: string,
): Said {
  const [first, last] = [row.first_day, row.last_day];
  if (row.any_time) {
    // Somebody who has an appointment waits for anything before it.
    const day = row.appointment && localDay(row.appointment.starts_at, timeZone);
    return day !== null && day <= last ? { kind: "anyBefore", day } : { kind: "any", first, last };
  }
  const range = { first, last };
  if (last === (first > today ? first : today)) return { kind: "day", day: last };
  if (first <= today) {
    return { kind: last === saturdayOf(today) ? "thisWeek" : "until", ...range };
  }
  const next = rangeOf("nextWeek", today);
  return { kind: first === next.first && last === next.last ? "nextWeek" : "range", ...range };
}

// Since when somebody waits.
export type Since = { kind: "today" | "yesterday" | "weekday" | "date"; day: string };
export function sinceOf(createdAt: string, today: string, timeZone: string): Since {
  const day = localDay(createdAt, timeZone);
  const kind =
    day >= today
      ? "today"
      : day === addDays(today, -1)
        ? "yesterday"
        : day > addDays(today, -7)
          ? "weekday"
          : "date";
  return { kind, day };
}

// ---- the form ---------------------------------------------------------------------------------------------------

export type WaitDraft = {
  name: string;
  phone: string;
  serviceId: string;
  // Empty: anybody.
  staffId: string;
  anyTime: boolean;
  first: string;
  last: string;
  // "HH:MM", or empty.
  from: string;
  until: string;
  // 0 is Sunday; none: every day.
  weekdays: number[];
};

export type WaitField = "name" | "phone" | "service" | "person" | "days" | "hours" | "form";
export type WaitProblem =
  | "nameRequired"
  | "phoneRequired"
  | "serviceRequired"
  | "daysRequired"
  | "daysOrder"
  | "daysPast"
  | "daysFar"
  | "hoursOrder"
  // The API's refusals.
  | "name"
  | "phone"
  | "service"
  | "person"
  | "nobodyWorks"
  | "hours"
  | "form";
export type WaitProblems = Partial<Record<WaitField, WaitProblem>>;

function daysProblem({ anyTime, first, last }: WaitDraft, today: string): WaitProblem | undefined {
  if (anyTime) return undefined;
  if (!isDay(first) || !isDay(last)) return "daysRequired";
  if (first > last) return "daysOrder";
  if (last < today) return "daysPast";
  return first > addDays(today, WAIT_DAYS) ? "daysFar" : undefined;
}

// What is missing or cannot be, before anything is sent.
export function draftProblems(draft: WaitDraft, today: string): WaitProblems {
  const found: WaitProblems = {
    name: draft.name.trim() === "" ? "nameRequired" : undefined,
    phone: draft.phone.trim() === "" ? "phoneRequired" : undefined,
    service: draft.serviceId === "" ? "serviceRequired" : undefined,
    days: daysProblem(draft, today),
    hours: draft.from && draft.until && draft.from >= draft.until ? "hoursOrder" : undefined,
  };
  return Object.fromEntries(Object.entries(found).filter(([, problem]) => problem !== undefined));
}

// The API's refused fields as the form's. `first_day` is refused by then only because nobody works on the days: a day
// too far or in the wrong order did not leave the form.
export function refusedProblems(fields: string[], anyTime: boolean): WaitProblems {
  const has = (...names: string[]) => names.some((name) => fields.includes(name));
  if (has("customer_name")) return { name: "name" };
  if (has("phone")) return { phone: "phone" };
  if (has("service_id")) return { service: "service" };
  if (has("staff_id")) return { person: "person" };
  if (has("last_day") && !anyTime) return { days: "daysPast" };
  if (has("first_day")) return { days: "nobodyWorks" };
  if (has("from_time", "until_time")) return { hours: "hours" };
  return { form: "form" };
}

export function requestOf(draft: WaitDraft): WaitlistRequest {
  const weekdays = [...new Set(draft.weekdays)].sort();
  return {
    customer_name: draft.name,
    phone: draft.phone,
    service_id: draft.serviceId,
    staff_id: draft.staffId || null,
    any_time: draft.anyTime,
    first_day: draft.anyTime ? null : draft.first,
    last_day: draft.anyTime ? null : draft.last,
    from_time: draft.from || null,
    until_time: draft.until || null,
    weekdays: weekdays.length === 0 || weekdays.length === 7 ? null : weekdays,
  };
}
