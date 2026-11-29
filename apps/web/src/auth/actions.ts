"use server";

import { cookies } from "next/headers";
import { isAuthError, isAuthRetryableFetchError } from "@supabase/supabase-js";
import { hasLocale } from "next-intl";
import { redirect } from "../i18n/navigation";
import { routing } from "../i18n/routing";
import { safeNextPath } from "./next-path";
import { MAX_PASSWORD_BYTES, MIN_PASSWORD_LENGTH } from "./password-rules";
import { describeAuthError, isAuthOutage } from "./supabase-client";
import { authKnownDown, createSupabaseServerClient } from "./supabase-server";

// A key of the `AuthErrors` message group. The mapping holds keys, never text (the lint rule does
// not read `.ts` files), and the form looks the text up in the page's locale.
export type SignInErrorKey =
  | "invalidCredentials"
  | "emailRequired"
  | "emailInvalid"
  | "passwordRequired"
  | "rateLimited"
  | "unavailable"
  | "generic";

// The keys sign-up uses. The messages that say "sign-in" are not reused on the sign-up page, so
// the two "unavailable" and "generic" answers have their own keys.
export type SignUpErrorKey =
  | "emailRequired"
  | "emailInvalid"
  | "passwordRequired"
  | "emailTaken"
  | "weakPassword"
  | "passwordTooLong"
  | "rateLimited"
  | "signUpUnavailable"
  | "signUpGeneric";

// What the form shows after an attempt. The password is never sent back.
export type SignInState = { email: string; error: SignInErrorKey | null };
export type SignUpState = { email: string; error: SignUpErrorKey | null };
// What either form holds. The actions take it (and ignore it) so one form component can run both.
export type AuthFormState = { email: string; error: SignInErrorKey | SignUpErrorKey | null };

// Codes that would tell a stranger whether an email has an account. They get the same message as a
// wrong password.
const SAME_AS_WRONG_PASSWORD = new Set([
  "invalid_credentials",
  "email_not_confirmed",
  "user_not_found",
  "user_banned",
]);

function errorKey(error: unknown): SignInErrorKey {
  if (!isAuthError(error)) return "generic";
  if (error.code !== undefined && SAME_AS_WRONG_PASSWORD.has(error.code))
    return "invalidCredentials";
  if (error.code === "over_request_rate_limit" || error.status === 429) return "rateLimited";
  if (isAuthRetryableFetchError(error) || (error.status !== undefined && error.status >= 500)) {
    return "unavailable";
  }
  return "generic";
}

const MAX_EMAIL_LENGTH = 254;

// The server checks again whatever the browser checked: a form value can be anything, a `File`
// included. Returns the email to show back, and the first problem if there is one.
// Sign-in has no minimum password length (an account made under an older, looser rule must still be
// able to sign in); sign-up adds its own check after this one.
function checkInput(formData: FormData): {
  email: string;
  password: string;
  problem?: "emailRequired" | "emailInvalid" | "passwordRequired";
} {
  const rawEmail = formData.get("email");
  const rawPassword = formData.get("password");
  const email = typeof rawEmail === "string" ? rawEmail.trim() : "";
  // Not trimmed: spaces may be part of a password.
  const password = typeof rawPassword === "string" ? rawPassword : "";

  if (email === "") return { email, password, problem: "emailRequired" };
  const parts = email.split("@");
  const wellFormed = parts.length === 2 && parts[0] !== "" && parts[1] !== "";
  if (!wellFormed || email.length > MAX_EMAIL_LENGTH)
    return { email, password, problem: "emailInvalid" };
  if (password === "") return { email, password, problem: "passwordRequired" };
  return { email, password };
}

// The locale the form was rendered in. It only picks the language of the redirect, so a forged
// value is harmless; anything unknown is Hebrew.
function localeOf(formData: FormData) {
  const value = formData.get("locale");
  return hasLocale(routing.locales, value) ? value : routing.defaultLocale;
}

// Sign-in runs on the server: the session cookie is set here, `HttpOnly`, and no Supabase code or
// key reaches the browser. Next compares the `Origin` header with the host for server actions, so a
// form posted from another site is refused before this runs.
export async function signInAction(
  _previous: AuthFormState,
  formData: FormData,
): Promise<SignInState> {
  const { email, password, problem } = checkInput(formData);
  if (problem) return { email, error: problem };

  const supabase = await createSupabaseServerClient();
  if (!supabase || (await authKnownDown())) return { email, error: "unavailable" };

  let failure: unknown;
  try {
    ({ error: failure } = await supabase.auth.signInWithPassword({ email, password }));
  } catch (error) {
    failure = error;
  }
  if (failure) {
    const key = errorKey(failure);
    if (key === "generic" || key === "unavailable") {
      console.error(`[web] sign-in failed: ${describeAuthError(failure)}`);
    }
    return { email, error: key };
  }

  // Outside the try: `redirect` works by throwing.
  return redirect({ href: safeNextPath(formData.get("next")), locale: localeOf(formData) });
}

