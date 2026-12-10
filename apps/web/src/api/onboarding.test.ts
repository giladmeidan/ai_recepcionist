import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { chooseSources, moveChapter } from "./onboarding";

const ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d";
const options = (fetcher: unknown) => ({
  fetch: fetcher as typeof fetch,
  env: { API_BASE_URL: "http://127.0.0.1:8046" },
});
const answering = (status: number, body?: unknown) =>
  vi.fn<(url: string, init: RequestInit) => Promise<Response>>(
    async () => new Response(body === undefined ? null : JSON.stringify(body), { status }),
  );
const SESSION = {
  state: "discovery",
  chapter: "business",
  started_at: "2026-12-09T10:00:00Z",
  has_sources: null,
  skipped: [],
  passed: [],
};
const refusal = (type: string) => ({
  error: { code: "state_move_refused", message: "x", details: [{ loc: [], type }] },
});

beforeEach(() => void vi.spyOn(console, "error").mockImplementation(() => {}));
afterEach(() => vi.restoreAllMocks());

// The sources step's one write (T223): its route and body, and how each refusal reads.
describe("chooseSources", () => {
  it.each([true, false])(
    "posts has_sources=%s to the sources route and gives the session",
    async (has) => {
      const fetcher = answering(200, { ...SESSION, has_sources: has });
      expect(await chooseSources("tok", ID, has, options(fetcher))).toEqual({
        status: "ok",
        session: { ...SESSION, has_sources: has },
      });
      const [url, init] = fetcher.mock.calls[0]!;
      expect(url).toBe(`http://127.0.0.1:8046/v1/businesses/${ID}/onboarding/session/sources`);
      expect(init.method).toBe("POST");
      expect(JSON.parse(String(init.body))).toEqual({ has_sources: has });
    },
  );

  it.each(["stale", "not_started"])("a 409 %s is a refusal with its reason", async (type) => {
    expect(await chooseSources("tok", ID, true, options(answering(409, refusal(type))))).toEqual({
      status: "refused",
      reason: type,
    });
  });

  it.each([
    [401, "unauthenticated"],
    [403, "forbidden"],
    [404, "not_found"],
    [422, "error"],
    [503, "unavailable"],
  ])("answers %i as %s", async (status, expected) => {
    expect((await chooseSources("tok", ID, false, options(answering(status)))).status).toBe(
      expected,
    );
  });

  it("a 409 of another kind, or a session of a state this page does not know, is an error", async () => {
    const other = { error: { code: "conflict", message: "x", details: [] } };
    expect((await chooseSources("tok", ID, true, options(answering(409, other)))).status).toBe(
      "error",
    );
    const odd = answering(200, { ...SESSION, state: "preferences" });
    expect((await chooseSources("tok", ID, true, options(odd))).status).toBe("error");
  });

  it("never calls the API for an id that is not a UUID", async () => {
    const fetcher = answering(200, SESSION);
    expect((await chooseSources("tok", "../x", true, options(fetcher))).status).toBe("error");
    expect(fetcher).not.toHaveBeenCalled();
  });
});

// A move between chapters (T224): the body is the move as the API has it, riders and all.
describe("moveChapter", () => {
  const move = { from_chapter: "business", to_chapter: "hours" } as const;

  it("posts the move to the state route and gives the session", async () => {
    const fetcher = answering(200, { ...SESSION, chapter: "hours" });
    const riders = { ...move, requirement: "hours.sunday", passing: ["location.street"] };
    expect(await moveChapter("tok", ID, riders, options(fetcher))).toEqual({
      status: "ok",
      session: { ...SESSION, chapter: "hours" },
    });
    const [url, init] = fetcher.mock.calls[0]!;
    expect(url).toBe(`http://127.0.0.1:8046/v1/businesses/${ID}/onboarding/session/state`);
    expect(init.method).toBe("POST");
    expect(JSON.parse(String(init.body))).toEqual(riders);
  });

  it.each(["stale", "not_allowed", "not_started"])("a 409 %s is a refusal", async (type) => {
    expect(await moveChapter("tok", ID, move, options(answering(409, refusal(type))))).toEqual({
      status: "refused",
      reason: type,
    });
  });

  it.each([
    [403, "forbidden"],
    [404, "not_found"],
    [422, "error"],
  ])("answers %i as %s", async (status, expected) => {
    expect((await moveChapter("tok", ID, move, options(answering(status)))).status).toBe(expected);
  });

  it("a session without a chapter, or one this page does not know, is an error", async () => {
    const { chapter: _chapter, ...old } = SESSION;
    void _chapter;
    expect((await moveChapter("tok", ID, move, options(answering(200, old)))).status).toBe("error");
    const odd = answering(200, { ...SESSION, chapter: "preferences" });
    expect((await moveChapter("tok", ID, move, options(odd))).status).toBe("error");
  });
});
