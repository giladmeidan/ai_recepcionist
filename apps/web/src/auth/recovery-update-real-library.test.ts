// The recovery gate and the password update with the REAL `@supabase/ssr` and auth-js (T092 B4, B6,
// B7): only `next/headers` and the global `fetch` replaced. A real ES256 key signs the tokens and its
// public half is served as Auth's key set, so `getClaims()` really verifies the signature. This pins
// that the real library's own error classes land in the right message (the unit tests build the
// errors by hand), and that a recovery token is accepted and the same token with `password` is not.
//
// No fake clock: ages are set relative to now (real WebCrypto runs in real time).
import crypto from "node:crypto";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fakeCookieStore, redirectTarget, TEST_SUPABASE_ENV } from "./test-support";

const store = vi.hoisted(() => ({ current: undefined as unknown, headers: new Headers() }));
vi.mock("next/headers", () => ({
  cookies: async () => store.current,
  headers: async () => store.headers,
}));

import { updatePasswordAction } from "./recovery-actions";
import { AuthUnavailableError, requireRecoverySession } from "./session";
import type { ResetPasswordState } from "./recovery";

const KID = "11111111-aaaa-bbbb-cccc-222222222222";
const USER = {
  id: "33333333-3333-3333-3333-333333333333",
  aud: "authenticated",
  role: "authenticated",
  email: "b@example.com",
};
const FORGOT = "/en/forgot-password?error=link";
const START: ResetPasswordState = { done: false, error: null };

const b64u = (value: string | Buffer) => Buffer.from(value).toString("base64url");
const now = () => Math.floor(Date.now() / 1000);

const key = crypto.generateKeyPairSync("ec", { namedCurve: "P-256" });
const JWKS = {
  keys: [
    {
      ...key.publicKey.export({ format: "jwk" }),
      kid: KID,
      alg: "ES256",
      use: "sig",
      key_ops: ["verify"],
    },
  ],
};

function token(amr: unknown, header: object = { alg: "ES256", typ: "JWT", kid: KID }) {
  const payload = {
    iss: "http://127.0.0.1:54321/auth/v1",
    aud: "authenticated",
    role: "authenticated",
    sub: USER.id,
    email: USER.email,
    iat: now() - 5,
    exp: now() + 3600,
    session_id: "s1",
    amr,
  };
  const input = `${b64u(JSON.stringify(header))}.${b64u(JSON.stringify(payload))}`;
  const signature = crypto.sign("sha256", Buffer.from(input), {
    key: key.privateKey,
    dsaEncoding: "ieee-p1363",
  });
  return `${input}.${b64u(signature)}`;
}
const recovery = (age: number) => [{ method: "recovery", timestamp: now() - age }];

function withSession(accessToken: string) {
  const session = {
    access_token: accessToken,
    token_type: "bearer",
    expires_in: 3600,
    expires_at: now() + 3600,
    refresh_token: "refresh-token-value",
    user: USER,
  };
  store.current = fakeCookieStore([
    { name: "sb-127-auth-token", value: `base64-${b64u(JSON.stringify(session))}` },
  ]);
}

type Answer = () => Response;
// Auth, as far as these tests need it: the key set and `PUT /user`.
function stubAuth(user: Answer = () => Response.json(USER)) {
  const calls: { method: string; path: string; body: Record<string, unknown> }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: unknown, init?: RequestInit) => {
      const url = new URL(String(input));
      if (url.pathname.endsWith("/.well-known/jwks.json")) return Response.json(JWKS);
      calls.push({
        method: String(init?.method ?? "GET"),
        path: url.pathname,
        body: init?.body ? JSON.parse(String(init.body)) : {},
      });
      if (url.pathname.endsWith("/user")) return user();
      throw new TypeError(`unexpected call ${url.pathname}`);
    }),
  );
  return calls;
}
const updates = (calls: ReturnType<typeof stubAuth>) =>
  calls.filter((c) => c.method === "PUT" && c.path.endsWith("/user"));

