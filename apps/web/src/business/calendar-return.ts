import { parseBusinessId } from "./id";

// Where a Google Calendar connect returns to when the API cannot say (T303): the business and the locale of the
// last connect this browser started, in a cookie the connect sets and the callback reads and deletes. It is a hint
// for the landing only (a forged one lands on a page the API answers for the user's own token); it is never the
// state, the code or anything Google sent. The API's own answer, found by the state's hash, wins over it.
export const CALENDAR_RETURN_COOKIE = "calendar-connect-return";
// As long as a connect attempt (the API's 10 minutes).
export const CALENDAR_RETURN_SECONDS = 600;

export type CalendarReturn = { businessId: string; locale: "he" | "en" };

export const calendarReturnValue = ({ businessId, locale }: CalendarReturn) =>
  `${locale}.${businessId}`;

export function parseCalendarReturn(value: string | undefined): CalendarReturn | null {
  if (!value) return null;
  const [locale, id, ...rest] = value.split(".");
  const businessId = parseBusinessId(id);
  if (rest.length > 0 || businessId === null || (locale !== "he" && locale !== "en")) return null;
  return { businessId, locale };
}

// The query parameter the callback lands with (`?calendar=<notice>`). Here, not in `calendar-callback.ts`
// (server-only), because the card takes it out of the address once it has shown the notice.
export const NOTICE_PARAM = "calendar";
