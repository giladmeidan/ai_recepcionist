// The password-reset request with the REAL `@supabase/ssr` and auth-js: only `next/headers` (the
// cookie store and the request headers) and the global `fetch` (Auth) are replaced. It pins what the
// design rests on: the flow id on the redirect URL, the three verifier cookies, and the same
// cookies and the same state for every answer that depends on the account (T029 A2, A3).
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fakeCookieStore, TEST_SUPABASE_ENV } from "./test-support";

const store = vi.hoisted(() => ({ current: undefined as unknown, headers: new Headers() }));
vi.mock("next/headers", () => ({
  cookies: async () => store.current,
  headers: async () => store.headers,
}));

import { requestPasswordResetAction } from "./recovery-actions";
import { RESET_FLOOR_MS, type ForgotPasswordState } from "./recovery";

const ORIGIN = "http://127.0.0.1:3029";
const EMPTY: ForgotPasswordState = { email: "", sent: false, error: null };
const VERIFIER_KEY = /^sb-127-auth-token(-flows?(-[\w-]+)?)?-code-verifier$/;

type Written = [string, string, Record<string, unknown>][];
const jar = () => store.current as ReturnType<typeof fakeCookieStore>;
const written = () => jar().set.mock.calls as unknown as Written;

const authError = (status: number, body: object) => () => Response.json(body, { status });
const answers = {
  ok: () => Response.json({}),
  accountLimit: authError(429, {
    code: 429,
    error_code: "over_email_send_rate_limit",
    msg: "For security purposes, you can only request this after 0 seconds.",
  }),
  failure: authError(500, {
    code: 500,
    error_code: "unexpected_failure",
    msg: "Error sending recovery email",
  }),
  unknownCode: authError(400, { code: 400, error_code: "something_new", msg: "new" }),
  timeout: () => {
    throw new DOMException("The operation was aborted due to timeout", "TimeoutError");
  },
  ipLimit: authError(429, { code: 429, error_code: "over_request_rate_limit", msg: "slow down" }),
  invalid: authError(400, {
    code: 400,
    error_code: "validation_failed",
    msg: "Unable to validate email address: invalid format",
  }),
  invalidAddress: authError(400, {
    code: 400,
    error_code: "email_address_invalid",
    msg: "Email address is invalid",
  }),
  refused: () => {
    throw new TypeError("fetch failed");
  },
  badGateway: () => new Response("", { status: 502 }),
};

// `answer` is for `/recover`; `tokenAnswer` for the `/token` refresh auth-js makes first when the
// session cookie has expired.
function stubAuth(answer: () => Response, tokenAnswer?: () => Response) {
  const fetchStub = vi.fn<typeof fetch>(async (input) =>
    String(input).includes("/auth/v1/token") && tokenAnswer ? tokenAnswer() : answer(),
  );
  vi.stubGlobal("fetch", fetchStub);
  return fetchStub;
}

function form(email = "a@example.com", locale = "en") {
  const data = new FormData();
  data.set("email", email);
  data.set("locale", locale);
  return data;
}

// Runs the action under the fake clock, advancing it in small steps until the action settles, so
// `took` is the time the action really waited (a single big jump would hide the floor).
// The clock moves only while the action waits on a timer. The PKCE challenge is real WebCrypto, which
// runs on a thread pool in real time: stepping the clock meanwhile would count that work as fake
// milliseconds, and a slow machine would overshoot the floor (seen in CI, T029).
async function run(email?: string, locale?: string) {
  const started = Date.now();
  let finishedAt: number | undefined;
  const pending = requestPasswordResetAction(EMPTY, form(email, locale)).then((state) => {
    finishedAt = Date.now();
    return state;
  });
  const realStart = performance.now();
  while (finishedAt === undefined) {
    if (Date.now() - started > 4_000)
      throw new Error("the action did not settle in 4 s of fake time");
    if (performance.now() - realStart > 4_000) throw new Error("the action did not settle in 4 s");
    if (vi.getTimerCount() > 0) await vi.advanceTimersByTimeAsync(10);
    // `setImmediate` is not faked: this lets real work (WebCrypto, I/O) finish.
    else await new Promise((resolve) => setImmediate(resolve));
  }
  return { state: await pending, took: finishedAt - started };
}

