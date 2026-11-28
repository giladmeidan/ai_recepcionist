import "server-only";
import { cookies, headers } from "next/headers";
import { AUTH_DOWN_HEADER } from "./auth-timeout";
import { createSessionClient } from "./supabase-client";

// The client for server components and server actions, over the request's cookies. Null when
// Supabase is not configured.
export async function createSupabaseServerClient() {
  const store = await cookies();
  return createSessionClient({
    getAll: () => store.getAll(),
    setAll(list) {
      try {
        for (const { name, value, options } of list) store.set(name, value, options);
      } catch {
        // A server component cannot set cookies. The proxy refreshes the session and writes the
        // cookie before the page renders, so nothing is lost here.
      }
    },
  });
}

// True when the proxy, earlier in this request, found that Auth did not answer. The page then says
// "unavailable" at once instead of waiting for the same answer again.
export async function authKnownDown(): Promise<boolean> {
  return (await headers()).get(AUTH_DOWN_HEADER) === "1";
}
