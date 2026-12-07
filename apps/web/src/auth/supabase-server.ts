import "server-only";
import { cookies, headers } from "next/headers";
import type { CookieMethodsServer } from "@supabase/ssr";
import { AUTH_DOWN_HEADER } from "./auth-timeout";
import { createSessionClient } from "./supabase-client";

// The client for server components and server actions, over the request's cookies. Null when
// Supabase is not configured.
export async function createSupabaseServerClient() {
  const store = await cookies();
  return createSessionClient(cookieMethods(store));
}

type CookieStore = Awaited<ReturnType<typeof cookies>>;

const SESSION_COOKIE = /^sb-.+-auth-token(\.\d+)?$/;
// Every PKCE verifier cookie auth-js keeps: the legacy `-code-verifier`, one slot per pending flow
// (`-flow-<id>-code-verifier`) and the index (`-flows-code-verifier`).
const VERIFIER_COOKIE = /^sb-.+-code-verifier$/;

// `hideSession`: the client does not see the session cookie (the verifier cookies are still seen).
function cookieMethods(
  store: CookieStore,
  accept: () => boolean = () => true,
  hideSession = false,
): CookieMethodsServer {
  return {
    getAll: () =>
      hideSession
        ? store.getAll().filter(({ name }) => !SESSION_COOKIE.test(name))
        : store.getAll(),
    setAll(list) {
      if (!accept()) return;
      try {
        for (const { name, value, options } of list) store.set(name, value, options);
      } catch {
        // A server component cannot set cookies. The proxy refreshes the session and writes the
        // cookie before the page renders, so nothing is lost here.
      }
    },
  };
}

// The client for the password-reset request. It differs from the one above in two ways, both so
// that the answer does not depend on whether the email has an account (D5):
// - cookie writes made after the request to Auth has left are dropped. Before it leaves,
//   auth-js stores the PKCE verifier (three cookies); after an error answer it removes it again
//   (`Max-Age=0`). Only an account that exists can make Auth answer with an error, so letting that
//   cleanup through would show the difference in the `Set-Cookie` headers. A verifier left behind
//   matches no email and is harmless.
// - it does not see the session cookie. A reset request needs no session, and with an expired one
//   auth-js would first refresh it, and when the refresh is refused it clears the session and every
//   verifier cookie, after the new verifier was stored (seen in a real-library test). Hidden, there
//   is nothing to refresh or clear, and the signed-in session is left exactly as it was.
// - it reports whether the call to `/recover` ran into the deadline, which auth-js hides.
export async function createRecoveryClient() {
  const store = await cookies();
  let requestLeft = false;
  let timedOut = false;
  // Only the call to `/recover` counts (defence: the session cookie is hidden above, so no other
  // call is expected). Another call, such as a `/token` refresh, must not stop the verifier cookies
  // from being written, and its timeout says nothing about the reset request.
  const isRecover = (url: string) => new URL(url).pathname.endsWith("/recover");
  const supabase = createSessionClient(
    cookieMethods(store, () => !requestLeft, true),
    {
      onRequest: (url) => {
        if (isRecover(url)) requestLeft = true;
      },
      onTimeout: (url) => {
        if (isRecover(url)) timedOut = true;
      },
    },
  );
  return supabase ? { supabase, timedOut: () => timedOut } : null;
}

// The client for the request of an emailed code (T214). Like the password-reset client, the answer
// must not depend on whether the address has an account, so:
// - it does not see the session cookie: a request for a code needs no session, and with an expired
//   one auth-js would first refresh it and could clear the session and the verifier cookies. Hidden,
//   the signed-in session is left exactly as it was;
// - it writes no cookie at all. auth-js stores a PKCE verifier before the request leaves and removes
//   it after an error answer, and only an account that exists can make Auth answer with an error, so
//   the `Set-Cookie` headers would show the difference. The verifier is not needed: Auth's `/verify`
//   takes the emailed code without one (T214 fact C3), so dropping the write loses nothing and
//   leaves no verifier cookie behind for every code asked for;
// - it reports whether the call to `/otp` ran into the deadline, which auth-js hides.
export async function createCodeRequestClient() {
  const store = await cookies();
  let timedOut = false;
  const supabase = createSessionClient(
    cookieMethods(store, () => false, true),
    {
      onTimeout: (url) => {
        if (new URL(url).pathname.endsWith("/otp")) timedOut = true;
      },
    },
  );
  return supabase ? { supabase, timedOut: () => timedOut } : null;
}

// The client for the start of "Continue with Google" (T215). Auth-js stores the PKCE verifier of the
// flow before it builds the address, so cookie writes are accepted (they are the point). It does not
// see the session cookie, for the reasons of `createRecoveryClient`: with an expired session whose
// refresh Auth refuses, auth-js would clear the session and every verifier cookie, after the new
// verifier was stored. Hidden, whoever is signed in stays exactly as they were, and the start never
// touches a session cookie.
export async function createOAuthStartClient() {
  const store = await cookies();
  return createSessionClient(cookieMethods(store, () => true, true));
}

// The client for the recovery callback's exchange of the emailed code (T092 D2, D3).
//
// - It does not see the session cookie (`hideSession`). Auth-js reads the session of its client at the
//   same time as the exchange and, for an expired one whose refresh Auth refuses, removes the session
//   and every verifier cookie: a race against the exchange, and it would spend the refresh token of
//   whoever else is signed in in this browser. Hidden, nothing is read, refreshed or cleared.
// - `leaveOnlyTheNewSession()` runs after a successful exchange. The library removes old chunks only
//   for names it can see, so with the session hidden it cannot tidy up: user A's unsplit cookie would
//   stay beside B's new split one (and the next read would return A), or A's chunks beside B's
//   unsplit one. So every session cookie of the request that the exchange did not just write is
//   deleted, and every verifier cookie too: the used flow's, the legacy one, other pending flows' and
//   the index (T031's sign-up leftovers included), which nothing else needs once a session exists.
//   After a failed exchange it is not called, and no session cookie is touched.
export async function createExchangeClient() {
  const store = await cookies();
  const requestNames = store.getAll().map(({ name }) => name);
  const written = new Set<string>();
  const methods = cookieMethods(store, () => true, true);
  const supabase = createSessionClient({
    ...methods,
    setAll(list, headers) {
      for (const { name } of list) written.add(name);
      return methods.setAll?.(list, headers);
    },
  });
  if (!supabase) return null;
  return {
    supabase,
    leaveOnlyTheNewSession() {
      for (const name of requestNames) {
        if ((SESSION_COOKIE.test(name) && !written.has(name)) || VERIFIER_COOKIE.test(name)) {
          store.delete(name);
        }
      }
    },
  };
}

// True when the proxy, earlier in this request, found that Auth did not answer. The page then says
// "unavailable" at once instead of waiting for the same answer again.
export async function authKnownDown(): Promise<boolean> {
  return (await headers()).get(AUTH_DOWN_HEADER) === "1";
}
