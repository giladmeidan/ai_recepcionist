// The switch between Google and our diary on "חיבורים" (T348): drawn only where the web server has `APP_ENV=local`, for
// the owner and an administrator. The cards of the connections have tests of their own.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { catalogues, esc, html, ID, view } from "../../../../../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../../../../../auth/session", async (original) => ({
  ...(await original<typeof import("../../../../../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({
  getBusiness: vi.fn(),
  readIntegrations: vi.fn(),
  readWhatsapp: vi.fn(),
  readDiaryMode: vi.fn(),
}));
vi.mock("../../../../../api/businesses", () => ({ getBusiness: api.getBusiness }));
vi.mock("../../../../../api/integrations", () => ({ readIntegrations: api.readIntegrations }));
vi.mock("../../../../../api/whatsapp", () => ({ readWhatsapp: api.readWhatsapp }));
vi.mock("../../../../../api/diary", () => ({ readDiaryMode: api.readDiaryMode }));
vi.mock("../../../../../components/integrations-calendar-card", () => ({
  CalendarCard: ({ switcher }: { switcher?: React.ReactNode }) => switcher ?? null,
  LaterIcon: () => null,
  UseBand: ({ use }: { use: string }) => `[${use}]`,
}));
vi.mock("../../../../../components/integrations-whatsapp-card", () => ({
  WhatsappCard: () => null,
  WhatsappLoadError: () => null,
}));
vi.mock("next-intl/server", () => ({ getTranslations: async () => (key: string) => key }));

import IntegrationsPage from "./page";

const draw = async (locale: "he" | "en") =>
  html(
    locale,
    await IntegrationsPage({
      params: Promise.resolve({ locale, id: ID }),
      searchParams: Promise.resolve({}),
    }),
  );

beforeEach(() => {
  vi.resetAllMocks();
  vi.stubEnv("APP_ENV", "local");
  session.requireUser.mockResolvedValue({ claims: { sub: "u" }, accessToken: "tok" });
  api.getBusiness.mockResolvedValue({ status: "ok", business: view() });
  api.readIntegrations.mockResolvedValue({
    status: "ok",
    view: { configured: true, google_calendar: null },
  });
  api.readWhatsapp.mockResolvedValue({ status: "error" });
  api.readDiaryMode.mockResolvedValue({ status: "ok", mode: "google" });
});
afterEach(() => vi.unstubAllEnvs());

describe.each(["he", "en"] as const)("the diary switch in %s", (locale) => {
  const m = catalogues[locale].Diary.mode;
  const prefix = locale === "he" ? "" : "/en";

  it.each(["google", "own"] as const)(
    "says which diary is used (%s), what the switch leaves alone, and links to the team",
    async (mode) => {
      api.readDiaryMode.mockResolvedValue({ status: "ok", mode });
      const out = await draw(locale);
      for (const text of [m.title, m.local, m.ownName, m.lead, m.note])
        expect(out).toContain(esc(text));
      expect(out).toContain(`data-diary-mode="${mode}"`);
      expect(out).toContain(mode === "own" ? "[here]" : "[other]");
      expect(out).toContain(esc(mode === "google" ? m.toOwn : m.toGoogle));
      expect(out).toContain(`name="mode" value="${mode === "google" ? "own" : "google"}"`);
      expect(out).toContain(`href="${prefix}/businesses/${ID}/diary/staff"`);
    },
  );

  it("says that it could not check, with no button", async () => {
    api.readDiaryMode.mockResolvedValue({ status: "error" });
    const out = await draw(locale);
    expect(out).toContain(esc(m.loadError));
    expect(out).not.toContain('name="mode"');
  });

  it.each(["production", "staging", ""])("is not drawn when APP_ENV is %j", async (value) => {
    vi.stubEnv("APP_ENV", value);
    const out = await draw(locale);
    expect(out).not.toContain(esc(m.title));
    expect(api.readDiaryMode).not.toHaveBeenCalled();
  });

  it.each(["operator", "viewer"])("is not drawn for the %s", async (role) => {
    api.getBusiness.mockResolvedValue({ status: "ok", business: view({ role }) });
    expect(await draw(locale)).not.toContain(esc(m.title));
  });

  it("is drawn for an administrator", async () => {
    api.getBusiness.mockResolvedValue({
      status: "ok",
      business: view({ role: "administrator" }),
    });
    expect(await draw(locale)).toContain(esc(m.title));
  });
});
