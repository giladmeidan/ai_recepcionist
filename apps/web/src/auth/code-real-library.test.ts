// The emailed code with the REAL `@supabase/ssr` and auth-js: only `next/headers` (the cookie store
// and the request headers) and the global `fetch` (Auth) are replaced (T214). It pins what the design
// rests on: a request that writes no cookie and never touches the session, the same state and time
// for every answer that depends on the account, and a verification that leaves exactly the new
// session in the jar, read back by a NEW client the way a later request would.
import { createServerClient } from "@supabase/ssr";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fakeCookieStore, redirectTarget, TEST_SUPABASE_ENV } from "./test-support";

const store = vi.hoisted(() => ({ current: undefined as unknown, headers: new Headers() }));
vi.mock("next/headers", () => ({
  cookies: async () => store.current,
  headers: async () => store.headers,
}));

import { AUTH_DOWN_HEADER } from "./auth-timeout";
import { requestCodeAction, verifyCodeAction } from "./code-actions";
import { type CodeRequestState, type CodeVerifyState } from "./code";
import { hasFreshRecovery, RESET_FLOOR_MS } from "./recovery";

const SUPABASE_URL = "http://127.0.0.1:54321";
const PUBLISHABLE_KEY = "sb_publishable_testvalue";
const SESSION_NAME = /^sb-127-auth-token(\.\d+)?$/;
const EMPTY_REQUEST: CodeRequestState = { email: "", sent: false, sentAt: null, error: null };
const EMPTY_VERIFY: CodeVerifyState = { email: "", error: null };

type Jar = ReturnType<typeof fakeCookieStore>;
const jar = () => store.current as Jar;
const names = () => [...jar().jar.keys()].sort();

const b64u = (value: string) => Buffer.from(value).toString("base64url");
const now = () => Math.floor(Date.now() / 1000);
// What Auth puts in a code session's token: `amr` is `otp`, not `recovery` (T214 fact F9).
const unsignedJwt = (sub: string, exp: number) =>
  `${b64u('{"alg":"ES256","typ":"JWT","kid":"k"}')}.${b64u(
    JSON.stringify({
      sub,
      aud: "authenticated",
      role: "authenticated",
      exp,
      amr: [{ method: "otp", timestamp: now() }],
    }),
  )}.sig`;

// What Auth answers for a session. `padding` makes the cookie long enough to be split in two.
function sessionBody(who: string, expiresAt = now() + 3600, padding = 0) {
  return {
    access_token: unsignedJwt(who, expiresAt),
    token_type: "bearer",
    expires_in: 3600,
    expires_at: expiresAt,
    refresh_token: `refresh-of-${who}`,
    user: {
      id: who,
      aud: "authenticated",
      role: "authenticated",
      email: `${who}@example.com`,
      app_metadata: {},
      user_metadata: { padding: "x".repeat(padding) },
      created_at: "2026-01-01T00:00:00Z",
    },
  };
}

const authError = (status: number, body: object) => () => Response.json(body, { status });
const answers = {
  ok: () => Response.json({}),
  noAccount: authError(422, {
    code: 422,
    error_code: "otp_disabled",
    msg: "Signups not allowed for otp",
  }),
  accountLimit: authError(429, {
    code: 429,
    error_code: "over_email_send_rate_limit",
    msg: "For security purposes, you can only request this after 59 seconds.",
  }),
  failure: authError(500, {
    code: 500,
    error_code: "unexpected_failure",
    msg: "Error sending magic link email",
  }),
  unknownCode: authError(400, { code: 400, error_code: "something_new", msg: "new" }),
  ipLimit: authError(429, { code: 429, error_code: "over_request_rate_limit", msg: "slow down" }),
  refusedCode: authError(403, {
    code: 403,
    error_code: "otp_expired",
    msg: "Token has expired or is invalid",
  }),
  timeout: () => {
    throw new DOMException("The operation was aborted due to timeout", "TimeoutError");
  },
  refused: () => {
    throw new TypeError("fetch failed");
  },
  badGateway: () => new Response("", { status: 502 }),
};

