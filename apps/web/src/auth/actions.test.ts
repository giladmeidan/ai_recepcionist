import { AuthApiError, AuthRetryableFetchError, AuthUnknownError } from "@supabase/supabase-js";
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

import { AUTH_DOWN_HEADER } from "./auth-timeout";
import { signInAction, signOutAction, type SignInState } from "./actions";

const EMPTY: SignInState = { email: "", error: null };

function form(fields: Record<string, string | File>) {
  const data = new FormData();
  for (const [key, value] of Object.entries(fields)) data.set(key, value);
  return data;
}

beforeEach(() => {
  resetSsr();
  store.current = fakeCookieStore();
  store.headers = new Headers();
  for (const [k, v] of Object.entries(TEST_SUPABASE_ENV)) vi.stubEnv(k, v);
  vi.spyOn(console, "error").mockImplementation(() => {});
  ssr.signInWithPassword.mockResolvedValue({ data: {}, error: null });
  ssr.signOut.mockResolvedValue({ error: null });
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe("signInAction: success", () => {
  const ok = { email: " a@example.com ", password: " secret ", locale: "en", next: "/account" };

  it("signs in with the trimmed email and the untrimmed password, then redirects", async () => {
    expect(await redirectTarget(() => signInAction(EMPTY, form(ok)))).toBe("/en/account");
    expect(ssr.signInWithPassword).toHaveBeenCalledWith({
      email: "a@example.com",
      password: " secret ",
    });
  });

  it("redirects to the Hebrew page without a prefix", async () => {
    expect(await redirectTarget(() => signInAction(EMPTY, form({ ...ok, locale: "he" })))).toBe(
      "/account",
    );
  });

  it("follows a safe next path", async () => {
    expect(await redirectTarget(() => signInAction(EMPTY, form({ ...ok, next: "/a/b" })))).toBe(
      "/en/a/b",
    );
  });

  it.each([
    "//evil.example",
    "https://evil.example",
    "/%2F%2Fevil.example",
    "/\\evil.example",
    "javascript:alert(1)",
    "",
  ])("sends %j to the account page instead", async (next) => {
    expect(await redirectTarget(() => signInAction(EMPTY, form({ ...ok, next })))).toBe(
      "/en/account",
    );
  });

  // Hebrew has no locale prefix, so the path is sent as it is: `/.//evil.example` would be read by
  // the browser as the protocol-relative `//evil.example`.
  it.each(["/.//evil.example", "/./", "/a/./b", "/a//b"])(
    "sends %j to /account in Hebrew, where there is no locale prefix to hide a bad path",
    async (next) => {
      expect(
        await redirectTarget(() => signInAction(EMPTY, form({ ...ok, locale: "he", next }))),
      ).toBe("/account");
    },
  );

  it("treats an unknown or missing locale as Hebrew", async () => {
    expect(await redirectTarget(() => signInAction(EMPTY, form({ ...ok, locale: "xx" })))).toBe(
      "/account",
    );
    const noLocale = form(ok);
    noLocale.delete("locale");
    expect(await redirectTarget(() => signInAction(EMPTY, noLocale))).toBe("/account");
  });

  it("does not enforce a minimum password length (a 6-character password goes to Auth)", async () => {
    await redirectTarget(() => signInAction(EMPTY, form({ ...ok, password: "abcdef" })));
    expect(ssr.signInWithPassword).toHaveBeenCalledTimes(1);
    await redirectTarget(() => signInAction(EMPTY, form({ ...ok, password: "a" })));
    expect(ssr.signInWithPassword).toHaveBeenCalledTimes(2);
  });
});

describe("signInAction: input checks make no Auth call", () => {
  const base = { email: "a@example.com", password: "secret", locale: "en" };
  const file = new File(["x"], "x.txt");

  it.each([
    ["an empty email", { ...base, email: "" }, "emailRequired", ""],
    ["a blank email", { ...base, email: "   " }, "emailRequired", ""],
    ["a File as the email", { ...base, email: file }, "emailRequired", ""],
    ["a missing email", { password: "secret" }, "emailRequired", ""],
    ["an email with no @", { ...base, email: "nope" }, "emailInvalid", "nope"],
    ["an email with two @", { ...base, email: "a@b@c" }, "emailInvalid", "a@b@c"],
    ["an email with nothing before @", { ...base, email: "@x.com" }, "emailInvalid", "@x.com"],
    ["an email with nothing after @", { ...base, email: "a@" }, "emailInvalid", "a@"],
    [
      "an email over 254 characters",
      { ...base, email: `${"a".repeat(250)}@x.com` },
      "emailInvalid",
      `${"a".repeat(250)}@x.com`,
    ],
    ["an empty password", { ...base, password: "" }, "passwordRequired", "a@example.com"],
    ["a File as the password", { ...base, password: file }, "passwordRequired", "a@example.com"],
    ["a missing password", { email: "a@example.com" }, "passwordRequired", "a@example.com"],
  ])("%s", async (_name, fields, error, email) => {
    const state = await signInAction(EMPTY, form(fields as Record<string, string | File>));
    expect(state).toEqual({ email, error });
    expect(ssr.createServerClient).not.toHaveBeenCalled();
    expect(ssr.signInWithPassword).not.toHaveBeenCalled();
  });
});

describe("signInAction: Auth errors", () => {
  const fields = { email: "a@example.com", password: "wrong", locale: "en" };
  const run = () => signInAction(EMPTY, form(fields));

  it("gives one message for a wrong password and for an unknown email", async () => {
    ssr.signInWithPassword.mockResolvedValue({
      data: {},
      error: new AuthApiError("Invalid login credentials", 400, "invalid_credentials"),
    });
    const wrongPassword = await run();
    ssr.signInWithPassword.mockResolvedValue({
      data: {},
      error: new AuthApiError("Invalid login credentials", 400, "invalid_credentials"),
    });
    const unknownEmail = await signInAction(
      EMPTY,
      form({ ...fields, email: "nobody@example.com" }),
    );
    expect(wrongPassword.error).toBe("invalidCredentials");
    expect(unknownEmail.error).toBe("invalidCredentials");
  });

  it.each(["email_not_confirmed", "user_not_found", "user_banned"])(
    "does not tell whether the email exists (%s)",
    async (code) => {
      ssr.signInWithPassword.mockResolvedValue({
        data: {},
        error: new AuthApiError("x", 400, code),
      });
      expect((await run()).error).toBe("invalidCredentials");
    },
  );

  it("maps a 429 without a code to the rate-limit message too", async () => {
    ssr.signInWithPassword.mockResolvedValue({
      data: {},
      error: new AuthApiError("slow down", 429, undefined),
    });
    expect((await run()).error).toBe("rateLimited");
  });

  it("says unavailable, without calling Auth, when the proxy found Auth down", async () => {
    store.headers = new Headers({ [AUTH_DOWN_HEADER]: "1" });
    expect(await run()).toEqual({ email: "a@example.com", error: "unavailable" });
    expect(ssr.signInWithPassword).not.toHaveBeenCalled();
  });

  it("maps the rate limit", async () => {
    ssr.signInWithPassword.mockResolvedValue({
      data: {},
      error: new AuthApiError("slow down", 429, "over_request_rate_limit"),
    });
    expect((await run()).error).toBe("rateLimited");
  });

  it.each([
    ["a retryable fetch error", () => new AuthRetryableFetchError("fetch failed", 0)],
    ["an Auth 5xx", () => new AuthApiError("boom", 500, "unexpected_failure")],
  ])("maps %s to unavailable", async (_name, make) => {
    ssr.signInWithPassword.mockResolvedValue({ data: {}, error: make() });
    expect((await run()).error).toBe("unavailable");
  });

  it("maps a thrown retryable error to unavailable", async () => {
    ssr.signInWithPassword.mockRejectedValue(new AuthRetryableFetchError("fetch failed", 0));
    expect((await run()).error).toBe("unavailable");
  });

  it.each([
    ["an unknown code", () => new AuthApiError("x", 400, "something_new")],
    ["an unknown error", () => new AuthUnknownError("x", new Error("y"))],
    ["a weak password code", () => new AuthApiError("x", 422, "weak_password")],
  ])("maps %s to the generic message", async (_name, make) => {
    ssr.signInWithPassword.mockResolvedValue({ data: {}, error: make() });
    expect((await run()).error).toBe("generic");
  });

  it("maps a plain thrown Error to the generic message", async () => {
    ssr.signInWithPassword.mockRejectedValue(new Error("kaboom"));
    expect((await run()).error).toBe("generic");
  });

  it("keeps the email and never returns the password", async () => {
    ssr.signInWithPassword.mockResolvedValue({
      data: {},
      error: new AuthApiError("x", 400, "invalid_credentials"),
    });
    const state = await run();
    expect(state).toEqual({ email: "a@example.com", error: "invalidCredentials" });
    expect(JSON.stringify(state)).not.toContain("wrong");
  });

  it("says unavailable, without calling Auth, when Supabase is not configured", async () => {
    vi.stubEnv("SUPABASE_URL", "");
    const state = await run();
    expect(state).toEqual({ email: "a@example.com", error: "unavailable" });
    expect(ssr.signInWithPassword).not.toHaveBeenCalled();
  });

  it("never logs the password", async () => {
    ssr.signInWithPassword.mockRejectedValue(new Error("failed with password wrong"));
    await run();
    expect(JSON.stringify(vi.mocked(console.error).mock.calls)).not.toContain("wrong");
  });
});

describe("signOutAction", () => {
  const out = (locale = "en") => redirectTarget(() => signOutAction(form({ locale })));

  it("signs out of this browser only, then goes to sign-in in the same locale", async () => {
    expect(await out("en")).toBe("/en/sign-in");
    expect(await out("he")).toBe("/sign-in");
    expect(ssr.signOut).toHaveBeenCalledWith({ scope: "local" });
    expect(ssr.signOut).not.toHaveBeenCalledWith({ scope: "global" });
    expect(ssr.signOut).not.toHaveBeenCalledWith();
  });

  it("still signs out when Auth is down", async () => {
    ssr.signOut.mockRejectedValue(new AuthRetryableFetchError("fetch failed", 0));
    expect(await out("en")).toBe("/en/sign-in");
    ssr.signOut.mockResolvedValue({ error: new AuthRetryableFetchError("fetch failed", 0) });
    expect(await out("en")).toBe("/en/sign-in");
  });

  it("needs no session", async () => {
    expect(await out("en")).toBe("/en/sign-in");
    expect(ssr.getClaims).not.toHaveBeenCalled();
  });

  it("clears the auth cookies by name when Supabase is not configured", async () => {
    vi.stubEnv("SUPABASE_URL", "");
    store.current = fakeCookieStore([
      { name: "sb-127-auth-token", value: "x" },
      { name: "sb-127-auth-token.0", value: "x" },
      { name: "other", value: "keep" },
    ]);
    expect(await out("en")).toBe("/en/sign-in");
    const cookieStore = store.current as ReturnType<typeof fakeCookieStore>;
    expect([...cookieStore.jar.keys()]).toEqual(["other"]);
  });
});
