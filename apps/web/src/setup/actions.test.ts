import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../auth/test-support";
import { ID } from "../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../auth/session", async (original) => ({
  ...(await original<typeof import("../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({
  chooseSources: vi.fn(),
  moveChapter: vi.fn(),
  readSession: vi.fn(),
  readStatus: vi.fn(),
  readInterview: vi.fn(),
}));
vi.mock("../api/onboarding", () => api);
const proposals = vi.hoisted(() => ({ countWaiting: vi.fn(), undoChange: vi.fn() }));
vi.mock("../api/proposals", () => proposals);

import { chooseSourcesAction, moveChapterAction, readSetupAction } from "./actions";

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

// A move between chapters (T224): what the form says goes to the API as a chapter move; anything that is not a chapter or a
// catalog id is refused before anything is read or sent.
describe("moveChapterAction", () => {
  const fields = { locale: "he", business: ID, from: "business", to: "hours" };
  const move = (extra: Record<string, string | undefined> = {}) => {
    const form = new FormData();
    for (const [name, value] of Object.entries({ ...fields, ...extra })) {
      if (value !== undefined) form.set(name, value);
    }
    return moveChapterAction(form);
  };

  it("sends the two chapters, for the signed-in person, and passes the session on", async () => {
    const ok = { status: "ok", session: { chapter: "hours" } };
    api.moveChapter.mockResolvedValue(ok);
    expect(await move()).toEqual(ok);
    expect(api.moveChapter).toHaveBeenCalledExactlyOnceWith("tok", ID, {
      from_chapter: "business",
      to_chapter: "hours",
    });
  });

  it("carries the requirement to open and the ids passed", async () => {
    api.moveChapter.mockResolvedValue({ status: "ok", session: {} });
    await move({ requirement: "location.phone", passing: "location.street,location.email" });
    expect(api.moveChapter).toHaveBeenCalledExactlyOnceWith("tok", ID, {
      from_chapter: "business",
      to_chapter: "hours",
      requirement: "location.phone",
      passing: ["location.street", "location.email"],
    });
  });

  it.each([
    { from: "discovery" },
    { to: "" },
    { to: undefined },
    { requirement: "not an id" },
    { passing: "location.street,<script>" },
  ])("%j is refused before anything is read or sent", async (extra) => {
    expect(await move(extra)).toEqual({ status: "error" });
    expect(session.requireUser).not.toHaveBeenCalled();
    expect(api.moveChapter).not.toHaveBeenCalled();
  });

  it("passes a refusal on with its reason, and a failure as an answer", async () => {
    api.moveChapter.mockResolvedValueOnce({ status: "refused", reason: "stale" });
    expect(await move()).toEqual({ status: "refused", reason: "stale" });
    api.moveChapter.mockResolvedValueOnce({ status: "forbidden", detail: "secret" });
    expect(await move()).toEqual({ status: "forbidden" });
  });

  it("sends a session that has ended to sign-in", async () => {
    api.moveChapter.mockResolvedValue({ status: "unauthenticated" });
    expect(await redirectTarget(() => move())).toBe(`/sign-in?next=%2Fbusinesses%2F${ID}%2Fsetup`);
  });
});

// Reading the setup again (T345): the number of suggestions that wait comes with it, read beside the rest.
describe("readSetupAction", () => {
  const form = () => {
    const data = new FormData();
    data.set("locale", "he");
    data.set("business", ID);
    return data;
  };
  beforeEach(() => {
    api.readSession.mockResolvedValue({ status: "ok", session: { chapter: "review" } });
    api.readStatus.mockResolvedValue({ status: "ok", readiness: { percent: 50 } });
    api.readInterview.mockResolvedValue({
      status: "ok",
      interview: { turns: [], running: false, open_question: null, moves: [] },
    });
  });

  it("carries the waiting count, asked for with the page's short timeout", async () => {
    proposals.countWaiting.mockResolvedValue({ status: "ok", waiting: 3 });
    expect(await readSetupAction(form())).toMatchObject({ status: "ok", waiting: 3 });
    expect(proposals.countWaiting).toHaveBeenCalledExactlyOnceWith("tok", ID, { timeoutMs: 2000 });
  });

  it.each(["unauthenticated", "not_found", "error"])(
    "a count answered %s is not known: null, and the rest is still read",
    async (status) => {
      proposals.countWaiting.mockResolvedValue({ status });
      expect(await readSetupAction(form())).toMatchObject({
        status: "ok",
        session: { chapter: "review" },
        waiting: null,
      });
    },
  );
});