// What a sign-up error looks like to the person: a key, never Auth's text. A taken email is said
// plainly: Auth answers the same to anyone who posts to `/auth/v1/signup` (Kong does not check the
// key there), so hiding it here would gain nothing and leave an owner with an account without a
// next step.
function signUpErrorKey(error: unknown): SignUpErrorKey {
  if (isAuthError(error)) {
    // Auth's own answer for a password over 72 bytes (the action checks before it asks, so this is
    // the backstop). Narrow on purpose: any other `validation_failed` stays generic.
    if (error.code === "validation_failed" && /password.*\blonger\b/i.test(error.message)) {
      return "passwordTooLong";
    }
    switch (error.code) {
      case "user_already_exists":
      case "email_exists":
        return "emailTaken";
      case "weak_password":
        return "weakPassword";
      case "email_address_invalid":
        return "emailInvalid";
      case "over_request_rate_limit":
      case "over_email_send_rate_limit":
        return "rateLimited";
    }
    if (error.status === 429) return "rateLimited";
  }
  return isAuthOutage(error) ? "signUpUnavailable" : "signUpGeneric";
}

// Sign-up runs on the server for the same reasons as sign-in. With email confirmations off (as
// locally) Auth answers with a session, which `@supabase/ssr` writes as the session cookie (through
// `setAll`, `HttpOnly`), so the new owner is signed in at once. No `options`: no redirect URL and no
// `user_metadata`. The minimum length is checked here, before Auth: the form's `noValidate` means
// the browser does not stop a short password.
export async function signUpAction(
  _previous: AuthFormState,
  formData: FormData,
): Promise<SignUpState> {
  const { email, password, problem } = checkInput(formData);
  if (problem) return { email, error: problem };
  if (password.length < MIN_PASSWORD_LENGTH) return { email, error: "weakPassword" };
  if (new TextEncoder().encode(password).length > MAX_PASSWORD_BYTES) {
    return { email, error: "passwordTooLong" };
  }

  const supabase = await createSupabaseServerClient();
  if (!supabase || (await authKnownDown())) return { email, error: "signUpUnavailable" };

  let failure: unknown;
  let signedIn = false;
  try {
    const { data, error } = await supabase.auth.signUp({ email, password });
    failure = error;
    signedIn = data?.session != null;
  } catch (error) {
    failure = error;
  }
  if (failure) {
    const key = signUpErrorKey(failure);
    if (key === "signUpGeneric" || key === "signUpUnavailable") {
      console.error(`[web] sign-up failed: ${describeAuthError(failure)}`);
    }
    return { email, error: key };
  }
  if (!signedIn) {
    // Only when confirmations are turned on: the account exists but there is no session. There is
    // no "check your email" screen yet, so this is an error for now.
    console.error("[web] sign-up returned no session");
    return { email, error: "signUpGeneric" };
  }

  // Outside the try: `redirect` works by throwing.
  return redirect({ href: safeNextPath(formData.get("next")), locale: localeOf(formData) });
}

const AUTH_COOKIE = /^sb-.+-auth-token(\.\d+)?$/;

// Sign-out is for this browser only (`scope: "local"`): the session is removed before Auth is
// called, so it works while Auth is down. The default, `global`, would fail and keep the user signed
// in when Auth is unreachable. It needs no session, so it does not call `requireUser`.
export async function signOutAction(formData: FormData): Promise<void> {
  const locale = localeOf(formData);
  const supabase = await createSupabaseServerClient();
  if (supabase) {
    try {
      await supabase.auth.signOut({ scope: "local" });
    } catch (error) {
      console.error(`[web] sign-out: ${describeAuthError(error)}`);
    }
  } else {
    // No Supabase configuration, so no client to remove the session: clear the cookies by name.
    const store = await cookies();
    for (const { name } of store.getAll()) if (AUTH_COOKIE.test(name)) store.delete(name);
  }
  return redirect({ href: "/sign-in", locale });
}
