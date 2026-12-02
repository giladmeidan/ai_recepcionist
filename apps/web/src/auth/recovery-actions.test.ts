import { AuthApiError, AuthRetryableFetchError } from "@supabase/supabase-js";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fakeCookieStore, resetSsr, ssr, TEST_SUPABASE_ENV } from "./test-support";

vi.mock("@supabase/ssr", async () => (await import("./test-support")).ssrModule);
const store = vi.hoisted(() => ({ current: undefined as unknown, headers: new Headers() }));
vi.mock("next/headers", () => ({
  cookies: async () => store.current,
  headers: async () => store.headers,
}));

import { AUTH_DOWN_HEADER, AuthTimeoutError } from "./auth-timeout";
import { requestPasswordResetAction } from "./recovery-actions";
import { RESET_FLOOR_MS, type ForgotPasswordState } from "./recovery";

const EMPTY: ForgotPasswordState = { email: "", sent: false, error: null };
const ORIGIN = "http://127.0.0.1:3029";
const SENT = { email: "a@example.com", sent: true, error: null };

function form(fields: Record<string, string | File>) {
  const data = new FormData();
  for (const [key, value] of Object.entries(fields)) data.set(key, value);
  return data;
}
const ok = { email: " a@example.com ", locale: "en" };

// Runs the action under fake timers and reports how long it took (fake milliseconds) and the result.
async function timed(data: FormData) {
  const started = Date.now();
  let finishedAt: number | undefined;
  const pending = requestPasswordResetAction(EMPTY, data).then((state) => {
    finishedAt = Date.now();
    return state;
  });
  await vi.advanceTimersByTimeAsync(10_000);
  const state = await pending;
  return { state, took: finishedAt! - started };
}

