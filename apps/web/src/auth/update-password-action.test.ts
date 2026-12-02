// `updatePasswordAction` (T092 B4 for the action, B6, B7, B11) with `@supabase/ssr` replaced by the
// stub in `test-support.ts`. No fake clock: ages are set relative to now, and a timeout is a hung
// promise stopped by the real 4 s deadline replaced with a short one below.
import {
  AuthApiError,
  AuthRetryableFetchError,
  AuthSessionMissingError,
} from "@supabase/supabase-js";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fakeCookieStore, redirectTarget, resetSsr, ssr, TEST_SUPABASE_ENV } from "./test-support";

vi.mock("@supabase/ssr", async () => (await import("./test-support")).ssrModule);
const store = vi.hoisted(() => ({ current: undefined as unknown, headers: new Headers() }));
vi.mock("next/headers", () => ({
  cookies: async () => store.current,
  headers: async () => store.headers,
}));

import { AUTH_DOWN_HEADER, AuthTimeoutError } from "./auth-timeout";
import { updatePasswordAction } from "./recovery-actions";
import type { ResetPasswordState } from "./recovery";

const START: ResetPasswordState = { done: false, error: null };
const ago = (seconds: number) => Math.floor(Date.now() / 1000) - seconds;
const recoveryClaims = (age = 10, extra: object = {}) => ({
  sub: "11111111-1111-1111-1111-111111111111",
  email: "a@example.com",
  amr: [{ method: "recovery", timestamp: ago(age) }],
  ...extra,
});
const GOOD = (claims: object = recoveryClaims()) => ({
  data: { claims, header: { alg: "ES256", kid: "k1" }, signature: [] },
  error: null,
});

function form(fields: Record<string, string | File>) {
  const data = new FormData();
  for (const [key, value] of Object.entries(fields)) data.set(key, value);
  return data;
}
const ok = { password: "abcd1234", locale: "en" };
const run = (fields: Record<string, string | File> = ok) =>
  updatePasswordAction(START, form(fields));
const api = (status: number, code?: string) => new AuthApiError("m", status, code);

