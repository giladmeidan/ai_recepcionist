import "server-only";
import {
  chooseTestCard,
  finishCardSetup,
  readBillingCard,
  type TestCardOutcome,
} from "../api/billing";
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
import { billingPath, testCardPath } from "./sections";

// The two route handlers of the card setup (T460):
// - `GET /auth/billing-card` is where the payment provider sends the owner's browser back (the API's
//   `BILLING_CARD_RETURN_URL`; the demo's test page comes here too). It reads the sealed attempt from the cookie,
//   asks the API to finish and lands on "חיוב" with a notice. Nothing from the query is read. Only a visit does it
//   (`isVisit`): a prefetch, or the fetch a server action's redirect makes ahead of the browser, does nothing.
// - `POST /auth/billing-card/test` is the demo test page's form. The route refuses a post from another site; then the
//   cookie and the session, a small body (`smallForm`), and the API's word that the demo is on.
// Every redirect is a 303 to a path built here, never cached. The cookie is removed once the attempt has an answer; it
// is kept when the API did not answer or the member is signed out, and sign-in leads back.

export const NO_STORE = {
  "cache-control": "private, no-store",
  "referrer-policy": "no-referrer",
} as const;

const COOKIE_ATTRIBUTES = "Path=/; HttpOnly; SameSite=Lax";
const CLEAR = `${CARD_COOKIE}=; Max-Age=0; ${COOKIE_ATTRIBUTES}`;
const RETURN_PATH = "/auth/billing-card";

export function isVisit(headers: Headers): boolean {
  if (headers.has("rsc") || headers.has("next-router-prefetch")) return false;
  const purpose = `${headers.get("purpose") ?? ""} ${headers.get("sec-purpose") ?? ""}`;
  if (purpose.includes("prefetch")) return false;
  const mode = headers.get("sec-fetch-mode");
  return mode === null || mode === "navigate";
}

// The test page's form is a few short fields and a sealed attempt is in the cookie, not here.
const MAX_FORM_BYTES = 2048;

// The fields of a small `application/x-www-form-urlencoded` body; null for any other kind or size.
export async function smallForm(request: Request): Promise<URLSearchParams | null> {
  const type = request.headers.get("content-type") ?? "";
  if (!type.startsWith("application/x-www-form-urlencoded") || request.body === null) return null;
  const reader = request.body.getReader();
  const decoder = new TextDecoder();
  let text = "";
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return new URLSearchParams(text + decoder.decode());
    size += value.byteLength;
    if (size > MAX_FORM_BYTES) {
      await reader.cancel();
      return null;
    }
    text += decoder.decode(value, { stream: true });
  }
}

function answer(path: string, cookie: string | null): Response {
  const headers = new Headers({ location: path, ...NO_STORE });
  if (cookie !== null) headers.append("set-cookie", cookie);
  return new Response(null, { status: 303, headers });
}

const refused = (status: number) => new Response(null, { status, headers: NO_STORE });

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

const businesses = (locale: Locale) => answer(getPathname({ href: "/businesses", locale }), null);

// Where sign-in leads back to, and what the screen says when the API gave no answer.
type Back = { next: string; noAnswer: "unanswered" | "unavailable" };

const signIn = (next: string, locale: Locale) =>
  answer(getPathname({ href: { pathname: "/sign-in", query: { next } }, locale }), null);

// The session, or the answer when there is none to act with.
async function sessionOr(
  businessId: string | null,
  locale: Locale,
  back: Back,
  read: () => Promise<Session | null>,
): Promise<Session | Response> {
  try {
    return (await read()) ?? signIn(back.next, locale);
  } catch (error) {
    if (error instanceof AuthUnavailableError) {
      return businessId === null
        ? businesses(locale)
        : billing(businessId, locale, { card: back.noAnswer }, null);
    }
    throw error;
  }
}

// What a failed call to the API lands on.
function failed(status: string, businessId: string, locale: Locale, back: Back): Response {
  switch (status) {
    case "unauthenticated":
      return signIn(back.next, locale);
    case "forbidden":
    case "not_found":
      return billing(businessId, locale, null, CLEAR);
    default:
      return billing(businessId, locale, { card: back.noAnswer }, null);
  }
}

type Deps = {
  session?: () => Promise<Session | null>;
  finish?: typeof finishCardSetup;
  choose?: typeof chooseTestCard;
  card?: typeof readBillingCard;
};

export async function cardReturn(
  routeLocale: Locale,
  cookie: string | undefined,
  deps: Deps = {},
): Promise<Response> {
  const started = parseCardCookie(cookie);
  if (started === null) return businesses(routeLocale);
  const { businessId, locale, attempt } = started;
  const back: Back = { next: RETURN_PATH, noAnswer: "unanswered" };
  const session = await sessionOr(businessId, locale, back, deps.session ?? currentSession);
  if (session instanceof Response) return session;
  const result = await (deps.finish ?? finishCardSetup)(session.accessToken, businessId, attempt);
  if (result.status !== "ok") return failed(result.status, businessId, locale, back);
  const { value } = result;
  return value.status === "saving"
    ? billing(businessId, locale, { card: "saving", setup: value.attemptId }, CLEAR)
    : billing(businessId, locale, { card: value.status }, CLEAR);
}

const OUTCOMES: readonly TestCardOutcome[] = ["approve", "decline", "insufficient"];

export async function testCardChoice(
  routeLocale: Locale,
  readForm: () => Promise<URLSearchParams | null>,
  cookie: string | undefined,
  deps: Deps = {},
): Promise<Response> {
  const started = parseCardCookie(cookie);
  const locale = started?.locale ?? routeLocale;
  const back: Back = {
    next: started ? testCardPath(started.businessId) : "/businesses",
    noAnswer: "unavailable",
  };
  const session = await sessionOr(
    started?.businessId ?? null,
    locale,
    back,
    deps.session ?? currentSession,
  );
  if (session instanceof Response) return session;
  const form = await readForm();
  if (form === null) return refused(400);
  const businessId = parseBusinessId(form.get("business"));
  if (businessId === null) return businesses(locale);
  const held = await (deps.card ?? readBillingCard)(session.accessToken, businessId);
  if (held.status !== "ok") return failed(held.status, businessId, locale, back);
  if (held.adding !== "test") return refused(404);
  // No request for this business in this browser: finished, run out, or another one was started since.
  if (started === null || started.businessId !== businessId) {
    return billing(businessId, locale, { card: "closed" }, null);
  }
  const chosen = form.get("outcome");
  if (chosen === "cancel") return billing(businessId, locale, { card: "cancelled" }, CLEAR);
  const outcome = OUTCOMES.find((value) => value === chosen);
  if (outcome === undefined) return billing(businessId, locale, { card: "invalid" }, CLEAR);
  const choose = deps.choose ?? chooseTestCard;
  const result = await choose(session.accessToken, businessId, started.attempt, outcome);
  if (result.status !== "ok") return failed(result.status, businessId, locale, back);
  const { value } = result;
  if (value.status !== "chosen") {
    return billing(businessId, locale, { card: value.status }, CLEAR);
  }
  const sealed = cardCookieValue({ locale, businessId, attempt: value.attempt });
  return answer(
    getPathname({ href: RETURN_PATH, locale }),
    `${CARD_COOKIE}=${sealed}; Max-Age=${CARD_COOKIE_SECONDS}; ${COOKIE_ATTRIBUTES}`,
  );
}
