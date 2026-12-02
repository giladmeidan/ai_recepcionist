import {
  AuthApiError,
  AuthRetryableFetchError,
  AuthUnknownError,
  AuthWeakPasswordError,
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

// `refresh()` throws outside a Server Action, so the unit tests stand in for it.
const cache = vi.hoisted(() => ({ refresh: vi.fn() }));
vi.mock("next/cache", () => ({ refresh: cache.refresh }));

import { AUTH_DOWN_HEADER, AuthTimeoutError } from "./auth-timeout";
import { signInAction, signOutAction, signUpAction, type SignInState } from "./actions";
import { MAX_PASSWORD_BYTES, MIN_PASSWORD_LENGTH } from "./password-rules";

const EMPTY: SignInState = { email: "", error: null };

function form(fields: Record<string, string | File>) {
  const data = new FormData();
  for (const [key, value] of Object.entries(fields)) data.set(key, value);
  return data;
}

beforeEach(() => {
  resetSsr();
  cache.refresh.mockReset();
  store.current = fakeCookieStore();
  store.headers = new Headers();
  for (const [k, v] of Object.entries(TEST_SUPABASE_ENV)) vi.stubEnv(k, v);
  vi.spyOn(console, "error").mockImplementation(() => {});
  ssr.signInWithPassword.mockResolvedValue({ data: {}, error: null });
  ssr.signUp.mockResolvedValue({ data: { user: {}, session: {} }, error: null });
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
  ])("sends %j to the businesses page instead", async (next) => {
    expect(await redirectTarget(() => signInAction(EMPTY, form({ ...ok, next })))).toBe(
      "/en/businesses",
    );
  });

  // Hebrew has no locale prefix, so the path is sent as it is: `/.//evil.example` would be read by
  // the browser as the protocol-relative `//evil.example`.
  it.each(["/.//evil.example", "/./", "/a/./b", "/a//b"])(
    "sends %j to /businesses in Hebrew, where there is no locale prefix to hide a bad path",
    async (next) => {
      expect(
        await redirectTarget(() => signInAction(EMPTY, form({ ...ok, locale: "he", next }))),
      ).toBe("/businesses");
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
    expect(ssr.signUp).not.toHaveBeenCalled();
  });

  it("does not enforce a maximum either (a 100-byte password goes to Auth)", async () => {
    await redirectTarget(() => signInAction(EMPTY, form({ ...ok, password: "a".repeat(100) })));
    await redirectTarget(() => signInAction(EMPTY, form({ ...ok, password: "א".repeat(60) })));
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

describe("signUpAction: success", () => {
  const ok = {
    email: " new@example.com ",
    password: " twelve-chars ",
    locale: "en",
    next: "/account",
  };
  const run = (fields: Record<string, string | File> = ok) => signUpAction(EMPTY, form(fields));

  it("signs up once with the trimmed email and the untrimmed password and no options, then redirects", async () => {
    expect(await redirectTarget(() => run())).toBe("/en/account");
    expect(ssr.signUp).toHaveBeenCalledTimes(1);
    // No `options`: no `emailRedirectTo`, no `data` (the web sends no metadata; local Auth fills some on its own).
    expect(ssr.signUp.mock.calls[0]).toEqual([
      { email: "new@example.com", password: " twelve-chars " },
    ]);
    expect(Object.keys(ssr.signUp.mock.calls[0]![0] as object)).toEqual(["email", "password"]);
    expect(ssr.signInWithPassword).not.toHaveBeenCalled();
  });

  it("redirects to the Hebrew page without a prefix", async () => {
    expect(await redirectTarget(() => run({ ...ok, locale: "he" }))).toBe("/account");
  });

  it("follows a safe next path", async () => {
    expect(await redirectTarget(() => run({ ...ok, next: "/a/b" }))).toBe("/en/a/b");
    expect(await redirectTarget(() => run({ ...ok, locale: "he", next: "/a/b" }))).toBe("/a/b");
  });

  it.each([
    "//evil.example",
    "https://evil.example",
    "/%2F%2Fevil.example",
    "/\\evil.example",
    "javascript:alert(1)",
    "/.//evil.example",
    "",
  ])("sends %j to the businesses page in both languages", async (next) => {
    expect(await redirectTarget(() => run({ ...ok, next }))).toBe("/en/businesses");
    expect(await redirectTarget(() => run({ ...ok, next, locale: "he" }))).toBe("/businesses");
  });

  it("treats an unknown locale as Hebrew", async () => {
    expect(await redirectTarget(() => run({ ...ok, locale: "xx" }))).toBe("/account");
  });
});

describe("signUpAction: the password length is checked before Auth", () => {
  const base = { email: "a@example.com", locale: "en" };
  const run = (password: string) => signUpAction(EMPTY, form({ ...base, password }));

  it("is the length the Supabase config sets", () => {
    expect(MIN_PASSWORD_LENGTH).toBe(8);
  });

  it.each(["1234567", "a", "      7", "ééééééé"])(
    "refuses %j (under 8) with no Auth call",
    async (password) => {
      expect(await run(password)).toEqual({ email: "a@example.com", error: "weakPassword" });
      expect(ssr.createServerClient).not.toHaveBeenCalled();
      expect(ssr.signUp).not.toHaveBeenCalled();
    },
  );

  it.each(["12345678", " 1234567", "1234567 ", "        "])(
    "sends %j (8 characters, spaces count) to Auth",
    async (password) => {
      await redirectTarget(() => run(password));
      expect(ssr.signUp).toHaveBeenCalledTimes(1);
      expect(ssr.signUp.mock.calls[0]).toEqual([{ email: "a@example.com", password }]);
    },
  );

  it("counts UTF-16 code units, like the browser's minLength (4 emoji are 8)", async () => {
    await redirectTarget(() => run("😀😀😀😀"));
    expect(ssr.signUp).toHaveBeenCalledTimes(1);
  });
});

describe("signUpAction: the password size is checked before Auth", () => {
  const base = { email: "a@example.com", locale: "en" };
  const run = (password: string) => signUpAction(EMPTY, form({ ...base, password }));

  it("is Auth's bcrypt limit, in UTF-8 bytes", () => {
    expect(MAX_PASSWORD_BYTES).toBe(72);
  });

  it.each([
    ["73 ASCII characters", "a".repeat(73)],
    ["37 Hebrew letters (74 bytes)", "א".repeat(37)],
    ["a very long password", "a".repeat(100_000)],
  ])("refuses %s with no Auth call", async (_name, password) => {
    expect(await run(password)).toEqual({ email: "a@example.com", error: "passwordTooLong" });
    expect(ssr.createServerClient).not.toHaveBeenCalled();
    expect(ssr.signUp).not.toHaveBeenCalled();
  });

  it.each([
    ["72 ASCII characters", "a".repeat(72)],
    ["36 Hebrew letters (72 bytes, a letter counts 2)", "א".repeat(36)],
  ])("sends %s to Auth", async (_name, password) => {
    await redirectTarget(() => run(password));
    expect(ssr.signUp).toHaveBeenCalledTimes(1);
  });

  it("counts bytes, not characters: 36 Hebrew letters plus one ASCII letter is 73 bytes", async () => {
    expect((await run("א".repeat(36) + "a")).error).toBe("passwordTooLong");
    expect(ssr.signUp).not.toHaveBeenCalled();
  });

  it("checks the minimum first, and a missing password is still passwordRequired", async () => {
    expect((await run("1234567")).error).toBe("weakPassword");
    expect((await run("")).error).toBe("passwordRequired");
  });

  it("does not return or log the long password", async () => {
    const long = "a".repeat(80);
    const state = await run(long);
    expect(JSON.stringify(state)).not.toContain(long);
    expect(console.error).not.toHaveBeenCalled();
  });
});

describe("signUpAction: input checks make no Auth call", () => {
  const base = { email: "a@example.com", password: "long-enough", locale: "en" };
  const file = new File(["x"], "x.txt");

  it.each([
    ["an empty email", { ...base, email: "" }, "emailRequired", ""],
    ["a blank email", { ...base, email: "   " }, "emailRequired", ""],
    ["a File as the email", { ...base, email: file }, "emailRequired", ""],
    ["a missing email", { password: "long-enough" }, "emailRequired", ""],
    ["an email with no @", { ...base, email: "a" }, "emailInvalid", "a"],
    ["an email with nothing after @", { ...base, email: "a@" }, "emailInvalid", "a@"],
    ["an email with nothing before @", { ...base, email: "@b" }, "emailInvalid", "@b"],
    ["an email with two @", { ...base, email: "a@b@c" }, "emailInvalid", "a@b@c"],
    [
      "an email of 255 characters",
      { ...base, email: `${"a".repeat(249)}@x.com` },
      "emailInvalid",
      `${"a".repeat(249)}@x.com`,
    ],
    ["an empty password", { ...base, password: "" }, "passwordRequired", "a@example.com"],
    ["a File as the password", { ...base, password: file }, "passwordRequired", "a@example.com"],
    ["a missing password", { email: "a@example.com" }, "passwordRequired", "a@example.com"],
  ])("%s", async (_name, fields, error, email) => {
    const state = await signUpAction(EMPTY, form(fields as Record<string, string | File>));
    expect(state).toEqual({ email, error });
    expect(ssr.createServerClient).not.toHaveBeenCalled();
    expect(ssr.signUp).not.toHaveBeenCalled();
  });

  it("accepts a 254-character email", async () => {
    const email = `${"a".repeat(248)}@x.com`;
    expect(email).toHaveLength(254);
    await redirectTarget(() => signUpAction(EMPTY, form({ ...base, email })));
    expect(ssr.signUp).toHaveBeenCalledTimes(1);
  });
});

describe("signUpAction: Auth answers", () => {
  const fields = { email: "a@example.com", password: "a-secret-pw", locale: "en" };
  const run = () => signUpAction(EMPTY, form(fields));
  const answer = (error: unknown) => ssr.signUp.mockResolvedValue({ data: {}, error });

  it.each(["user_already_exists", "email_exists"])("maps %s to emailTaken", async (code) => {
    answer(new AuthApiError("User already registered", 422, code));
    expect(await run()).toEqual({ email: "a@example.com", error: "emailTaken" });
  });

  it.each([
    ["an AuthWeakPasswordError", () => new AuthWeakPasswordError("x", 422, ["length"])],
    [
      "an AuthWeakPasswordError with other reasons",
      () => new AuthWeakPasswordError("x", 422, ["pwned", "characters"]),
    ],
    ["a weak_password API error", () => new AuthApiError("x", 422, "weak_password")],
  ])("maps %s to weakPassword", async (_name, make) => {
    answer(make());
    expect((await run()).error).toBe("weakPassword");
  });

  it("maps Auth's own too-long answer (400 validation_failed, a password-length message) to passwordTooLong", async () => {
    answer(
      new AuthApiError("Password cannot be longer than 72 characters", 400, "validation_failed"),
    );
    expect(await run()).toEqual({ email: "a@example.com", error: "passwordTooLong" });
    expect(console.error).not.toHaveBeenCalled();
  });

  it.each([
    ["another validation_failed message", "Unable to validate email address: invalid format"],
    ["a validation_failed with no message about the password", "x"],
    ["a longer-than message that is not about the password", "Email cannot be longer than 5"],
  ])("keeps %s generic", async (_name, message) => {
    answer(new AuthApiError(message, 400, "validation_failed"));
    expect((await run()).error).toBe("signUpGeneric");
  });

  it("does not take a too-long message under another code for passwordTooLong", async () => {
    answer(new AuthApiError("Password cannot be longer than 72 characters", 400, "something_new"));
    expect((await run()).error).toBe("signUpGeneric");
  });

  it("maps email_address_invalid to emailInvalid", async () => {
    answer(new AuthApiError("x", 400, "email_address_invalid"));
    expect((await run()).error).toBe("emailInvalid");
  });

  it.each([
    ["over_request_rate_limit", new AuthApiError("x", 429, "over_request_rate_limit")],
    ["over_email_send_rate_limit", new AuthApiError("x", 429, "over_email_send_rate_limit")],
    [
      "over_email_send_rate_limit without a 429",
      new AuthApiError("x", 400, "over_email_send_rate_limit"),
    ],
    [
      "over_request_rate_limit without a 429",
      new AuthApiError("x", 400, "over_request_rate_limit"),
    ],
    ["a 429 with no code", new AuthApiError("x", 429, undefined)],
    ["a 429 with an unknown code", new AuthApiError("x", 429, "something_new")],
  ])("maps %s to rateLimited", async (_name, error) => {
    answer(error);
    expect((await run()).error).toBe("rateLimited");
  });

  it.each([
    ["a retryable fetch error", () => new AuthRetryableFetchError("fetch failed", 0)],
    ["a 503", () => new AuthApiError("x", 503, undefined)],
    ["a 500 with a code", () => new AuthApiError("x", 500, "unexpected_failure")],
    ["an AuthTimeoutError", () => new AuthTimeoutError("no answer")],
  ])("maps %s to signUpUnavailable and logs it", async (_name, make) => {
    answer(make());
    expect((await run()).error).toBe("signUpUnavailable");
    expect(console.error).toHaveBeenCalledTimes(1);
  });

  it("maps a thrown retryable error and a thrown timeout to signUpUnavailable", async () => {
    ssr.signUp.mockRejectedValue(new AuthRetryableFetchError("fetch failed", 0));
    expect((await run()).error).toBe("signUpUnavailable");
    ssr.signUp.mockRejectedValue(new AuthTimeoutError("no answer"));
    expect((await run()).error).toBe("signUpUnavailable");
  });

  it("says signUpUnavailable, without calling Auth, when the proxy found Auth down", async () => {
    store.headers = new Headers({ [AUTH_DOWN_HEADER]: "1" });
    expect(await run()).toEqual({ email: "a@example.com", error: "signUpUnavailable" });
    expect(ssr.signUp).not.toHaveBeenCalled();
  });

  it("says signUpUnavailable, without calling Auth, when Supabase is not configured", async () => {
    vi.stubEnv("SUPABASE_URL", "");
    expect(await run()).toEqual({ email: "a@example.com", error: "signUpUnavailable" });
    expect(ssr.signUp).not.toHaveBeenCalled();
  });

  it.each([
    ["signup_disabled", () => new AuthApiError("x", 422, "signup_disabled")],
    ["validation_failed", () => new AuthApiError("x", 400, "validation_failed")],
    ["an unknown code", () => new AuthApiError("x", 400, "something_new")],
    ["an unknown error", () => new AuthUnknownError("x", new Error("y"))],
  ])("maps %s to signUpGeneric and logs name, code and status only", async (_name, make) => {
    answer(make());
    expect((await run()).error).toBe("signUpGeneric");
    expect(console.error).toHaveBeenCalledTimes(1);
    expect(vi.mocked(console.error).mock.calls[0]?.[0]).toMatch(
      /^\[web\] sign-up failed: \w+ code=\S+ status=\S+$/,
    );
  });

  it("maps a thrown plain Error to signUpGeneric", async () => {
    ssr.signUp.mockRejectedValue(new Error("kaboom"));
    expect((await run()).error).toBe("signUpGeneric");
    expect(console.error).toHaveBeenCalledTimes(1);
  });

  it("maps success without a session (confirmations on) to signUpGeneric, and logs it", async () => {
    ssr.signUp.mockResolvedValue({ data: { user: { id: "u" }, session: null }, error: null });
    expect(await run()).toEqual({ email: "a@example.com", error: "signUpGeneric" });
    expect(console.error).toHaveBeenCalledWith("[web] sign-up returned no session");
  });

  it("does not log a taken email, a weak password or a rate limit", async () => {
    for (const error of [
      new AuthApiError("x", 422, "user_already_exists"),
      new AuthWeakPasswordError("x", 422, ["length"]),
      new AuthApiError("x", 429, "over_request_rate_limit"),
    ]) {
      answer(error);
      await run();
    }
    expect(console.error).not.toHaveBeenCalled();
  });

  it.each([
    ["a taken email", () => new AuthApiError("x", 422, "user_already_exists")],
    ["an outage", () => new AuthRetryableFetchError("fetch failed", 0)],
    ["an unknown code", () => new AuthApiError("x", 400, "something_new")],
  ])(
    "on %s: keeps the email, never returns or logs the password or the email",
    async (_name, make) => {
      answer(make());
      const state = await run();
      expect(state.email).toBe("a@example.com");
      expect(JSON.stringify(state)).not.toContain("a-secret-pw");
      expect(Object.keys(state).sort()).toEqual(["email", "error"]);
      const logged = JSON.stringify(vi.mocked(console.error).mock.calls);
      expect(logged).not.toContain("a-secret-pw");
      expect(logged).not.toContain("a@example.com");
    },
  );

  it("never logs the password or the email, even when the thrown error holds them", async () => {
    ssr.signUp.mockRejectedValue(new Error("failed for a@example.com with a-secret-pw"));
    await run();
    const logged = JSON.stringify(vi.mocked(console.error).mock.calls);
    expect(logged).not.toContain("a-secret-pw");
    expect(logged).not.toContain("a@example.com");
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

  // T075 S1. The browser's router keeps the pages it has shown and, after a sign-out, empties that
  // memory only if the action changed a cookie or asked for it. With the cookie already gone (the person
  // signed out in another tab first) nothing changes, so Back would show the private pages again.
  // `refresh()` asks, whatever the cookies were. It comes first, so a failure below cannot skip it.
  describe("asks the router to forget what it has shown", () => {
    it("when there is a session", async () => {
      store.current = fakeCookieStore([{ name: "sb-127-auth-token", value: "x" }]);
      expect(await out("en")).toBe("/en/sign-in");
      expect(cache.refresh).toHaveBeenCalledTimes(1);
    });

    it("when the session cookie is already gone", async () => {
      store.current = fakeCookieStore([]);
      expect(await out("he")).toBe("/sign-in");
      expect(cache.refresh).toHaveBeenCalledTimes(1);
    });

    it("when Auth fails, by throwing or by answering an error", async () => {
      ssr.signOut.mockRejectedValue(new AuthRetryableFetchError("fetch failed", 0));
      expect(await out("en")).toBe("/en/sign-in");
      ssr.signOut.mockResolvedValue({ error: new AuthRetryableFetchError("fetch failed", 0) });
      expect(await out("en")).toBe("/en/sign-in");
      expect(cache.refresh).toHaveBeenCalledTimes(2);
    });

    it("when Supabase is not configured", async () => {
      vi.stubEnv("SUPABASE_URL", "");
      expect(await out("en")).toBe("/en/sign-in");
      expect(cache.refresh).toHaveBeenCalledTimes(1);
    });

    it("before it calls Auth", async () => {
      await out("en");
      expect(cache.refresh.mock.invocationCallOrder[0]).toBeLessThan(
        ssr.signOut.mock.invocationCallOrder[0] ?? 0,
      );
    });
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
