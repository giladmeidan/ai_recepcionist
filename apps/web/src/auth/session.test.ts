import {
  AuthApiError,
  AuthRetryableFetchError,
  AuthSessionMissingError,
} from "@supabase/supabase-js";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fakeCookieStore, redirectTarget, resetSsr, ssr, TEST_SUPABASE_ENV } from "./test-support";

vi.mock("@supabase/ssr", async () => (await import("./test-support")).ssrModule);
const store = vi.hoisted(() => ({
  current: undefined as unknown,
  headers: new Headers(),
}));
vi.mock("next/headers", () => ({
  cookies: async () => store.current,
  headers: async () => store.headers,
}));

import { AUTH_DOWN_HEADER, AuthTimeoutError } from "./auth-timeout";
import { AuthUnavailableError, requireRecoverySession, requireUser } from "./session";

const CLAIMS = { sub: "11111111-1111-1111-1111-111111111111", email: "a@example.com" };
const TOKEN = "header.payload.signature";
const GOOD = { claims: CLAIMS, header: { alg: "ES256", kid: "k1" }, signature: [] };

beforeEach(() => {
  resetSsr();
  store.current = fakeCookieStore([{ name: "sb-127-auth-token", value: "base64-x" }]);
  store.headers = new Headers();
  for (const [k, v] of Object.entries(TEST_SUPABASE_ENV)) vi.stubEnv(k, v);
  ssr.getSession.mockResolvedValue({ data: { session: { access_token: TOKEN } }, error: null });
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe.each([
  ["en", "/en/sign-in?next=%2Faccount"],
  ["he", "/sign-in?next=%2Faccount"],
] as const)("requireUser in %s", (locale, signIn) => {
  const call = () => requireUser(locale, "/account");

  it("redirects to sign-in when there is no session", async () => {
    ssr.getClaims.mockResolvedValue({ data: null, error: null });
    expect(await redirectTarget(call)).toBe(signIn);
    expect(ssr.getSession).not.toHaveBeenCalled();
  });

  it("redirects when getClaims returns an Auth error", async () => {
    ssr.getClaims.mockResolvedValue({ data: null, error: new AuthSessionMissingError() });
    expect(await redirectTarget(call)).toBe(signIn);
    ssr.getClaims.mockResolvedValue({
      data: null,
      error: new AuthApiError("bad jwt", 401, "bad_jwt"),
    });
    expect(await redirectTarget(call)).toBe(signIn);
  });

  it("fails closed when getClaims throws a plain Error (an alg none token)", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    ssr.getClaims.mockRejectedValue(new Error("Unsupported algorithm none"));
    expect(await redirectTarget(call)).toBe(signIn);
  });

  it("shows the error state, not a redirect, when Auth is unreachable", async () => {
    ssr.getClaims.mockResolvedValue({ data: null, error: new AuthRetryableFetchError("down", 0) });
    await expect(call()).rejects.toBeInstanceOf(AuthUnavailableError);
    ssr.getClaims.mockRejectedValue(new AuthRetryableFetchError("down", 503));
    await expect(call()).rejects.toBeInstanceOf(AuthUnavailableError);
    ssr.getClaims.mockResolvedValue({
      data: null,
      error: new AuthApiError("boom", 500, undefined),
    });
    await expect(call()).rejects.toBeInstanceOf(AuthUnavailableError);
  });

  it("returns the claims and the access token for a valid session", async () => {
    ssr.getClaims.mockResolvedValue({
      data: GOOD,
      error: null,
    });
    await expect(call()).resolves.toEqual({ claims: CLAIMS, accessToken: TOKEN });
    // getClaims decides; getSession only supplies the token to forward.
    expect(ssr.getClaims.mock.invocationCallOrder[0]).toBeLessThan(
      ssr.getSession.mock.invocationCallOrder[0] ?? 0,
    );
  });

  // The API accepts ES256 with a key id only, so the page must not treat anything else as signed
  // in (local Auth still accepts HS256 tokens signed with the CLI's public secret).
  it.each([
    ["HS256", { alg: "HS256", kid: "k1" }],
    ["none", { alg: "none", kid: "k1" }],
    ["RS256", { alg: "RS256", kid: "k1" }],
    ["ES256 with no kid", { alg: "ES256" }],
    ["an empty header", {}],
  ])("redirects when the token is %s, although getClaims accepted it", async (_name, header) => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    ssr.getClaims.mockResolvedValue({ data: { ...GOOD, header }, error: null });
    expect(await redirectTarget(call)).toBe(signIn);
    expect(ssr.getSession).not.toHaveBeenCalled();
  });

  it("shows the error state when Auth does not answer in time", async () => {
    ssr.getClaims.mockReturnValue(new Promise(() => {}));
    vi.useFakeTimers();
    try {
      const outcome = expect(call()).rejects.toBeInstanceOf(AuthUnavailableError);
      await vi.advanceTimersByTimeAsync(10_000);
      await outcome;
    } finally {
      vi.useRealTimers();
    }
  });

  it("shows the error state when a timeout error comes out of getClaims", async () => {
    ssr.getClaims.mockRejectedValue(new AuthTimeoutError("slow"));
    await expect(call()).rejects.toBeInstanceOf(AuthUnavailableError);
  });

  it("does not ask Auth again when the proxy already found it down", async () => {
    store.headers = new Headers({ [AUTH_DOWN_HEADER]: "1" });
    await expect(call()).rejects.toBeInstanceOf(AuthUnavailableError);
    expect(ssr.getClaims).not.toHaveBeenCalled();
  });

  it("redirects when the session has no access token after getClaims passed", async () => {
    ssr.getClaims.mockResolvedValue({
      data: GOOD,
      error: null,
    });
    ssr.getSession.mockResolvedValue({ data: { session: null }, error: null });
    expect(await redirectTarget(call)).toBe(signIn);
  });
});