// An answer that reached Auth waits for the floor, and no more than a step or so beyond it.
const expectFloor = (took: number, label?: string) => {
  expect(took, label).toBeGreaterThanOrEqual(RESET_FLOOR_MS);
  expect(took, label).toBeLessThan(RESET_FLOOR_MS + 100);
};

// The cookie writes as comparable text: the flow id in a name is random, so it is replaced.
const shape = () =>
  [
    ...new Set(
      written().map(
        ([name, , options]) =>
          `${name.replace(/flow-[\w-]+?-code/, "flow-ID-code")} ${JSON.stringify(options)}`,
      ),
    ),
  ].sort();

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] });
  for (const [k, v] of Object.entries(TEST_SUPABASE_ENV)) vi.stubEnv(k, v);
  store.current = fakeCookieStore();
  store.headers = new Headers({ origin: ORIGIN });
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("the request to /recover (A2)", () => {
  it("posts the email and a code challenge, and a redirect_to that ends in the flow id of the verifier cookie it wrote", async () => {
    const fetchStub = stubAuth(answers.ok);
    const { state } = await run(" a@example.com ", "en");
    expect(state).toEqual({ email: "a@example.com", sent: true, error: null });

    const call = fetchStub.mock.calls[0]!;
    const url = new URL(String(call[0]));
    expect(url.pathname).toBe("/auth/v1/recover");
    const body = JSON.parse(String(call[1]!.body));
    expect(body.email).toBe("a@example.com");
    expect(body.code_challenge).toBeTruthy();
    expect(body.code_challenge_method).toBeTruthy();

    const flowCookie = written().find(([name]) =>
      /^sb-127-auth-token-flow-.+-code-verifier$/.test(name),
    );
    expect(flowCookie, "the per-flow verifier cookie").toBeTruthy();
    const id = /^sb-127-auth-token-flow-(.+)-code-verifier$/.exec(flowCookie![0])![1];
    expect(url.searchParams.get("redirect_to")).toBe(`${ORIGIN}/en/auth/recovery?sb_flow_id=${id}`);
    // The verifier is stored for a recovery, as `<verifier>/recovery`.
    expect(Buffer.from(flowCookie![1].replace(/^base64-/, ""), "base64url").toString()).toMatch(
      /\/recovery"$/,
    );
  });

  it("returns to the Hebrew path without a prefix", async () => {
    const fetchStub = stubAuth(answers.ok);
    await run("a@example.com", "he");
    const url = new URL(String(fetchStub.mock.calls[0]![0]));
    expect(url.searchParams.get("redirect_to")).toMatch(
      new RegExp(`^${ORIGIN}/auth/recovery\\?sb_flow_id=[\\w-]+$`),
    );
  });

  it("sends the same redirect for a form that tries to add a next or a redirect_to", async () => {
    const fetchStub = stubAuth(answers.ok);
    const data = form();
    data.set("next", "//evil.example");
    data.set("redirect_to", "https://evil.example");
    const pending = requestPasswordResetAction(EMPTY, data);
    await vi.advanceTimersByTimeAsync(10_000);
    await pending;
    const url = new URL(String(fetchStub.mock.calls[0]![0]));
    expect(url.searchParams.get("redirect_to")).toMatch(
      /^http:\/\/127\.0\.0\.1:3029\/en\/auth\/recovery\?sb_flow_id=/,
    );
    expect(String(fetchStub.mock.calls[0]![0])).not.toContain("evil");
  });
});

