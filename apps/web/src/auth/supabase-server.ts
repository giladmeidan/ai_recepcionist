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

function cookieMethods(
  store: CookieStore,
  accept: () => boolean = () => true,
): CookieMethodsServer {
  return {
    getAll: () => store.getAll(),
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
// - it reports whether a call to Auth ran into the deadline, which auth-js hides.
export async function createRecoveryClient() {
  const store = await cookies();
  let requestLeft = false;
  let timedOut = false;
  const supabase = createSessionClient(
    cookieMethods(store, () => !requestLeft),
    {
      onRequest: () => {
        requestLeft = true;
      },
      onTimeout: () => {
        timedOut = true;
      },
    },
  );
  return supabase ? { supabase, timedOut: () => timedOut } : null;
}

// True when the proxy, earlier in this request, found that Auth did not answer. The page then says
// "unavailable" at once instead of waiting for the same answer again.
export async function authKnownDown(): Promise<boolean> {
  return (await headers()).get(AUTH_DOWN_HEADER) === "1";
}
