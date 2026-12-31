// The diary's day (T349): the day of the address, the grid's layout, who is offered a free time and the key of an add.
// Plain functions, used by the server and the browser. All times are the business's.
import type { AppointmentView, StaffView, TimeOffView } from "../api/diary";
import { addDays, clockOf, instantAt, startOfDay } from "./diary-time";

const MINUTE_MS = 60_000;
// The height an appointment is at least drawn as, so a very short one can be read; what lies under it goes beside it.
export const MIN_MINUTES = 20;

export const isDay = (value: string) =>
  /^20[2-9]\d-\d\d-\d\d$/.test(value) &&
  !Number.isNaN(Date.parse(`${value}T00:00:00Z`)) &&
  addDays(value, 0) === value;

// The day `?day=` names; anything else is today.
export const parseDay = (value: string | string[] | undefined, today: string): string =>
  typeof value === "string" && isDay(value) ? value : today;

// 0 is Sunday, as in the API.
const weekdayOf = (day: string) => new Date(`${day}T00:00:00Z`).getUTCDay();

export function weekOf(day: string): string[] {
  const first = addDays(day, -weekdayOf(day));
  return Array.from({ length: 7 }, (_, i) => addDays(first, i));
}

// A day of the business's opening hours, as the Brain holds it. Only a dated one is read here.
export type DatedDay = {
  on_date?: string | null;
  is_closed?: boolean;
  opens_at?: string | null;
  closes_at?: string | null;
  break_starts_at?: string | null;
  break_ends_at?: string | null;
};

type Part = [string, string];

function partsOf(entry: DatedDay): Part[] {
  const { opens_at: opens, closes_at: closes, break_starts_at: from, break_ends_at: to } = entry;
  if (entry.is_closed || !opens || !closes) return [];
  return from && to
    ? [
        [opens, from],
        [to, closes],
      ]
    : [[opens, closes]];
}

const dated = (days: DatedDay[], day: string) => days.find((one) => one.on_date === day);

export function closedOn(days: DatedDay[], day: string): boolean {
  const entry = dated(days, day);
  return entry !== undefined && partsOf(entry).length === 0;
}

// When a person works on a date, by the API's rule (`diary/free.py`): their own week, narrowed on a date the business
// described by itself. "HH:MM" sorts as text.
function workingParts(person: StaffView, day: string, days: DatedDay[]): Part[] {
  const own: Part[] = person.hours
    .filter((shift) => shift.weekday === weekdayOf(day))
    .map((shift): Part => [shift.starts_at, shift.ends_at])
    .sort(([a], [b]) => a.localeCompare(b));
  const entry = dated(days, day);
  if (entry === undefined) return own;
  return own.flatMap(([from, to]) =>
    partsOf(entry).flatMap(([opens, closes]): Part[] => {
      const [start, end] = [from > opens ? from : opens, to < closes ? to : closes];
      return start < end ? [[start, end]] : [];
    }),
  );
}

type Placed = { top: number; height: number };
export type GridAppointment = Placed & {
  kind: "appointment";
  appointment: AppointmentView;
  // Where it stands among the ones that share its time.
  lane: number;
  lanes: number;
  // It started before this day, or ends after it.
  before: boolean;
  after: boolean;
};
// Not free: a break, hours not worked, or time off.
export type GridBlock = Placed & { kind: "break" | "off" | "blocked"; from: string; to: string };
export type GridItem = GridAppointment | GridBlock;

export type Column = {
  person: StaffView;
  // The first start and the last end of the day's work, or null for a day off.
  hours: { from: string; to: string } | null;
  items: GridItem[];
};

// Minutes are real ones from the grid's first hour, so an hour the clocks skip has no room and one that comes twice
// has two; each hour line is labelled as the clock shows it.
export type Layout = {
  length: number;
  ticks: { top: number; clock: string }[];
  columns: Column[];
};

type Span = { start: number; end: number };

const span = (entry: { starts_at: string; ends_at: string }): Span => ({
  start: Date.parse(entry.starts_at),
  end: Date.parse(entry.ends_at),
});

function lanes(items: GridAppointment[]): void {
  let group: GridAppointment[] = [];
  let free: number[] = [];
  const close = () => {
    for (const item of group) item.lanes = free.length;
    group = [];
    free = [];
  };
  for (const item of items) {
    if (group.length > 0 && free.every((end) => end <= item.top)) close();
    const open = free.findIndex((end) => end <= item.top);
    item.lane = open === -1 ? free.length : open;
    free[item.lane] = item.top + Math.max(item.height, MIN_MINUTES);
    group.push(item);
  }
  close();
}

