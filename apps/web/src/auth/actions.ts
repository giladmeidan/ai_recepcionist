"use server";

import { cookies } from "next/headers";
import { isAuthError, isAuthRetryableFetchError } from "@supabase/supabase-js";
import { hasLocale } from "next-intl";
import { redirect } from "../i18n/navigation";
import { routing } from "../i18n/routing";
import { safeNextPath } from "./next-path";
import { describeAuthError } from "./supabase-client";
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

// What the form shows after an attempt. The password is never sent back.
export type SignInState = { email: string; error: SignInErrorKey | null };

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
function checkInput(formData: FormData): {
  email: string;
  password: string;
  problem?: SignInErrorKey;
} {
  const rawEmail = formData.get("email");
  const rawPassword = formData.get("password");
  const email = typeof rawEmail === "string" ? rawEmail.trim() : "";
  // Not trimmed: spaces may be part of a password. No minimum length: an account made under an
  // older, looser rule must still be able to sign in.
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
  _previous: SignInState,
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