type Answer = () => Response;
type Call = { path: string; query: URLSearchParams; body: Record<string, unknown> };

// Replaces `fetch` for Auth. A path with no answer is recorded and fails like a refused connection,
// so a call the test did not expect shows up in `calls`.
function stubAuth(byPath: Record<string, Answer>) {
  const calls: Call[] = [];
  const stub = vi.fn<typeof fetch>(async (input, init) => {
    const url = new URL(String(input));
    calls.push({
      path: url.pathname,
      query: url.searchParams,
      body: init?.body ? JSON.parse(String(init.body)) : {},
    });
    const answer = byPath[url.pathname];
    if (!answer) throw new TypeError(`no stub for ${url.pathname}`);
    return answer();
  });
  vi.stubGlobal("fetch", stub);
  return { calls, paths: () => calls.map((c) => c.path) };
}
const otp = (answer: Answer) => ({ "/auth/v1/otp": answer });
const verify = (answer: Answer) => ({ "/auth/v1/verify": answer });

function form(fields: Record<string, string>) {
  const data = new FormData();
  for (const [key, value] of Object.entries(fields)) data.set(key, value);
  return data;
}

// Runs an action under the fake clock, advancing it only while the action waits on a timer (the PKCE
// challenge is real WebCrypto, which runs in real time: see recovery-real-library.test.ts).
async function settle<T>(start: () => Promise<T>) {
  const started = Date.now();
  let finishedAt: number | undefined;
  const pending = start().then((value) => {
    finishedAt = Date.now();
    return value;
  });
  const realStart = performance.now();
  while (finishedAt === undefined) {
    if (performance.now() - realStart > 4_000) throw new Error("the action did not settle in 4 s");
    if (vi.getTimerCount() > 0) await vi.advanceTimersByTimeAsync(10);
    else await new Promise((resolve) => setImmediate(resolve));
  }
  return { result: await pending, took: finishedAt - started, started };
}
const request = (email = "a@example.com") =>
  settle(() => requestCodeAction(EMPTY_REQUEST, form({ email, locale: "en" })));
const verifyCode = (fields: Record<string, string> = {}) =>
  settle(() =>
    verifyCodeAction(
      EMPTY_VERIFY,
      form({ email: "b@example.com", code: "123456", locale: "en", next: "/account", ...fields }),
    ),
  );

// Signs a user in through the real library over `target`, so the jar holds the cookies the library
// itself writes (split or not, by the size of the session).
async function signIn(target: Jar, who: string, padding = 0) {
  stubAuth({ "/auth/v1/token": () => Response.json(sessionBody(who, now() + 3600, padding)) });
  const client = createServerClient(SUPABASE_URL, PUBLISHABLE_KEY, {
    cookieOptions: { httpOnly: true, sameSite: "lax", path: "/" },
    cookies: {
      getAll: () => target.getAll(),
      setAll: (list) =>
        list.forEach(({ name, value, options }) => target.set(name, value, options)),
    },
  });
  const { error } = await client.auth.signInWithPassword({
    email: `${who}@example.com`,
    password: "x",
  });
  expect(error).toBeNull();
}

// What a later request would read from the jar: a NEW client, the session it returns, and whether it
// had to ask Auth (it never should: the session is valid).
async function readBack() {
  const { paths } = stubAuth({});
  const client = createServerClient(SUPABASE_URL, PUBLISHABLE_KEY, {
    cookies: { getAll: () => jar().getAll(), setAll: () => {} },
  });
  const { data } = await client.auth.getSession();
  return { session: data.session, who: data.session?.user.id ?? null, asked: paths() };
}