describe("requireUser without configuration", () => {
  it("shows the error state when SUPABASE_URL is not set", async () => {
    vi.stubEnv("SUPABASE_URL", "");
    vi.spyOn(console, "error").mockImplementation(() => {});
    await expect(requireUser("en", "/account")).rejects.toBeInstanceOf(AuthUnavailableError);
    expect(ssr.createServerClient).not.toHaveBeenCalled();
  });
});

describe("the server client", () => {
  it("gives every Auth call a timeout", async () => {
    ssr.getClaims.mockResolvedValue({ data: null, error: null });
    await redirectTarget(() => requireUser("en", "/account"));
    const options = ssr.options as unknown as { global?: { fetch?: unknown } };
    expect(typeof options.global?.fetch).toBe("function");
  });

  it("builds the session cookie as HttpOnly, SameSite=Lax, Path=/ and keeps a failed write quiet", async () => {
    ssr.getClaims.mockResolvedValue({ data: null, error: null });
    await redirectTarget(() => requireUser("en", "/account"));
    expect(ssr.options?.cookieOptions).toEqual({ httpOnly: true, sameSite: "lax", path: "/" });
    const cookieStore = store.current as ReturnType<typeof fakeCookieStore>;
    cookieStore.set.mockImplementation(() => {
      throw new Error("Cookies can only be modified in a Server Action or Route Handler");
    });
    // In a server component the write throws; setAll must swallow it (the proxy does the write).
    expect(() =>
      ssr.options?.cookies.setAll?.([{ name: "a", value: "b", options: {} }], {}),
    ).not.toThrow();
  });
});

// T092 D6, B4: the recovery gate. Ages are set relative to the real clock (no fake clock: the real
// library tests run real WebCrypto, and this file shares the habit).
describe.each([
  ["en", "/en/forgot-password?error=link"],
  ["he", "/forgot-password?error=link"],
] as const)("requireRecoverySession in %s", (locale, forgot) => {
  const call = () => requireRecoverySession(locale);
  const ago = (seconds: number) => Math.floor(Date.now() / 1000) - seconds;
  const claimsWith = (amr: unknown) => ({ ...CLAIMS, amr });
  const good = (amr: unknown) => ({ ...GOOD, claims: claimsWith(amr) });
  const recovery = (ageSeconds: number) => [{ method: "recovery", timestamp: ago(ageSeconds) }];

  it("returns the claims and the client for a recovery session 10 s old", async () => {
    ssr.getClaims.mockResolvedValue({ data: good(recovery(10)), error: null });
    const result = await call();
    expect(result.claims).toEqual(claimsWith(recovery(10)));
    expect(typeof result.supabase.auth.getClaims).toBe("function");
  });

  it.each([
    ["no session", () => ({ data: null, error: null })],
    ["a getClaims error", () => ({ data: null, error: new AuthSessionMissingError() })],
    [
      "an amr method of password",
      () => ({ data: good([{ method: "password", timestamp: ago(1) }]), error: null }),
    ],
    ["a recovery entry 3601 s old", () => ({ data: good(recovery(3601)), error: null })],
    ["no amr", () => ({ data: { ...GOOD, claims: CLAIMS }, error: null })],
    ["amr as a list of strings", () => ({ data: good(["recovery"]), error: null })],
    ["an entry with no timestamp", () => ({ data: good([{ method: "recovery" }]), error: null })],
    [
      "an entry whose timestamp is not a number",
      () => ({ data: good([{ method: "recovery", timestamp: "now" }]), error: null }),
    ],
    [
      "an HS256 token with a recovery amr",
      () => ({
        data: { ...good(recovery(1)), header: { alg: "HS256", kid: "k1" } },
        error: null,
      }),
    ],
    [
      "an ES256 token with no key id",
      () => ({ data: { ...good(recovery(1)), header: { alg: "ES256" } }, error: null }),
    ],
  ])("redirects to the forgot page with error=link for %s", async (_name, arrange) => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    ssr.getClaims.mockResolvedValue(arrange());
    expect(await redirectTarget(call)).toBe(forgot);
  });

  it("redirects when getClaims throws a plain Error", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    ssr.getClaims.mockRejectedValue(new Error("Unsupported algorithm none"));
    expect(await redirectTarget(call)).toBe(forgot);
  });

  it("throws AuthUnavailableError, not a redirect, when Auth is unreachable, known down or unconfigured", async () => {
    ssr.getClaims.mockResolvedValue({ data: null, error: new AuthRetryableFetchError("down", 0) });
    await expect(call()).rejects.toBeInstanceOf(AuthUnavailableError);
    store.headers = new Headers({ [AUTH_DOWN_HEADER]: "1" });
    await expect(call()).rejects.toBeInstanceOf(AuthUnavailableError);
    vi.stubEnv("SUPABASE_URL", "");
    store.headers = new Headers();
    vi.spyOn(console, "error").mockImplementation(() => {});
    await expect(call()).rejects.toBeInstanceOf(AuthUnavailableError);
  });
});
