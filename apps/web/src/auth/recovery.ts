import { isAuthError, isAuthRetryableFetchError } from "@supabase/supabase-js";
import type { AppLocale } from "../i18n/locale";
import { getPathname } from "../i18n/navigation";
import { AuthTimeoutError } from "./auth-timeout";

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
// failed never reached it. The account-level limit (`over_email_send_rate_limit`, one recovery
// email per account per second), a 500 from the mail send, a timeout after the request left and any
// other code can only come from an account that exists, so they get the sent answer.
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
