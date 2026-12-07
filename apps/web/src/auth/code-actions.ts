"use server";

import { redirect } from "../i18n/navigation";
import { codeRequestAnswer, codeVerifyFailure } from "./code-answers";
import { cleanCode, isPastExpiry, type CodeRequestState, type CodeVerifyState } from "./code";
import { checkEmail, localeOf } from "./form-input";
import { safeNextPath } from "./next-path";
import { RESET_FLOOR_MS, waitUntil } from "./recovery";
import { describeAuthError } from "./supabase-client";
import { authKnownDown, createCodeRequestClient, createExchangeClient } from "./supabase-server";

// Auth's own answers for an expected outcome: an address with no account, and one mail a minute per
// account. They are not worth a log line on every typo or double click.
const QUIET = new Set(["otp_disabled", "over_email_send_rate_limit"]);

function isQuiet(failure: unknown): boolean {
  return (
    typeof failure === "object" &&
    failure !== null &&
    QUIET.has((failure as { code?: string }).code ?? "")
  );
}

// Asks Auth to email a sign-in code (T214). The answer must not tell whether the address has an
// account, in its text, its cookies or its time (account enumeration), by the rules of
// `requestPasswordResetAction`:
// - the text: every outcome that could depend on the account is the same "sent" state (see
//   `codeRequestAnswer`). `shouldCreateUser: false`: a code signs in, it never makes an account, so an
//   unknown address gets Auth's `otp_disabled` and no mail;
// - the cookies: the client writes none and hides the session (see `createCodeRequestClient`);
// - the time: every path that called Auth answers no sooner than `RESET_FLOOR_MS` after it started.
// Paths that never call Auth (a bad address, no configuration, Auth known to be down) answer at once.
//
// No redirect URL is sent: the email holds only the code, there is no link. `sentAt` goes back to the
// code step so a later refusal can say "expired". Nothing is logged but the error's name, code and
// status, never the address.
export async function requestCodeAction(
  _previous: CodeRequestState,
  formData: FormData,
): Promise<CodeRequestState> {
  const started = Date.now();
  const { email, problem } = checkEmail(formData.get("email"));
  if (problem) return { email, sent: false, sentAt: null, error: problem };

  const client = await createCodeRequestClient();
  if (!client || (await authKnownDown())) {
    return { email, sent: false, sentAt: null, error: "codeUnavailable" };
  }

  let failure: unknown;
  try {
    ({ error: failure } = await client.supabase.auth.signInWithOtp({
      email,
      options: { shouldCreateUser: false },
    }));
  } catch (error) {
    failure = error;
  }
  const error = failure ? codeRequestAnswer(failure, client.timedOut()) : null;
  if (failure && !isQuiet(failure)) {
    console.error(`[web] code request: ${describeAuthError(failure)}`);
  }

  await waitUntil(started + RESET_FLOOR_MS);
  return error
    ? { email, sent: false, sentAt: null, error }
    : { email, sent: true, sentAt: started, error: null };
}

// Signs in with the emailed code (T214). The form's checks are made again here: the address, and the
// code, which is cleaned of spaces and dashes and must then be exactly 6 ASCII digits, else
// `codeFormat` and no request to Auth.
//
// Auth answers every refusal alike (a wrong, used, replaced or expired code, another address's code,
// an address with no account), so there is one message, `codeWrong`, and `codeExpired` when the code
// step's `sentAt` (a hidden field) is past `otp_expiry`: only the wording depends on it. A refusal
// takes the same floor as the request, so its time says nothing either.
//
// On success the exchange client leaves exactly the new session in the jar (whoever was signed in
// before, split or unsplit cookie) and no verifier cookie, then the person goes to the checked
// `next`. Auth's `/verify` needs no verifier for a code, so a request made by another browser's
// verifier, or by none, works the same. Nothing is logged but the error's name, code and status; a
// plain refusal is not logged.
export async function verifyCodeAction(
  _previous: CodeVerifyState,
  formData: FormData,
): Promise<CodeVerifyState> {
  const started = Date.now();
  const { email, problem } = checkEmail(formData.get("email"));
  if (problem) return { email, error: problem };
  const token = cleanCode(formData.get("code"));
  if (token === null) return { email, error: "codeFormat" };

  const client = await createExchangeClient();
  if (!client || (await authKnownDown())) return { email, error: "codeUnavailable" };

  let failure: unknown;
  let signedIn = false;
  try {
    const { data, error } = await client.supabase.auth.verifyOtp({ email, token, type: "email" });
    failure = error;
    signedIn = data?.session != null;
  } catch (error) {
    failure = error;
  }
  if (!failure && !signedIn) {
    // Auth said yes and sent no session: not a case that should happen.
    console.error("[web] code verification returned no session");
    await waitUntil(started + RESET_FLOOR_MS);
    return { email, error: "codeUnavailable" };
  }
  if (failure) {
    const key = codeVerifyFailure(failure, isPastExpiry(formData.get("sentAt"), Date.now()));
    if (key !== "codeWrong" && key !== "codeExpired") {
      console.error(`[web] code verification: ${describeAuthError(failure)}`);
    }
    await waitUntil(started + RESET_FLOOR_MS);
    return { email, error: key };
  }

  client.leaveOnlyTheNewSession();
  // Outside the try: `redirect` works by throwing.
  return redirect({ href: safeNextPath(formData.get("next")), locale: localeOf(formData) });
}
