import { isAuthError } from "@supabase/supabase-js";
import { AuthTimeoutError } from "./auth-timeout";
import { answerFor } from "./recovery";
import { isAuthOutage } from "./supabase-client";

// Sign-in with an emailed code (T214). Pure helpers; the actions are in `code-actions.ts`.

// The values of `auth.email` in `supabase/config.jsonc` that the web depends on. `otp-config.test.ts`
// pins them to the config.
export const CODE_LENGTH = 6;
// How long a code works (`otp_expiry`): only the wording of a refusal depends on it.
export const CODE_EXPIRY_S = 600;
// The shortest time between two mails to one account (`max_frequency`): the resend button's countdown.
export const CODE_RESEND_S = 60;

export type CodeRequestErrorKey =
  "emailRequired" | "emailInvalid" | "rateLimited" | "codeUnavailable";

// What the address step shows after an attempt. `sent` is the same for every well-formed address and
// for every Auth answer that can depend on the account. `sentAt` (milliseconds) is when the request
// started: the code step carries it back so a refusal can say "expired" (see `isPastExpiry`).
export type CodeRequestState = {
  email: string;
  sent: boolean;
  sentAt: number | null;
  error: CodeRequestErrorKey | null;
};

export type CodeVerifyErrorKey =
  | "emailRequired"
  | "emailInvalid"
  | "codeFormat"
  | "codeWrong"
  | "codeExpired"
  | "rateLimited"
  | "codeUnavailable";

// What the code step shows after an attempt. The code is never sent back.
export type CodeVerifyState = { email: string; error: CodeVerifyErrorKey | null };

// A pasted code may hold spaces, dashes ("123 456", "123-456") and the invisible direction marks that
// copying from a right-to-left page can add (`Cf`). After that it must be exactly `CODE_LENGTH` ASCII
// digits, or null. Whatever Auth would answer for a bad shape is not asked.
const IGNORED = /[\s\p{Pd}\p{Cf}]/gu;
const DIGITS = new RegExp(`^[0-9]{${CODE_LENGTH}}$`);

export function cleanCode(raw: unknown): string | null {
  if (typeof raw !== "string") return null;
  const code = raw.replace(IGNORED, "");
  return DIGITS.test(code) ? code : null;
}

// True when `sentAt` (the form's hidden field: a whole number of milliseconds) is more than
// `CODE_EXPIRY_S` before `nowMs`. The field comes from the browser, so a forged value can only change
// which of two refusals is worded: anything unusable is "not past", the plain wrong-code message.
export function isPastExpiry(sentAt: unknown, nowMs: number): boolean {
  if (typeof sentAt !== "string" || !/^[1-9][0-9]{0,15}$/.test(sentAt)) return false;
  return nowMs - Number(sentAt) > CODE_EXPIRY_S * 1000;
}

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
