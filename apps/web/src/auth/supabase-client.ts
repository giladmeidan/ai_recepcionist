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

// What a caller can learn about its calls to Auth (the password-reset request uses both). Each hook
// gets the URL of the call, so a caller can tell `/recover` from a `/token` refresh that auth-js
// makes first when the session cookie has expired.
export type FetchHooks = {
  /** Called as each request to Auth starts, before it is sent. */
  onRequest?: (url: string) => void;
  /** Called when a request failed because it hit the deadline in auth-timeout.ts. */
  onTimeout?: (url: string) => void;
};

function urlOf(input: Parameters<typeof fetch>[0]): string {
  return input instanceof Request ? input.url : String(input);
}

// The deadline fetch, told about each call. auth-js turns any failed `fetch` into an
// `AuthRetryableFetchError` (status 0), so the timeout is noted here, where it is still a
// `TimeoutError`.
function noteCalls(base: typeof fetch, hooks: FetchHooks): typeof fetch {
  return async (input, init) => {
    const url = urlOf(input);
    hooks.onRequest?.(url);
    try {
      return await base(input, init);
    } catch (error) {
      if ((error as { name?: unknown } | null)?.name === "TimeoutError") hooks.onTimeout?.(url);
      throw error;
    }
  };
}

// One client per request, never shared: it holds the request's cookies. Null when Supabase is not
// configured (the missing variable has been logged by name).
//
// `experimental.appendPkceFlowIdToRedirects` makes auth-js add `sb_flow_id=<id>` to the redirect URL
// of a call that sends one (`resetPasswordForEmail`), so the callback can find the verifier of that
// flow among several pending ones. Sign-up and sign-in send no redirect URL, so nothing changes
// for them.
export function createSessionClient(cookies: CookieMethodsServer, hooks?: FetchHooks) {
  const config = getSupabaseConfig();
  if (!config) return null;
  const timeoutFetch = createTimeoutFetch();
  return createServerClient(config.url, config.publishableKey, {
    cookieOptions: SESSION_COOKIE_OPTIONS,
    cookies,
    auth: { experimental: { appendPkceFlowIdToRedirects: true } },
    // Every call to Auth has a deadline: see auth-timeout.ts.
    global: { fetch: hooks ? noteCalls(timeoutFetch, hooks) : timeoutFetch },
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
