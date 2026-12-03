import "server-only";
import { cache } from "react";
import type { JwtPayload } from "@supabase/supabase-js";
import type { AppLocale } from "../i18n/locale";
import { redirect } from "../i18n/navigation";
import { withDeadline } from "./auth-timeout";
import { hasFreshRecovery } from "./recovery";
import { describeAuthError, isAuthOutage } from "./supabase-client";
import { authKnownDown, createSupabaseServerClient } from "./supabase-server";

// Thrown when the session cannot be checked because Auth (or its configuration) is unavailable.
// A page shows its error state for it. It must not look like a sign-out, so it is not a redirect.
export class AuthUnavailableError extends Error {
  override name = "AuthUnavailableError";
}

export type Session = { claims: JwtPayload; accessToken: string };

export function redirectToSignIn(locale: AppLocale, path: string): never {
  return redirect({ href: { pathname: "/sign-in", query: { next: path } }, locale });
}

type ServerClient = NonNullable<Awaited<ReturnType<typeof createSupabaseServerClient>>>;

// The client for a session check, or `AuthUnavailableError` when there is none to ask: no Supabase
// configuration, or the proxy already found Auth down in this request.
async function openClient(): Promise<ServerClient> {
  const supabase = await createSupabaseServerClient();
  if (!supabase) throw new AuthUnavailableError("Supabase is not configured");
  if (await authKnownDown()) throw new AuthUnavailableError("the proxy found Auth down");
  return supabase;
}

// The reading part of every session check: the verified claims and the access token, or null for
// "not signed in". It asks `getClaims()` (the token's signature is checked, never `getSession()`'s
// unverified cookie) and fails closed: anything that is not a clear "valid" or a clear "Auth is
// down" is null.
//
// `getSession()` is called once, after `getClaims()` passed, only to get the access token to
// forward to the API, which checks it again. It is the one `getSession()` call in this app.
async function readSession(supabase: ServerClient): Promise<Session | null> {
  let claims: JwtPayload | undefined;
  let acceptable = false;
  try {
    const { data, error } = await withDeadline(supabase.auth.getClaims());
    if (error) {
      if (isAuthOutage(error)) throw new AuthUnavailableError(describeAuthError(error));
      console.error(`[web] session check failed: ${describeAuthError(error)}`);
    }
    claims = data?.claims;
    // The same rule as the API: ES256 with a key id. For a token with no `kid` or an HS algorithm
    // `getClaims()` asks Auth (`getUser()`), and local Auth still accepts HS256 tokens signed with
    // the CLI's public secret. The API refuses those, so the web must not treat them as signed in.
    acceptable = data?.header.alg === "ES256" && Boolean(data.header.kid);
    if (claims && !acceptable) {
      console.error(`[web] session check: token refused (alg=${String(data?.header.alg)})`);
    }
  } catch (error) {
    if (error instanceof AuthUnavailableError) throw error;
    if (isAuthOutage(error)) throw new AuthUnavailableError(describeAuthError(error));
    // For example `getAlgorithm` throws a plain Error for an `alg` it does not support.
    console.error(`[web] session check threw: ${describeAuthError(error)}`);
  }
  if (!claims || !acceptable) return null;

  const { data } = await supabase.auth.getSession();
  const accessToken = data.session?.access_token;
  return accessToken ? { claims, accessToken } : null;
}

// The server-side session check. Every page and server action that acts for a signed-in user calls
// it; the proxy does not decide anything. A session that is not clearly valid goes to sign-in.
async function checkSession(locale: AppLocale, path: string): Promise<Session> {
  const session = await readSession(await openClient());
  return session ?? redirectToSignIn(locale, path);
}

// The session for a route handler that answers a script (a `fetch` of the page), where a redirect to the
// sign-in page would be an answer nobody can use: the verified session, or null for "not signed in". The same
// check as `requireUser`; Auth being down is the same `AuthUnavailableError`.
export async function currentSession(): Promise<Session | null> {
  return readSession(await openClient());
}

// Where a recovery page or action sends a person whose session is not a fresh recovery session.
// The forgot page shows `ForgotPassword.linkInvalid` for `error=link`.
export function redirectToForgotPassword(locale: AppLocale): never {
  return redirect({ href: { pathname: "/forgot-password", query: { error: "link" } }, locale });
}

// The check in front of the new-password page and action (T092 D6): the same session check as
// above, and the session must be a recovery session less than an hour old, counted from the callback's exchange (`hasFreshRecovery`), so a
// normal sign-in cannot set a password without the old one. Otherwise the person is sent to ask for a
// new link. Returns the verified claims and the client that checked them (the action calls
// `updateUser` on it). This is a stricter gate in front of Auth, not tenant authorization: Auth
// still decides whether the password may change.
export async function requireRecoverySession(locale: AppLocale) {
  const supabase = await openClient();
  const session = await readSession(supabase);
  if (!session || !hasFreshRecovery(session.claims, Date.now()))
    return redirectToForgotPassword(locale);
  return { claims: session.claims, supabase };
}

// Cached for the duration of one request (React `cache`), so a layout and the page under it that
// both call it check once. Outside a server render (the unit tests) it does not cache.
export const requireUser = cache(checkSession);
