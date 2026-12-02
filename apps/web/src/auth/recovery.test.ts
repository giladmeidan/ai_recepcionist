import {
  AuthApiError,
  AuthPKCECodeVerifierMissingError,
  AuthRetryableFetchError,
  AuthSessionMissingError,
  AuthUnknownError,
} from "@supabase/supabase-js";
import { describe, expect, it } from "vitest";
import { AuthTimeoutError } from "./auth-timeout";
import {
  answerFor,
  callbackFailure,
  callbackParams,
  hasFreshRecovery,
  recoveryRedirectUrl,
  requestOrigin,
  resetFailure,
} from "./recovery";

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

describe("callbackParams (T092 B2)", () => {
  const params = (query: string) => new URLSearchParams(query);
  const ID = "0123456789abcdef0123456789abcdef";

  it("returns the one code and the one flow id", () => {
    expect(callbackParams(params(`code=c-1&sb_flow_id=${ID}`))).toEqual({
      code: "c-1",
      flowId: ID,
    });
  });

  it.each([
    ["nothing", ""],
    ["Auth's error redirect", "error=access_denied&error_code=otp_expired&error_description=x"],
    ["no flow id", "code=c"],
    ["no code", `sb_flow_id=${ID}`],
    ["an empty code", `code=&sb_flow_id=${ID}`],
    ["an empty flow id", "code=c&sb_flow_id="],
    ["a repeated code", `code=a&code=b&sb_flow_id=${ID}`],
    ["a repeated flow id", `code=c&sb_flow_id=${ID}&sb_flow_id=${ID}`],
    ["a flow id that is too short", "code=c&sb_flow_id=abc"],
    ["a flow id of 65 characters", `code=c&sb_flow_id=${"a".repeat(65)}`],
    ["a flow id with a slash", "code=c&sb_flow_id=abcdefgh%2Fijkl"],
    ["a flow id with a dot", "code=c&sb_flow_id=abcdefgh.ijkl"],
    ["a flow id with a space", "code=c&sb_flow_id=abcdefgh%20ijkl"],
  ])("returns null for %s", (_name, query) => {
    expect(callbackParams(params(query))).toBeNull();
  });

  it("ignores next and redirect_to", () => {
    expect(
      callbackParams(params(`code=c&sb_flow_id=${ID}&next=//evil.example&redirect_to=https://e.x`)),
    ).toEqual({ code: "c", flowId: ID });
  });
});

describe("callbackFailure (T092 B2)", () => {
  const api = (status: number, code?: string) => new AuthApiError("m", status, code);

  it.each([
    ["flow_state_not_found", api(404, "flow_state_not_found")],
    ["bad_code_verifier", api(400, "bad_code_verifier")],
    ["flow_state_expired", api(400, "flow_state_expired")],
    ["an unknown code", api(400, "something_new")],
    ["a 401", api(401)],
    ["a 422", api(422)],
    ["the library's own missing verifier", new AuthPKCECodeVerifierMissingError()],
  ])("%s is a link that no longer works", (_name, error) => {
    expect(callbackFailure(error)).toBe("link");
  });

  it.each([
    ["a refused connection", new AuthRetryableFetchError("down", 0)],
    ["a 502", new AuthRetryableFetchError("down", 502)],
    ["a 500", api(500, "unexpected_failure")],
    ["the deadline", new AuthTimeoutError("no answer")],
    ["a 429", api(429, "over_request_rate_limit")],
    ["a 429 without a code", api(429)],
    ["a thrown TypeError", new TypeError("fetch failed")],
    ["a thrown string", "boom"],
  ])("%s is unavailable", (_name, error) => {
    expect(callbackFailure(error)).toBe("unavailable");
  });
});