// A session of this long is split in two cookies (the library's limit is 3180 characters).
const SPLIT = 3300;

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] });
  for (const [k, v] of Object.entries(TEST_SUPABASE_ENV)) vi.stubEnv(k, v);
  store.current = fakeCookieStore();
  store.headers = new Headers();
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("the request for a code", () => {
  it("posts the address with create_user false and no redirect URL, and writes no cookie", async () => {
    const auth = stubAuth(otp(answers.ok));
    const { result, started } = await request(" a@example.com ");
    expect(result).toEqual({ email: "a@example.com", sent: true, sentAt: started, error: null });

    expect(auth.paths()).toEqual(["/auth/v1/otp"]);
    const call = auth.calls[0]!;
    expect(call.body).toMatchObject({ email: "a@example.com", create_user: false });
    expect(call.body).not.toHaveProperty("redirect_to");
    expect(call.query.has("redirect_to")).toBe(false);
    expect(jar().set).not.toHaveBeenCalled();
    expect(jar().delete).not.toHaveBeenCalled();
    expect(names()).toEqual([]);
  });

  describe("the same state, the same cookies and the same time, whatever Auth said (criterion 2)", () => {
    const sameAsKnown = [
      ["200 for a known address", answers.ok],
      ["422 otp_disabled for an unknown address", answers.noAccount],
      ["429 over_email_send_rate_limit", answers.accountLimit],
      ["500 unexpected_failure", answers.failure],
      ["a fetch that hit the deadline after the request left", answers.timeout],
      ["a 400 with an unknown code", answers.unknownCode],
    ] as const;

    it.each([0, 2])(
      "with %i verifier cookies of other flows already in the jar",
      async (leftovers) => {
        const outcome = async (answer: Answer) => {
          const held = Array.from({ length: leftovers }, (_, i) => ({
            name: `sb-127-auth-token-flow-leftover${i}-code-verifier`,
            value: "v",
          }));
          store.current = fakeCookieStore(held);
          stubAuth(otp(answer));
          const { result, took } = await request();
          return {
            result,
            took,
            sets: jar().set.mock.calls.length,
            deletes: jar().delete.mock.calls.length,
            jar: names(),
          };
        };
        const reference = await outcome(answers.ok);
        expect(reference.result).toMatchObject({ sent: true, error: null });
        expect(reference).toMatchObject({ sets: 0, deletes: 0 });
        for (const [name, answer] of sameAsKnown) {
          const other = await outcome(answer);
          expect(other.result, name).toEqual({
            ...reference.result,
            sentAt: other.result.sentAt,
          });
          expect(other.result.sent, name).toBe(true);
          expect({ ...other, result: undefined, took: undefined }, name).toEqual({
            ...reference,
            result: undefined,
            took: undefined,
          });
          expect(other.took, name).toBe(RESET_FLOOR_MS);
          expect(reference.took).toBe(RESET_FLOOR_MS);
        }
      },
    );
  });

  describe("the session of whoever is signed in", () => {
    const expired = () => `base64-${b64u(JSON.stringify(sessionBody("user-a", now() - 3600)))}`;

    it.each([
      ["a valid one", () => signIn(jar(), "user-a")],
      [
        "an expired one, whose refresh Auth would refuse",
        async () => {
          jar().set("sb-127-auth-token", expired());
          jar().set.mockClear();
        },
      ],
    ])("is neither read, refreshed nor changed: %s", async (_name, arrange) => {
      await arrange();
      const before = new Map(jar().jar);
      jar().set.mockClear();
      const auth = stubAuth(otp(answers.ok));
      const { result } = await request();
      expect(result.sent).toBe(true);
      expect(auth.paths(), "no refresh, no other call").toEqual(["/auth/v1/otp"]);
      expect(jar().set).not.toHaveBeenCalled();
      expect(jar().delete).not.toHaveBeenCalled();
      expect(new Map(jar().jar)).toEqual(before);
    });
  });

  describe("an answer that does not depend on the account", () => {
    it.each([
      ["the IP limit", answers.ipLimit, "rateLimited"],
      ["a refused connection", answers.refused, "codeUnavailable"],
      ["a 502", answers.badGateway, "codeUnavailable"],
    ] as const)("%s is %s, after the floor", async (_name, answer, error) => {
      stubAuth(otp(answer));
      const { result, took } = await request();
      expect(result).toEqual({ email: "a@example.com", sent: false, sentAt: null, error });
      expect(took).toBe(RESET_FLOOR_MS);
      expect(jar().set).not.toHaveBeenCalled();
    });

    it("is unavailable at once, with no call, when the proxy found Auth down or Auth is not configured", async () => {
      const auth = stubAuth(otp(answers.ok));
      store.headers = new Headers({ [AUTH_DOWN_HEADER]: "1" });
      const down = await request();
      expect(down.result.error).toBe("codeUnavailable");
      expect(down.took).toBe(0);

      store.headers = new Headers();
      vi.stubEnv("SUPABASE_URL", "");
      vi.stubEnv("SUPABASE_PUBLISHABLE_KEY", "");
      const none = await request();
      expect(none.result.error).toBe("codeUnavailable");
      expect(none.took).toBe(0);
      expect(auth.calls).toEqual([]);
    });
  });

  it("logs the name, code and status of a failure, and never the address, a cookie or a code", async () => {
    for (const answer of [
      answers.failure,
      answers.timeout,
      answers.unknownCode,
      answers.ipLimit,
      answers.refused,
    ]) {
      vi.mocked(console.error).mockClear();
      stubAuth(otp(answer));
      await request("secret.person@example.com");
      const lines = vi.mocked(console.error).mock.calls.flat().map(String);
      expect(lines).toHaveLength(1);
      expect(lines[0]).toMatch(/^\[web\] code request: \w+ code=\S+ status=\S+$/);
      for (const leaked of ["secret.person", "example.com", "sb-127"]) {
        expect(lines[0]).not.toContain(leaked);
      }
    }
    for (const answer of [answers.ok, answers.noAccount, answers.accountLimit]) {
      vi.mocked(console.error).mockClear();
      stubAuth(otp(answer));
      await request();
      expect(console.error).not.toHaveBeenCalled();
    }
  });
});

