import { isAuthError } from "@supabase/supabase-js";
import { AuthTimeoutError } from "./auth-timeout";
import type { CodeRequestErrorKey, CodeVerifyErrorKey } from "./code";
import { answerFor } from "./recovery";
import { isAuthOutage } from "./supabase-client";

// What Auth's answers to a code request and a code verification mean for the person (T214).

// What an error from `/otp` means for the person, or null for "show the sent answer": the rules of
// the password-reset request (`answerFor`). Auth answers an address with no account `otp_disabled`
// (422, "Signups not allowed for otp") because the request says `create_user: false`; that and the
// per-account send limit (`over_email_send_rate_limit`, one mail a minute) can only come from the
// account lookup, so they are the sent answer. Only the IP limit, the format check and an Auth that
// cannot be reached say something else.
export function codeRequestAnswer(error: unknown, timedOut: boolean): CodeRequestErrorKey | null {
  const key = answerFor(error, timedOut);
  return key === "resetUnavailable" ? "codeUnavailable" : key;
}

// What a refused `verifyOtp` means. Auth answers a wrong, used, replaced or expired code, another
// address's code and an address with no account with the same 403 `otp_expired` ("Token has expired
// or is invalid"), so there is one message for all of them, and `expired` (the step's send time is
// past `otp_expiry`) only picks its wording. The IP limit and an Auth that is down say something else.
export function codeVerifyFailure(error: unknown, expired: boolean): CodeVerifyErrorKey {
  if (error instanceof AuthTimeoutError) return "codeUnavailable";
  if (!isAuthError(error)) return "codeUnavailable";
  if (error.code === "over_request_rate_limit" || error.status === 429) return "rateLimited";
  if (isAuthOutage(error)) return "codeUnavailable";
  return expired ? "codeExpired" : "codeWrong";
}