beforeEach(() => {
  resetSsr();
  store.current = fakeCookieStore([{ name: "sb-127-auth-token", value: "base64-x" }]);
  store.headers = new Headers();
  for (const [k, v] of Object.entries(TEST_SUPABASE_ENV)) vi.stubEnv(k, v);
  vi.spyOn(console, "error").mockImplementation(() => {});
  ssr.getClaims.mockResolvedValue(GOOD());
  ssr.getSession.mockResolvedValue({ data: { session: { access_token: "t" } }, error: null });
  ssr.updateUser.mockResolvedValue({ data: { user: {} }, error: null });
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe("B6: saving works", () => {
  it("calls updateUser once with the password exactly as typed, and says done", async () => {
    const password = "  spaces and Ünï  ";
    expect(await run({ password, locale: "en" })).toEqual({ done: true, error: null });
    expect(ssr.updateUser).toHaveBeenCalledTimes(1);
    expect(ssr.updateUser).toHaveBeenCalledWith({ password });
  });

  it("makes no other call that changes anything, and no extra Auth client for the write", async () => {
    await run();
    expect(ssr.updateUser.mock.calls[0]).toHaveLength(1);
    expect(ssr.signOut).not.toHaveBeenCalled();
    expect(ssr.signInWithPassword).not.toHaveBeenCalled();
  });

  it("does not put the password in the state", async () => {
    expect(JSON.stringify(await run({ password: "SECRET-PASSWORD", locale: "en" }))).not.toContain(
      "SECRET",
    );
  });
});

describe("B4: only a fresh recovery session may set a password", () => {
  const link = (locale: "en" | "he") =>
    locale === "en" ? "/en/forgot-password?error=link" : "/forgot-password?error=link";

  it.each([
    ["no session", () => ssr.getClaims.mockResolvedValue({ data: null, error: null })],
    [
      "a password session",
      () =>
        ssr.getClaims.mockResolvedValue(
          GOOD({ ...recoveryClaims(), amr: [{ method: "password", timestamp: ago(1) }] }),
        ),
    ],
    [
      "a recovery entry 3601 s old",
      () => ssr.getClaims.mockResolvedValue(GOOD(recoveryClaims(3601))),
    ],
    ["no amr", () => ssr.getClaims.mockResolvedValue(GOOD({ sub: "u", email: "a@example.com" }))],
    [
      "amr as a list of strings",
      () => ssr.getClaims.mockResolvedValue(GOOD({ ...recoveryClaims(), amr: ["recovery"] })),
    ],
    [
      "an entry with no timestamp",
      () =>
        ssr.getClaims.mockResolvedValue(
          GOOD({ ...recoveryClaims(), amr: [{ method: "recovery" }] }),
        ),
    ],
    [
      "an HS256 token with a recovery amr",
      () =>
        ssr.getClaims.mockResolvedValue({
          data: { ...GOOD().data, header: { alg: "HS256", kid: "k1" } },
          error: null,
        }),
    ],
  ])(
    "%s: redirects to the forgot page in the form's locale, with no updateUser call",
    async (_n, arrange) => {
      arrange();
      for (const locale of ["en", "he"] as const) {
        expect(await redirectTarget(() => run({ ...ok, locale }))).toBe(link(locale));
      }
      expect(ssr.updateUser).not.toHaveBeenCalled();
    },
  );

  it("a recovery entry 10 s old gets to update", async () => {
    await run();
    expect(ssr.updateUser).toHaveBeenCalledTimes(1);
  });

  it("checks the session before it looks at the password, so a lost session is not a typing error", async () => {
    ssr.getClaims.mockResolvedValue({ data: null, error: null });
    expect(await redirectTarget(() => run({ password: "", locale: "he" }))).toBe(link("he"));
  });

  it.each([
    ["Auth known to be down (the proxy's header)", () => store.headers.set(AUTH_DOWN_HEADER, "1")],
    ["no Supabase configuration", () => vi.stubEnv("SUPABASE_URL", "")],
    [
      "a retryable error from getClaims",
      () =>
        ssr.getClaims.mockResolvedValue({
          data: null,
          error: new AuthRetryableFetchError("down", 0),
        }),
    ],
    ["a getClaims that never answers", () => ssr.getClaims.mockReturnValue(new Promise(() => {}))],
  ])(
    "%s: resetUnavailable, never thrown to the browser, no updateUser call",
    async (name, arrange) => {
      arrange();
      if (name.startsWith("a getClaims that never")) vi.useFakeTimers();
      const pending = run();
      if (name.startsWith("a getClaims that never")) await vi.advanceTimersByTimeAsync(10_000);
      expect(await pending).toEqual({ done: false, error: "resetUnavailable" });
      expect(ssr.updateUser).not.toHaveBeenCalled();
    },
  );
});

describe("B7: saving fails safely", () => {
  it.each([
    ["empty", ""],
    ["a File", new File(["x"], "x.txt")],
  ])("%s: passwordRequired, no call", async (_name, value) => {
    expect(await run({ password: value, locale: "en" })).toEqual({
      done: false,
      error: "passwordRequired",
    });
    expect(ssr.updateUser).not.toHaveBeenCalled();
  });

  it("no password field at all: passwordRequired", async () => {
    expect(await run({ locale: "en" })).toEqual({ done: false, error: "passwordRequired" });
    expect(ssr.updateUser).not.toHaveBeenCalled();
  });

  it("7 characters: weakPassword, no call. ' 1234567' is 8 characters and does call, untrimmed", async () => {
    expect(await run({ password: "1234567", locale: "en" })).toEqual({
      done: false,
      error: "weakPassword",
    });
    expect(ssr.updateUser).not.toHaveBeenCalled();
    expect(await run({ password: " 1234567", locale: "en" })).toEqual({ done: true, error: null });
    expect(ssr.updateUser).toHaveBeenCalledWith({ password: " 1234567" });
  });

  it("over 72 bytes (37 Hebrew letters): passwordTooLong, no call; 36 letters is allowed", async () => {
    expect(await run({ password: "א".repeat(37), locale: "he" })).toEqual({
      done: false,
      error: "passwordTooLong",
    });
    expect(ssr.updateUser).not.toHaveBeenCalled();
    expect((await run({ password: "א".repeat(36), locale: "he" })).done).toBe(true);
  });

  it.each([
    ["same_password", api(422, "same_password"), "samePassword"],
    ["weak_password", api(422, "weak_password"), "weakPassword"],
    ["over_request_rate_limit", api(429, "over_request_rate_limit"), "rateLimited"],
    ["any 429", api(429), "rateLimited"],
    ["a retryable error", new AuthRetryableFetchError("down", 0), "resetUnavailable"],
    ["a 500", api(500, "unexpected_failure"), "resetUnavailable"],
    ["a 503", new AuthRetryableFetchError("down", 503), "resetUnavailable"],
    ["reauthentication_needed (a 401)", api(401, "reauthentication_needed"), "resetGeneric"],
    ["an unknown code", api(400, "something_new"), "resetGeneric"],
  ])("%s from Auth gives %s", async (_name, error, expected) => {
    ssr.updateUser.mockResolvedValue({ data: { user: null }, error });
    expect(await run()).toEqual({ done: false, error: expected });
    expect(ssr.updateUser).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["a thrown Error", new Error("boom")],
    ["a thrown string", "boom"],
  ])("%s gives resetGeneric", async (_name, thrown) => {
    ssr.updateUser.mockRejectedValue(thrown);
    expect(await run()).toEqual({ done: false, error: "resetGeneric" });
  });

  it("our deadline gives resetUnavailable", async () => {
    ssr.updateUser.mockReturnValue(new Promise(() => {}));
    vi.useFakeTimers();
    const pending = run();
    await vi.advanceTimersByTimeAsync(10_000);
    expect(await pending).toEqual({ done: false, error: "resetUnavailable" });
  });

  it("a thrown AuthTimeoutError gives resetUnavailable", async () => {
    ssr.updateUser.mockRejectedValue(new AuthTimeoutError("slow"));
    expect(await run()).toEqual({ done: false, error: "resetUnavailable" });
  });

  it.each([
    ["session_not_found", api(403, "session_not_found")],
    ["the library's own missing session", new AuthSessionMissingError()],
    ["bad_jwt", api(401, "bad_jwt")],
    ["any other 401", api(401)],
    ["any other 403", api(403)],
  ])("%s: redirects to the forgot page in the form's locale", async (_name, error) => {
    ssr.updateUser.mockResolvedValue({ data: { user: null }, error });
    expect(await redirectTarget(() => run({ ...ok, locale: "en" }))).toBe(
      "/en/forgot-password?error=link",
    );
    expect(await redirectTarget(() => run({ ...ok, locale: "he" }))).toBe(
      "/forgot-password?error=link",
    );
  });

  it("an unknown locale is Hebrew", async () => {
    ssr.updateUser.mockResolvedValue({ data: { user: null }, error: api(401) });
    expect(await redirectTarget(() => run({ ...ok, locale: "xx" }))).toBe(
      "/forgot-password?error=link",
    );
  });

  it("the password is in no returned state", async () => {
    for (const error of [
      api(422, "same_password"),
      api(422, "weak_password"),
      api(500, "unexpected_failure"),
      api(400, "something_new"),
    ]) {
      ssr.updateUser.mockResolvedValue({ data: { user: null }, error });
      expect(
        JSON.stringify(await run({ password: "SECRET-PASSWORD", locale: "en" })),
      ).not.toContain("SECRET");
    }
  });
});

describe("B11: logs", () => {
  it("an unavailable and a generic answer log one line each: name, code and status only", async () => {
    for (const error of [
      new AuthApiError("SECRET-PASSWORD in the message a@example.com", 500, "unexpected_failure"),
      new AuthApiError("SECRET-PASSWORD", 400, "something_new"),
      new AuthRetryableFetchError("SECRET-PASSWORD", 0),
    ]) {
      vi.mocked(console.error).mockClear();
      ssr.updateUser.mockResolvedValue({ data: { user: null }, error });
      await run({ password: "SECRET-PASSWORD", locale: "en" });
      expect(console.error).toHaveBeenCalledTimes(1);
      const line = String(vi.mocked(console.error).mock.calls[0]![0]);
      expect(line).toMatch(/^\[web\] password update: \w+ code=\S+ status=\S+$/);
      for (const leaked of ["SECRET", "a@example.com", "sb-127", "base64-x"]) {
        expect(line).not.toContain(leaked);
      }
    }
  });

  it("a thrown error logs its name only", async () => {
    ssr.updateUser.mockRejectedValue(new TypeError("SECRET-PASSWORD"));
    await run({ password: "SECRET-PASSWORD", locale: "en" });
    expect(console.error).toHaveBeenCalledTimes(1);
    expect(String(vi.mocked(console.error).mock.calls[0]![0])).toBe(
      "[web] password update: TypeError",
    );
  });

  it("an answer the person caused logs nothing", async () => {
    for (const error of [api(422, "same_password"), api(422, "weak_password"), api(429)]) {
      ssr.updateUser.mockResolvedValue({ data: { user: null }, error });
      await run();
    }
    await run({ password: "", locale: "en" });
    expect(console.error).not.toHaveBeenCalled();
  });
});
