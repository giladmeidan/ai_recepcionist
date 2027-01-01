// The route the gift's page asks for the AI's suggestion (T373): not a server action, so a save does not wait behind
// the model. Only this page may post to it; it reads with the user's own token and passes on no words of the API's.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const session = vi.hoisted(() => ({ read: vi.fn() }));
vi.mock("../../../../../../../auth/session", async (original) => ({
  ...(await original<typeof import("../../../../../../../auth/session")>()),
  currentSession: session.read,
}));

import { AuthUnavailableError } from "../../../../../../../auth/session";
import { POST } from "./route";

const ID = "11111111-1111-4111-8111-111111111111";
const api = vi.fn();
const OURS = { origin: "http://web", host: "web" };
const ask = (headers: Record<string, string> = OURS, id = ID, locale = "en") =>
  POST(new Request("http://web/suggest", { method: "POST", headers }), {
    params: Promise.resolve({ locale, id }),
  });

beforeEach(() => {
  session.read.mockResolvedValue({ accessToken: "token-of-the-user", claims: {} });
  api.mockResolvedValue(Response.json({ suggestion: { visits: 4, gift: "y", reason: "z" } }));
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

describe("POST gift suggestion", () => {
  it("asks once, in the page's language, with the user's own token", async () => {
    expect(await answered(await ask(), 200)).toEqual({
      suggestion: { visits: 4, gift: "y", reason: "z" },
    });
    expect(api).toHaveBeenCalledTimes(1);
    const [url, init] = api.mock.calls[0]!;
    expect(url).toBe(`http://api/v1/businesses/${ID}/diary/gift/terms/suggest`);
    expect(init.headers.authorization).toBe("Bearer token-of-the-user");
    expect(JSON.parse(init.body)).toEqual({ language: "en" });
  });

  it("passes on that the AI did not suggest", async () => {
    api.mockResolvedValue(Response.json({ suggestion: null }));
    expect(await answered(await ask(), 200)).toEqual({ suggestion: null });
  });

  it.each([
    ["another site", { origin: "http://other", host: "web" }],
    ["no origin", { host: "web" }],
    ["a cross-site fetch", { ...OURS, "sec-fetch-site": "cross-site" }],
  ])("refuses %s before it reads anything", async (_name, headers) => {
    expect(await answered(await ask(headers), 403)).toEqual({ error: { code: "forbidden" } });
    expect(session.read).not.toHaveBeenCalled();
    expect(api).not.toHaveBeenCalled();
  });

  it("refuses an address that is not ours", async () => {
    await answered(await ask(OURS, "x"), 404);
    await answered(await ask(OURS, ID, "fr"), 404);
    expect(api).not.toHaveBeenCalled();
  });

  it("says 401 with no session, and 503 when sign-in cannot be checked", async () => {
    session.read.mockResolvedValue(null);
    expect(await answered(await ask(), 401)).toEqual({ error: { code: "unauthenticated" } });
    session.read.mockRejectedValue(new AuthUnavailableError());
    expect(await answered(await ask(), 503)).toEqual({ error: { code: "unavailable" } });
    expect(api).not.toHaveBeenCalled();
  });

  it.each([
    [409, "diary_off", 409, "diary_off"],
    [403, "forbidden", 403, "forbidden"],
    [404, "not_found", 404, "not_found"],
    [429, "rate_limited", 429, "too_many"],
    [500, "internal_error", 502, "error"],
  ])("turns the API's %i %s into %i %s, without its words", async (status, code, out, said) => {
    api.mockResolvedValue(
      Response.json({ error: { code, message: "secret words", details: [] } }, { status }),
    );
    const body = await answered(await ask(), out);
    expect(body).toEqual({ error: { code: said } });
  });
});
