// The waiting list's page (T394): its reads, and when nothing of the list is asked. What the screen draws has tests of its
// own.
import { beforeEach, describe, expect, it, vi } from "vitest";
import { catalogues, esc, html, ID, view } from "../../../../../../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../../../../../../auth/session", async (original) => ({
  ...(await original<typeof import("../../../../../../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({
  getBusiness: vi.fn(),
  readBrain: vi.fn(),
  readDiaryMode: vi.fn(),
  readDiaryStaff: vi.fn(),
  readWaitlist: vi.fn(),
}));
vi.mock("../../../../../../api/businesses", () => ({ getBusiness: api.getBusiness }));
vi.mock("../../../../../../api/brain", () => ({ readBrain: api.readBrain }));
vi.mock("../../../../../../api/diary", () => ({
  readDiaryMode: api.readDiaryMode,
  readDiaryStaff: api.readDiaryStaff,
}));
vi.mock("../../../../../../api/diary-waitlist", () => ({ readWaitlist: api.readWaitlist }));
vi.mock("../../../../../../components/diary-waitlist-screen", () => ({
  WaitlistScreen: ({ desk }: { desk: boolean }) => <main>{`screen ${desk}`}</main>,
  NoWaitlist: ({ why, manage }: { why: string; manage: boolean }) => (
    <main>{`none ${why} ${manage}`}</main>
  ),
}));
vi.mock("next-intl/server", () => ({
  getTranslations: async () => (key: string) =>
    catalogues.he.Diary.waitlist[key.slice("waitlist.".length) as "title" | "loadError"],
}));

import WaitlistPage from "./page";

const draw = async () =>
  html("he", await WaitlistPage({ params: Promise.resolve({ locale: "he", id: ID }) }));
const own = { status: "ok", mode: "own", paused: false, waitlist: true };

beforeEach(() => {
  vi.resetAllMocks();
  session.requireUser.mockResolvedValue({ claims: { sub: "u" }, accessToken: "tok" });
  api.getBusiness.mockResolvedValue({ status: "ok", business: view({ role: "operator" }) });
  api.readDiaryMode.mockResolvedValue(own);
  api.readBrain.mockResolvedValue({ status: "ok", brain: { services: [] } });
  api.readDiaryStaff.mockResolvedValue({ status: "ok", staff: [] });
  api.readWaitlist.mockResolvedValue({ status: "ok", list: { on: true, rows: [] } });
});

describe("the waiting list's page", () => {
  it("gives the desk the list", async () => expect(await draw()).toContain("screen true"));

  it.each([
    [{ ...own, waitlist: false }, "off"],
    [{ ...own, paused: true }, "paused"],
    [{ ...own, mode: "google" }, "google"],
  ])("%j: says why there is none, and asks nothing of it", async (use, why) => {
    api.readDiaryMode.mockResolvedValue(use);
    expect(await draw()).toContain(`none ${why} false`);
    expect(api.readWaitlist).not.toHaveBeenCalled();
  });

  it("says off when it was turned off between the two reads", async () => {
    api.readWaitlist.mockResolvedValue({ status: "ok", list: { on: false, rows: [] } });
    expect(await draw()).toContain("none off");
  });

  it.each(["getBusiness", "readDiaryMode", "readBrain", "readDiaryStaff", "readWaitlist"] as const)(
    "says that it could not load, with a retry, when %s fails",
    async (read) => {
      api[read].mockResolvedValue({ status: "error" });
      const out = await draw();
      expect(out).toContain(`<p role="alert">${esc(catalogues.he.Diary.waitlist.loadError)}</p>`);
      expect(out).toContain(`href="/businesses/${ID}/diary/waitlist"`);
    },
  );

  // A move in the browser does not run the layout (T371).
  it("is a 404 and a sign-in by itself", async () => {
    api.getBusiness.mockResolvedValue({ status: "not_found" });
    await expect(draw()).rejects.toThrow(/NEXT_HTTP_ERROR_FALLBACK;404/);
    api.getBusiness.mockResolvedValue({ status: "unauthenticated" });
    await expect(draw()).rejects.toThrow(/NEXT_REDIRECT/);
  });
});
