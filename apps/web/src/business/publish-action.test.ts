import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../auth/test-support";
import { ID } from "../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../auth/session", async (original) => ({
  ...(await original<typeof import("../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({ publishVersion: vi.fn(), rollbackVersion: vi.fn() }));
vi.mock("../api/snapshots", () => api);
const next = vi.hoisted(() => ({ refresh: vi.fn() }));
vi.mock("next/cache", () => next);

import { AuthUnavailableError } from "../auth/session";
import { publishAction } from "./publish-action";
import { rollbackAction } from "./rollback-action";

const HASH = "b".repeat(64);
const form = (fields: Record<string, string>) => {
  const data = new FormData();
  for (const [name, value] of Object.entries(fields)) data.set(name, value);
  return data;
};
const publish = (fields: Record<string, string> = { locale: "en", business: ID, hash: HASH }) =>
  publishAction({ status: "idle" }, form(fields));
const restore = (fields: Record<string, string> = { locale: "en", business: ID, version: "2" }) =>
  rollbackAction({ status: "idle" }, form(fields));

beforeEach(() => {
  vi.resetAllMocks();
  session.requireUser.mockResolvedValue({ claims: {}, accessToken: "tok" });
});

describe("publishAction", () => {
  it.each([
    [true, "published"],
    [false, "unchanged"],
  ])(
    "sends the approved hash, says the version (created: %s) and draws again",
    async (created, status) => {
      api.publishVersion.mockResolvedValue({ status: "ok", created, version: 4 });
      expect(await publish()).toEqual({ status, version: 4 });
      expect(api.publishVersion).toHaveBeenCalledExactlyOnceWith("tok", ID, HASH);
      expect(next.refresh).toHaveBeenCalledTimes(1);
    },
  );

  it("a refusal is an answer, and the page is drawn again with the draft as it is now", async () => {
    const result = { status: "refused", refusal: { reason: "changed" } };
    api.publishVersion.mockResolvedValue(result);
    expect(await publish()).toEqual(result);
    expect(next.refresh).toHaveBeenCalledTimes(1);
  });

  it.each([
    [{ status: "forbidden" }, undefined],
    [{ status: "unavailable" }, undefined],
    [{ status: "error" }, undefined],
    [{ status: "not_found" }, { status: "error" }],
  ])("%j is an answer, and nothing is drawn again", async (result, expected) => {
    api.publishVersion.mockResolvedValue(result);
    expect(await publish()).toEqual(expected ?? result);
    expect(next.refresh).not.toHaveBeenCalled();
  });

  it("a missing hash is sent as nothing the API accepts, not as the draft", async () => {
    api.publishVersion.mockResolvedValue({ status: "invalid", fields: [] });
    expect(await publish({ locale: "en", business: ID })).toEqual({ status: "error" });
    expect(api.publishVersion).toHaveBeenCalledExactlyOnceWith("tok", ID, "");
  });

  it("a session that has ended goes to sign-in and back to the publish page", async () => {
    api.publishVersion.mockResolvedValue({ status: "unauthenticated" });
    const target = `/en/sign-in?next=%2Fbusinesses%2F${ID}%2Fpublish`;
    expect(await redirectTarget(() => publish())).toBe(target);
    expect(session.requireUser).toHaveBeenCalledWith("en", `/businesses/${ID}/publish`);
  });

  it("Auth being down is an answer, not a sign-out, and publishes nothing", async () => {
    session.requireUser.mockRejectedValue(new AuthUnavailableError("down"));
    expect(await publish()).toEqual({ status: "unavailable" });
    expect(api.publishVersion).not.toHaveBeenCalled();
  });

  it("a business that is not an id is refused before the session check", async () => {
    expect(await publish({ business: "../x" })).toEqual({ status: "error" });
    expect(session.requireUser).not.toHaveBeenCalled();
  });
});

describe("rollbackAction", () => {
  it.each([
    [true, "restored"],
    [false, "already"],
  ])("says the version (changed: %s) and draws again", async (changed, status) => {
    api.rollbackVersion.mockResolvedValue({ status: "ok", changed, version: 2 });
    expect(await restore()).toEqual({ status, version: 2 });
    expect(api.rollbackVersion).toHaveBeenCalledExactlyOnceWith("tok", ID, 2);
    expect(next.refresh).toHaveBeenCalledTimes(1);
  });

  it.each([
    [{ status: "not_found" }, { status: "gone" }],
    [{ status: "forbidden" }, undefined],
    [{ status: "unavailable" }, undefined],
    [{ status: "invalid", fields: [] }, { status: "error" }],
  ])("%j is an answer, and nothing is drawn again", async (result, expected) => {
    api.rollbackVersion.mockResolvedValue(result);
    expect(await restore()).toEqual(expected ?? result);
    expect(next.refresh).not.toHaveBeenCalled();
  });

  it("a session that has ended goes to sign-in and back to the publish page", async () => {
    api.rollbackVersion.mockResolvedValue({ status: "unauthenticated" });
    const target = `/en/sign-in?next=%2Fbusinesses%2F${ID}%2Fpublish`;
    expect(await redirectTarget(() => restore())).toBe(target);
  });
});