export function layoutDay({
  day,
  timeZone,
  staff,
  appointments,
  timeOff,
  dated: days,
}: {
  day: string;
  timeZone: string;
  staff: StaffView[];
  appointments: AppointmentView[];
  timeOff: TimeOffView[];
  dated: DatedDay[];
}): Layout {
  const dayStart = startOfDay(day, timeZone).getTime();
  const dayEnd = startOfDay(addDays(day, 1), timeZone).getTime();
  const at = (clock: string) => instantAt(day, clock, timeZone).getTime();
  const held = appointments.filter((one) => one.status !== "cancelled");
  const people = staff.filter(
    (person) => person.is_active || held.some((one) => one.staff_id === person.id),
  );
  const parts = people.map((person) => workingParts(person, day, days));

  // The first and the last hour drawn: the work, the appointments, and where a time off begins or ends inside the day.
  const starts = [
    ...parts.flatMap((own) => own.map(([from]) => at(from))),
    ...held.map((one) => Math.max(span(one).start, dayStart)),
    ...timeOff.map((one) => span(one).start).filter((start) => start > dayStart),
  ];
  const ends = [
    ...parts.flatMap((own) => own.map(([, to]) => at(to))),
    ...held.map((one) => Math.min(span(one).end, dayEnd)),
    ...timeOff.map((one) => span(one).end).filter((end) => end < dayEnd),
  ];
  const minutesPast = (instant: number) => Number(clockOf(instant, timeZone).slice(3));
  const first = starts.length > 0 ? Math.min(...starts) : at("08:00");
  const last = ends.length > 0 ? Math.max(...ends) : at("18:00");
  const from = Math.max(dayStart, first - minutesPast(first) * MINUTE_MS);
  const to = Math.min(dayEnd, last + ((60 - minutesPast(last)) % 60) * MINUTE_MS);

  const place = ({ start, end }: Span): Placed => ({
    top: (start - from) / MINUTE_MS,
    height: (end - start) / MINUTE_MS,
  });
  const block = (kind: GridBlock["kind"], start: number, end: number): GridBlock[] => {
    const inside = { start: Math.max(start, from), end: Math.min(end, to) };
    if (inside.start >= inside.end) return [];
    return [
      {
        kind,
        ...place(inside),
        from: clockOf(inside.start, timeZone),
        to: clockOf(inside.end, timeZone),
      },
    ];
  };

  const columns = people.map((person, i): Column => {
    const own = parts[i]!.map(([start, end]) => ({ start: at(start), end: at(end) }));
    const notWorked = [
      ...block("off", from, own[0]?.start ?? to),
      ...own.slice(1).flatMap((part, n) => block("break", own[n]!.end, part.start)),
      ...(own.length > 0 ? block("off", own[own.length - 1]!.end, to) : []),
    ];
    const blocked = timeOff
      .filter((one) => one.staff_id === null || one.staff_id === person.id)
      .flatMap((one) => block("blocked", span(one).start, span(one).end));
    const booked = held
      .filter((one) => one.staff_id === person.id)
      .sort((a, b) => span(a).start - span(b).start)
      .map((appointment): GridAppointment => {
        const { start, end } = span(appointment);
        return {
          kind: "appointment",
          ...place({ start: Math.max(start, from), end: Math.min(end, to) }),
          appointment,
          lane: 0,
          lanes: 1,
          before: start < dayStart,
          after: end > dayEnd,
        };
      });
    lanes(booked);
    const [head] = parts[i]!;
    return {
      person,
      hours: head ? { from: head[0], to: parts[i]![parts[i]!.length - 1]![1] } : null,
      items: [...booked, ...notWorked, ...blocked].sort((a, b) => a.top - b.top),
    };
  });

  const length = (to - from) / MINUTE_MS;
  const ticks = Array.from({ length: Math.ceil(length / 60) }, (_, n) => ({
    top: n * 60,
    clock: clockOf(from + n * 60 * MINUTE_MS, timeZone),
  }));
  return { length, ticks, columns };
}

export type FreeChoice = { startsAt: string; staffId: string };

// A move keeps the appointment's own length, but the free times are for the treatment's length today (`span`). A start
// holds an appointment of `length` when the treatment's free times from it on cover it whole, without a hole. One no
// longer than the treatment fits at every start.
export function startsThatFit(starts: string[], span: number, length: number): string[] {
  const ms = (minutes: number) => minutes * MINUTE_MS;
  const instants = starts.map((start) => Date.parse(start));
  return starts.filter((_, first) => {
    const end = instants[first]! + ms(length);
    let covered = instants[first]! + ms(span);
    for (const next of instants.slice(first + 1)) {
      if (covered >= end || next > covered) break;
      covered = next + ms(span);
    }
    return covered >= end;
  });
}

// Each free time once, earliest first, with who it is offered with: of those free then, the one with the fewest
// appointments that day; of two with as many, the first in `order` (the staff's own).
export function freeChoices(
  free: { staff_id: string; starts: string[] }[],
  appointments: AppointmentView[],
  order: string[],
): FreeChoice[] {
  const load = new Map<string, number>();
  for (const one of appointments) {
    if (one.status === "booked") load.set(one.staff_id, (load.get(one.staff_id) ?? 0) + 1);
  }
  const ranked = [...free].sort(
    (a, b) =>
      (load.get(a.staff_id) ?? 0) - (load.get(b.staff_id) ?? 0) ||
      order.indexOf(a.staff_id) - order.indexOf(b.staff_id),
  );
  const times = new Map<number, FreeChoice>();
  for (const { staff_id: staffId, starts } of ranked) {
    for (const startsAt of starts) {
      const instant = Date.parse(startsAt);
      if (!times.has(instant)) times.set(instant, { startsAt, staffId });
    }
  }
  return [...times.entries()].sort(([a], [b]) => a - b).map(([, choice]) => choice);
}

// One form's keys: the same details sent again carry the same key, so they make no second appointment; anything else
// gets a new one.
export function keysOfForm(make: () => string) {
  const sent = new Map<string, string>();
  return (details: Record<string, string>): string => {
    const signature = JSON.stringify(Object.entries(details).sort());
    let key = sent.get(signature);
    if (key === undefined) {
      key = make();
      sent.set(signature, key);
    }
    return key;
  };
}
