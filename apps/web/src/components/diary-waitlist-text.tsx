"use client";

import { useFormatter, useTranslations } from "next-intl";
import type { WaitlistRow } from "../api/diary-waitlist";
import { clockOf, localDay } from "../business/diary-time";
import { daysOf, sinceOf } from "../business/diary-waitlist";
import { useDayName } from "./day-name";

// How the waiting list writes what somebody waits for (T394), by the salon's clock.

// "7.1", and with the weekday "יום חמישי, 7.1". A day, not an instant: in UTC.
export function useShortDay() {
  const format = useFormatter();
  return (day: string, weekday = false) =>
    format.dateTime(new Date(`${day}T12:00:00Z`), {
      ...(weekday ? { weekday: "long" } : {}),
      day: "numeric",
      month: "numeric",
      timeZone: "UTC",
    });
}

// "ראשון", for where "יום" is said already, or once for several. 0 is Sunday.
export function useWeekdayName() {
  const t = useTranslations("Diary.waitlist");
  return (weekday: number) => t("weekdayName", { day: `${weekday}` });
}

// An instant as a day and a time.
export function useMoment(timeZone: string) {
  const t = useTranslations("Diary.waitlist");
  const short = useShortDay();
  return (at: string) =>
    t("moment", { day: short(localDay(at, timeZone), true), time: clockOf(at, timeZone) });
}

// The days, the weekdays and the hours of a request in one line.
export function useAsked(today: string, timeZone: string) {
  const t = useTranslations("Diary.waitlist.asked");
  const short = useShortDay();
  const weekdayName = useWeekdayName();
  const format = useFormatter();
  return (row: WaitlistRow): string => {
    const said = daysOf(row, today, timeZone);
    const days =
      "day" in said
        ? t(said.kind, { day: short(said.day, true) })
        : t(said.kind, { first: short(said.first), last: short(said.last) });
    const weekdays =
      row.weekdays === null
        ? null
        : t("weekdays", {
            count: row.weekdays.length,
            days: format.list(row.weekdays.map(weekdayName)),
          });
    const [from, until] = [row.from_time ?? "", row.until_time ?? ""];
    const hours =
      from && until
        ? t("between", { from, until })
        : from
          ? t("from", { from })
          : until
            ? t("before", { until })
            : null;
    return [days, weekdays, hours].filter((part) => part !== null).join(", ");
  };
}

export function useSince(today: string, timeZone: string) {
  const t = useTranslations("Diary.waitlist.since");
  const short = useShortDay();
  const dayName = useDayName();
  return (createdAt: string): string => {
    const { kind, day } = sinceOf(createdAt, today, timeZone);
    return t(kind, {
      day:
        kind === "weekday"
          ? dayName({ weekday: new Date(`${day}T00:00:00Z`).getUTCDay() })
          : short(day),
    });
  };
}
