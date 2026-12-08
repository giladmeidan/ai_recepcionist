import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../auth/test-support";
import { ID } from "../test-support/businesses";
import { ME } from "../test-support/proposals";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../auth/session", async (original) => ({
  ...(await original<typeof import("../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({ suggestPreferences: vi.fn() }));
vi.mock("../api/preferences", () => api);
const next = vi.hoisted(() => ({ refresh: vi.fn() }));
vi.mock("next/cache", () => next);

import { AuthUnavailableError } from "../auth/session";
import { suggestPreferencesAction } from "./preferences-actions";

const data = (fields: Record<string, string> = {}) => {
  const form = new FormData();
  for (const [name, value] of Object.entries({ locale: "en", business: ID, ...fields })) {
    form.set(name, value);
  }
  return form;
};
const press = (fields?: Record<string, string>) =>
  suggestPreferencesAction({ status: "idle" }, data(fields));

beforeEach(() => {
  vi.resetAllMocks();
  session.requireUser.mockResolvedValue({ claims: { sub: ME }, accessToken: "tok" });
});

describe("suggestPreferencesAction", () => {
  it("asks for the signed-in owner's business and draws the page again with what was made", async () => {
    const suggestion = { reason: "suggested", suggestion_id: ID, fields: ["tone"], defaults: [] };
    api.suggestPreferences.mockResolvedValue({ status: "ok", suggestion });
    expect(await press()).toEqual({ status: "done", reason: "suggested" });
    expect(api.suggestPreferences.mock.calls[0]!.slice(0, 2)).toEqual(["tok", ID]);
    expect(next.refresh).toHaveBeenCalledTimes(1);
  });

  it.each(["no_interview", "all_set", "nothing_to_suggest"])(
    "says %s, the reason the agent had nothing to suggest",
    async (reason) => {
      api.suggestPreferences.mockResolvedValue({
        status: "ok",
        suggestion: { reason, suggestion_id: null, fields: [], defaults: [] },
      });
      expect(await press()).toEqual({ status: "done", reason });
    },
  );

  it.each([
    [{ status: "model", code: "model_failed" }, "model_failed"],
    [{ status: "model", code: "model_unavailable" }, "model_unavailable"],
    [{ status: "busy" }, "busy"],
    [{ status: "forbidden" }, "forbidden"],
    [{ status: "not_found" }, "gone"],
    [{ status: "unavailable" }, "unavailable"],
    [{ status: "error" }, "generic"],
  ])("%j is the problem %s, and draws nothing again", async (answer, problem) => {
    api.suggestPreferences.mockResolvedValue(answer);
    expect(await press()).toEqual({ status: "failed", problem });
    expect(next.refresh).not.toHaveBeenCalled();
  });

  it("sends a signed-out person to sign in and back to this screen", async () => {
    api.suggestPreferences.mockResolvedValue({ status: "unauthenticated" });
    expect(await redirectTarget(() => press())).toContain(
      encodeURIComponent(`/businesses/${ID}/receptionist`),
    );
  });

  it("asks nothing when auth is down or the business is not an id", async () => {
    session.requireUser.mockRejectedValue(new AuthUnavailableError());
    expect(await press()).toEqual({ status: "failed", problem: "unavailable" });
    expect(await press({ business: "x" })).toEqual({ status: "failed", problem: "generic" });
    expect(api.suggestPreferences).not.toHaveBeenCalled();
  });
});