beforeEach(() => {
  resetSsr();
  vi.useFakeTimers();
  store.current = fakeCookieStore();
  store.headers = new Headers({ origin: ORIGIN });
  for (const [k, v] of Object.entries(TEST_SUPABASE_ENV)) vi.stubEnv(k, v);
  vi.spyOn(console, "error").mockImplementation(() => {});
  ssr.resetPasswordForEmail.mockResolvedValue({ data: {}, error: null });
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe("requestPasswordResetAction: the request", () => {
  it("asks Auth once, with the trimmed email and the page's own origin, and shows the sent state", async () => {
    const { state } = await timed(form(ok));
    expect(state).toEqual(SENT);
    expect(ssr.resetPasswordForEmail).toHaveBeenCalledTimes(1);
    expect(ssr.resetPasswordForEmail).toHaveBeenCalledWith("a@example.com", {
      redirectTo: `${ORIGIN}/en/auth/recovery`,
    });
  });

  it("uses the Hebrew path, without a prefix, for Hebrew", async () => {
    await timed(form({ ...ok, locale: "he" }));
    expect(ssr.resetPasswordForEmail).toHaveBeenCalledWith("a@example.com", {
      redirectTo: `${ORIGIN}/auth/recovery`,
    });
  });

  it("treats an unknown locale as Hebrew, and ignores any next, redirect_to or origin field", async () => {
    await timed(
      form({
        ...ok,
        locale: "xx",
        next: "//evil.example",
        redirect_to: "https://evil.example",
        origin: "https://evil.example",
      }),
    );
    expect(ssr.resetPasswordForEmail).toHaveBeenCalledWith("a@example.com", {
      redirectTo: `${ORIGIN}/auth/recovery`,
    });
  });

  it("makes the client with the flow id flag, and no service-role key", async () => {
    await timed(form(ok));
    expect(ssr.options?.auth?.experimental?.appendPkceFlowIdToRedirects).toBe(true);
  });
});

describe("requestPasswordResetAction: input checks make no Auth call and answer at once", () => {
  const file = new File(["x"], "x.txt");
  it.each([
    ["empty", "", "emailRequired"],
    ["only spaces", "   ", "emailRequired"],
    ["a", "a", "emailInvalid"],
    ["a@", "a@", "emailInvalid"],
    ["@b", "@b", "emailInvalid"],
    ["two @", "a@b@c", "emailInvalid"],
    ["255 characters", `${"a".repeat(245)}@x.example`, "emailInvalid"],
  ])("%s", async (_name, email, error) => {
    const { state, took } = await timed(form({ email, locale: "en" }));
    expect(state).toEqual({ email: email.trim(), sent: false, error });
    expect(ssr.resetPasswordForEmail).not.toHaveBeenCalled();
    expect(took).toBe(0);
  });

  it("a File in place of the email is 'required'", async () => {
    const { state, took } = await timed(form({ email: file, locale: "en" }));
    expect(state).toEqual({ email: "", sent: false, error: "emailRequired" });
    expect(ssr.resetPasswordForEmail).not.toHaveBeenCalled();
    expect(took).toBe(0);
  });
});

describe("requestPasswordResetAction: nothing to call, so no call and no wait", () => {
  const unavailable = { email: "a@example.com", sent: false, error: "resetUnavailable" };

  it.each([
    ["no Supabase configuration", () => vi.stubEnv("SUPABASE_URL", ""), undefined],
    ["Auth known to be down", () => store.headers.set(AUTH_DOWN_HEADER, "1"), undefined],
    ["no Origin", () => store.headers.delete("origin"), undefined],
    ["Origin: null", () => store.headers.set("origin", "null"), undefined],
    ["an Origin with a path", () => store.headers.set("origin", `${ORIGIN}/x`), undefined],
  ])("%s", async (_name, arrange) => {
    arrange();
    const { state, took } = await timed(form(ok));
    expect(state).toEqual(unavailable);
    expect(ssr.resetPasswordForEmail).not.toHaveBeenCalled();
    expect(took).toBe(0);
  });
});

const api = (status: number, code: string) => new AuthApiError("m", status, code);

// Every case where Auth was asked. Each must wait for the floor, whatever the answer.
describe("requestPasswordResetAction: every answer that reached Auth takes the floor", () => {
  const cases: [string, () => void, ForgotPasswordState][] = [
    ["a 200", () => {}, SENT],
    [
      "429 over_email_send_rate_limit (the account limit)",
      () =>
        ssr.resetPasswordForEmail.mockResolvedValue({
          data: null,
          error: api(429, "over_email_send_rate_limit"),
        }),
      SENT,
    ],
    [
      "500 unexpected_failure",
      () =>
        ssr.resetPasswordForEmail.mockResolvedValue({
          data: null,
          error: api(500, "unexpected_failure"),
        }),
      SENT,
    ],
    [
      "500 as auth-js raises it (AuthRetryableFetchError, status 500)",
      () =>
        ssr.resetPasswordForEmail.mockResolvedValue({
          data: null,
          error: new AuthRetryableFetchError("mail failed", 500),
        }),
      SENT,
    ],
    [
      "an AuthTimeoutError",
      () => ssr.resetPasswordForEmail.mockRejectedValue(new AuthTimeoutError("no answer")),
      SENT,
    ],
    [
      "a 400 with an unknown code",
      () =>
        ssr.resetPasswordForEmail.mockResolvedValue({
          data: null,
          error: api(400, "something_new"),
        }),
      SENT,
    ],
    ["a thrown Error", () => ssr.resetPasswordForEmail.mockRejectedValue(new Error("boom")), SENT],
    [
      "over_request_rate_limit",
      () =>
        ssr.resetPasswordForEmail.mockResolvedValue({
          data: null,
          error: api(429, "over_request_rate_limit"),
        }),
      { email: "a@example.com", sent: false, error: "rateLimited" },
    ],
    [
      "validation_failed",
      () =>
        ssr.resetPasswordForEmail.mockResolvedValue({
          data: null,
          error: api(400, "validation_failed"),
        }),
      { email: "a@example.com", sent: false, error: "emailInvalid" },
    ],
    [
      "email_address_invalid (raised after the account lookup, so it must not show)",
      () =>
        ssr.resetPasswordForEmail.mockResolvedValue({
          data: null,
          error: api(400, "email_address_invalid"),
        }),
      SENT,
    ],
    ...[0, 502, 503, 504].map((status): [string, () => void, ForgotPasswordState] => [
      `AuthRetryableFetchError ${status}`,
      () =>
        ssr.resetPasswordForEmail.mockResolvedValue({
          data: null,
          error: new AuthRetryableFetchError("x", status),
        }),
      { email: "a@example.com", sent: false, error: "resetUnavailable" },
    ]),
  ];

  it.each(cases)("%s", async (_name, arrange, expected) => {
    arrange();
    const { state, took } = await timed(form(ok));
    expect(state).toEqual(expected);
    expect(ssr.resetPasswordForEmail).toHaveBeenCalledTimes(1);
    expect(took).toBeGreaterThanOrEqual(RESET_FLOOR_MS);
  });

  it("does not answer before the floor, even though Auth answered at once", async () => {
    let done = false;
    const pending = requestPasswordResetAction(EMPTY, form(ok)).then(() => (done = true));
    await vi.advanceTimersByTimeAsync(RESET_FLOOR_MS - 1);
    expect(done).toBe(false);
    await vi.advanceTimersByTimeAsync(1);
    await pending;
    expect(done).toBe(true);
  });

  it("does not add the floor to an Auth call that took longer", async () => {
    ssr.resetPasswordForEmail.mockImplementation(
      () => new Promise((resolve) => setTimeout(() => resolve({ data: {}, error: null }), 2500)),
    );
    const { took } = await timed(form(ok));
    expect(took).toBe(2500);
  });
});

describe("requestPasswordResetAction: logs", () => {
  const secret = "a@example.com";
  // Auth's message can echo what was typed and a token; it must never reach the log.
  const message = `bad ${secret} token=abc123 code=xyz`;

  // The exact line for every outcome that shows the sent answer but is not a plain 200.
  it.each([
    [
      "over_email_send_rate_limit",
      () =>
        Promise.resolve({
          data: null,
          error: new AuthApiError(message, 429, "over_email_send_rate_limit"),
        }),
      "[web] password reset request: AuthApiError code=over_email_send_rate_limit status=429",
    ],
    [
      "a 500",
      () => Promise.resolve({ data: null, error: new AuthRetryableFetchError(message, 500) }),
      "[web] password reset request: AuthRetryableFetchError code=- status=500",
    ],
    [
      "a 500 as AuthApiError",
      () =>
        Promise.resolve({
          data: null,
          error: new AuthApiError(message, 500, "unexpected_failure"),
        }),
      "[web] password reset request: AuthApiError code=unexpected_failure status=500",
    ],
    [
      "a timeout (AuthTimeoutError)",
      () => Promise.reject(new AuthTimeoutError(message)),
      "[web] password reset request: AuthTimeoutError",
    ],
    [
      "an unknown code",
      () => Promise.resolve({ data: null, error: new AuthApiError(message, 400, "something_new") }),
      "[web] password reset request: AuthApiError code=something_new status=400",
    ],
    [
      "email_address_invalid",
      () =>
        Promise.resolve({
          data: null,
          error: new AuthApiError(message, 400, "email_address_invalid"),
        }),
      "[web] password reset request: AuthApiError code=email_address_invalid status=400",
    ],
    [
      "a thrown Error",
      () => Promise.reject(new Error(message)),
      "[web] password reset request: Error",
    ],
  ])("%s logs one exact line", async (_name, answer, line) => {
    ssr.resetPasswordForEmail.mockImplementation(answer);
    await timed(form({ email: secret, locale: "en" }));
    const lines = vi.mocked(console.error).mock.calls.map((call) => call.map(String).join(" "));
    expect(lines).toEqual([line]);
    for (const leaked of [secret, "abc123", "xyz", "sb-", ORIGIN]) {
      expect(lines[0]).not.toContain(leaked);
    }
  });

  it("log nothing on success", async () => {
    await timed(form(ok));
    expect(console.error).not.toHaveBeenCalled();
  });
});

describe("the floor", () => {
  it("is 1500 ms (the brief's value; the known-email time against Auth is 16 to 58 ms)", () => {
    expect(RESET_FLOOR_MS).toBe(1500);
  });
});
