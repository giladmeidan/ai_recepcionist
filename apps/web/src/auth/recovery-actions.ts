"use server";

import { headers } from "next/headers";
import { checkEmail, localeOf } from "./form-input";
import {
  answerFor,
  recoveryRedirectUrl,
  requestOrigin,
  RESET_FLOOR_MS,
  waitUntil,
  type ForgotPasswordState,
} from "./recovery";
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
