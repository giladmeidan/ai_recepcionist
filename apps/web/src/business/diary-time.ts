// The diary's days and instants (T348, T349): the API takes instants, the owner thinks in the business's local days.
// Plain functions, used by the server and the browser.

const DAY_MS = 86_400_000;
// The most days the API reads in one call (`diary/models.py`).
export const RANGE_DAYS_MAX = 62;

// How far ahead the owner can choose a day of time off: the API takes one of less than 366 days, and the staff page
// reads a year. Here and not in a component: a server component gets no value from a "use client" module.
export const DAYS_AHEAD = 364;

const formats = new Map<string, Intl.DateTimeFormat>();

// The wall clock of an instant in a zone, as the milliseconds the same clock would be in UTC.
function wallClock(instant: number, timeZone: string): number {
  let format = formats.get(timeZone);
  if (format === undefined) {
    format = new Intl.DateTimeFormat("en-US", {
      timeZone,
      hourCycle: "h23",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
    formats.set(timeZone, format);
  }
  const part: Record<string, number> = {};
  for (const { type, value } of format.formatToParts(instant)) part[type] = Number(value);
  return Date.UTC(part.year!, part.month! - 1, part.day!, part.hour, part.minute, part.second);
}

const dayOf = (ms: number) => new Date(ms).toISOString().slice(0, 10);

// The local date (YYYY-MM-DD) of an instant.
export function localDay(instant: string | number | Date, timeZone: string): string {
  return dayOf(wallClock(new Date(instant).getTime(), timeZone));
}

// The time of day (HH:MM) of an instant.
export function clockOf(instant: string | number | Date, timeZone: string): string {
  return new Date(wallClock(new Date(instant).getTime(), timeZone)).toISOString().slice(11, 16);
}

export function addDays(day: string, days: number): string {
  return dayOf(Date.parse(`${day}T00:00:00Z`) + days * DAY_MS);
}

// The first instant of a local date: its midnight, or, where the clocks skip midnight, the moment they land on.
export function startOfDay(day: string, timeZone: string): Date {
  const wall = Date.parse(`${day}T00:00:00Z`);
  const candidates = [wall - DAY_MS, wall + DAY_MS].map(
    (near) => wall - (wallClock(near, timeZone) - near),
  );
  return new Date(Math.min(...candidates.filter((at) => localDay(at, timeZone) === day)));
}

// The instant of a wall-clock time of a local date, as the API reads one: of a time that comes twice the first, and a
// time that is skipped is read with the offset before the change.
export function instantAt(day: string, clock: string, timeZone: string): Date {
  const wall = Date.parse(`${day}T${clock}:00Z`);
  const offsetAt = (near: number) => wallClock(near, timeZone) - near;
  const [before, after] = [wall - DAY_MS, wall + DAY_MS].map((near) => wall - offsetAt(near));
  const exact = [before!, after!].filter((at) => wallClock(at, timeZone) === wall);
  return new Date(exact.length > 0 ? Math.min(...exact) : before!);
}

// Time off for whole days, both ends included: from the first day's start to the start of the day after the last.
export function wholeDays(first: string, last: string, timeZone: string) {
  return {
    starts_at: startOfDay(first, timeZone).toISOString(),
    ends_at: startOfDay(addDays(last, 1), timeZone).toISOString(),
  };
}

// `[from, to)` cut into ranges the API takes in one call.
export function windows(from: Date, to: Date): [Date, Date][] {
  const parts: [Date, Date][] = [];
  for (let start = from.getTime(); start < to.getTime(); start += RANGE_DAYS_MAX * DAY_MS) {
    parts.push([
      new Date(start),
      new Date(Math.min(start + RANGE_DAYS_MAX * DAY_MS, to.getTime())),
    ]);
  }
  return parts;
}

// Whether a stored time off is whole local days: from a midnight to a midnight.
export function isWholeDays(
  { starts_at, ends_at }: { starts_at: string; ends_at: string },
  timeZone: string,
): boolean {
  const atMidnight = (iso: string) =>
    startOfDay(localDay(iso, timeZone), timeZone).getTime() === Date.parse(iso);
  return atMidnight(starts_at) && atMidnight(ends_at);
}
