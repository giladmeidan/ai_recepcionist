// The route the badge and the open inbox ask (T360, criterion 7): a number and nothing else, never a redirect.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const session = vi.hoisted(() => ({ read: vi.fn() }));
vi.mock("../../../../../../auth/session", () => ({
  currentSession: session.read,
  AuthUnavailableError: class AuthUnavailableError extends Error {},
}));

import { AuthUnavailableError } from "../../../../../../auth/session";
import { GET } from "./route";

const ID = "11111111-1111-4111-8111-111111111111";
const api = vi.fn();
const ask = (id = ID, locale = "he") =>
  GET(new Request("http://web/waiting"), { params: Promise.resolve({ locale, id }) });
const page = {
  rows: [],
  next_cursor: null,
  totals: { contacts: 9, waiting: 3, unanswered: 1, blocked: 0 },
};

beforeEach(() => {
  session.read.mockResolvedValue({ accessToken: "token-of-the-user", claims: {} });
  api.mockResolvedValue(Response.json(page));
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

describe("GET conversations/waiting", () => {
  it("answers only how many wait, read with the filter paused and the user's own token", async () => {
    expect(await answered(await ask(), 200)).toEqual({ waiting: 3 });
    const [url, init] = api.mock.calls[0]!;
    expect(url).toBe(`http://api/v1/businesses/${ID}/conversations?filter=paused`);
    expect(init.headers.authorization).toBe("Bearer token-of-the-user");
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
    [403, 503],
    [500, 503],
  ])("answers the API's %i with %i", async (from, to) => {
    api.mockResolvedValue(
      Response.json({ error: { code: "x", message: "secret" } }, { status: from }),
    );
    const body = await answered(await ask(), to);
    expect(JSON.stringify(body)).not.toContain("secret");
  });

  it("is 503 when Auth is down or the API does not answer", async () => {
    session.read.mockRejectedValue(new AuthUnavailableError("down"));
    await answered(await ask(), 503);
    session.read.mockResolvedValue({ accessToken: "t", claims: {} });
    api.mockRejectedValue(new Error("refused"));
    await answered(await ask(), 503);
  });

  it("logs no id of the business", async () => {
    api.mockResolvedValue(Response.json({}, { status: 500 }));
    await ask();
    expect(JSON.stringify(vi.mocked(console.error).mock.calls)).not.toContain(ID);
  });
});
