import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../auth/test-support";
import { ID } from "../test-support/businesses";
import { CHANGE, ME } from "../test-support/proposals";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../auth/session", async (original) => ({
  ...(await original<typeof import("../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({ undoChange: vi.fn() }));
vi.mock("../api/proposals", () => api);
const next = vi.hoisted(() => ({ refresh: vi.fn() }));
vi.mock("next/cache", () => next);

import { AuthUnavailableError } from "../auth/session";
import { undoAction } from "./undo-action";

const undo = (fields: Record<string, string> = {}) => {
  const data = new FormData();
  for (const [name, value] of Object.entries({
    locale: "en",
    business: ID,
    change: CHANGE,
    ...fields,
  })) {
    data.set(name, value);
  }
  return undoAction({ status: "idle" }, data);
};

beforeEach(() => {
  vi.resetAllMocks();
  session.requireUser.mockResolvedValue({ claims: { sub: ME }, accessToken: "tok" });
  api.undoChange.mockResolvedValue({ status: "ok" });
});

describe("undoAction", () => {
  it.each([
    [{}, false],
    [{ published: "1" }, true],
  ])("%j: undoes the change once and draws the page again", async (fields, published) => {
    expect(await undo(fields)).toEqual({ status: "undone", change: CHANGE, published });
    expect(api.undoChange.mock.calls).toEqual([["tok", ID, CHANGE]]);
    expect(next.refresh).toHaveBeenCalledTimes(1);
  });

  it.each([
    [{ status: "refused", reason: "already_undone" }, "already_undone"],
    [{ status: "refused", reason: "changed_again" }, "changed_again"],
    [{ status: "refused", reason: "key_taken" }, "key_taken"],
    [{ status: "refused", reason: "list_full" }, "list_full"],
    [{ status: "forbidden" }, "forbidden"],
    [{ status: "not_found" }, "gone"],
    [{ status: "unavailable" }, "unavailable"],
    [{ status: "error" }, "generic"],
  ])("%j is %s", async (result, problem) => {
    api.undoChange.mockResolvedValue(result);
    expect(await undo({ section: "contact" })).toEqual({ status: "kept", change: CHANGE, problem });
    // The section's form may hold what was typed since.
    expect(next.refresh).not.toHaveBeenCalled();
  });

  it("a refusal on the first page draws its list again", async () => {
    api.undoChange.mockResolvedValue({ status: "refused", reason: "changed_again" });
    await undo();
    expect(next.refresh).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["hours", "%2Fdetails%2Fhours"],
    ["", "%2Fdetails"],
    ["//evil.example", "%2Fdetails"],
  ])("a session that has ended, on %j, comes back to that page", async (section, path) => {
    api.undoChange.mockResolvedValue({ status: "unauthenticated" });
    expect(await redirectTarget(() => undo({ section }))).toBe(
      `/en/sign-in?next=%2Fbusinesses%2F${ID}${path}`,
    );
  });

  it("Auth being down, or a business that is not an id, undoes nothing", async () => {
    expect(await undo({ business: "x" })).toMatchObject({ status: "kept", problem: "generic" });
    session.requireUser.mockRejectedValue(new AuthUnavailableError("down"));
    expect(await undo()).toMatchObject({ status: "kept", problem: "unavailable" });
    expect(api.undoChange).not.toHaveBeenCalled();
  });
});