const authFail =
  (status: number, code: string, extra: object = {}) =>
  () =>
    Response.json({ code: status, error_code: code, msg: "m", ...extra }, { status });

function form(password: string, locale = "en", account: string = USER.id) {
  const data = new FormData();
  data.set("account", account);
  data.set("password", password);
  data.set("locale", locale);
  return data;
}
const run = (password = "abcd1234", locale = "en", account: string = USER.id) =>
  updatePasswordAction(START, form(password, locale, account));

beforeEach(() => {
  for (const [k, v] of Object.entries(TEST_SUPABASE_ENV)) vi.stubEnv(k, v);
  store.headers = new Headers();
  vi.spyOn(console, "error").mockImplementation(() => {});
  vi.spyOn(console, "warn").mockImplementation(() => {});
  withSession(token(recovery(10)));
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("the gate with a real signed token (B4)", () => {
  it("accepts a token signed with Auth's key and a recovery entry 10 s old", async () => {
    stubAuth();
    const { claims } = await requireRecoverySession("en");
    expect(claims.sub).toBe(USER.id);
    expect(claims.email).toBe(USER.email);
  });

  it("refuses the same token with amr password", async () => {
    stubAuth();
    withSession(token([{ method: "password", timestamp: now() - 1 }]));
    expect(await redirectTarget(() => requireRecoverySession("en"))).toBe(FORGOT);
  });

  it("refuses the same token with a recovery entry older than an hour", async () => {
    stubAuth();
    withSession(token(recovery(3601)));
    expect(await redirectTarget(() => requireRecoverySession("en"))).toBe(FORGOT);
  });

  it("refuses a token with no amr, and one whose amr is a list of strings", async () => {
    stubAuth();
    withSession(token(undefined));
    expect(await redirectTarget(() => requireRecoverySession("en"))).toBe(FORGOT);
    withSession(token(["recovery"]));
    expect(await redirectTarget(() => requireRecoverySession("en"))).toBe(FORGOT);
  });

  it("refuses a recovery token signed with another key", async () => {
    stubAuth();
    const other = crypto.generateKeyPairSync("ec", { namedCurve: "P-256" });
    const good = token(recovery(1)).split(".");
    const forged = crypto.sign("sha256", Buffer.from(`${good[0]}.${good[1]}`), {
      key: other.privateKey,
      dsaEncoding: "ieee-p1363",
    });
    withSession(`${good[0]}.${good[1]}.${b64u(forged)}`);
    expect(await redirectTarget(() => requireRecoverySession("en"))).toBe(FORGOT);
  });

  it("refuses an HS256 token with a recovery amr, even when Auth would accept it", async () => {
    stubAuth();
    const header = { alg: "HS256", typ: "JWT", kid: KID };
    const input = `${b64u(JSON.stringify(header))}.${b64u(
      JSON.stringify({
        sub: USER.id,
        aud: "authenticated",
        exp: now() + 3600,
        amr: recovery(1),
      }),
    )}`;
    const hs = `${input}.${b64u(crypto.createHmac("sha256", "public").update(input).digest())}`;
    withSession(hs);
    const calls = vi.mocked(fetch);
    calls.mockImplementation(async (url: unknown) =>
      String(url).includes("/user") ? Response.json(USER) : Response.json(JWKS),
    );
    expect(await redirectTarget(() => requireRecoverySession("en"))).toBe(FORGOT);
  });

  it("says unavailable, not 'link', when the key set cannot be fetched", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new TypeError("fetch failed");
      }),
    );
    // A token with a key id and a cold cache needs the key set. (A cached one would not call.)
    withSession(token(recovery(1), { alg: "ES256", typ: "JWT", kid: "another-kid-not-cached" }));
    await expect(requireRecoverySession("en")).rejects.toBeInstanceOf(AuthUnavailableError);
  });
});

