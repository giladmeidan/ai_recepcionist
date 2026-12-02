"use server";

import { headers } from "next/headers";
import { withDeadline } from "./auth-timeout";
import { checkEmail, localeOf } from "./form-input";
import { MAX_PASSWORD_BYTES, MIN_PASSWORD_LENGTH } from "./password-rules";
import {
  answerFor,
  recoveryRedirectUrl,
  requestOrigin,
  resetFailure,
  RESET_FLOOR_MS,
  waitUntil,
  type ForgotPasswordState,
  type ResetPasswordState,
} from "./recovery";
import { AuthUnavailableError, redirectToForgotPassword, requireRecoverySession } from "./session";
import { describeAuthError } from "./supabase-client";
import { authKnownDown, createRecoveryClient } from "./supabase-server";

// Asks Auth to email a reset link. The answer must not tell whether the email has an account, in
// its text, its cookies or its time (account enumeration):
// - the text: every outcome that could depend on the account is the same "sent" state (see
//   `answerFor`);
// - the cookies: see `createRecoveryClient`;
// - the time: every path that called Auth answers no sooner than `RESET_FLOOR_MS` after it started.
// Paths that never call Auth (a bad email, no configuration, no usable `Origin`) answer at once.
//
// Auth's `/recover` can be called directly (Kong does not check the key on `/auth/v1/*`), so this
// is defence in depth, not the only barrier: sign-up already says whether an email is taken, and
// the residuals are in the T029 brief.
//
// The link returns to the page's own origin, taken from the `Origin` header: Next compares it with
// `Host` for server actions before this runs, and Auth checks the URL against its allow-list again.
// No service-role key is used here, and nothing is logged but the error's name, code and status.
export async function requestPasswordResetAction(
  _previous: ForgotPasswordState,
  formData: FormData,
): Promise<ForgotPasswordState> {
  const started = Date.now();
  const { email, problem } = checkEmail(formData.get("email"));
  if (problem) return { email, sent: false, error: problem };

  const origin = requestOrigin((await headers()).get("origin"));
  const client = await createRecoveryClient();
  if (!client || !origin || (await authKnownDown())) {
    return { email, sent: false, error: "resetUnavailable" };
  }

  let failure: unknown;
  try {
    ({ error: failure } = await client.supabase.auth.resetPasswordForEmail(email, {
      redirectTo: recoveryRedirectUrl(origin, localeOf(formData)),
    }));
  } catch (error) {
    failure = error;
  }
  const error = failure ? answerFor(failure, client.timedOut()) : null;
  if (failure) console.error(`[web] password reset request: ${describeAuthError(failure)}`);

  await waitUntil(started + RESET_FLOOR_MS);
  return error ? { email, sent: false, error } : { email, sent: true, error: null };
}

// Saves the new password (T092). The person arrived by the emailed link, which signed them in with a
// recovery session; Auth lets that session set a password without the old one.
//
// The gate comes first: `requireRecoverySession` accepts only a recovery session less than an hour old (counted from the callback's exchange)
// (`hasFreshRecovery`), so a normal sign-in cannot use this to change a password it does not know. A
// session that is not that sends the person to ask for a new link. This is a stricter gate in front
// of Auth, not authorization: Auth decides whether the password changes. When Auth cannot be asked
// (down, slow, not configured) the state is `resetUnavailable`, never an exception to the browser.
//
// The form's checks are made again here, and the password is never trimmed (spaces may be part of
// it) and never in the returned state. The minimum is the sign-up one (`auth.minimum_password_length`
// in `supabase/config.jsonc`), and 72 bytes is Auth's bcrypt limit.
//
// After a change Auth ends every other session of the account (a refresh then fails there) and sends
// no extra email; this session stays signed in. The request to Auth is bounded by the usual 4 s
// deadline, and a save that timed out may still have gone through: trying again then gives
// `samePassword`. A failure logs one line (name, code, status), never the password or the email.
export async function updatePasswordAction(
  _previous: ResetPasswordState,
  formData: FormData,
): Promise<ResetPasswordState> {
  const locale = localeOf(formData);

  let supabase;
  let claims;
  try {
    ({ supabase, claims } = await requireRecoverySession(locale));
  } catch (error) {
    if (error instanceof AuthUnavailableError) return { done: false, error: "resetUnavailable" };
    throw error; // a redirect, which works by throwing
  }

  // The form names the account it was shown for (`account`, the verified `sub` the page put in a
  // hidden field). If the session in the jar is another account's, the person sees one account on the
  // page and would change another's password: two tabs, each opened from a different person's link,
  // share one jar and the last link wins. So the field may only narrow what is allowed: it must be
  // there once and equal to the session's own `sub`, or the save is refused and nothing is sent to
  // Auth. It never chooses the account; Auth changes the password of the session's user. (T092 fix
  // pass, R1 and S2.)
  const accounts = formData.getAll("account");
  if (accounts.length !== 1 || typeof claims.sub !== "string" || accounts[0] !== claims.sub) {
    return redirectToForgotPassword(locale);
  }

  const raw = formData.get("password");
  const password = typeof raw === "string" ? raw : "";
  if (password === "") return { done: false, error: "passwordRequired" };
  if (password.length < MIN_PASSWORD_LENGTH) return { done: false, error: "weakPassword" };
  if (new TextEncoder().encode(password).length > MAX_PASSWORD_BYTES) {
    return { done: false, error: "passwordTooLong" };
  }

  let failure: unknown;
  try {
    ({ error: failure } = await withDeadline(supabase.auth.updateUser({ password })));
  } catch (error) {
    failure = error;
  }
  if (!failure) return { done: true, error: null };

  const outcome = resetFailure(failure);
  if (outcome === "link") return redirectToForgotPassword(locale);
  if (outcome === "resetUnavailable" || outcome === "resetGeneric") {
    console.error(`[web] password update: ${describeAuthError(failure)}`);
  }
  return { done: false, error: outcome };
}