describe("hasFreshRecovery (T092 D6, B4)", () => {
  const NOW = 1_800_000_000_000;
  const at = (ageSeconds: number) => Math.floor(NOW / 1000) - ageSeconds;
  const entry = (method: string, ageSeconds: number) => ({ method, timestamp: at(ageSeconds) });

  it("accepts a recovery entry 10 s old, and one exactly 3600 s old", () => {
    expect(hasFreshRecovery({ amr: [entry("recovery", 10)] }, NOW)).toBe(true);
    expect(hasFreshRecovery({ amr: [entry("recovery", 3600)] }, NOW)).toBe(true);
  });

  it("accepts a fresh recovery entry among others, in any order", () => {
    expect(hasFreshRecovery({ amr: [entry("password", 5), entry("recovery", 7)] }, NOW)).toBe(true);
    expect(hasFreshRecovery({ amr: [entry("recovery", 7000), entry("recovery", 7)] }, NOW)).toBe(
      true,
    );
  });

  it("a timestamp in the future counts as fresh (a skewed clock; the claims are signed), by design", () => {
    expect(hasFreshRecovery({ amr: [entry("recovery", -30)] }, NOW)).toBe(true);
    expect(hasFreshRecovery({ amr: [entry("recovery", -7200)] }, NOW)).toBe(true);
  });

  it.each([
    ["a recovery entry 3601 s old", { amr: [{ method: "recovery", timestamp: at(3601) }] }],
    ["a password entry", { amr: [{ method: "password", timestamp: at(1) }] }],
    ["no amr", {}],
    ["amr that is not a list", { amr: "recovery" }],
    ["amr as a list of strings", { amr: ["recovery"] }],
    ["an entry that is null", { amr: [null] }],
    ["an entry with no timestamp", { amr: [{ method: "recovery" }] }],
    ["a timestamp that is a string", { amr: [{ method: "recovery", timestamp: String(at(5)) }] }],
    ["a timestamp that is NaN", { amr: [{ method: "recovery", timestamp: Number.NaN }] }],
    ["a timestamp that is Infinity", { amr: [{ method: "recovery", timestamp: Infinity }] }],
    ["a method that is not a string", { amr: [{ method: ["recovery"], timestamp: at(1) }] }],
    ["a different case", { amr: [{ method: "Recovery", timestamp: at(1) }] }],
    ["claims that are null", null],
    ["claims that are a string", "recovery"],
  ])("refuses %s", (_name, claims) => {
    expect(hasFreshRecovery(claims, NOW)).toBe(false);
  });
});

describe("resetFailure (T092 B7: the code first, then the status)", () => {
  const api = (status: number, code?: string) => new AuthApiError("m", status, code);

  it.each([
    ["same_password (422)", api(422, "same_password"), "samePassword"],
    ["weak_password (422)", api(422, "weak_password"), "weakPassword"],
    ["over_request_rate_limit", api(429, "over_request_rate_limit"), "rateLimited"],
    ["any 429", api(429), "rateLimited"],
    ["a 429 with an unknown code", api(429, "something_new"), "rateLimited"],
    ["a refused connection", new AuthRetryableFetchError("down", 0), "resetUnavailable"],
    ["a 502", new AuthRetryableFetchError("down", 502), "resetUnavailable"],
    ["a 500", api(500, "unexpected_failure"), "resetUnavailable"],
    ["the deadline", new AuthTimeoutError("no answer"), "resetUnavailable"],
    ["session_not_found (403)", api(403, "session_not_found"), "link"],
    ["bad_jwt (401)", api(401, "bad_jwt"), "link"],
    ["the library's own missing session", new AuthSessionMissingError(), "link"],
    ["a plain 401", api(401), "link"],
    ["a plain 403", api(403), "link"],
    // `reauthentication_needed` is a 401 too: the code is read first, so it is not "the link".
    ["reauthentication_needed (401)", api(401, "reauthentication_needed"), "resetGeneric"],
    ["an unknown code", api(400, "something_new"), "resetGeneric"],
    ["an unknown code with a 422", api(422, "something_new"), "resetGeneric"],
    ["a thrown Error", new Error("boom"), "resetGeneric"],
    ["a thrown string", "boom", "resetGeneric"],
  ])("%s", (_name, error, expected) => {
    expect(resetFailure(error)).toBe(expected);
  });
});
