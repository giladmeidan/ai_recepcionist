import "server-only";
import { chooseTestCard, finishCardSetup, type TestCardOutcome } from "../api/billing";
import { AuthUnavailableError, currentSession, type Session } from "../auth/session";
import { getPathname } from "../i18n/navigation";
import {
  CARD_COOKIE,
  CARD_COOKIE_SECONDS,
  cardCookieValue,
  parseCardCookie,
  type CardReturnNotice,
} from "./card-setup";
import { parseBusinessId } from "./id";
import { billingPath } from "./sections";

// The two route handlers of the card setup (T460):
// - `GET /auth/billing-card` is where the payment provider sends the owner's browser back (the API's
//   `BILLING_CARD_RETURN_URL`; the demo's test page comes here too). It reads the sealed attempt from the cookie,
//   asks the API to finish and lands on "חיוב" with a notice. Nothing from the query is read.
// - `POST /auth/billing-card/test` is the demo test page's form. SameSite=Lax keeps the cookie from a form on
//   another site.
// Every answer is a 303 to a path built here, never cached. The cookie is removed once the attempt has an answer; it
// is kept when the API did not answer, so that coming back can try again.

export const NO_STORE = {
  "cache-control": "private, no-store",
  "referrer-policy": "no-referrer",
} as const;

const COOKIE_ATTRIBUTES = "Path=/; HttpOnly; SameSite=Lax";
const CLEAR = `${CARD_COOKIE}=; Max-Age=0; ${COOKIE_ATTRIBUTES}`;

function answer(path: string, cookie: string | null): Response {
  const headers = new Headers({ location: path, ...NO_STORE });
  if (cookie !== null) headers.append("set-cookie", cookie);
  return new Response(null, { status: 303, headers });
}

type Locale = "he" | "en";

function billing(
  businessId: string,
  locale: Locale,
  query: { card: CardReturnNotice; setup?: string } | null,
  cookie: string | null,
): Response {
  const pathname = billingPath(businessId);
  const href = query ? { pathname, query } : pathname;
  return answer(getPathname({ href, locale }), cookie);
}

const signIn = (businessId: string, locale: Locale) =>
  answer(
    getPathname({
      href: { pathname: "/sign-in", query: { next: billingPath(businessId) } },
      locale,
    }),
    null,
  );

// The session, or the answer when there is none to act with.
async function sessionOr(
  businessId: string,
  locale: Locale,
  read: () => Promise<Session | null>,
): Promise<Session | Response> {
  try {
    return (await read()) ?? signIn(businessId, locale);
  } catch (error) {
    if (error instanceof AuthUnavailableError) {
      return billing(businessId, locale, { card: "unavailable" }, null);
    }
    throw error;
  }
}

// What a failed call to the API lands on.
function failed(status: string, businessId: string, locale: Locale): Response {
  switch (status) {
    case "unauthenticated":
      return signIn(businessId, locale);
    case "forbidden":
    case "not_found":
      return billing(businessId, locale, null, CLEAR);
    default:
      return billing(businessId, locale, { card: "unavailable" }, null);
  }
}

type Deps = {
  session?: () => Promise<Session | null>;
  finish?: typeof finishCardSetup;
  choose?: typeof chooseTestCard;
};

export async function cardReturn(
  routeLocale: Locale,
  cookie: string | undefined,
  deps: Deps = {},
): Promise<Response> {
  const started = parseCardCookie(cookie);
  if (started === null) {
    return answer(getPathname({ href: "/businesses", locale: routeLocale }), null);
  }
  const { businessId, locale, attempt } = started;
  const session = await sessionOr(businessId, locale, deps.session ?? currentSession);
  if (session instanceof Response) return session;
  const result = await (deps.finish ?? finishCardSetup)(session.accessToken, businessId, attempt);
  if (result.status !== "ok") return failed(result.status, businessId, locale);
  const { value } = result;
  return value.status === "saving"
    ? billing(businessId, locale, { card: "saving", setup: value.attemptId }, CLEAR)
    : billing(businessId, locale, { card: value.status }, CLEAR);
}

const OUTCOMES: readonly TestCardOutcome[] = ["approve", "decline", "insufficient"];

export async function testCardChoice(
  routeLocale: Locale,
  form: FormData,
  cookie: string | undefined,
  deps: Deps = {},
): Promise<Response> {
  const businessId = parseBusinessId(form.get("business"));
  if (businessId === null) {
    return answer(getPathname({ href: "/businesses", locale: routeLocale }), null);
  }
  const started = parseCardCookie(cookie);
  // No attempt for this business in this browser: it ran out, or another one was started since.
  if (started === null || started.businessId !== businessId) {
    return billing(businessId, routeLocale, { card: "expired" }, null);
  }
  const { locale, attempt } = started;
  const chosen = form.get("outcome");
  if (chosen === "cancel") return billing(businessId, locale, { card: "cancelled" }, CLEAR);
  const outcome = OUTCOMES.find((value) => value === chosen);
  if (outcome === undefined) return billing(businessId, locale, { card: "invalid" }, CLEAR);
  const session = await sessionOr(businessId, locale, deps.session ?? currentSession);
  if (session instanceof Response) return session;
  const choose = deps.choose ?? chooseTestCard;
  const result = await choose(session.accessToken, businessId, attempt, outcome);
  if (result.status !== "ok") return failed(result.status, businessId, locale);
  const { value } = result;
  if (value.status !== "chosen") {
    return billing(businessId, locale, { card: value.status }, CLEAR);
  }
  const sealed = cardCookieValue({ locale, businessId, attempt: value.attempt });
  return answer(
    getPathname({ href: "/auth/billing-card", locale }),
    `${CARD_COOKIE}=${sealed}; Max-Age=${CARD_COOKIE_SECONDS}; ${COOKIE_ATTRIBUTES}`,
  );
}
