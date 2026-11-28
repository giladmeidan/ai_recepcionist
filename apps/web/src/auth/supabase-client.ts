import "server-only";
import { createServerClient, type CookieMethodsServer } from "@supabase/ssr";
import { isAuthError, isAuthRetryableFetchError, type AuthError } from "@supabase/supabase-js";
import { getSupabaseConfig } from "../config/server-env";
import { AuthTimeoutError, createTimeoutFetch } from "./auth-timeout";

// The session cookie is `HttpOnly` so a script in the page cannot read it. There is no browser
// Supabase client in this app on purpose: sign-in, sign-out and the session check all run on the
// server, so nothing from Supabase reaches the browser bundle. `@supabase/ssr` merges these over
// its defaults (`httpOnly: false`, `sameSite: "lax"`, `path: "/"`, `maxAge` 400 days).
export const SESSION_COOKIE_OPTIONS = { httpOnly: true, sameSite: "lax", path: "/" } as const;

// One client per request, never shared: it holds the request's cookies. Null when Supabase is not
// configured (the missing variable has been logged by name).
export function createSessionClient(cookies: CookieMethodsServer) {
  const config = getSupabaseConfig();
  if (!config) return null;
  return createServerClient(config.url, config.publishableKey, {
    cookieOptions: SESSION_COOKIE_OPTIONS,
    cookies,
    // Every call to Auth has a deadline: see auth-timeout.ts.
    global: { fetch: createTimeoutFetch() },
  });
}

// What a log line may say about a failure: the error's name, code and status. Never its message,
// which can echo input, and never a token or a cookie.
export function describeAuthError(error: unknown): string {
  if (isAuthError(error)) {
    return `${error.name} code=${error.code ?? "-"} status=${error.status ?? "-"}`;
  }
  return error instanceof Error ? error.name : "unknown";
}

// Auth is down or too slow, not "this token is bad": a failed fetch, a 5xx, or no answer in time.
export function isAuthOutage(error: unknown): boolean {
  if (error instanceof AuthTimeoutError) return true;
  if (!isAuthError(error)) return false;
  return (
    isAuthRetryableFetchError(error) ||
    ((error as AuthError).status !== undefined && (error as AuthError).status! >= 500)
  );
}
