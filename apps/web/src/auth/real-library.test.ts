// The session check and the cookie read and write with the REAL `@supabase/ssr` and auth-js: only
// `next/headers` (the cookie store) and the global `fetch` (Auth) are replaced. An ES256 key is
// generated here and its public half is served as Auth's key set, so nothing needs the stack or a
// `.env`. This pins the library behaviour the security design rests on (a plain Error for
// `alg` none, the `getUser()` fallback for HS256, the cookie options it hands `setAll`) so a version
// bump that changes it turns a test red. The other auth tests stub the library.
import crypto from "node:crypto";
import { AuthUnavailableError, requireUser } from "./session";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fakeCookieStore, redirectTarget, TEST_SUPABASE_ENV } from "./test-support";

const store = vi.hoisted(() => ({ current: undefined as unknown, headers: new Headers() }));
// `refresh()` throws outside a Server Action; what it does is asserted in actions.test.ts.
vi.mock("next/cache", () => ({ refresh: vi.fn() }));
vi.mock("next/headers", () => ({
  cookies: async () => store.current,
  headers: async () => store.headers,
}));

import { signInAction, signOutAction, signUpAction } from "./actions";

const KID = "11111111-aaaa-bbbb-cccc-222222222222";
const USER = {
  id: "33333333-3333-3333-3333-333333333333",
  aud: "authenticated",
  role: "authenticated",
  email: "a@example.com",
};
const SIGN_IN = "/en/sign-in?next=%2Faccount";

const b64u = (value: string | Buffer) => Buffer.from(value).toString("base64url");
const now = () => Math.floor(Date.now() / 1000);

const goodKey = crypto.generateKeyPairSync("ec", { namedCurve: "P-256" });
const otherKey = crypto.generateKeyPairSync("ec", { namedCurve: "P-256" });
const JWKS = {
  keys: [
    {
      ...goodKey.publicKey.export({ format: "jwk" }),
      kid: KID,
      alg: "ES256",
      use: "sig",
      key_ops: ["verify"],
    },
  ],
};

function claims(exp = now() + 3600) {
  return {
    iss: "http://127.0.0.1:54321/auth/v1",
    aud: "authenticated",
    role: "authenticated",
    sub: USER.id,
    email: USER.email,
    iat: now() - 5,
    exp,
    session_id: "s1",
  };
}

function jwt(header: object, payload: object, sign?: (input: string) => Buffer): string {
  const input = `${b64u(JSON.stringify(header))}.${b64u(JSON.stringify(payload))}`;
  return `${input}.${sign ? b64u(sign(input)) : ""}`;
}
const es256 = (key: crypto.KeyObject) => (input: string) =>
  crypto.sign("sha256", Buffer.from(input), { key, dsaEncoding: "ieee-p1363" });

function cookieFor(accessToken: string): string {
  const session = {
    access_token: accessToken,
    token_type: "bearer",
    expires_in: 3600,
    expires_at: now() + 3600,
    refresh_token: "refresh-token-value",
    user: USER,
  };
  return `base64-${b64u(JSON.stringify(session))}`;
}

const validToken = () =>
  jwt({ alg: "ES256", typ: "JWT", kid: KID }, claims(), es256(goodKey.privateKey));

// Auth, as far as these tests need it.
type Routes = {
  jwks?: () => Response;
  user?: () => Response;
  token?: () => Response;
  signup?: () => Response;
  logout?: () => Response;
};
function stubAuth(routes: Routes = {}) {
  const calls: string[] = [];
  const fetchStub = vi.fn(async (input: unknown) => {
    const url = String(input);
    calls.push(url);
    if (url.includes("/.well-known/jwks.json"))
      return (routes.jwks ?? (() => Response.json(JWKS)))();
    if (url.includes("/auth/v1/user"))
      return (
        routes.user ??
        (() => {
          throw new TypeError("fetch failed");
        })
      )();
    if (url.includes("/auth/v1/token"))
      return (
        routes.token ??
        (() => {
          throw new TypeError("fetch failed");
        })
      )();
    if (url.includes("/auth/v1/signup"))
      return (
        routes.signup ??
        (() => {
          throw new TypeError("fetch failed");
        })
      )();
    if (url.includes("/auth/v1/logout"))
      return (
        routes.logout ??
        (() => {
          throw new TypeError("fetch failed");
        })
      )();
    throw new TypeError(`unexpected call ${url}`);
  });
  vi.stubGlobal("fetch", fetchStub);
  return calls;
}

