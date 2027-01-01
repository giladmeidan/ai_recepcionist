// The route the search box asks (T367, criteria 5 and 7): the words in a POST body with the user's own session, the list's
// rows back, never a redirect, and nothing typed in an address or a log.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const session = vi.hoisted(() => ({ read: vi.fn() }));
vi.mock("../../../../../../auth/session", () => ({
  currentSession: session.read,
  AuthUnavailableError: class AuthUnavailableError extends Error {},
}));

import { AuthUnavailableError } from "../../../../../../auth/session";
import { POST } from "./route";

const ID = "11111111-1111-4111-8111-111111111111";
const WORDS = "0500000123";
const api = vi.fn();
const asked = { query: WORDS, filter: "all", cursor: null };
function ask(
  body: unknown = asked,
  {
    id = ID,
    locale = "he",
    headers = {} as Record<string, string>,
    raw = undefined as string | undefined,
  } = {},
) {
  return POST(
    new Request("http://web/search", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        origin: "http://web",
        host: "web",
        ...headers,
      },
      body: raw ?? JSON.stringify(body),
    }),
    { params: Promise.resolve({ locale, id }) },
  );
}
const row = {
  contact_id: "c",
  conversation_id: "d",
  customer_name: "דנה",
  paused: false,
  outcome: "answered",
  counts: {},
};
const page = {
  rows: [row],
  next_cursor: "abc",
  totals: { contacts: 9, waiting: 3, unanswered: 1, blocked: 0 },
};
const logged = () =>
  JSON.stringify([
    vi.mocked(console.error).mock.calls,
    vi.mocked(console.log).mock.calls,
    vi.mocked(console.warn).mock.calls,
    vi.mocked(console.info).mock.calls,
  ]);

beforeEach(() => {
  session.read.mockResolvedValue({ accessToken: "token-of-the-user", claims: {} });
  api.mockImplementation(async () => Response.json(page));
  vi.stubGlobal("fetch", api);
  vi.stubEnv("API_BASE_URL", "http://api");
  for (const level of ["error", "log", "warn", "info"] as const) {
    vi.spyOn(console, level).mockImplementation(() => undefined);
  }
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
  api.mockReset();
});

async function answered(response: Response, status: number) {
  expect(response.status).toBe(status);
  expect(response.headers.get("cache-control")).toBe("no-store");
  expect(response.headers.get("location")).toBeNull();
  return response.json();
}

describe("POST conversations/search", () => {
  it("passes the words in the body to the API with the user's own token and answers the rows", async () => {
    expect(await answered(await ask({ ...asked, cursor: "c2" }), 200)).toEqual({
      rows: [row],
      next_cursor: "abc",
    });
    const [url, init] = api.mock.calls[0]!;
    expect(url).toBe(`http://api/v1/businesses/${ID}/conversations/search`);
    expect(url).not.toContain(WORDS);
    expect(init.method).toBe("POST");
    expect(init.headers.authorization).toBe("Bearer token-of-the-user");
    expect(JSON.parse(init.body)).toEqual({ query: WORDS, filter: "all", cursor: "c2" });
    expect(logged()).not.toContain(WORDS);
  });

  it.each([
    ["no origin", { origin: "" }],
    ["another origin", { origin: "http://evil.example" }],
    ["a cross-site fetch", { "sec-fetch-site": "cross-site" }],
  ])("refuses %s before the session and the API", async (_what, headers) => {
    await answered(await ask(asked, { headers }), 403);
    expect(session.read).not.toHaveBeenCalled();
    expect(api).not.toHaveBeenCalled();
  });

  it("is 404 for a malformed id or locale, before the session and the API", async () => {
    await answered(await ask(asked, { id: "not-an-id" }), 404);
    await answered(await ask(asked, { locale: "fr" }), 404);
    expect(session.read).not.toHaveBeenCalled();
    expect(api).not.toHaveBeenCalled();
  });

  it("refuses a body that is not the three fields, and asks nobody", async () => {
    await answered(await ask(asked, { headers: { "content-type": "text/plain" } }), 415);
    await answered(await ask(asked, { raw: "not json" }), 400);
    await answered(await ask({ query: WORDS, filter: "all" }), 400);
    await answered(await ask({ ...asked, filter: "everything" }), 400);
    await answered(await ask({ ...asked, query: 5 }), 400);
    await answered(await ask({ ...asked, cursor: "a b" }), 400);
    await answered(await ask({ ...asked, more: true }), 400);
    await answered(await ask({ ...asked, query: "x".repeat(20_000) }), 413);
    expect(api).not.toHaveBeenCalled();
    expect(logged()).not.toContain(WORDS);
  });

  it("is 401 with no session, never a redirect, and calls nothing", async () => {
    session.read.mockResolvedValue(null);
    await answered(await ask(), 401);
    expect(api).not.toHaveBeenCalled();
  });

  it.each([
    [401, 401],
    [404, 404],
    [422, 422],
    [403, 503],
    [500, 503],
  ])("answers the API's %i with %i and none of its words", async (from, to) => {
    api.mockResolvedValue(
      Response.json({ error: { code: "x", message: WORDS } }, { status: from }),
    );
    expect(JSON.stringify(await answered(await ask(), to))).not.toContain(WORDS);
    expect(logged()).not.toContain(WORDS);
    expect(logged()).not.toContain(ID);
  });

  it("is 503 when Auth is down, the API does not answer or answers something else", async () => {
    session.read.mockRejectedValue(new AuthUnavailableError("down"));
    await answered(await ask(), 503);
    session.read.mockResolvedValue({ accessToken: "t", claims: {} });
    api.mockRejectedValue(new Error(WORDS));
    await answered(await ask(), 503);
    api.mockResolvedValue(Response.json({ rows: "no" }));
    await answered(await ask(), 503);
    expect(logged()).not.toContain(WORDS);
  });
});
