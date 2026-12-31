// The staff page's reads (T348): the year of time off from the business's own today, and the error with its retry when
// any of them fails. What the screen draws has tests of its own.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { catalogues, esc, html, ID, view } from "../../../../../../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../../../../../../auth/session", async (original) => ({
  ...(await original<typeof import("../../../../../../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({
  getBusiness: vi.fn(),
  readBrain: vi.fn(),
  readDiaryStaff: vi.fn(),
  readTimeOff: vi.fn(),
  readDraftStatus: vi.fn(),
}));
vi.mock("../../../../../../api/businesses", () => ({ getBusiness: api.getBusiness }));
vi.mock("../../../../../../api/brain", () => ({ readBrain: api.readBrain }));
vi.mock("../../../../../../api/diary", () => ({
  readDiaryStaff: api.readDiaryStaff,
  readTimeOff: api.readTimeOff,
}));
vi.mock("../../../../../../api/diary-draft", () => ({ readDraftStatus: api.readDraftStatus }));
vi.mock("../../../../../../components/diary-staff-screen", () => ({
  DiaryStaffScreen: ({ fill }: { fill: string | null }) => (
    <main>the screen, fill: {`${fill}`}</main>
  ),
}));
vi.mock("next-intl/server", () => ({
  getTranslations: async ({ locale }: { locale: "he" | "en" }) => {
    return (key: "title" | "loadError") => catalogues[locale].Diary[key];
  },
}));

import StaffPage from "./page";

const draw = async (locale: "he" | "en") =>
  html(locale, await StaffPage({ params: Promise.resolve({ locale, id: ID }) }));

beforeEach(() => {
  vi.resetAllMocks();
  // 23:30 in Israel is still 9 January there; in UTC it is 21:30.
  vi.useFakeTimers({ now: new Date("2027-01-09T21:30:00Z"), toFake: ["Date"] });
  session.requireUser.mockResolvedValue({ claims: { sub: "u" }, accessToken: "tok" });
  api.getBusiness.mockResolvedValue({ status: "ok", business: view() });
  api.readBrain.mockResolvedValue({
    status: "ok",
    brain: { services: [], employees: [{ id: "n", name: "נועה" }] },
  });
  api.readDraftStatus.mockResolvedValue({
    status: "ok",
    draft: { offer: false, allowed: true, state: null, draft: null },
  });
  api.readDiaryStaff.mockResolvedValue({ status: "ok", staff: [] });
  api.readTimeOff.mockResolvedValue({ status: "ok", entries: [] });
});
afterEach(() => vi.useRealTimers());

describe.each(["he", "en"] as const)("the staff page in %s", (locale) => {
  const m = catalogues[locale].Diary;
  const prefix = locale === "he" ? "" : "/en";

  it("reads the time off from the start of the business's today, a year ahead", async () => {
    expect(await draw(locale)).toContain("the screen");
    expect(api.readTimeOff).toHaveBeenCalledWith(
      "tok",
      ID,
      new Date("2027-01-08T22:00:00Z"),
      new Date("2028-01-08T22:00:00Z"),
    );
  });

  it("links to the draft for who manages, and is drawn without it when it cannot be read", async () => {
    expect(await draw(locale)).toContain("fill: start");
    api.readDraftStatus.mockResolvedValue({ status: "error" });
    expect(await draw(locale)).toContain("fill: null");
  });

  it.each(["operator", "viewer"])("asks for no draft for the role %s", async (role) => {
    api.getBusiness.mockResolvedValue({ status: "ok", business: view({ role }) });
    expect(await draw(locale)).toContain("fill: null");
    expect(api.readDraftStatus).not.toHaveBeenCalled();
  });

  it.each(["getBusiness", "readBrain", "readDiaryStaff", "readTimeOff"] as const)(
    "says that it could not load, with a retry, when %s fails",
    async (read) => {
      api[read].mockResolvedValue({ status: "error" });
      const out = await draw(locale);
      expect(out).toContain(`<p role="alert">${esc(m.loadError)}</p>`);
      expect(out).toContain(`href="${prefix}/businesses/${ID}/diary/staff"`);
      expect(out).not.toContain("the screen");
    },
  );
});
