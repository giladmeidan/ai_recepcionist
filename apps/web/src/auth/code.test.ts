import { AuthApiError, AuthRetryableFetchError, AuthUnknownError } from "@supabase/supabase-js";
import { describe, expect, it } from "vitest";
import { AuthTimeoutError } from "./auth-timeout";
import { codeRequestAnswer, codeVerifyFailure } from "./code-answers";
import { cleanCode, CODE_EXPIRY_S, isPastExpiry } from "./code";

describe("cleanCode: exactly 6 ASCII digits once spaces and dashes are gone", () => {
  it.each([
    ["123456", "123456"],
    ["123 456", "123456"],
    ["123-456", "123456"],
    ["  123456\n", "123456"],
    [" 1 2 3 – 4 5 6 ", "123456"],
    // An RTL copy can carry an invisible direction mark.
    ["‎123456‏", "123456"],
    [" 123 456", "123456"],
  ])("%j gives %j", (raw, clean) => {
    expect(cleanCode(raw)).toBe(clean);
  });

  it.each([
    "",
    "   ",
    "12345",
    "1234567",
    "12345a",
    "abcdef",
    "١٢٣٤٥٦", // Arabic-Indic digits are not ASCII digits
    "12.3456",
    "123456\u0000",
  ])("refuses %j", (raw) => {
    expect(cleanCode(raw)).toBeNull();
  });

  it("refuses a value that is not a string (a missing field, a repeated one, a file)", () => {
    expect(cleanCode(null)).toBeNull();
    expect(cleanCode(undefined)).toBeNull();
    expect(cleanCode(new File(["123456"], "code.txt"))).toBeNull();
  });
});

describe("isPastExpiry: the step's send time against Auth's otp_expiry", () => {
  const sent = 1_700_000_000_000;
  it("is past only after CODE_EXPIRY_S seconds", () => {
    expect(isPastExpiry(String(sent), sent + CODE_EXPIRY_S * 1000)).toBe(false);
    expect(isPastExpiry(String(sent), sent + CODE_EXPIRY_S * 1000 + 1)).toBe(true);
  });
  it.each([null, undefined, "", "abc", "1.5", "-5", "0", "1e3", "NaN", "9".repeat(30)])(
    "is not past for the unusable value %j (the plain wrong-code message then)",
    (value) => {
      expect(isPastExpiry(value, sent + 10 * CODE_EXPIRY_S * 1000)).toBe(false);
    },
  );
  it("is not past for a send time in the future", () => {
    expect(isPastExpiry(String(sent + 5_000), sent)).toBe(false);
  });
});

const api = (status: number, code: string) => new AuthApiError("m", status, code);

describe("codeRequestAnswer: what a request for a code may say (account enumeration)", () => {
  it.each([
    ["no account (otp_disabled, 422)", api(422, "otp_disabled")],
    ["the per-account send limit", api(429, "over_email_send_rate_limit")],
    ["a failed mail (500)", new AuthRetryableFetchError("m", 500)],
    ["an unknown 4xx", api(400, "something_new")],
    ["email_address_invalid, raised after the account lookup", api(400, "email_address_invalid")],
    ["something that is not an Auth error", new Error("boom")],
    ["our own deadline error", new AuthTimeoutError("late")],
  ])("%s is the sent answer", (_name, error) => {
    expect(codeRequestAnswer(error, false)).toBeNull();
  });

  it("is the sent answer when the fetch hit the deadline after the request left", () => {
    expect(codeRequestAnswer(new AuthRetryableFetchError("m", 0), true)).toBeNull();
  });

  it.each([
    ["the IP limit", api(429, "over_request_rate_limit"), "rateLimited"],
    [
      "validation_failed (before the account is looked up)",
      api(400, "validation_failed"),
      "emailInvalid",
    ],
    ["a refused connection", new AuthRetryableFetchError("m", 0), "codeUnavailable"],
    ["a 502", new AuthRetryableFetchError("m", 502), "codeUnavailable"],
    ["a 503", new AuthRetryableFetchError("m", 503), "codeUnavailable"],
  ] as const)("%s", (_name, error, key) => {
    expect(codeRequestAnswer(error, false)).toBe(key);
  });
});

describe("codeVerifyFailure: one message for every refusal", () => {
  it.each([
    [
      "wrong, used, replaced, another address's or no account (403 otp_expired)",
      api(403, "otp_expired"),
    ],
    ["a token missing (400 validation_failed)", api(400, "validation_failed")],
    ["an unknown 4xx", api(422, "something_new")],
    ["a 401", api(401, "bad_jwt")],
    ["an unknown Auth error", new AuthUnknownError("m", new Error("x"))],
  ])("%s is codeWrong before the expiry and codeExpired after it", (_name, error) => {
    expect(codeVerifyFailure(error, false)).toBe("codeWrong");
    expect(codeVerifyFailure(error, true)).toBe("codeExpired");
  });

  it.each([
    ["the IP limit", api(429, "over_request_rate_limit")],
    ["any 429", api(429, "something")],
  ])("%s is rateLimited, expired or not", (_name, error) => {
    expect(codeVerifyFailure(error, false)).toBe("rateLimited");
    expect(codeVerifyFailure(error, true)).toBe("rateLimited");
  });

  it.each([
    ["a refused connection or a deadline in the fetch", new AuthRetryableFetchError("m", 0)],
    ["a 500", api(500, "unexpected_failure")],
    ["a 502", new AuthRetryableFetchError("m", 502)],
    ["our own deadline", new AuthTimeoutError("late")],
    ["something that is not an Auth error", new Error("boom")],
  ])("%s is codeUnavailable, expired or not", (_name, error) => {
    expect(codeVerifyFailure(error, false)).toBe("codeUnavailable");
    expect(codeVerifyFailure(error, true)).toBe("codeUnavailable");
  });
});
