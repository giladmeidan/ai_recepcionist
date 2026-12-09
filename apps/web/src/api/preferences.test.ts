import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { readPreferenceDefaults, suggestPreferences } from "./preferences";

const ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d";
const TOKEN = "header.payload.SECRET-SIGNATURE";
const ENV = { API_BASE_URL: "http://127.0.0.1:8046" };
const URL = `http://127.0.0.1:8046/v1/businesses/${ID}/onboarding/preferences-suggestion`;

const answering = (status: number, body?: unknown) =>
  vi.fn<(url: string, init: RequestInit) => Promise<Response>>(
    async () => new Response(body === undefined ? null : JSON.stringify(body), { status }),
  );
const options = (fetcher: unknown) => ({ fetch: fetcher as typeof fetch, env: ENV });
const error = (code: string, type?: string) => ({
  error: {
    code,
    message: "SECRET-TEXT",
    request_id: "req-1",
    details: type ? [{ loc: [], type }] : [],
  },
});

let log: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  log = vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.restoreAllMocks());

describe("readPreferenceDefaults", () => {
  it("gives the two fixed texts", async () => {
    const body = { handoff_rules: "א", topics_to_avoid: "ב" };
    const fetcher = answering(200, body);
    expect(await readPreferenceDefaults(TOKEN, ID, options(fetcher))).toEqual({
      status: "ok",
      defaults: body,
    });
    expect(fetcher.mock.calls[0]![0]).toBe(URL);
  });

  it("is an error for a body that is not the two texts", async () => {
    const result = await readPreferenceDefaults(TOKEN, ID, options(answering(200, { x: 1 })));
    expect(result).toEqual({ status: "error" });
  });
});

describe("suggestPreferences", () => {
  it("posts with no body and gives what the API answered", async () => {
    const body = { reason: "suggested", suggestion_id: ID, fields: ["tone"], defaults: [] };
    const fetcher = answering(200, body);
    expect(await suggestPreferences(TOKEN, ID, null, options(fetcher))).toEqual({
      status: "ok",
      suggestion: body,
    });
    const [url, init] = fetcher.mock.calls[0]!;
    expect(url).toBe(URL);
    expect(init.method).toBe("POST");
    expect(init.body).toBeUndefined();
  });

  it("sends the owner's description as the body, and nothing else", async () => {
    const body = { reason: "suggested", suggestion_id: ID, fields: ["tone"], defaults: [] };
    const fetcher = answering(200, body);
    await suggestPreferences(TOKEN, ID, "נעימה ומקצועית", options(fetcher));
    const [, init] = fetcher.mock.calls[0]!;
    expect(JSON.parse(init.body as string)).toEqual({ description: "נעימה ומקצועית" });
    expect((init.headers as Record<string, string>)["content-type"]).toBe("application/json");
  });

  it("says a description the API refused (422) without logging its text", async () => {
    const fetcher = answering(422, error("validation_error", "string_too_long"));
    const result = await suggestPreferences(TOKEN, ID, "SECRET-DESCRIPTION", options(fetcher));
    expect(result).toEqual({ status: "invalid", fields: [] });
    expect(JSON.stringify(log.mock.calls)).not.toContain("SECRET-DESCRIPTION");
  });

  it("is an error for an answer with an unknown reason", async () => {
    const result = await suggestPreferences(
      TOKEN,
      ID,
      null,
      options(answering(200, { reason: "x" })),
    );
    expect(result).toEqual({ status: "error" });
  });

  // Every detail the API gives a 502 (it says why the model did not answer) is the one word `model_failed`.
  it.each([
    [502, error("model_failed", "model_timeout"), "model_failed"],
    [502, error("model_failed", "budget_exhausted"), "model_failed"],
    [502, error("model_failed", "model_invalid_output"), "model_failed"],
    [502, error("model_failed"), "model_failed"],
    [503, error("model_unavailable"), "model_unavailable"],
  ])("says why the model did not answer (%i)", async (status, body, code) => {
    const result = await suggestPreferences(TOKEN, ID, null, options(answering(status, body)));
    expect(result).toEqual({ status: "model", code });
    // The log holds the code and the request id, never the text.
    expect(JSON.stringify(log.mock.calls)).not.toContain("SECRET-TEXT");
  });

  // Another press is making a suggestion for this business (the API's own code; the contract types may not have it yet).
  it("says that a suggestion is already being made (429 preferences_suggest_busy)", async () => {
    const result = await suggestPreferences(
      TOKEN,
      ID,
      null,
      options(answering(429, error("preferences_suggest_busy"))),
    );
    expect(result).toEqual({ status: "busy" });
    expect(JSON.stringify(log.mock.calls)).not.toContain("SECRET-TEXT");
  });

  it("any other 429 is an error, not a busy agent", async () => {
    const result = await suggestPreferences(TOKEN, ID, null, options(answering(429, error("x"))));
    expect(result).toEqual({ status: "error" });
  });

  it.each([
    [401, { status: "unauthenticated" }],
    [403, { status: "forbidden" }],
    [404, { status: "not_found" }],
    [500, { status: "error" }],
    [503, { status: "unavailable" }],
  ])("ends %i as %j", async (status, expected) => {
    const body = status === 503 ? error("database_unavailable") : error("x");
    expect(await suggestPreferences(TOKEN, ID, null, options(answering(status, body)))).toEqual(
      expected,
    );
  });

  it("is unavailable when nothing answers", async () => {
    const fetcher = vi.fn(async () => {
      throw new Error("down");
    });
    expect(await suggestPreferences(TOKEN, ID, null, options(fetcher))).toEqual({
      status: "unavailable",
    });
  });
});
