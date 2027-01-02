// The diary page's reads (T349): the day of the address by the business's clock, a business that books through Google,
// and the error with its retry. What the screen draws has tests of its own.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { catalogues, esc, html, ID, view } from "../../../../../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../../../../../auth/session", async (original) => ({
  ...(await original<typeof import("../../../../../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({
  getBusiness: vi.fn(),
  readBrain: vi.fn(),
  readDiaryMode: vi.fn(),
  readDiaryStaff: vi.fn(),
  readAppointments: vi.fn(),
  readTimeOff: vi.fn(),
}));
vi.mock("../../../../../api/businesses", () => ({ getBusiness: api.getBusiness }));
vi.mock("../../../../../api/brain", () => ({ readBrain: api.readBrain }));
vi.mock("../../../../../api/diary", () => ({
  readDiaryMode: api.readDiaryMode,
  readDiaryStaff: api.readDiaryStaff,
  readAppointments: api.readAppointments,
  readTimeOff: api.readTimeOff,
}));
const screen = vi.hoisted(() => vi.fn());
vi.mock("../../../../../components/diary-screen", () => ({
  DiaryScreen: (props: unknown) => {
    screen(props);
    return <main>the screen</main>;
  },
}));
vi.mock("next-intl/server", () => ({
  getTranslations: async ({ locale }: { locale: "he" | "en" }) => {
    return (key: string) =>
      catalogues[locale].Diary.day[key.slice("day.".length) as "title" | "loadError"];
  },
}));

import DiaryPage from "./page";

const draw = async (locale: "he" | "en", day?: string) =>
  html(
    locale,
    await DiaryPage({
      params: Promise.resolve({ locale, id: ID }),
      searchParams: Promise.resolve(day === undefined ? {} : { day }),
    }),
  );

beforeEach(() => {
  vi.resetAllMocks();
  // 23:30 in Israel is still 9 January there; in UTC it is 21:30.
  vi.useFakeTimers({ now: new Date("2027-01-09T21:30:00Z"), toFake: ["Date"] });
  session.requireUser.mockResolvedValue({ claims: { sub: "u" }, accessToken: "tok" });
  api.getBusiness.mockResolvedValue({ status: "ok", business: view() });
  api.readDiaryMode.mockResolvedValue({ status: "ok", mode: "own" });
  api.readBrain.mockResolvedValue({ status: "ok", brain: { services: [], hours: [] } });
  api.readDiaryStaff.mockResolvedValue({ status: "ok", staff: [] });
  api.readAppointments.mockResolvedValue({ status: "ok", entries: [] });
  api.readTimeOff.mockResolvedValue({ status: "ok", entries: [] });
});
afterEach(() => vi.useRealTimers());

describe.each(["he", "en"] as const)("the diary page in %s", (locale) => {
  const m = catalogues[locale].Diary;
  const prefix = locale === "he" ? "" : "/en";

  it("shows the business's today for no day or a bad one", async () => {
    for (const day of [undefined, "2027-13-01"]) {
      await draw(locale, day);
      expect(screen).toHaveBeenLastCalledWith(
        expect.objectContaining({ day: "2027-01-09", today: "2027-01-09" }),
      );
    }
  });

  // The clocks go back on 31 October 2027: the day is 25 hours.
  it("reads the whole local day of the address", async () => {
    await draw(locale, "2027-10-31");
    const range = [new Date("2027-10-30T21:00:00Z"), new Date("2027-10-31T22:00:00Z")];
    expect(api.readAppointments).toHaveBeenCalledWith("tok", ID, ...range);
    expect(api.readTimeOff).toHaveBeenCalledWith("tok", ID, ...range);
  });

  it("says that a business books through Google when our diary has nothing ahead", async () => {
    api.readDiaryMode.mockResolvedValue({ status: "ok", mode: "google", paused: false });
    api.readAppointments.mockResolvedValue({ status: "ok", entries: [{ status: "cancelled" }] });
    expect(await draw(locale)).toContain(esc(m.day.google));
    expect(screen).not.toHaveBeenCalled();
    // 366 days on: the furthest a switch can be set to look.
    const range = [new Date("2027-01-08T22:00:00Z"), new Date("2028-01-09T22:00:00Z")];
    expect(api.readAppointments).toHaveBeenCalledWith("tok", ID, ...range);
  });

  // T354: after going back to Google, and while the copy to it is not finished.
  it.each([
    ["google", false, "before"],
    ["own", true, "paused"],
    ["own", false, null],
  ] as const)("on %s, paused %s: the diary is locked as %s", async (mode, paused, locked) => {
    api.readDiaryMode.mockResolvedValue({ status: "ok", mode, paused });
    api.readAppointments.mockResolvedValue({ status: "ok", entries: [{ status: "booked" }] });
    await draw(locale);
    expect(screen).toHaveBeenLastCalledWith(expect.objectContaining({ locked }));
  });

  it.each([
    "getBusiness",
    "readDiaryMode",
    "readBrain",
    "readDiaryStaff",
    "readAppointments",
    "readTimeOff",
  ] as const)("says that it could not load, with a retry, when %s fails", async (read) => {
    api[read].mockResolvedValue({ status: "error" });
    const out = await draw(locale, "2027-01-12");
    expect(out).toContain(`<p role="alert">${esc(m.day.loadError)}</p>`);
    expect(out).toContain(`href="${prefix}/businesses/${ID}/diary?day=2027-01-12"`);
    expect(out).not.toContain("the screen");
  });
});
