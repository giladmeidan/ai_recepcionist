import { AuthApiError, AuthRetryableFetchError } from "@supabase/supabase-js";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fakeCookieStore, redirectTarget, resetSsr, ssr, TEST_SUPABASE_ENV } from "./test-support";

vi.mock("@supabase/ssr", async () => (await import("./test-support")).ssrModule);
const store = vi.hoisted(() => ({ current: undefined as unknown, headers: new Headers() }));
vi.mock("next/headers", () => ({
  cookies: async () => store.current,
  headers: async () => store.headers,
}));

import { AUTH_DOWN_HEADER } from "./auth-timeout";
import { requestCodeAction, verifyCodeAction } from "./code-actions";
import { CODE_EXPIRY_S, type CodeRequestState, type CodeVerifyState } from "./code";
import { RESET_FLOOR_MS } from "./recovery";

const EMPTY_REQUEST: CodeRequestState = { email: "", sent: false, sentAt: null, error: null };
const EMPTY_VERIFY: CodeVerifyState = { email: "", error: null };

function form(fields: Record<string, string | File>) {
  const data = new FormData();
  for (const [key, value] of Object.entries(fields)) data.set(key, value);
  return data;
}
const api = (status: number, code: string) => new AuthApiError("m", status, code);

// Runs an action under fake timers and reports how long it took (fake milliseconds).
async function timed<T>(run: () => Promise<T>) {
  const started = Date.now();
  let finishedAt: number | undefined;
  const pending = run().then((state) => {
    finishedAt = Date.now();
    return state;
  });
  await vi.advanceTimersByTimeAsync(10_000);
  const state = await pending;
  return { state, took: finishedAt! - started, started };
}

