// The gift page's reads (T373): the Google note with nothing else read, the screen from what was read, and the error
// with its retry when a read fails. What the screen draws has tests of its own.
import { beforeEach, describe, expect, it, vi } from "vitest";
import { catalogues, esc, html, ID, view } from "../../../../../../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../../../../../../auth/session", async (original) => ({
  ...(await original<typeof import("../../../../../../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({
  getBusiness: vi.fn(),
  readDiaryMode: vi.fn(),
  readGiftRule: vi.fn(),
  readGiftTerms: vi.fn(),
}));
vi.mock("../../../../../../api/businesses", () => ({ getBusiness: api.getBusiness }));
vi.mock("../../../../../../api/diary", () => ({ readDiaryMode: api.readDiaryMode }));
vi.mock("../../../../../../api/diary-gift", () => ({
  readGiftRule: api.readGiftRule,
  readGiftTerms: api.readGiftTerms,
}));
vi.mock("../../../../../../components/diary-gift-screen", () => ({
  DiaryGiftScreen: ({ manage, terms }: { manage: boolean; terms: unknown }) => (
    <main>
      the screen {String(manage)}
      {terms === null && " with no terms"}
    </main>
  ),
  DiaryGiftGoogle: () => <main>on google</main>,
}));
vi.mock("next-intl/server", () => ({
  getTranslations: async ({ locale }: { locale: "he" | "en" }) => {
    return (key: "gift.title" | "gift.loadError" | "gift.pageTitle") =>
      catalogues[locale].Diary.gift[key.slice("gift.".length) as "title"];
  },
}));

import GiftPage from "./page";

const draw = async (locale: "he" | "en") =>
  html(locale, await GiftPage({ params: Promise.resolve({ locale, id: ID }) }));

beforeEach(() => {
  vi.resetAllMocks();
  session.requireUser.mockResolvedValue({ claims: { sub: "u" }, accessToken: "tok" });
  api.getBusiness.mockResolvedValue({ status: "ok", business: view() });
  api.readDiaryMode.mockResolvedValue({ status: "ok", mode: "own" });
  api.readGiftRule.mockResolvedValue({ status: "ok", rule: {} });
  api.readGiftTerms.mockResolvedValue({ status: "ok", terms: {} });
});

describe.each(["he", "en"] as const)("the gift page in %s", (locale) => {
  const m = catalogues[locale].Diary.gift;
  const prefix = locale === "he" ? "" : "/en";

  it("draws the screen, and says who may save", async () => {
    expect(await draw(locale)).toContain("the screen true");
    api.getBusiness.mockResolvedValue({ status: "ok", business: view({ role: "operator" }) });
    expect(await draw(locale)).toContain("the screen false");
  });

  it("says the Google note, and reads no rule and no terms", async () => {
    api.readDiaryMode.mockResolvedValue({ status: "ok", mode: "google" });
    expect(await draw(locale)).toContain("on google");
    expect(api.readGiftRule).not.toHaveBeenCalled();
    expect(api.readGiftTerms).not.toHaveBeenCalled();
  });

  it("draws the screen without the terms when only they fail", async () => {
    api.readGiftTerms.mockResolvedValue({ status: "error" });
    expect(await draw(locale)).toContain("the screen true with no terms");
  });

  it.each(["getBusiness", "readDiaryMode", "readGiftRule"] as const)(
    "says that it could not load, with a retry, when %s fails",
    async (read) => {
      api[read].mockResolvedValue({ status: "error" });
      const out = await draw(locale);
      expect(out).toContain(`<p role="alert">${esc(m.loadError)}</p>`);
      expect(out).toContain(`href="${prefix}/businesses/${ID}/diary/gift"`);
      expect(out).not.toContain("the screen");
    },
  );
});
