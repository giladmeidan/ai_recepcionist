import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../auth/test-support";
import { ID } from "../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../auth/session", async (original) => ({
  ...(await original<typeof import("../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({ publishBrain: vi.fn() }));
vi.mock("../api/brain", () => api);
const next = vi.hoisted(() => ({ refresh: vi.fn() }));
vi.mock("next/cache", () => next);

import { AuthUnavailableError } from "../auth/session";
import { publishAction } from "./publish-action";

const publish = (fields: Record<string, string> = { locale: "en", business: ID }) => {
  const form = new FormData();
  for (const [name, value] of Object.entries(fields)) form.set(name, value);
  return publishAction({ status: "idle" }, form);
};

beforeEach(() => {
  vi.resetAllMocks();
  session.requireUser.mockResolvedValue({ claims: {}, accessToken: "tok" });
});

describe("publishAction", () => {
  it.each([
    [true, "published"],
    [false, "unchanged"],
  ])("says the version (created: %s) and draws the page again", async (created, status) => {
    api.publishBrain.mockResolvedValue({ status: "ok", created, version: 4 });
    expect(await publish()).toEqual({ status, version: 4 });
    expect(api.publishBrain).toHaveBeenCalledExactlyOnceWith("tok", ID);
    expect(next.refresh).toHaveBeenCalledTimes(1);
  });

  it.each([
    [{ status: "refused", reasons: ["no_services"] }, undefined],
    [{ status: "forbidden" }, undefined],
    [{ status: "unavailable" }, undefined],
    [{ status: "error" }, undefined],
    [{ status: "not_found" }, { status: "error" }],
  ])("%j is an answer, and nothing is drawn again", async (result, expected) => {
    api.publishBrain.mockResolvedValue(result);
    expect(await publish()).toEqual(expected ?? result);
    expect(next.refresh).not.toHaveBeenCalled();
  });

  it("a session that has ended goes to sign-in and back to the details page", async () => {
    api.publishBrain.mockResolvedValue({ status: "unauthenticated" });
    const target = `/en/sign-in?next=%2Fbusinesses%2F${ID}%2Fdetails`;
    expect(await redirectTarget(() => publish())).toBe(target);
    expect(session.requireUser).toHaveBeenCalledWith("en", `/businesses/${ID}/details`);
  });

  it("Auth being down is an answer, not a sign-out, and publishes nothing", async () => {
    session.requireUser.mockRejectedValue(new AuthUnavailableError("down"));
    expect(await publish()).toEqual({ status: "unavailable" });
    expect(api.publishBrain).not.toHaveBeenCalled();
  });

  it("a business that is not an id is refused before the session check", async () => {
    expect(await publish({ business: "../x" })).toEqual({ status: "error" });
    expect(session.requireUser).not.toHaveBeenCalled();
  });
});
