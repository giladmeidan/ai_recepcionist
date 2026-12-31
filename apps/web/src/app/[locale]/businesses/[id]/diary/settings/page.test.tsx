// The booking settings page's reads (T350): the error with its retry when any of them fails. What the screen draws has
// tests of its own.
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
  readDiarySettings: vi.fn(),
  readBookingTemplates: vi.fn(),
}));
vi.mock("../../../../../../api/businesses", () => ({ getBusiness: api.getBusiness }));
vi.mock("../../../../../../api/brain", () => ({ readBrain: api.readBrain }));
vi.mock("../../../../../../api/diary", () => ({
  readDiarySettings: api.readDiarySettings,
  readBookingTemplates: api.readBookingTemplates,
}));
vi.mock("../../../../../../components/diary-settings-screen", () => ({
  DiarySettingsScreen: () => <main>the screen</main>,
}));
vi.mock("next-intl/server", () => ({
  getTranslations: async ({ locale }: { locale: "he" | "en" }) => {
    return (key: "setup.title" | "setup.loadError") =>
      catalogues[locale].Diary.setup[key === "setup.title" ? "title" : "loadError"];
  },
}));

import DiarySettingsPage from "./page";

const draw = async (locale: "he" | "en") =>
  html(locale, await DiarySettingsPage({ params: Promise.resolve({ locale, id: ID }) }));

beforeEach(() => {
  vi.resetAllMocks();
  session.requireUser.mockResolvedValue({ claims: { sub: "u" }, accessToken: "tok" });
  api.getBusiness.mockResolvedValue({ status: "ok", business: view() });
  api.readBrain.mockResolvedValue({ status: "ok", brain: { services: [] } });
  api.readDiarySettings.mockResolvedValue({ status: "ok", settings: {} });
  api.readBookingTemplates.mockResolvedValue({ status: "ok", templates: [], defaults: {} });
});

describe.each(["he", "en"] as const)("the booking settings page in %s", (locale) => {
  const m = catalogues[locale].Diary.setup;
  const prefix = locale === "he" ? "" : "/en";

  it("draws the screen from what it read", async () => {
    expect(await draw(locale)).toContain("the screen");
  });

  it.each(["getBusiness", "readBrain", "readDiarySettings", "readBookingTemplates"] as const)(
    "says that it could not load, with a retry, when %s fails",
    async (read) => {
      api[read].mockResolvedValue({ status: "error" });
      const out = await draw(locale);
      expect(out).toContain(`<p role="alert">${esc(m.loadError)}</p>`);
      expect(out).toContain(`href="${prefix}/businesses/${ID}/diary/settings"`);
      expect(out).not.toContain("the screen");
    },
  );
});
