import { describe, expect, it, vi } from "vitest";
import { readBusinessOverview } from "./overview";

vi.mock("server-only", () => ({}));

const ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d";
const env = { API_BASE_URL: "http://api.test" };
const BODY = {
  today_date: "2026-12-31",
  has_chats: true,
  week: { customers: 1, bookings: 0, handoffs: 0, unanswered: 0, days: [] },
  previous: null,
  today: { items: [], total: 0 },
  tomorrow: 0,
};

const answer = (body: unknown, status = 200) =>
  vi.fn<typeof fetch>(async () => new Response(JSON.stringify(body), { status }));

describe("readBusinessOverview", () => {
  it("reads the business's overview with the user's token", async () => {
    const fetch = answer(BODY);
    expect(await readBusinessOverview("tok", ID, { fetch, env })).toEqual({
      status: "ok",
      overview: BODY,
    });
    expect(fetch.mock.calls[0]![0]).toBe(`http://api.test/v1/businesses/${ID}/overview`);
    expect(fetch.mock.calls[0]![1]!.headers).toMatchObject({ authorization: "Bearer tok" });
  });

  it.each([
    [{ ...BODY, week: null }, 200, "error"],
    [{ ...BODY, today: { total: 0 } }, 200, "error"],
    [BODY, 404, "not_found"],
    [BODY, 401, "unauthenticated"],
  ])("an answer it cannot use (%#)", async (body, status, expected) => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    expect(await readBusinessOverview("tok", ID, { fetch: answer(body, status), env })).toEqual({
      status: expected,
    });
  });
});
