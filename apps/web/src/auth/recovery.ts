import { isAuthError, isAuthRetryableFetchError } from "@supabase/supabase-js";
import type { AppLocale } from "../i18n/locale";
import { getPathname } from "../i18n/navigation";
import { AuthTimeoutError } from "./auth-timeout";
import { isAuthOutage } from "./supabase-client";

// The password-reset request (T029 part A). Pure helpers; the action is in `recovery-actions.ts`.

// Every answer that reached Auth takes at least this long, whichever way Auth answered. A known
// email makes Auth send a mail inside the request (tens of milliseconds locally, more with a real
// SMTP server); an unknown one is answered in about a millisecond. The floor hides that.
export const RESET_FLOOR_MS = 1500;

export type ForgotErrorKey = "emailRequired" | "emailInvalid" | "rateLimited" | "resetUnavailable";

// What the form shows after an attempt. `sent` is the same for every email that passed the checks
// and for every Auth answer that can depend on the account.
export type ForgotPasswordState = {
  email: string;
  sent: boolean;
  error: ForgotErrorKey | null;
};

// The request's `Origin` as a bare http or https origin, else null. The browser sets it on a form
// post and Next has already checked it against `Host`. No path, query, fragment or credentials; the
// text must be exactly the origin (`http://a/` and `null` are refused).
export function requestOrigin(value: string | null): string | null {
  if (value === null) return null;
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    return null;
  }
  const bare =
    (url.protocol === "http:" || url.protocol === "https:") &&
    url.username === "" &&
    url.password === "" &&
    url.origin === value;
  return bare ? url.origin : null;
}

// Where the emailed link returns. Only the checked origin and a fixed path: there is no `next` in
// this flow, so nothing from the request but the locale (already a known value) reaches the URL.
export function recoveryRedirectUrl(origin: string, locale: AppLocale): string {
  return `${origin}${getPathname({ href: "/auth/recovery", locale })}`;
}

// What an error from Auth means for the person, or null for "show the sent answer". Only outcomes
// that cannot depend on whether the account exists get their own message: the IP limit and the
// format check (`validation_failed`) run before Auth looks the account up, and a connection that
// failed never reached it. The account-level limit (`over_email_send_rate_limit`, one email per
// account per `max_frequency`: 1 s for recovery, 60 s with T214's setting), a 500 from the mail
// send, a timeout after the request left and any other code can only come from an account that
// exists, so they get the sent answer.
// `email_address_invalid` is one of those: Auth raises it from the mail send (the extended address
// check), which runs only after the account is found, so showing it as "invalid email" would tell a
// stranger the account exists. (The brief's F5 and D4 listed it with `validation_failed`; wrong.)
//
// `timedOut`: auth-js reports a `fetch` that hit our deadline as an `AuthRetryableFetchError`, the
// same as a refused connection. The client tells the two apart (see `createRecoveryClient`).
export function answerFor(error: unknown, timedOut: boolean): ForgotErrorKey | null {
  // Defensive: nothing in this path throws our own `AuthTimeoutError` (the deadline is the fetch
  // timeout, noted through `timedOut`), but if one did it would be a timeout after the request left.
  if (error instanceof AuthTimeoutError) return null;
  if (!isAuthError(error)) return null;
  if (error.code === "over_request_rate_limit") return "rateLimited";
  if (error.code === "validation_failed") return "emailInvalid";
  if (isAuthRetryableFetchError(error)) {
    // auth-js calls every 5xx "retryable", a 500 included. A 500 is Auth's own answer when the mail
    // or the database failed, and it only gets that far for an account that exists; a refused
    // connection (status 0), a gateway error (502, 503, 504) or an Auth that is down is not.
    if (timedOut || error.status === 500) return null;
    return "resetUnavailable";
  }
  return null;
}

// Resolves once `deadline` (a `Date.now()` value) has passed.
export function waitUntil(deadline: number): Promise<void> {
  const remaining = deadline - Date.now();
  return remaining > 0
    ? new Promise((resolve) => setTimeout(resolve, remaining))
    : Promise.resolve();
}

// ---- The callback and the new password (T092) ----

// A flow id as auth-js makes and accepts it (`validatePKCEFlowId`): 8 to 64 characters of
// `[A-Za-z0-9_-]`. It becomes part of a cookie name, so the callback checks it before anything else.
const FLOW_ID = /^[A-Za-z0-9_-]{8,64}$/;

