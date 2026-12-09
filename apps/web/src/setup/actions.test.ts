import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../auth/test-support";
import { ID } from "../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../auth/session", async (original) => ({
  ...(await original<typeof import("../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({ chooseSources: vi.fn() }));
vi.mock("../api/onboarding", () => api);

import { chooseSourcesAction } from "./actions";

const choose = (
  fields: Record<string, string | undefined> = { locale: "he", business: ID, has: "true" },
) => {
  const form = new FormData();
  for (const [name, value] of Object.entries(fields))
    if (value !== undefined) form.set(name, value);
  return chooseSourcesAction(form);
};

beforeEach(() => {
  vi.resetAllMocks();
  session.requireUser.mockResolvedValue({ claims: { sub: "u" }, accessToken: "tok" });
});

// The sources step's answer (T223): what the form says goes to the API as a boolean, and each answer comes back as data.
describe("chooseSourcesAction", () => {
  it.each(["true", "false"])("sends has=%s as a boolean, for the signed-in person", async (has) => {
    const ok = { status: "ok", session: { state: "discovery" } };
    api.chooseSources.mockResolvedValue(ok);
    expect(await choose({ locale: "he", business: ID, has })).toEqual(ok);
    expect(api.chooseSources).toHaveBeenCalledExactlyOnceWith("tok", ID, has === "true");
    expect(session.requireUser).toHaveBeenCalledWith("he", `/businesses/${ID}/setup`);
  });

  it("a refusal (stale: another tab moved it) is passed on with its reason", async () => {
    api.chooseSources.mockResolvedValue({ status: "refused", reason: "stale" });
    expect(await choose()).toEqual({ status: "refused", reason: "stale" });
  });

  it.each([
    ["forbidden", "forbidden"],
    ["not_found", "not_found"],
    ["unavailable", "unavailable"],
    ["error", "error"],
  ])("%s is an answer, never the API's words", async (result, status) => {
    api.chooseSources.mockResolvedValue({ status: result, detail: "secret" });
    expect(await choose()).toEqual({ status });
  });

  it("a session that has ended goes to sign-in and back to the setup screen", async () => {
    api.chooseSources.mockResolvedValue({ status: "unauthenticated" });
    expect(await redirectTarget(() => choose())).toBe(
      `/sign-in?next=%2Fbusinesses%2F${ID}%2Fsetup`,
    );
  });

  it.each([{ has: "yes" }, { has: "" }, {}])(
    "%j is refused before anything is read or sent",
    async (extra) => {
      expect(await choose({ locale: "he", business: ID, ...extra })).toEqual({ status: "error" });
      expect(session.requireUser).not.toHaveBeenCalled();
      expect(api.chooseSources).not.toHaveBeenCalled();
    },
  );
});
