import {
  AuthApiError,
  AuthRetryableFetchError,
  AuthSessionMissingError,
} from "@supabase/supabase-js";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fakeCookieStore, redirectTarget, resetSsr, ssr, TEST_SUPABASE_ENV } from "./test-support";

vi.mock("@supabase/ssr", async () => (await import("./test-support")).ssrModule);
const store = vi.hoisted(() => ({ current: undefined as unknown }));
vi.mock("next/headers", () => ({ cookies: async () => store.current }));

import { AuthUnavailableError, requireUser } from "./session";

const CLAIMS = { sub: "11111111-1111-1111-1111-111111111111", email: "a@example.com" };
const TOKEN = "header.payload.signature";

beforeEach(() => {
  resetSsr();
  store.current = fakeCookieStore([{ name: "sb-127-auth-token", value: "base64-x" }]);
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
      data: { claims: CLAIMS, header: {}, signature: [] },
      error: null,
    });
    await expect(call()).resolves.toEqual({ claims: CLAIMS, accessToken: TOKEN });
    // getClaims decides; getSession only supplies the token to forward.
    expect(ssr.getClaims.mock.invocationCallOrder[0]).toBeLessThan(
      ssr.getSession.mock.invocationCallOrder[0] ?? 0,
    );
  });

  it("redirects when the session has no access token after getClaims passed", async () => {
    ssr.getClaims.mockResolvedValue({
      data: { claims: CLAIMS, header: {}, signature: [] },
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
