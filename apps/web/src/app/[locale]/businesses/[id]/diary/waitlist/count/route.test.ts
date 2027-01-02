// The route "סקירה" and "יומן" ask after they are drawn (T394): two numbers and nothing else, by the user's own token.
import { afterEach, beforeEach, expect, it, vi } from "vitest";

const session = vi.hoisted(() => ({ read: vi.fn() }));
vi.mock("../../../../../../../auth/session", async (original) => ({
  ...(await original<typeof import("../../../../../../../auth/session")>()),
  currentSession: session.read,
}));

import { AuthUnavailableError } from "../../../../../../../auth/session";
import { GET } from "./route";

const ID = "11111111-1111-4111-8111-111111111111";
const api = vi.fn();
const ask = async (id = ID, locale = "he") => {
  const response = await GET(new Request("http://web/count"), {
    params: Promise.resolve({ locale, id }),
  });
  expect(response.headers.get("cache-control")).toBe("no-store");
  expect(response.headers.get("location")).toBeNull();
  return [response.status, await response.json()] as const;
};

beforeEach(() => {
  api.mockResolvedValue(Response.json({ waiting: 5, fits: 2, secret: "name" }));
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

it("answers the two numbers, read with the user's own token", async () => {
  expect(await ask()).toEqual([200, { waiting: 5, fits: 2 }]);
  const [url, init] = api.mock.calls[0]!;
  expect(url).toBe(`http://api/v1/businesses/${ID}/diary/waitlist/count`);
  expect(init.headers.authorization).toBe("Bearer token-of-the-user");
});

it("refuses a malformed address, no session and Auth down before the API", async () => {
  expect((await ask("no"))[0]).toBe(404);
  expect((await ask(ID, "fr"))[0]).toBe(404);
  session.read.mockResolvedValue(null);
  expect((await ask())[0]).toBe(401);
  session.read.mockRejectedValue(new AuthUnavailableError());
  expect((await ask())[0]).toBe(503);
  expect(api).not.toHaveBeenCalled();
});

it.each([
  [401, 401],
  [404, 404],
  [500, 503],
])("answers the API's %i with %i and none of its words", async (from, to) => {
  api.mockResolvedValue(
    Response.json({ error: { code: "x", message: "secret" } }, { status: from }),
  );
  const [status, body] = await ask();
  expect(status).toBe(to);
  expect(JSON.stringify(body)).not.toContain("secret");
});
