import { cookies } from "next/headers";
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