describe("saving with the real library (B6, B7)", () => {
  it("sends PUT /user with the password exactly as typed, once, and says done", async () => {
    const calls = stubAuth();
    const password = " spaced password ";
    expect(await run(password)).toEqual({ done: true, error: null });
    expect(updates(calls)).toHaveLength(1);
    // The library adds `code_challenge: null`; the password is what counts, and it is not trimmed.
    expect(updates(calls)[0]!.body).toMatchObject({ password });
  });

  it.each([
    ["same_password gives samePassword", authFail(422, "same_password"), "samePassword"],
    [
      "weak_password gives weakPassword",
      authFail(422, "weak_password", { weak_password: { reasons: ["length"] } }),
      "weakPassword",
    ],
    [
      "over_request_rate_limit gives rateLimited",
      authFail(429, "over_request_rate_limit"),
      "rateLimited",
    ],
    [
      "a 429 with another code gives rateLimited",
      authFail(429, "over_email_send_rate_limit"),
      "rateLimited",
    ],
    ["a 500 gives resetUnavailable", authFail(500, "unexpected_failure"), "resetUnavailable"],
    ["a 502 gives resetUnavailable", () => new Response("", { status: 502 }), "resetUnavailable"],
    [
      "a refused connection gives resetUnavailable",
      () => {
        throw new TypeError("fetch failed");
      },
      "resetUnavailable",
    ],
    [
      "our 3 s deadline gives resetUnavailable",
      () => {
        throw new DOMException("The operation was aborted due to timeout", "TimeoutError");
      },
      "resetUnavailable",
    ],
    [
      "reauthentication_needed (a 401) gives resetGeneric",
      authFail(401, "reauthentication_needed"),
      "resetGeneric",
    ],
    ["an unknown code gives resetGeneric", authFail(400, "something_new"), "resetGeneric"],
  ])("%s", async (name, answer, expected) => {
    const calls = stubAuth(answer);
    expect(name).toContain(expected);
    expect(await run()).toEqual({ done: false, error: expected });
    expect(updates(calls)).toHaveLength(1);
  });

  it.each([
    ["session_not_found", authFail(403, "session_not_found")],
    ["bad_jwt", authFail(401, "bad_jwt")],
    ["any other 401", authFail(401, "no_authorization")],
    ["any other 403", authFail(403, "not_admin")],
  ])("%s: redirects to the forgot page", async (_name, answer) => {
    stubAuth(answer);
    expect(await redirectTarget(() => run())).toBe(FORGOT);
  });

  it("makes no call to Auth for a password that fails the checks", async () => {
    const calls = stubAuth();
    for (const password of ["", "1234567", "א".repeat(37)]) await run(password);
    expect(updates(calls)).toEqual([]);
  });

  it("B's jar and a form that was shown for A (two tabs): redirects, and nothing is sent to Auth", async () => {
    const calls = stubAuth();
    const A = "99999999-9999-9999-9999-999999999999"; // the session in the jar is USER's (B)
    expect(await redirectTarget(() => run("abcd1234", "en", A))).toBe(FORGOT);
    expect(updates(calls)).toEqual([]);
    // and the same jar with a form shown for B goes through
    expect(await run("abcd1234", "en", USER.id)).toEqual({ done: true, error: null });
    expect(updates(calls)).toHaveLength(1);
  });

  it("makes no update for a session that is not a fresh recovery session", async () => {
    const calls = stubAuth();
    withSession(token([{ method: "password", timestamp: now() - 1 }]));
    expect(await redirectTarget(() => run())).toBe(FORGOT);
    expect(updates(calls)).toEqual([]);
  });

  it("logs no password, email, token or cookie", async () => {
    stubAuth(authFail(500, "unexpected_failure"));
    await run("SECRET-PASSWORD-123");
    const text = [...vi.mocked(console.error).mock.calls, ...vi.mocked(console.warn).mock.calls]
      .flat()
      .map(String)
      .join("\n");
    for (const leaked of ["SECRET", USER.email, "refresh-token-value", "base64-", "sb-127"]) {
      expect(text).not.toContain(leaked);
    }
  });
});
