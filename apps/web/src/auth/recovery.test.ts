import { AuthApiError, AuthRetryableFetchError, AuthUnknownError } from "@supabase/supabase-js";
import { describe, expect, it } from "vitest";
import { AuthTimeoutError } from "./auth-timeout";
import { answerFor, recoveryRedirectUrl, requestOrigin } from "./recovery";

describe("requestOrigin", () => {
  it.each(["http://127.0.0.1:3029", "http://localhost:3029", "https://app.example.com"])(
    "accepts the bare origin %s",
    (origin) => expect(requestOrigin(origin)).toBe(origin),
  );
  it.each([
    null,
    "",
    "null",
    "http://127.0.0.1:3029/",
    "http://127.0.0.1:3029/path",
    "http://127.0.0.1:3029?x=1",
    "http://127.0.0.1:3029#x",
    "http://user:pw@127.0.0.1:3029",
    "ftp://127.0.0.1",
    "javascript:alert(1)",
    "//evil.example",
    "evil.example",
  ])("refuses %j", (value) => expect(requestOrigin(value)).toBeNull());
});

describe("recoveryRedirectUrl", () => {
  it("is the origin and a fixed path, with the locale prefix in English only", () => {
    expect(recoveryRedirectUrl("http://127.0.0.1:3029", "he")).toBe(
      "http://127.0.0.1:3029/auth/recovery",
    );
    expect(recoveryRedirectUrl("http://127.0.0.1:3029", "en")).toBe(
      "http://127.0.0.1:3029/en/auth/recovery",
    );
  });
});

const api = (status: number, code: string) => new AuthApiError("m", status, code);

describe("answerFor: only what cannot depend on the account has its own answer", () => {
  it.each([
    ["the IP limit", api(429, "over_request_rate_limit"), false, "rateLimited"],
    ["validation_failed", api(400, "validation_failed"), false, "emailInvalid"],
    [
      "a refused connection",
      new AuthRetryableFetchError("fetch failed", 0),
      false,
      "resetUnavailable",
    ],
    ["a 502", new AuthRetryableFetchError("bad gateway", 502), false, "resetUnavailable"],
    ["a 503", new AuthRetryableFetchError("down", 503), false, "resetUnavailable"],
    ["a 504", new AuthRetryableFetchError("slow", 504), false, "resetUnavailable"],
  ] as const)("%s", (_name, error, timedOut, expected) => {
    expect(answerFor(error, timedOut)).toBe(expected);
  });

  it.each([
    ["the one-per-second account limit", api(429, "over_email_send_rate_limit"), false],
    ["a 500", api(500, "unexpected_failure"), false],
    [
      "email_address_invalid (raised after the account lookup, so it must not show)",
      api(400, "email_address_invalid"),
      false,
    ],
    [
      "a 500 as auth-js raises it (retryable, status 500)",
      new AuthRetryableFetchError("mail failed", 500),
      false,
    ],
    ["a 400 with an unknown code", api(400, "something_new"), false],
    ["a 429 with no code", new AuthApiError("m", 429, undefined), false],
    ["our own deadline error", new AuthTimeoutError("no answer"), false],
    [
      "a fetch that hit the deadline (auth-js calls it retryable)",
      new AuthRetryableFetchError("t", 0),
      true,
    ],
    ["an unknown auth error", new AuthUnknownError("x", new Error("x")), false],
    ["a thrown Error", new Error("boom"), false],
  ])("%s gets the sent answer (null)", (_name, error, timedOut) => {
    expect(answerFor(error, timedOut)).toBeNull();
  });
});