describe("the same answer and the same cookies, whatever Auth said (A3)", () => {
  const sameAsKnown = [
    ["200 for a known email", answers.ok],
    ["200 for an unknown email", answers.ok],
    ["429 over_email_send_rate_limit", answers.accountLimit],
    ["500 unexpected_failure", answers.failure],
    ["a fetch that hit the deadline after the request left", answers.timeout],
    ["a 400 with an unknown code", answers.unknownCode],
    ["email_address_invalid (raised only after the account lookup)", answers.invalidAddress],
  ] as const;

  async function outcome(answer: () => Response, pendingFlows: number) {
    store.current = fakeCookieStore();
    stubAuth(answers.ok);
    for (let i = 0; i < pendingFlows; i += 1) await run();
    jar().set.mockClear();
    vi.mocked(console.error).mockClear();
    stubAuth(answer);
    const { state, took } = await run();
    return { state, took, cookies: shape(), logs: vi.mocked(console.error).mock.calls.length };
  }

  it.each([0, 2])(
    "with %i flows already pending: every case gives one state and one set of cookies",
    async (pending) => {
      const reference = await outcome(answers.ok, pending);
      expect(reference.state).toEqual({ email: "a@example.com", sent: true, error: null });
      // The three verifier cookies, HttpOnly, SameSite=Lax, Path=/, never removed. (That holds below
      // 5 pending flows: auth-js evicts the oldest slot, with a removal, before the request leaves.
      // The eviction does not depend on the account.)
      expect(reference.cookies).toHaveLength(3);
      for (const line of reference.cookies) {
        expect(line.split(" ")[0]).toMatch(VERIFIER_KEY);
        expect(JSON.parse(line.slice(line.indexOf(" ") + 1))).toMatchObject({
          httpOnly: true,
          sameSite: "lax",
          path: "/",
        });
        expect(line).not.toMatch(/"maxAge":0/);
      }
      for (const [name, answer] of sameAsKnown) {
        const result = await outcome(answer, pending);
        expect(result.state, name).toEqual(reference.state);
        expect(result.cookies, name).toEqual(reference.cookies);
        expectFloor(result.took, name);
      }
    },
  );

  it("logs one line for every case except the plain 200", async () => {
    expect((await outcome(answers.ok, 0)).logs).toBe(0);
    for (const [name, answer] of sameAsKnown.slice(2)) {
      expect((await outcome(answer, 0)).logs, name).toBe(1);
    }
  });

  it("the library really removes the verifier after an error: only dropping the write keeps the cookies equal", async () => {
    // Pins the library behaviour D5 works around. Without the drop, a 500 would add a `Max-Age=0`
    // write for the flow's slot (auth-js `removePKCEVerifier`); a version bump that changes this
    // turns the test red so the design is looked at again.
    const { createServerClient } = await import("@supabase/ssr");
    const writes: { name: string; maxAge?: number }[] = [];
    const held = new Map<string, string>();
    const client = createServerClient("http://127.0.0.1:54321", "sb_publishable_testvalue", {
      cookies: {
        getAll: () => [...held].map(([name, value]) => ({ name, value })),
        setAll: (list) =>
          void list.forEach(({ name, value, options }) => {
            writes.push({ name, maxAge: options.maxAge });
            if (options.maxAge === 0) held.delete(name);
            else held.set(name, value);
          }),
      },
      auth: { experimental: { appendPkceFlowIdToRedirects: true } },
    });
    stubAuth(answers.failure);
    const pending = client.auth.resetPasswordForEmail("a@example.com", {
      redirectTo: `${ORIGIN}/auth/recovery`,
    });
    await vi.advanceTimersByTimeAsync(10_000);
    await pending;
    expect(writes.some((w) => w.maxAge === 0)).toBe(true);
  });
});

