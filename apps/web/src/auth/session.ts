import { cache } from "react";
import {
  isAuthError,
  isAuthRetryableFetchError,
  type AuthError,
  type JwtPayload,
} from "@supabase/supabase-js";
import type { AppLocale } from "../i18n/locale";
import { redirect } from "../i18n/navigation";
import { describeAuthError } from "./supabase-client";
import { createSupabaseServerClient } from "./supabase-server";

// Thrown when the session cannot be checked because Auth (or its configuration) is unavailable.
// A page shows its error state for it. It must not look like a sign-out, so it is not a redirect.
export class AuthUnavailableError extends Error {
  override name = "AuthUnavailableError";
}

export type Session = { claims: JwtPayload; accessToken: string };

export function redirectToSignIn(locale: AppLocale, path: string): never {
  return redirect({ href: { pathname: "/sign-in", query: { next: path } }, locale });
}

// Auth is down, not "this token is bad": a failed fetch or a 5xx answer.
function isOutage(error: AuthError): boolean {
  return isAuthRetryableFetchError(error) || (error.status !== undefined && error.status >= 500);
}

// The server-side session check. Every page and server action that acts for a signed-in user calls
// it; the proxy does not decide anything. It asks `getClaims()` (the token's signature is checked,
// never `getSession()`'s unverified cookie) and fails closed: anything that is not a clear "valid"
// or a clear "Auth is down" counts as "not signed in".
//
// `getSession()` is called once, after `getClaims()` passed, only to get the access token to
// forward to the API, which checks it again. It is the one `getSession()` call in this app.
async function checkSession(locale: AppLocale, path: string): Promise<Session> {
  const supabase = await createSupabaseServerClient();
  if (!supabase) throw new AuthUnavailableError("Supabase is not configured");

  let claims: JwtPayload | undefined;
  try {
    const { data, error } = await supabase.auth.getClaims();
    if (error) {
      if (isOutage(error)) throw new AuthUnavailableError(describeAuthError(error));
      console.error(`[web] session check failed: ${describeAuthError(error)}`);
    }
    claims = data?.claims;
  } catch (error) {
    if (error instanceof AuthUnavailableError) throw error;
    if (isAuthError(error) && isOutage(error))
      throw new AuthUnavailableError(describeAuthError(error));
    // For example `getAlgorithm` throws a plain Error for an `alg` it does not support.
    console.error(`[web] session check threw: ${describeAuthError(error)}`);
  }
  if (!claims) return redirectToSignIn(locale, path);

  const { data } = await supabase.auth.getSession();
  const accessToken = data.session?.access_token;
  if (!accessToken) return redirectToSignIn(locale, path);
  return { claims, accessToken };
}

// Cached for the duration of one request (React `cache`), so a layout and the page under it that
// both call it check once. Outside a server render (the unit tests) it does not cache.
export const requireUser = cache(checkSession);