beforeEach(() => {
  for (const [k, v] of Object.entries(TEST_SUPABASE_ENV)) vi.stubEnv(k, v);
  store.headers = new Headers();
  vi.spyOn(console, "error").mockImplementation(() => {});
  vi.spyOn(console, "warn").mockImplementation(() => {});
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const withCookie = (value: string | null) => {
  store.current = fakeCookieStore(value === null ? [] : [{ name: "sb-127-auth-token", value }]);
};
const check = () => requireUser("en", "/account");

describe("requireUser with the real getClaims", () => {
  it("accepts a token signed with the key Auth publishes, and returns its claims and the token", async () => {
    stubAuth();
    const token = validToken();
    withCookie(cookieFor(token));
    const session = await check();
    expect(session.claims.sub).toBe(USER.id);
    expect(session.accessToken).toBe(token);
  });

  it("redirects when the cookie holds a token signed with another key and the real kid", async () => {
    stubAuth();
    withCookie(
      cookieFor(jwt({ alg: "ES256", typ: "JWT", kid: KID }, claims(), es256(otherKey.privateKey))),
    );
    expect(await redirectTarget(check)).toBe(SIGN_IN);
  });

  it("redirects for alg none, which the library answers with a plain Error", async () => {
    stubAuth();
    withCookie(cookieFor(jwt({ alg: "none", typ: "JWT", kid: KID }, claims())));
    expect(await redirectTarget(check)).toBe(SIGN_IN);
  });

  it("redirects for HS256 that Auth itself accepts (the CLI's public secret), because the API would refuse it", async () => {
    stubAuth({ user: () => Response.json(USER) });
    const hs = jwt({ alg: "HS256", typ: "JWT", kid: KID }, claims(), (i) =>
      crypto.createHmac("sha256", "public-local-secret").update(i).digest(),
    );
    withCookie(cookieFor(hs));
    expect(await redirectTarget(check)).toBe(SIGN_IN);
  });

  it("redirects for HS256 that Auth refuses", async () => {
    stubAuth({
      user: () =>
        Response.json({ code: 403, error_code: "bad_jwt", msg: "bad jwt" }, { status: 403 }),
    });
    const hs = jwt({ alg: "HS256", typ: "JWT" }, claims(), (i) =>
      crypto.createHmac("sha256", "guess").update(i).digest(),
    );
    withCookie(cookieFor(hs));
    expect(await redirectTarget(check)).toBe(SIGN_IN);
  });

  it("shows the unavailable state for HS256 when Auth cannot be reached (a redirect would look like a sign-out)", async () => {
    stubAuth();
    const hs = jwt({ alg: "HS256", typ: "JWT", kid: KID }, claims(), (i) =>
      crypto.createHmac("sha256", "x").update(i).digest(),
    );
    withCookie(cookieFor(hs));
    await expect(check()).rejects.toBeInstanceOf(AuthUnavailableError);
  });

  it("redirects for a garbage cookie and for no cookie, without calling Auth", async () => {
    const calls = stubAuth();
    withCookie("base64-AAAA");
    expect(await redirectTarget(check)).toBe(SIGN_IN);
    withCookie("garbage");
    expect(await redirectTarget(check)).toBe(SIGN_IN);
    withCookie(null);
    expect(await redirectTarget(check)).toBe(SIGN_IN);
    expect(calls).toEqual([]);
  });
});

describe("the server client reads and writes the session cookie (supabase-server.ts)", () => {
  const form = (fields: Record<string, string>) => {
    const data = new FormData();
    for (const [k, v] of Object.entries(fields)) data.set(k, v);
    return data;
  };
  const fields = {
    email: "a@example.com",
    password: "right-password",
    locale: "en",
    next: "/account",
  };
  const sessionAnswer = () =>
    Response.json({
      access_token: validToken(),
      token_type: "bearer",
      expires_in: 3600,
      expires_at: now() + 3600,
      refresh_token: "refresh-token-value",
      user: USER,
    });

  it("reads the cookie from the store: a cookie in the store signs the user in, an empty store does not", async () => {
    stubAuth();
    withCookie(cookieFor(validToken()));
    await expect(check()).resolves.toBeTruthy();
    withCookie(null);
    expect(await redirectTarget(check)).toBe(SIGN_IN);
  });

  it("sign-in writes the cookie to the store, HttpOnly, SameSite=Lax, Path=/", async () => {
    stubAuth({ token: sessionAnswer });
    withCookie(null);
    expect(await redirectTarget(() => signInAction({ email: "", error: null }, form(fields)))).toBe(
      "/en/account",
    );
    const cookieStore = store.current as ReturnType<typeof fakeCookieStore>;
    const written = cookieStore.set.mock.calls as unknown as [
      string,
      string,
      Record<string, unknown>,
    ][];
    expect(written.length).toBeGreaterThan(0);
    for (const [name, value, options] of written) {
      expect(name).toMatch(/^sb-127-auth-token(\.\d+)?$/);
      expect(value.length).toBeGreaterThan(0);
      expect(options).toMatchObject({ httpOnly: true, sameSite: "lax", path: "/" });
    }
    const first = written.find(([name]) => /auth-token(\.0)?$/.test(name));
    expect(first?.[1]).toMatch(/^base64-/);
  });

  it("a wrong password writes no cookie and gives the same message as an unknown email", async () => {
    stubAuth({
      token: () =>
        Response.json(
          { error_code: "invalid_credentials", msg: "Invalid login credentials" },
          { status: 400 },
        ),
    });
    withCookie(null);
    const state = await signInAction({ email: "", error: null }, form(fields));
    expect(state).toEqual({ email: "a@example.com", error: "invalidCredentials" });
    expect((store.current as ReturnType<typeof fakeCookieStore>).set).not.toHaveBeenCalled();
  });

  it("sign-out clears the cookie in the store (Max-Age 0) even when Auth cannot be reached", async () => {
    stubAuth();
    withCookie(cookieFor(validToken()));
    expect(await redirectTarget(() => signOutAction(form({ locale: "en" })))).toBe("/en/sign-in");
    const cookieStore = store.current as ReturnType<typeof fakeCookieStore>;
    const written = cookieStore.set.mock.calls as unknown as [
      string,
      string,
      Record<string, unknown>,
    ][];
    const cleared = written.filter(
      ([name, value, options]) =>
        name.startsWith("sb-127-auth-token") && value === "" && options.maxAge === 0,
    );
    expect(cleared.length).toBeGreaterThan(0);
  });
});

describe("sign-up with the real library", () => {
  const form = (fields: Record<string, string>) => {
    const data = new FormData();
    for (const [k, v] of Object.entries(fields)) data.set(k, v);
    return data;
  };
  const fields = {
    email: "a@example.com",
    password: "twelve-chars",
    locale: "en",
    next: "/account",
  };
  const empty = { email: "", error: null };
  const sessionAnswer = () =>
    Response.json({
      access_token: validToken(),
      token_type: "bearer",
      expires_in: 3600,
      expires_at: now() + 3600,
      refresh_token: "refresh-token-value",
      user: USER,
    });
  type Written = [string, string, Record<string, unknown>][];
  const written = () =>
    (store.current as ReturnType<typeof fakeCookieStore>).set.mock.calls as unknown as Written;
  // Whatever the library wrote, none of it is a session cookie: only PKCE verifier names.
  const expectNoSessionCookie = () => {
    for (const [name] of written()) {
      expect(name).not.toMatch(SESSION);
      expect(name).toMatch(VERIFIER);
    }
  };
  const authError = (status: number, body: object) => () => Response.json(body, { status });

  // The session cookie, and the PKCE verifier cookies `signUp` stores before it calls Auth (the
  // library forces the PKCE flow, and keeps the verifier after a success). Anything else is new.
  const SESSION = /^sb-127-auth-token(\.\d+)?$/;
  const VERIFIER = /^sb-127-auth-token(-flows?(-[\w-]+)?)?-code-verifier$/;

  it("signs up and writes the session cookie and only the PKCE verifier cookies, all HttpOnly, SameSite=Lax, Path=/", async () => {
    stubAuth({ signup: sessionAnswer });
    withCookie(null);
    expect(await redirectTarget(() => signUpAction(empty, form(fields)))).toBe("/en/account");
    const names = [...new Set(written().map(([name]) => name))].sort();
    expect(names.filter((name) => !SESSION.test(name) && !VERIFIER.test(name))).toEqual([]);
    expect(names.some((name) => SESSION.test(name))).toBe(true);
    expect(names.filter((name) => VERIFIER.test(name))).toHaveLength(3);
    for (const [name, value, options] of written()) {
      expect(value.length, name).toBeGreaterThan(0);
      expect(options, name).toMatchObject({ httpOnly: true, sameSite: "lax", path: "/" });
    }
    const first = written().find(([name]) => /auth-token(\.0)?$/.test(name));
    expect(first?.[1]).toMatch(/^base64-/);
  });

  it("posts exactly the keys auth-js sends for a plain sign-up: no redirect URL, no metadata, no captcha", async () => {
    stubAuth({ signup: sessionAnswer });
    withCookie(null);
    await redirectTarget(() => signUpAction(empty, form(fields)));
    const call = vi
      .mocked(fetch)
      .mock.calls.find(([url]) => String(url).includes("/auth/v1/signup"));
    expect(call).toBeTruthy();
    const body = JSON.parse(String((call![1] as RequestInit).body));
    expect(body).toMatchObject({ email: "a@example.com", password: "twelve-chars" });
    // The exact set: an `options` passed by the action (a redirect URL, `data`) would change it.
    expect(Object.keys(body).sort()).toEqual([
      "code_challenge",
      "code_challenge_method",
      "data",
      "email",
      "gotrue_meta_security",
      "password",
    ]);
    // auth-js sends an empty `data` object when no `options.data` is given. The web sends no
    // metadata and reads none (local Auth fills some on its own).
    expect(body.data ?? {}).toEqual({});
    expect(body.gotrue_meta_security?.captcha_token).toBeUndefined();
  });

  const refusals = [
    [
      "a taken email (422 user_already_exists)",
      authError(422, {
        code: 422,
        error_code: "user_already_exists",
        msg: "User already registered",
      }),
      "emailTaken",
    ],
    [
      "a taken email (422 email_exists)",
      authError(422, {
        code: 422,
        error_code: "email_exists",
        msg: "A user with this email address has already been registered",
      }),
      "emailTaken",
    ],
    [
      "a weak password (422 weak_password with reasons)",
      authError(422, {
        code: 422,
        error_code: "weak_password",
        msg: "Password should be at least 8 characters.",
        weak_password: { reasons: ["length"] },
      }),
      "weakPassword",
    ],
    [
      "a weak password (422 weak_password without reasons)",
      authError(422, { code: 422, error_code: "weak_password", msg: "Password is too weak" }),
      "weakPassword",
    ],
    [
      "a password over 72 bytes (400 validation_failed)",
      authError(400, {
        code: 400,
        error_code: "validation_failed",
        msg: "Password cannot be longer than 72 characters",
      }),
      "passwordTooLong",
    ],
    [
      "another validation_failed",
      authError(400, {
        code: 400,
        error_code: "validation_failed",
        msg: "Unable to validate email address: invalid format",
      }),
      "signUpGeneric",
    ],
    [
      "an invalid email",
      authError(400, {
        code: 400,
        error_code: "email_address_invalid",
        msg: "Email address is invalid",
      }),
      "emailInvalid",
    ],
    [
      "the rate limit",
      authError(429, {
        code: 429,
        error_code: "over_request_rate_limit",
        msg: "Request rate limit reached",
      }),
      "rateLimited",
    ],
    [
      "sign-ups turned off",
      authError(422, { code: 422, error_code: "signup_disabled", msg: "Signups not allowed" }),
      "signUpGeneric",
    ],
    ["a 503 from Auth", authError(503, { msg: "down" }), "signUpUnavailable"],
  ] as const;

  it.each(refusals)("%s: the right key and no session cookie", async (_name, answer, key) => {
    stubAuth({ signup: answer });
    withCookie(null);
    const state = await signUpAction(empty, form(fields));
    expect(state).toEqual({ email: "a@example.com", error: key });
    // `signUp` stores the PKCE verifier before it calls Auth, and `removePKCEVerifier` clears it
    // after the error. Only verifier names are written, never a session cookie. The library clears
    // the two newer verifier names and leaves the legacy one (`sb-127-auth-token-code-verifier`):
    // a random value that is useless without an emailed code. Pinned here so a library upgrade that
    // changes it shows up (the brief accepts the leftover, see Risks).
    const last = new Map(written().map(([name, value, options]) => [name, { value, options }]));
    expect(last.size).toBeGreaterThan(0);
    for (const name of last.keys()) expect(name).toMatch(VERIFIER);
    const notCleared = [...last].filter(([, { value }]) => value !== "").map(([name]) => name);
    expect(notCleared).toEqual(["sb-127-auth-token-code-verifier"]);
    for (const [name, { value, options }] of last) {
      if (value === "") expect(options.maxAge, name).toBe(0);
    }
  });

  it("gives signUpUnavailable when Auth cannot be reached", async () => {
    stubAuth();
    withCookie(null);
    const state = await signUpAction(empty, form(fields));
    expect(state).toEqual({ email: "a@example.com", error: "signUpUnavailable" });
    expectNoSessionCookie();
  });

  it("gives signUpGeneric and writes no session cookie when Auth answers with a user and no session (confirmations on)", async () => {
    stubAuth({ signup: () => Response.json({ ...USER, email_confirmed_at: null }) });
    withCookie(null);
    const state = await signUpAction(empty, form(fields));
    expect(state).toEqual({ email: "a@example.com", error: "signUpGeneric" });
    expectNoSessionCookie();
  });

  it("sends a 7-character password nowhere", async () => {
    const calls = stubAuth({ signup: sessionAnswer });
    withCookie(null);
    const state = await signUpAction(empty, form({ ...fields, password: "1234567" }));
    expect(state).toEqual({ email: "a@example.com", error: "weakPassword" });
    expect(calls).toEqual([]);
    expect(written()).toEqual([]);
  });

  it("sign-in still sends weak_password to the generic message", async () => {
    stubAuth({
      token: authError(422, {
        code: 422,
        error_code: "weak_password",
        msg: "x",
        weak_password: { reasons: ["length"] },
      }),
    });
    withCookie(null);
    const state = await signInAction(empty, form(fields));
    expect(state).toEqual({ email: "a@example.com", error: "generic" });
  });
});