// The one `code` and the one `sb_flow_id` of the emailed link's return, or null for anything else:
// missing, empty, repeated, or a flow id of another shape. Auth's own failure redirect
// (`?error=access_denied&error_code=otp_expired&...`) has neither, so it is null too. Nothing else
// in the query is read: there is no `next` and no `redirect_to` in this flow.
export function callbackParams(search: URLSearchParams): { code: string; flowId: string } | null {
  const codes = search.getAll("code");
  const flowIds = search.getAll("sb_flow_id");
  const [code, flowId] = [codes[0], flowIds[0]];
  if (codes.length !== 1 || flowIds.length !== 1 || !code || !flowId) return null;
  return FLOW_ID.test(flowId) ? { code, flowId } : null;
}

// What a failed exchange means for the person. An answer from Auth that refuses the code (any 4xx
// except the rate limit: the code is wrong, used, expired or its verifier does not match, or the
// library found no verifier here) is "this link no longer works". A refused connection, our own
// deadline, a 5xx, the rate limit and anything thrown that is not an Auth error say nothing about
// the link, so they are "unavailable".
export function callbackFailure(error: unknown): "link" | "unavailable" {
  if (!isAuthError(error)) return "unavailable";
  if (error.code === "over_request_rate_limit" || error.status === 429) return "unavailable";
  return isAuthOutage(error) ? "unavailable" : "link";
}

// The newest `recovery` entry in `amr` may be this old (seconds). The age counts from the exchange
// (the moment the callback made the session), not from the email: after an hour of using the form in
// this browser the page and the action send the person to ask for a new link. It is NOT the link's
// own window. The link works for only 5 minutes from the request: Auth measures a recovery PKCE flow
// from its creation (`flow_state_expired` after 300 s, the default and the minimum; no CLI setting),
// while the token in the email lives 3600 s. A link used later fails in the callback with
// `flow_state_expired`, which is `error=link`. (T092 fix pass, S1; T095 must fix this.)
export const RECOVERY_MAX_AGE_S = 3600;

// True when the verified claims show a sign-in by recovery link less than an hour ago (the exchange's
// time, see above): an `amr` entry
// that is an object with `method: "recovery"` and a finite numeric `timestamp` (seconds) no more than
// `RECOVERY_MAX_AGE_S` old. Anything else is false: no entry, a list of strings, a timestamp that is
// missing or not a number. A timestamp in the future counts as fresh (a skewed clock between this
// machine and Auth; the claims are signed, so it cannot be forged). This is a stricter gate in front of
// Auth, which would also accept a normal session for a password change: it is not authorization of a
// tenant, and Auth stays the authority.
export function hasFreshRecovery(claims: unknown, nowMs: number): boolean {
  if (typeof claims !== "object" || claims === null) return false;
  const amr = (claims as { amr?: unknown }).amr;
  if (!Array.isArray(amr)) return false;
  return amr.some((entry: unknown) => {
    if (typeof entry !== "object" || entry === null) return false;
    const { method, timestamp } = entry as { method?: unknown; timestamp?: unknown };
    return (
      method === "recovery" &&
      typeof timestamp === "number" &&
      Number.isFinite(timestamp) &&
      nowMs / 1000 - timestamp <= RECOVERY_MAX_AGE_S
    );
  });
}

// What the reset form shows after an attempt. The password is never in the state.
export type ResetErrorKey =
  | "passwordRequired"
  | "weakPassword"
  | "passwordTooLong"
  | "samePassword"
  | "rateLimited"
  | "resetUnavailable"
  | "resetGeneric";

export type ResetPasswordState = { done: boolean; error: ResetErrorKey | null };

// What an error from `updateUser` means: a message key, or "link" (the session is not usable any
// more, so the person asks for a new link). The code is read before the status:
// `reauthentication_needed` is a 401 and must not be taken for a lost session.
export function resetFailure(error: unknown): ResetErrorKey | "link" {
  if (error instanceof AuthTimeoutError) return "resetUnavailable";
  if (!isAuthError(error)) return "resetGeneric";
  if (error.name === "AuthSessionMissingError") return "link";
  switch (error.code) {
    case "same_password":
      return "samePassword";
    case "weak_password":
      return "weakPassword";
    case "over_request_rate_limit":
      return "rateLimited";
    case "session_not_found":
    case "bad_jwt":
      return "link";
    case "reauthentication_needed":
      return "resetGeneric";
  }
  if (error.status === 429) return "rateLimited";
  if (isAuthOutage(error)) return "resetUnavailable";
  if (error.status === 401 || error.status === 403) return "link";
  return "resetGeneric";
}
