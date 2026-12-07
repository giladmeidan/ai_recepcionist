// Shared helpers for the auth unit tests. `@supabase/ssr` is the one port this app has to Auth, so
// the tests replace it with this stub. Not imported by app code.
import type { CookieMethodsServer } from "@supabase/ssr";
import { vi } from "vitest";

type ClientOptions = {
  cookies: CookieMethodsServer;
  cookieOptions?: Record<string, unknown>;
  auth?: { experimental?: { appendPkceFlowIdToRedirects?: boolean } };
  global?: { fetch?: unknown };
};

export const ssr = {
  getClaims: vi.fn(),
  getSession: vi.fn(),
  signInWithPassword: vi.fn(),
  signUp: vi.fn(),
  signOut: vi.fn(),
  resetPasswordForEmail: vi.fn(),
  exchangeCodeForSession: vi.fn(),
  updateUser: vi.fn(),
  signInWithOtp: vi.fn(),
  verifyOtp: vi.fn(),
  signInWithOAuth: vi.fn(),
  options: undefined as ClientOptions | undefined,
  createServerClient: vi.fn((_url: string, _key: string, options: ClientOptions) => {
    ssr.options = options;
    return {
      auth: {
        getClaims: ssr.getClaims,
        getSession: ssr.getSession,
        signInWithPassword: ssr.signInWithPassword,
        signUp: ssr.signUp,
        signOut: ssr.signOut,
        resetPasswordForEmail: ssr.resetPasswordForEmail,
        exchangeCodeForSession: ssr.exchangeCodeForSession,
        updateUser: ssr.updateUser,
        signInWithOtp: ssr.signInWithOtp,
        verifyOtp: ssr.verifyOtp,
        signInWithOAuth: ssr.signInWithOAuth,
      },
    };
  }),
};

// What `vi.mock("@supabase/ssr", ...)` returns.
export const ssrModule = { createServerClient: ssr.createServerClient };

export function resetSsr(): void {
  for (const fn of [
    ssr.getClaims,
    ssr.getSession,
    ssr.signInWithPassword,
    ssr.signUp,
    ssr.signOut,
    ssr.resetPasswordForEmail,
    ssr.exchangeCodeForSession,
    ssr.updateUser,
    ssr.signInWithOtp,
    ssr.verifyOtp,
    ssr.signInWithOAuth,
  ]) {
    fn.mockReset();
  }
  ssr.createServerClient.mockClear();
  ssr.options = undefined;
}

export const TEST_SUPABASE_ENV = {
  SUPABASE_URL: "http://127.0.0.1:54321",
  SUPABASE_PUBLISHABLE_KEY: "sb_publishable_testvalue",
} as const;

// Runs `fn`, which must end in next/navigation's `redirect`, and returns the path it redirects to
// (null when it did not redirect). The digest is `NEXT_REDIRECT;<type>;<url>;<status>;`.
export async function redirectTarget(fn: () => unknown): Promise<string | null> {
  try {
    await fn();
  } catch (error) {
    const digest = (error as { digest?: unknown }).digest;
    if (typeof digest === "string" && digest.startsWith("NEXT_REDIRECT;")) {
      return digest.split(";")[2] ?? null;
    }
    throw error;
  }
  return null;
}

// A cookie store like the one `next/headers` gives: `getAll`, `set`, `delete`. A write that expires
// the cookie (`maxAge: 0`, or `expires` in the past) removes it from the jar, as a browser would, so
// a test can read the jar a later request would send.
export function fakeCookieStore(initial: { name: string; value: string }[] = []) {
  const jar = new Map(initial.map((c) => [c.name, c.value]));
  return {
    jar,
    getAll: vi.fn(() => [...jar].map(([name, value]) => ({ name, value }))),
    set: vi.fn(
      (
        name: string,
        value: string,
        options?: { maxAge?: number; expires?: Date; path?: string },
      ) => {
        const expired =
          options?.maxAge === 0 ||
          (options?.expires !== undefined && options.expires.getTime() <= Date.now());
        if (expired) jar.delete(name);
        else jar.set(name, value);
      },
    ),
    delete: vi.fn((name: string) => void jar.delete(name)),
  };
}
