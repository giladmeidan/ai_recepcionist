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
  refused: () => {
    throw new TypeError("fetch failed");
  },
  badGateway: () => new Response("", { status: 502 }),
};

function stubAuth(answer: () => Response) {
  const fetchStub = vi.fn<typeof fetch>(async () => answer());
  vi.stubGlobal("fetch", fetchStub);
  return fetchStub;
}

function form(email = "a@example.com", locale = "en") {
  const data = new FormData();
  data.set("email", email);
  data.set("locale", locale);
  return data;
}

async function run(email?: string, locale?: string) {
  const started = Date.now();
  let finishedAt = 0;
  const pending = requestPasswordResetAction(EMPTY, form(email, locale)).then((state) => {
    finishedAt = Date.now();
    return state;
  });
  await vi.advanceTimersByTimeAsync(10_000);
  return { state: await pending, took: finishedAt - started };
}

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
      // The three verifier cookies, HttpOnly, SameSite=Lax, Path=/, never removed.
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
        expect(result.took, name).toBeGreaterThanOrEqual(RESET_FLOOR_MS);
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
    expect(took).toBeGreaterThanOrEqual(RESET_FLOOR_MS);
  });

  it("makes no call when there is no usable Origin", async () => {
    const fetchStub = stubAuth(answers.ok);
    store.headers = new Headers();
    const { state } = await run();
    expect(state.error).toBe("resetUnavailable");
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