describe("an expired session cookie in the jar (the refresh must not change the verifier cookies)", () => {
  const b64u = (value: string) => Buffer.from(value).toString("base64url");
  const user = { id: "u1", aud: "authenticated", email: "a@example.com" };
  const unsignedJwt = (exp: number) =>
    `${b64u('{"alg":"ES256","typ":"JWT","kid":"k"}')}.${b64u(
      JSON.stringify({ sub: "u1", aud: "authenticated", role: "authenticated", exp }),
    )}.sig`;
  const session = (expiresAt: number) => ({
    access_token: unsignedJwt(expiresAt),
    token_type: "bearer",
    expires_in: 3600,
    expires_at: expiresAt,
    refresh_token: "refresh-value",
    user,
  });
  const expiredCookie = () =>
    `base64-${b64u(JSON.stringify(session(Math.floor(Date.now() / 1000) - 3600)))}`;
  const refreshed = () => Response.json(session(Math.floor(Date.now() / 1000) + 3600));
  const refused = authError(400, {
    code: 400,
    error_code: "refresh_token_not_found",
    msg: "Invalid Refresh Token: Refresh Token Not Found",
  });

  // What the response ends up setting for each verifier cookie: the last write to a name wins (the
  // cookie store is keyed by name). A refused refresh makes auth-js clear the old verifiers first
  // (`Max-Age=0`), before the request to /recover leaves; the fresh three are written after that.
  const verifierShape = () => {
    const last = new Map<string, string>();
    for (const [name, , options] of written()) {
      if (VERIFIER_KEY.test(name)) {
        last.set(name.replace(/flow-[\w-]+?-code/, "flow-ID-code"), JSON.stringify(options));
      }
    }
    return [...last].map(([name, options]) => `${name} ${options}`).sort();
  };

  it.each([
    ["the refresh works", refreshed],
    ["the refresh is refused", refused],
  ])(
    "%s: /recover still gets the same three verifier cookies as for a signed-out browser",
    async (_name, tokenAnswer) => {
      stubAuth(answers.ok);
      await run();
      const signedOut = verifierShape();
      expect(signedOut).toHaveLength(3);

      store.current = fakeCookieStore([{ name: "sb-127-auth-token", value: expiredCookie() }]);
      const fetchStub = stubAuth(answers.ok, tokenAnswer);
      const { state, took } = await run();
      const urls = fetchStub.mock.calls.map(([input]) => new URL(String(input)).pathname);
      expect(urls, "the session is not read, so there is no refresh").toEqual(["/auth/v1/recover"]);
      expect(
        written().filter(([name]) => /^sb-127-auth-token(\.\d+)?$/.test(name)),
        "the session cookie is left exactly as it was",
      ).toEqual([]);
      expect(state).toEqual({ email: "a@example.com", sent: true, error: null });
      expectFloor(took);
      expect(verifierShape()).toEqual(signedOut);
      for (const line of verifierShape()) expect(line).not.toMatch(/"maxAge":0/);
    },
  );
});

describe("the answers that do not depend on the account (A5, real library)", () => {
  it.each([
    ["the IP limit", answers.ipLimit, "rateLimited"],
    ["validation_failed", answers.invalid, "emailInvalid"],
    ["a refused connection", answers.refused, "resetUnavailable"],
    ["a 502", answers.badGateway, "resetUnavailable"],
  ])("%s", async (_name, answer, error) => {
    stubAuth(answer);
    const { state, took } = await run();
    expect(state).toEqual({ email: "a@example.com", sent: false, error });
    expectFloor(took);
  });

  it("makes no call when there is no usable Origin", async () => {
    const fetchStub = stubAuth(answers.ok);
    store.headers = new Headers();
    const { state, took } = await run();
    expect(state.error).toBe("resetUnavailable");
    expect(took).toBeLessThan(RESET_FLOOR_MS);
    expect(fetchStub).not.toHaveBeenCalled();
    expect(written()).toEqual([]);
  });
});

describe("logs hold no email, token, code, flow id or cookie value (A7, real library)", () => {
  it("for each failing case", async () => {
    for (const answer of [
      answers.accountLimit,
      answers.failure,
      answers.timeout,
      answers.unknownCode,
      answers.ipLimit,
      answers.refused,
    ]) {
      vi.mocked(console.error).mockClear();
      stubAuth(answer);
      store.current = fakeCookieStore();
      await run("secret.person@example.com");
      const flow = written()
        .map(([name]) => /flow-(.+)-code/.exec(name)?.[1])
        .find(Boolean);
      const values = written().map(([, value]) => value);
      const text = vi.mocked(console.error).mock.calls.flat().map(String).join("\n");
      for (const leaked of ["secret.person", "example.com", flow, ...values, "sb-127", ORIGIN]) {
        if (leaked) expect(text).not.toContain(leaked);
      }
    }
  });
});
