// The route the sidebar asks after a move between pages (T371, criterion 7): three values and nothing else.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { view } from "../../../../../test-support/businesses";

const session = vi.hoisted(() => ({ read: vi.fn() }));
vi.mock("../../../../../auth/session", async (original) => ({
  ...(await original<typeof import("../../../../../auth/session")>()),
  currentSession: session.read,
}));

import { AuthUnavailableError } from "../../../../../auth/session";
import type { Role } from "../../../../../api/businesses";
import { GET } from "./route";

const ID = "11111111-1111-4111-8111-111111111111";
const API = `http://api/v1/businesses/${ID}`;
const api = vi.fn();
const ask = (id = ID, locale = "he") =>
  GET(new Request("http://web/menu"), { params: Promise.resolve({ locale, id }) });

// What the API answers to each address; a missing one is a 500.
let answers: Record<string, () => Response>;
const json =
  (body: unknown, status = 200) =>
  () =>
    Response.json(body, { status });
const business = (role: Role) => json(view({ id: ID, role }));

beforeEach(() => {
  answers = {
    [API]: business("owner"),
    [`${API}/proposals/count`]: json({ waiting: 4 }),
    [`${API}/conversations?filter=paused`]: json({
      rows: [],
      next_cursor: null,
      totals: { contacts: 9, waiting: 3, unanswered: 1, blocked: 0 },
    }),
    [`${API}/diary/settings`]: json({ mode: "own", secret: "rule" }),
  };
  api.mockImplementation((url: string) => Promise.resolve((answers[url] ?? json({}, 500))()));
  session.read.mockResolvedValue({ accessToken: "token-of-the-user", claims: {} });
  vi.stubGlobal("fetch", api);
  vi.stubEnv("API_BASE_URL", "http://api");
  vi.spyOn(console, "error").mockImplementation(() => undefined);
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

describe("GET menu", () => {
  it("answers the two counts and the diary, read with the user's own token", async () => {
    expect(await answered(await ask(), 200)).toEqual({ suggestions: 4, chats: 3, diary: true });
    expect(api.mock.calls.map(([url]) => url).sort()).toEqual(Object.keys(answers).sort());
    for (const [, init] of api.mock.calls) {
      expect(init.headers.authorization).toBe("Bearer token-of-the-user");
    }
  });

  it("asks no count for a viewer", async () => {
    answers[API] = business("viewer");
    expect(await answered(await ask(), 200)).toEqual({
      suggestions: null,
      chats: null,
      diary: true,
    });
    expect(api).toHaveBeenCalledTimes(2);
  });

  it("says null for what could not be read", async () => {
    answers = { [API]: answers[API]! };
    expect(await answered(await ask(), 200)).toEqual({
      suggestions: null,
      chats: null,
      diary: null,
    });
  });

  it("is 404 for a malformed id or locale, before the session and the API", async () => {
    await answered(await ask("not-an-id"), 404);
    await answered(await ask(ID, "fr"), 404);
    expect(session.read).not.toHaveBeenCalled();
    expect(api).not.toHaveBeenCalled();
  });

  it("is 401 with no session, and calls nothing", async () => {
    session.read.mockResolvedValue(null);
    await answered(await ask(), 401);
    expect(api).not.toHaveBeenCalled();
  });

  it.each([
    [401, 401],
    [404, 404],
    [500, 503],
  ])("answers the business's %i with %i, and reads nothing more", async (from, to) => {
    answers[API] = json({ error: { code: "x", message: "secret" } }, from);
    expect(JSON.stringify(await answered(await ask(), to))).not.toContain("secret");
    expect(api).toHaveBeenCalledTimes(1);
    expect(JSON.stringify(vi.mocked(console.error).mock.calls)).not.toContain(ID);
  });

  it("is 503 when Auth is down", async () => {
    session.read.mockRejectedValue(new AuthUnavailableError());
    await answered(await ask(), 503);
  });
});
