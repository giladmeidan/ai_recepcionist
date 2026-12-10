import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../../../../../auth/test-support";
import { catalogues, esc, html, ID, view } from "../../../../../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../../../../../auth/session", async (original) => ({
  ...(await original<typeof import("../../../../../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({
  readSession: vi.fn(),
  readStatus: vi.fn(),
  readInterview: vi.fn(),
}));
vi.mock("../../../../../api/onboarding", () => api);
const business = vi.hoisted(() => ({ getBusiness: vi.fn() }));
vi.mock("../../../../../api/businesses", () => business);
const proposals = vi.hoisted(() => ({ countWaiting: vi.fn(), readProposals: vi.fn() }));
vi.mock("../../../../../api/proposals", () => proposals);
vi.mock("../../../../../setup/actions", () => ({
  readSetupAction: vi.fn(),
  startSetupAction: vi.fn(),
  moveStepAction: vi.fn(),
  skipAction: vi.fn(),
  undoRecordedAction: vi.fn(),
}));
vi.mock("../../../../../business/publish-action", () => ({ publishAction: vi.fn() }));
vi.mock("next-intl/server", () => ({
  getTranslations: async ({ locale, namespace }: { locale: "he" | "en"; namespace: "Setup" }) => {
    const group = catalogues[locale][namespace] as unknown as Record<string, string>;
    return (key: string) => group[key];
  },
}));

import SetupPage, { generateMetadata } from "./page";

const params = (locale: string) => ({ params: Promise.resolve({ locale, id: ID }) });
const draw = async (locale: "he" | "en") => html(locale, await SetupPage(params(locale)));

beforeEach(() => {
  vi.clearAllMocks();
  session.requireUser.mockResolvedValue({ claims: {}, accessToken: "tok" });
  business.getBusiness.mockResolvedValue({ status: "ok", business: view({ role: "owner" }) });
  proposals.countWaiting.mockResolvedValue({ status: "ok", waiting: 2 });
  api.readSession.mockResolvedValue({
    status: "ok",
    session: {
      state: "discovery",
      chapter: "business",
      started_at: "2026-12-06T10:00:00Z",
      has_sources: null,
      skipped: [],
      passed: [],
    },
  });
  api.readStatus.mockResolvedValue({
    status: "ok",
    readiness: {
      percent: 0,
      done: 0,
      total: 34,
      groups: [],
      missing: [],
      missing_critical: [],
      critical_by_none: [],
      candidates: ["location.city"],
      chapters: [],
      next_chapter: "hours",
      previous_chapter: "sources",
      focus: null,
    },
  });
  api.readInterview.mockResolvedValue({
    status: "ok",
    interview: {
      turns: [],
      running: false,
      open_question: { requirement: "location.city", text: null },
      moves: [],
    },
  });
});

describe.each(["he", "en"] as const)("the setup page in %s", (locale) => {
  const m = catalogues[locale].Setup;
  const setup = `${locale === "he" ? "" : "/en"}/businesses/${ID}/setup`;

  it("draws the screen from the three reads, with the user's token", async () => {
    const out = await draw(locale);
    expect(out).toContain(`<h1 class="text-h1">${m.title}</h1>`);
    // The server's open question is the one drawn.
    expect(out).toContain(esc(catalogues[locale].Catalog.location.city.hint));
    expect(out).toContain("<textarea");
    for (const read of [api.readSession, api.readStatus, api.readInterview]) {
      expect(read).toHaveBeenCalledWith("tok", ID);
    }
  });

  it.each(["readSession", "readStatus", "readInterview"] as const)(
    "%s fails: the error state, named after this page, with a retry of it",
    async (read) => {
      api[read].mockResolvedValue({ status: "error" });
      const out = await draw(locale);
      expect(out).toContain(`<h1 class="text-h1">${m.title}</h1>`);
      expect(out).toContain(esc(m.loadError));
      expect(out).toContain(`<a href="${setup}"`);
      expect(out).not.toContain("<textarea");
    },
  );

  it("a read the API refuses as signed out goes to sign-in, back to this page", async () => {
    api.readInterview.mockResolvedValue({ status: "unauthenticated" });
    expect(await redirectTarget(() => draw(locale))).toContain("/sign-in");
  });

  it("has its own page title", async () => {
    expect(await generateMetadata(params(locale))).toEqual({ title: m.pageTitle });
  });
});