describe("the verification of a code", () => {
  it("posts the address, the cleaned code and type email, and goes to next with exactly one session", async () => {
    const auth = stubAuth(verify(() => Response.json(sessionBody("user-b"))));
    const target = await redirectTarget(() =>
      verifyCodeAction(
        EMPTY_VERIFY,
        form({ email: "b@example.com", code: " 123 456 ", locale: "en", next: "/account" }),
      ),
    );
    expect(target).toBe("/en/account");
    expect(auth.paths()).toEqual(["/auth/v1/verify"]);
    expect(auth.calls[0]!.body).toMatchObject({
      email: "b@example.com",
      token: "123456",
      type: "email",
    });
    expect(names()).toEqual(["sb-127-auth-token"]);
    const sessionWrites = jar().set.mock.calls.filter(([name]) => SESSION_NAME.test(name));
    for (const [, , options] of sessionWrites) {
      expect(options).toMatchObject({ httpOnly: true, sameSite: "lax", path: "/" });
    }
    const back = await readBack();
    expect(back.who).toBe("user-b");
    expect(back.asked).toEqual([]);
  });

  it("makes a code session that is not a recovery session (criterion 10)", async () => {
    stubAuth(verify(() => Response.json(sessionBody("user-b"))));
    await redirectTarget(() =>
      verifyCodeAction(EMPTY_VERIFY, form({ email: "b@example.com", code: "123456" })),
    );
    const { session } = await readBack();
    const claims = JSON.parse(
      Buffer.from(session!.access_token.split(".")[1]!, "base64url").toString(),
    );
    expect(claims.amr).toEqual([expect.objectContaining({ method: "otp" })]);
    expect(hasFreshRecovery(claims, Date.now())).toBe(false);
  });

  describe("somebody else is signed in in this browser (criterion 10)", () => {
    it.each([
      ["A's session is in two cookies, B's in one", SPLIT, 0],
      ["A's session is in one cookie, B's in two", 0, SPLIT],
    ])(
      "%s: one session is left, B's, and no verifier cookie",
      async (_name, aPadding, bPadding) => {
        await signIn(jar(), "user-a", aPadding);
        // Verifier cookies of earlier flows (a password reset, a sign-up): nothing needs them now.
        jar().set("sb-127-auth-token-flow-abcdefgh-code-verifier", "v");
        jar().set("sb-127-auth-token-flows-code-verifier", "v");
        jar().set("sb-127-auth-token-code-verifier", "v");
        expect(names().filter((n) => SESSION_NAME.test(n)).length).toBe(aPadding ? 2 : 1);

        stubAuth(verify(() => Response.json(sessionBody("user-b", now() + 3600, bPadding))));
        const auth = vi.mocked(fetch);
        const target = await redirectTarget(() =>
          verifyCodeAction(
            EMPTY_VERIFY,
            form({ email: "b@example.com", code: "123456", locale: "en" }),
          ),
        );
        expect(target).toBe("/en/businesses");
        expect(auth).toHaveBeenCalledTimes(1);
        expect(names()).toEqual(
          bPadding ? ["sb-127-auth-token.0", "sb-127-auth-token.1"] : ["sb-127-auth-token"],
        );
        const back = await readBack();
        expect(back.who).toBe("user-b");
        expect(back.asked).toEqual([]);
      },
    );

    it("a refused code leaves A signed in, exactly as before", async () => {
      await signIn(jar(), "user-a");
      const before = new Map(jar().jar);
      stubAuth(verify(answers.refusedCode));
      const { result } = await verifyCode();
      expect(result).toEqual({ email: "b@example.com", error: "codeWrong" });
      expect(new Map(jar().jar)).toEqual(before);
      expect((await readBack()).who).toBe("user-a");
    });
  });

  describe("a refusal, nobody signed in (criterion 4)", () => {
    it("is one message, after the floor, and leaves the jar empty", async () => {
      stubAuth(verify(answers.refusedCode));
      const { result, took } = await verifyCode();
      expect(result).toEqual({ email: "b@example.com", error: "codeWrong" });
      expect(took).toBe(RESET_FLOOR_MS);
      expect(names()).toEqual([]);
      expect(console.error).not.toHaveBeenCalled();
    });

    it("says it expired when the code step was sent more than 600 s ago", async () => {
      stubAuth(verify(answers.refusedCode));
      const { result } = await verifyCode({ sentAt: String(Date.now() - 601_000) });
      expect(result.error).toBe("codeExpired");
    });
  });

  it.each([
    ["the IP limit", answers.ipLimit, "rateLimited"],
    ["a refused connection", answers.refused, "codeUnavailable"],
    ["a fetch that hit the deadline", answers.timeout, "codeUnavailable"],
    ["a 502", answers.badGateway, "codeUnavailable"],
    ["a 500", answers.failure, "codeUnavailable"],
  ] as const)("%s is %s, with one log line", async (_name, answer, error) => {
    stubAuth(verify(answer));
    const { result, took } = await verifyCode({ email: "secret.person@example.com" });
    expect(result).toEqual({ email: "secret.person@example.com", error });
    expect(took).toBe(RESET_FLOOR_MS);
    expect(names()).toEqual([]);
    const lines = vi.mocked(console.error).mock.calls.flat().map(String);
    expect(lines).toHaveLength(1);
    expect(lines[0]).toMatch(/^\[web\] code verification: \w+ code=\S+ status=\S+$/);
    expect(lines[0]).not.toMatch(/secret\.person|123456|sb-127/);
  });

  it("is unavailable at once, with no call, when the proxy found Auth down or Auth is not configured", async () => {
    const auth = stubAuth(verify(() => Response.json(sessionBody("user-b"))));
    store.headers = new Headers({ [AUTH_DOWN_HEADER]: "1" });
    const down = await verifyCode();
    expect(down.result.error).toBe("codeUnavailable");
    expect(down.took).toBe(0);

    store.headers = new Headers();
    vi.stubEnv("SUPABASE_URL", "");
    vi.stubEnv("SUPABASE_PUBLISHABLE_KEY", "");
    expect((await verifyCode()).result.error).toBe("codeUnavailable");
    expect(auth.calls).toEqual([]);
  });

  it("sends nothing to Auth for a code of the wrong shape", async () => {
    const auth = stubAuth(verify(() => Response.json(sessionBody("user-b"))));
    for (const code of ["", "12345", "1234567", "abcdef", "12 34"]) {
      const { result, took } = await verifyCode({ code });
      expect(result.error, code).toBe("codeFormat");
      expect(took).toBe(0);
    }
    expect(auth.calls).toEqual([]);
  });
});
