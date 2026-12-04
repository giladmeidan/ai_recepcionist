import { useFormatter } from "next-intl";

// The name of a day of the opening hours: a weekday (0 is Sunday, as in the API), or a date with its weekday.
export function useDayName() {
  const format = useFormatter();
  return (day: { weekday?: number | null; on_date?: string | null }): string =>
    day.on_date != null
      ? // The day, not an instant: read and shown in UTC, so no time zone moves it.
        format.dateTime(new Date(`${day.on_date}T00:00:00Z`), {
          dateStyle: "full",
          timeZone: "UTC",
        })
      : // 1 January 2023 was a Sunday.
        format.dateTime(new Date(Date.UTC(2023, 0, 1 + (day.weekday ?? 0))), {
          weekday: "long",
          timeZone: "UTC",
        });
}
