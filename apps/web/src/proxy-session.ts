import type { NextRequest, NextResponse } from "next/server";
import { AUTH_DOWN_HEADER, withDeadline } from "./auth/auth-timeout";
import { createSessionClient, describeAuthError, isAuthOutage } from "./auth/supabase-client";

// The cache headers `@supabase/ssr` passes with the cookies it sets: a response that sets a
// session cookie must not be cached, or one user's session could be served to another.
const CACHE_HEADERS = new Set(["cache-control", "expires", "pragma"]);

type PendingCookie = { name: string; value: string; options: object };

// Copies what the refresh set onto the response next-intl returned (a rewrite, a `next` or a
// redirect: every kind needs it, or the browser keeps a refresh token that has been used).
export type CarryCookies = (response: NextResponse) => NextResponse;

const nothingToCarry: CarryCookies = (response) => response;

// Asks Supabase to check the session cookie on `request` and refresh it when it is about to
// expire. A refreshed session is written to `request.cookies` (which rewrites the request's
// `cookie` header, so next-intl forwards it to the page) and remembered for the response.
//
// This never throws and never decides anything: if the check fails for any reason it is logged
// (the error's name and code only, never a token or cookie) and the request carries on unchanged.
export async function refreshSession(request: NextRequest): Promise<CarryCookies> {
  const pending: PendingCookie[] = [];
  const cacheHeaders: Record<string, string> = {};

  try {
    const supabase = createSessionClient({
      getAll: () => request.cookies.getAll(),
      setAll(cookies, headers) {
        for (const { name, value } of cookies) request.cookies.set(name, value);
        pending.push(...cookies);
        Object.assign(cacheHeaders, headers);
      },
    });
    if (!supabase) return nothingToCarry;

    const { error } = await withDeadline(supabase.auth.getClaims());
    if (error) {
      console.error(`[web] session refresh: ${describeAuthError(error)}`);
      if (isAuthOutage(error)) request.headers.set(AUTH_DOWN_HEADER, "1");
    }
  } catch (error) {
    console.error(`[web] session refresh threw: ${describeAuthError(error)}`);
    // Tell the page, which would otherwise wait for the same answer again.
    if (isAuthOutage(error)) request.headers.set(AUTH_DOWN_HEADER, "1");
  }

  if (pending.length === 0 && Object.keys(cacheHeaders).length === 0) return nothingToCarry;
  return (response) => {
    for (const { name, value, options } of pending) response.cookies.set(name, value, options);
    for (const [name, value] of Object.entries(cacheHeaders)) {
      if (CACHE_HEADERS.has(name.toLowerCase())) response.headers.set(name, value);
    }
    return response;
  };
}