beforeEach(() => {
  resetSsr();
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-12-07T10:00:00Z"));
  store.current = fakeCookieStore();
  store.headers = new Headers();
  for (const [k, v] of Object.entries(TEST_SUPABASE_ENV)) vi.stubEnv(k, v);
  vi.spyOn(console, "error").mockImplementation(() => {});
  ssr.signInWithOtp.mockResolvedValue({ data: {}, error: null });
  ssr.verifyOtp.mockResolvedValue({ data: { session: { access_token: "t" } }, error: null });
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe("requestCodeAction", () => {
  const ok = { email: " a@example.com ", locale: "en" };
  const request = (fields: Record<string, string | File> = ok) =>
    timed(() => requestCodeAction(EMPTY_REQUEST, form(fields)));

  it("asks Auth once, for the trimmed address, to sign in only and with no redirect URL", async () => {
    const { state, started } = await request();
    expect(state).toEqual({ email: "a@example.com", sent: true, sentAt: started, error: null });
    expect(ssr.signInWithOtp).toHaveBeenCalledTimes(1);
    expect(ssr.signInWithOtp).toHaveBeenCalledWith({
      email: "a@example.com",
      options: { shouldCreateUser: false },
    });
  });

  it("ignores a next, a redirect_to or an origin the form carries", async () => {
    await request({ ...ok, next: "//evil.example", redirect_to: "https://evil.example" });
    expect(ssr.signInWithOtp).toHaveBeenCalledWith({
      email: "a@example.com",
      options: { shouldCreateUser: false },
    });
  });

  it.each([
    ["", "emailRequired"],
    ["   ", "emailRequired"],
    ["not-an-email", "emailInvalid"],
    ["a@b@c", "emailInvalid"],
    ["a".repeat(250) + "@x.com", "emailInvalid"],
  ])("answers %j with %s at once and asks nobody", async (email, error) => {
    const { state, took } = await request({ ...ok, email });
    expect(state).toEqual({ email: email.trim(), sent: false, sentAt: null, error });
    expect(took).toBe(0);
    expect(ssr.signInWithOtp).not.toHaveBeenCalled();
  });

  it("refuses an address that is not a string", async () => {
    const { state } = await request({ email: new File(["a@example.com"], "a.txt") });
    expect(state.error).toBe("emailRequired");
    expect(ssr.signInWithOtp).not.toHaveBeenCalled();
  });

  describe("the same state and the same time, whatever Auth said about the account", () => {
    const sameAsKnown = [
      [
        "no account (422 otp_disabled)",
        () => ssr.signInWithOtp.mockResolvedValue({ data: {}, error: api(422, "otp_disabled") }),
      ],
      [
        "the per-account limit (429)",
        () =>
          ssr.signInWithOtp.mockResolvedValue({
            data: {},
            error: api(429, "over_email_send_rate_limit"),
          }),
      ],
      [
        "a failed mail (500)",
        () =>
          ssr.signInWithOtp.mockResolvedValue({
            data: {},
            error: new AuthRetryableFetchError("m", 500),
          }),
      ],
      ["a thrown error", () => ssr.signInWithOtp.mockRejectedValue(new Error("boom"))],
      [
        "an unknown 4xx",
        () => ssr.signInWithOtp.mockResolvedValue({ data: {}, error: api(400, "new_code") }),
      ],
    ] as const;

    it.each(sameAsKnown)("%s", async (_name, arrange) => {
      const known = await request();
      arrange();
      const other = await request();
      expect(other.state).toEqual({ ...known.state, sentAt: other.started });
      expect(other.state.sent).toBe(true);
      expect(other.took).toBe(RESET_FLOOR_MS);
      expect(known.took).toBe(RESET_FLOOR_MS);
    });
  });

  it.each([
    ["the IP limit", api(429, "over_request_rate_limit"), "rateLimited"],
    ["validation_failed", api(400, "validation_failed"), "emailInvalid"],
    ["a refused connection", new AuthRetryableFetchError("m", 0), "codeUnavailable"],
    ["a 502", new AuthRetryableFetchError("m", 502), "codeUnavailable"],
  ] as const)("%s: %s, after the floor", async (_name, failure, error) => {
    ssr.signInWithOtp.mockResolvedValue({ data: {}, error: failure });
    const { state, took } = await request();
    expect(state).toEqual({ email: "a@example.com", sent: false, sentAt: null, error });
    expect(took).toBe(RESET_FLOOR_MS);
  });

  it("is unavailable at once when Auth is not configured", async () => {
    vi.unstubAllEnvs();
    vi.stubEnv("SUPABASE_URL", "");
    vi.stubEnv("SUPABASE_PUBLISHABLE_KEY", "");
    const { state, took } = await request();
    expect(state.error).toBe("codeUnavailable");
    expect(took).toBe(0);
    expect(ssr.signInWithOtp).not.toHaveBeenCalled();
  });

  it("is unavailable at once when the proxy found Auth down", async () => {
    store.headers = new Headers({ [AUTH_DOWN_HEADER]: "1" });
    const { state, took } = await request();
    expect(state.error).toBe("codeUnavailable");
    expect(took).toBe(0);
    expect(ssr.signInWithOtp).not.toHaveBeenCalled();
  });

  describe("the log", () => {
    it("holds the error's name, code and status, and never the address", async () => {
      ssr.signInWithOtp.mockResolvedValue({
        data: {},
        error: new AuthRetryableFetchError("secret.person@example.com failed", 502),
      });
      await request({ ...ok, email: "secret.person@example.com" });
      const lines = vi.mocked(console.error).mock.calls.map((call) => call.join(" "));
      expect(lines).toEqual(["[web] code request: AuthRetryableFetchError code=- status=502"]);
    });

    it("says nothing for an unknown address, the per-account limit or a plain success", async () => {
      await request();
      ssr.signInWithOtp.mockResolvedValue({ data: {}, error: api(422, "otp_disabled") });
      await request();
      ssr.signInWithOtp.mockResolvedValue({
        data: {},
        error: api(429, "over_email_send_rate_limit"),
      });
      await request();
      expect(console.error).not.toHaveBeenCalled();
    });

    it("says one line for the IP limit", async () => {
      ssr.signInWithOtp.mockResolvedValue({ data: {}, error: api(429, "over_request_rate_limit") });
      await request();
      expect(vi.mocked(console.error).mock.calls).toHaveLength(1);
    });
  });

  it("gives the client no way to write a cookie or read the session", async () => {
    store.current = fakeCookieStore([
      { name: "sb-127-auth-token", value: "session" },
      { name: "sb-127-auth-token.0", value: "chunk" },
      { name: "other", value: "x" },
    ]);
    await request();
    const methods = ssr.options!.cookies;
    expect((await methods.getAll!())?.map((c) => c.name)).toEqual(["other"]);
    methods.setAll!([{ name: "sb-127-auth-token-code-verifier", value: "v", options: {} }], {});
    expect((store.current as ReturnType<typeof fakeCookieStore>).set).not.toHaveBeenCalled();
  });
});

describe("verifyCodeAction", () => {
  const ok = {
    email: " a@example.com ",
    code: "123456",
    locale: "en",
    next: "/account",
    sentAt: String(Date.now()),
  };
  const verify = (fields: Record<string, string | File> = ok) =>
    timed(() => verifyCodeAction(EMPTY_VERIFY, form(fields)));
  const redirected = async (fields: Record<string, string | File> = ok) =>
    redirectTarget(() => verifyCodeAction(EMPTY_VERIFY, form(fields)));

  it("verifies the trimmed address and the cleaned code as an email code, then redirects at once", async () => {
    expect(await redirected()).toBe("/en/account");
    expect(ssr.verifyOtp).toHaveBeenCalledTimes(1);
    expect(ssr.verifyOtp).toHaveBeenCalledWith({
      email: "a@example.com",
      token: "123456",
      type: "email",
    });
  });

  it("redirects to the Hebrew page without a prefix", async () => {
    expect(await redirected({ ...ok, locale: "he" })).toBe("/account");
  });

  it.each(["123 456", "123-456", "  123456  ", " 123 – 456\n"])(
    "signs in with the pasted code %j",
    async (code) => {
      await redirected({ ...ok, code });
      expect(ssr.verifyOtp).toHaveBeenCalledWith(expect.objectContaining({ token: "123456" }));
    },
  );

  it.each(["//evil.example", "/\\evil.example", "https://evil.example", "/%2F%2Fevil.example", ""])(
    "sends next %j to the businesses page instead",
    async (next) => {
      expect(await redirected({ ...ok, next })).toBe("/en/businesses");
    },
  );

  it("goes to the businesses page when next is missing", async () => {
    const data = form(ok);
    data.delete("next");
    expect(await redirectTarget(() => verifyCodeAction(EMPTY_VERIFY, data))).toBe("/en/businesses");
  });

  it.each(["", "12345", "1234567", "abcdef", "12 34 5", "١٢٣٤٥٦", "123456a"])(
    "shows the 6-digit message for %j and sends nothing to Auth",
    async (code) => {
      const { state, took } = await verify({ ...ok, code });
      expect(state).toEqual({ email: "a@example.com", error: "codeFormat" });
      expect(took).toBe(0);
      expect(ssr.verifyOtp).not.toHaveBeenCalled();
    },
  );

  it("shows it for a missing code field too", async () => {
    const data = form(ok);
    data.delete("code");
    const { state } = await timed(() => verifyCodeAction(EMPTY_VERIFY, data));
    expect(state.error).toBe("codeFormat");
    expect(ssr.verifyOtp).not.toHaveBeenCalled();
  });

  it.each([
    ["", "emailRequired"],
    ["nope", "emailInvalid"],
  ])("checks the address again: %j gives %s and sends nothing", async (email, error) => {
    const { state } = await verify({ ...ok, email });
    expect(state.error).toBe(error);
    expect(ssr.verifyOtp).not.toHaveBeenCalled();
  });

  describe("every refusal is one message, after the floor", () => {
    const refusals = [
      [
        "wrong, used, replaced or another address's code, or no account (403 otp_expired)",
        api(403, "otp_expired"),
      ],
      ["a 422", api(422, "something")],
      ["a 400 validation_failed", api(400, "validation_failed")],
    ] as const;

    it.each(refusals)("%s", async (_name, failure) => {
      ssr.verifyOtp.mockResolvedValue({ data: { session: null }, error: failure });
      const { state, took } = await verify();
      expect(state).toEqual({ email: "a@example.com", error: "codeWrong" });
      expect(took).toBe(RESET_FLOOR_MS);
      expect(console.error).not.toHaveBeenCalled();
    });

    it("says the code expired when the send time is more than the code's life ago", async () => {
      ssr.verifyOtp.mockResolvedValue({ data: { session: null }, error: api(403, "otp_expired") });
      const sentAt = String(Date.now() - (CODE_EXPIRY_S * 1000 + 1));
      const { state, took } = await verify({ ...ok, sentAt });
      expect(state.error).toBe("codeExpired");
      expect(took).toBe(RESET_FLOOR_MS);
    });

    // The send time is made inside the test, from the fake clock the action reads.
    it.each([
      ["a send time just inside the code's life", () => String(Date.now() - CODE_EXPIRY_S * 1000)],
      ["no send time", () => ""],
      ["a forged send time", () => "soon"],
    ])("keeps the plain message for %s", async (_name, sentAtNow) => {
      ssr.verifyOtp.mockResolvedValue({ data: { session: null }, error: api(403, "otp_expired") });
      expect((await verify({ ...ok, sentAt: sentAtNow() })).state.error).toBe("codeWrong");
    });
  });

  it.each([
    ["the IP limit", api(429, "over_request_rate_limit"), "rateLimited"],
    ["a refused connection", new AuthRetryableFetchError("m", 0), "codeUnavailable"],
    ["a 500", api(500, "unexpected_failure"), "codeUnavailable"],
    ["a thrown error", new Error("boom"), "codeUnavailable"],
  ] as const)("%s is %s, with one log line", async (_name, failure, error) => {
    ssr.verifyOtp.mockImplementation(async () => {
      if (failure instanceof AuthApiError || failure instanceof AuthRetryableFetchError) {
        return { data: { session: null }, error: failure };
      }
      throw failure;
    });
    const { state, took } = await verify();
    expect(state).toEqual({ email: "a@example.com", error });
    expect(took).toBe(RESET_FLOOR_MS);
    expect(vi.mocked(console.error).mock.calls).toHaveLength(1);
  });

  it("logs the name, code and status, and never the address, the code or the send time", async () => {
    ssr.verifyOtp.mockResolvedValue({
      data: { session: null },
      error: new AuthRetryableFetchError("secret.person@example.com 654321", 502),
    });
    await verify({ ...ok, email: "secret.person@example.com", code: "654321" });
    const lines = vi.mocked(console.error).mock.calls.map((call) => call.join(" "));
    expect(lines).toEqual(["[web] code verification: AuthRetryableFetchError code=- status=502"]);
  });

  it("does not sign anybody in when Auth says yes and sends no session", async () => {
    ssr.verifyOtp.mockResolvedValue({ data: { session: null }, error: null });
    const { state } = await verify();
    expect(state.error).toBe("codeUnavailable");
    expect(console.error).toHaveBeenCalledTimes(1);
  });

  it("is unavailable at once when Auth is not configured or known to be down", async () => {
    store.headers = new Headers({ [AUTH_DOWN_HEADER]: "1" });
    const down = await verify();
    expect(down.state.error).toBe("codeUnavailable");
    expect(down.took).toBe(0);
    store.headers = new Headers();
    vi.unstubAllEnvs();
    vi.stubEnv("SUPABASE_URL", "");
    vi.stubEnv("SUPABASE_PUBLISHABLE_KEY", "");
    const none = await verify();
    expect(none.state.error).toBe("codeUnavailable");
    expect(ssr.verifyOtp).not.toHaveBeenCalled();
  });
});
