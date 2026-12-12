import "server-only";
import { finishCalendarConnect, type CallbackOutcome } from "../api/integrations";
import { AuthUnavailableError, currentSession, type Session } from "../auth/session";
import { getPathname } from "../i18n/navigation";
import {
  CALENDAR_RETURN_COOKIE,
  NOTICE_PARAM,
  parseCalendarReturn,
  type CalendarReturn,
} from "./calendar-return";
import { integrationsPath } from "./sections";

// Where Google sends the browser back after "חיבור ל-Google" (T303, ADR-034): the fixed redirect URI
// `http://127.0.0.1:3000/auth/google-calendar`, served by `app/[locale]/auth/google-calendar/route.ts`. The handler
// takes `state` with `code` (or `error`) from the query and posts them, with the user's own token, to the API, which
// finds the attempt by the state's hash among the user's own, checks it and exchanges the code. Then:
// - the browser lands on the card (`/businesses/<id>/integrations`) in the attempt's locale, with the outcome as a
//   notice (`?calendar=<outcome>`) and NEVER the code or the state: a 303 to a relative path built here;
// - every answer is `Cache-Control: private, no-store` and `Referrer-Policy: no-referrer`, so the address with the
//   code is neither kept nor sent on;
// - signed out: the sign-in page, back to the card afterwards when this browser started the connect (the connect
//   must be started again: the code is not kept);
// - the API cannot say which business (an unknown state, nothing found) or does not answer: the business of the
//   connect this browser started (`calendar-return.ts`), else the list of businesses.
// The proxy neither redirects nor refreshes on this path (`proxy-paths.ts`). Only `GET`; `HEAD` is 405, so a link
// preview cannot spend the one-time code. Nothing is logged here: the API client logs a route and a status only.

export type Notice = CallbackOutcome | "unavailable";

export const NOTICES: readonly Notice[] = [
  "connected",
  "reconnected",
  "not_set_up",
  "unknown_state",
  "other_user",
  "used",
  "expired",
  "not_allowed",
  "cancelled",
  "google_error",
  "token_failed",
  "missing_scope",
  "no_refresh_token",
  "unavailable",
];

export { NOTICE_PARAM };

export function parseNotice(value: unknown): Notice | null {
  return NOTICES.find((notice) => notice === value) ?? null;
}

export const NO_STORE = {
  "cache-control": "private, no-store",
  "referrer-policy": "no-referrer",
} as const;

// At most what Google sends: the API bounds them again.
const MAX_STATE = 256;
const MAX_CODE = 2048;
const MAX_ERROR = 256;

function param(query: URLSearchParams, name: string, max: number): string | null {
  const value = query.get(name);
  return value && value.length <= max ? value : null;
}

type Deps = {
  session?: () => Promise<Session | null>;
  finish?: typeof finishCalendarConnect;
};

export async function calendarCallback(
  query: URLSearchParams,
  routeLocale: "he" | "en",
  returnCookie: string | undefined,
  deps: Deps = {},
): Promise<Response> {
  const started: CalendarReturn | null = parseCalendarReturn(returnCookie);
  const land = (
    businessId: string | null,
    locale: "he" | "en" | null,
    notice: Notice,
  ): Response => {
    const id = businessId ?? started?.businessId ?? null;
    const where = locale ?? started?.locale ?? routeLocale;
    const href = id
      ? { pathname: integrationsPath(id), query: { [NOTICE_PARAM]: notice } }
      : "/businesses";
    return answer(getPathname({ href, locale: where }));
  };

  const state = param(query, "state", MAX_STATE);
  if (state === null) return land(null, null, "google_error");

  let session: Session | null;
  try {
    session = await (deps.session ?? currentSession)();
  } catch (error) {
    if (error instanceof AuthUnavailableError) return land(null, null, "unavailable");
    throw error;
  }
  const signIn = () => {
    const next = started ? integrationsPath(started.businessId) : "/businesses";
    const where = started?.locale ?? routeLocale;
    return answer(getPathname({ href: { pathname: "/sign-in", query: { next } }, locale: where }));
  };
  if (session === null) return signIn();

  const result = await (deps.finish ?? finishCalendarConnect)(session.accessToken, {
    state,
    code: param(query, "code", MAX_CODE),
    error: param(query, "error", MAX_ERROR),
  });
  if (result.status === "ok") {
    const { businessId, locale, outcome } = result.landing;
    return land(businessId, locale, outcome);
  }
  if (result.status === "unauthenticated") return signIn();
  return land(null, null, "unavailable");
}

// A 303 to a path built here, with the return cookie removed. `#` at the end drops any fragment the redirect carried.
function answer(path: string): Response {
  const headers = new Headers({ location: `${path}#`, ...NO_STORE });
  headers.append(
    "set-cookie",
    `${CALENDAR_RETURN_COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax`,
  );
  return new Response(null, { status: 303, headers });
}
