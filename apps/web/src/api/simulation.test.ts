import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { isScenarioKey, readScenario, startRun } from "./simulation";

const ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d";
const RUN = "44444444-4444-4444-8444-444444444444";
const ENV = { API_BASE_URL: "http://127.0.0.1:8046" };
const answering = (status: number, body?: unknown) =>
  vi.fn<(url: string, init: RequestInit) => Promise<Response>>(
    async () => new Response(body === undefined ? null : JSON.stringify(body), { status }),
  );
const options = (fetcher: unknown) => ({ fetch: fetcher as typeof fetch, env: ENV });
const error = (code: string, details?: unknown) => ({
  error: { code, message: "SECRET-TEXT", request_id: "req-1", details },
});

beforeEach(() => {
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.restoreAllMocks());

describe("startRun", () => {
  const RUN_BODY = {
    id: RUN,
    mode: "text",
    state: "running",
    scenario_count: 3,
    matches_draft: true,
  };

  it("posts the mode to the business's runs with the token and gives the run back on 202", async () => {
    const fetcher = answering(202, RUN_BODY);
    expect(await startRun("tok", ID, "whatsapp", "full", options(fetcher))).toMatchObject({
      status: "ok",
      run: { id: RUN },
    });
    const [url, init] = fetcher.mock.calls[0]!;
    expect(url).toBe(`http://127.0.0.1:8046/v1/businesses/${ID}/simulation/runs`);
    expect(init.method).toBe("POST");
    expect(init.body).toBe(JSON.stringify({ mode: "whatsapp", scope: "full" }));
    expect((init.headers as Record<string, string>).authorization).toBe("Bearer tok");
  });

  it.each([
    [409, "simulation_running"],
    [429, "simulation_cap_reached"],
    [503, "model_unavailable"],
  ] as const)("says %s %s as that refusal", async (status, code) => {
    const result = await startRun(
      "tok",
      ID,
      "text",
      "full",
      options(answering(status, error(code))),
    );
    expect(result).toEqual({ status: "refused", code, blockers: [] });
  });

  it("asks for the short test, and gives the one reason it will not do (T369)", async () => {
    const fetcher = answering(
      409,
      error("simulation_not_ready", [{ loc: ["short"], type: "too_many_changes", msg: "SECRET" }]),
    );
    const result = await startRun("tok", ID, "text", "short", options(fetcher));
    expect(fetcher.mock.calls[0]![1].body).toBe(JSON.stringify({ mode: "text", scope: "short" }));
    expect(result).toEqual({
      status: "refused",
      code: "simulation_not_ready",
      blockers: ["too_many_changes"],
    });
  });

  it("gives the reasons of a draft that is not ready, as codes only", async () => {
    const body = error("simulation_not_ready", [
      { loc: ["draft"], type: "no_services", msg: "SECRET-TEXT" },
      { loc: ["draft"], type: "no_weekly_hours", msg: "SECRET-TEXT" },
    ]);
    const result = await startRun("tok", ID, "text", "full", options(answering(409, body)));
    expect(result).toEqual({
      status: "refused",
      code: "simulation_not_ready",
      blockers: ["no_services", "no_weekly_hours"],
    });
    expect(JSON.stringify(result)).not.toContain("SECRET");
  });

  it("tells the others apart: 403, 404, 401, a queue that is down (503 unavailable), a 422", async () => {
    const status = async (code: number, body?: unknown) =>
      (await startRun("tok", ID, "text", "full", options(answering(code, body)))).status;
    expect(await status(403, error("forbidden"))).toBe("forbidden");
    expect(await status(404, error("not_found"))).toBe("not_found");
    expect(await status(401, error("unauthenticated"))).toBe("unauthenticated");
    expect(await status(503, error("unavailable"))).toBe("unavailable");
    expect(await status(422, error("validation_error"))).toBe("error");
  });

  it("sends nothing for an id or a mode that is not one", async () => {
    const fetcher = answering(202, RUN_BODY);
    expect(await startRun("tok", "../x", "text", "full", options(fetcher))).toEqual({
      status: "error",
    });
    expect(await startRun("tok", ID, "voice" as never, "full", options(fetcher))).toEqual({
      status: "error",
    });
    expect(fetcher).not.toHaveBeenCalled();
  });
});

describe("a scenario's key", () => {
  it("is a plain token before it goes into a route", async () => {
    expect(isScenarioKey(`service.${ID}`)).toBe(true);
    expect(isScenarioKey("handoff.booking_failed")).toBe(true);
    for (const bad of ["", "../x", "a b", "a/b", "a?b", 7, null])
      expect(isScenarioKey(bad)).toBe(false);
    const fetcher = answering(200, {});
    expect(await readScenario("tok", ID, RUN, "../x", options(fetcher))).toEqual({
      status: "error",
    });
    expect(fetcher).not.toHaveBeenCalled();
  });
});
