import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../auth/test-support";
import { ID } from "../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../auth/session", async (original) => ({
  ...(await original<typeof import("../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({ startRun: vi.fn(), readRun: vi.fn(), readScenario: vi.fn() }));
vi.mock("../api/simulation", async (original) => ({
  ...(await original<typeof import("../api/simulation")>()),
  ...api,
}));
const cache = vi.hoisted(() => ({ refresh: vi.fn() }));
vi.mock("next/cache", () => cache);

import { readRunAction, startRunAction } from "./actions";

const RUN = "44444444-4444-4444-8444-444444444444";
const form = (fields: Record<string, string>) => {
  const data = new FormData();
  for (const [name, value] of Object.entries({ locale: "he", business: ID, ...fields })) {
    data.set(name, value);
  }
  return data;
};
const start = (mode = "text") => startRunAction({ status: "idle" }, form({ mode }));

beforeEach(() => {
  vi.resetAllMocks();
  session.requireUser.mockResolvedValue({ claims: { sub: "u" }, accessToken: "tok" });
});

describe("startRunAction", () => {
  it("passes the short test on only when the form says so exactly (T369)", async () => {
    api.startRun.mockResolvedValue({ status: "ok", run: { id: RUN } });
    for (const [scope, sent] of [
      ["short", "short"],
      ["full", "full"],
      ["SHORT", "full"],
    ] as const) {
      await startRunAction({ status: "idle" }, form({ mode: "text", scope }));
      expect(api.startRun).toHaveBeenLastCalledWith("tok", ID, "text", sent);
    }
  });

  it("starts the run in the mode of the form, for its business, with the session's token, and draws the page again", async () => {
    api.startRun.mockResolvedValue({ status: "ok", run: { id: RUN } });
    expect(await start("whatsapp")).toEqual({ status: "started" });
    expect(api.startRun).toHaveBeenCalledWith("tok", ID, "whatsapp", "full");
    expect(cache.refresh).toHaveBeenCalledTimes(1);
  });

  it("sends nothing for a mode that is not one", async () => {
    expect(await start("voice")).toEqual({ status: "error" });
    expect(api.startRun).not.toHaveBeenCalled();
  });

  it("passes a refusal's code and reasons on; a run that is already going draws the page again to show it", async () => {
    api.startRun.mockResolvedValue({
      status: "refused",
      code: "simulation_not_ready",
      blockers: ["no_services"],
    });
    expect(await start()).toEqual({
      status: "refused",
      code: "simulation_not_ready",
      blockers: ["no_services"],
    });
    expect(cache.refresh).not.toHaveBeenCalled();
    api.startRun.mockResolvedValue({ status: "refused", code: "simulation_running", blockers: [] });
    await start();
    expect(cache.refresh).toHaveBeenCalledTimes(1);
  });

  it.each(["forbidden", "unavailable"] as const)("keeps %s as it is", async (status) => {
    api.startRun.mockResolvedValue({ status });
    expect(await start()).toEqual({ status });
  });

  it("is the general error for anything else, and goes to sign-in when the API refuses the token", async () => {
    api.startRun.mockResolvedValue({ status: "not_found" });
    expect(await start()).toEqual({ status: "error" });
    api.startRun.mockResolvedValue({ status: "unauthenticated" });
    expect(await redirectTarget(() => start())).toContain("/sign-in");
  });
});

describe("readRunAction", () => {
  const read = (fields: Record<string, string> = {}) =>
    readRunAction(form({ run: RUN, ...fields }));
  const detail = (states: [string, string][]) => ({
    status: "ok",
    detail: {
      run: { id: RUN, state: "running" },
      scenarios: states.map(([key, state]) => ({ key, state })),
    },
  });

  it("reads the run and keeps the scenario it was asked for, in full once it has a result", async () => {
    api.readRun.mockResolvedValue(
      detail([
        ["a", "passed"],
        ["b", "failed"],
      ]),
    );
    api.readScenario.mockResolvedValue({ status: "ok", detail: { checks: [] } });
    const answer = await read({ scenario: "a" });
    expect(answer).toMatchObject({ status: "ok", chosen: "a", scenario: { checks: [] } });
    expect(api.readScenario).toHaveBeenCalledWith("tok", ID, RUN, "a");
  });

  it("reads no scenario that has no result yet", async () => {
    api.readRun.mockResolvedValue(detail([["a", "pending"]]));
    expect(await read({ scenario: "a" })).toMatchObject({ chosen: "a", scenario: null });
    expect(api.readScenario).not.toHaveBeenCalled();
  });

  it("refuses a run that is not an id, and says when the run is not there", async () => {
    expect(await readRunAction(form({ run: "../x" }))).toEqual({ status: "not_found" });
    expect(api.readRun).not.toHaveBeenCalled();
    api.readRun.mockResolvedValue({ status: "not_found" });
    expect(await read()).toEqual({ status: "not_found" });
    api.readRun.mockResolvedValue({ status: "error" });
    expect(await read()).toEqual({ status: "error" });
  });
});
