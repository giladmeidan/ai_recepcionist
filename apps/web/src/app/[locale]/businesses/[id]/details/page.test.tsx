import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Brain } from "../../../../../api/brain";
import { SECTIONS } from "../../../../../business/sections";
import { catalogues, esc, html, ID, view } from "../../../../../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../../../../../auth/session", async (original) => ({
  ...(await original<typeof import("../../../../../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({
  getBusiness: vi.fn(),
  readBrain: vi.fn(),
  readLiveVersion: vi.fn(),
}));
vi.mock("../../../../../api/businesses", () => ({ getBusiness: api.getBusiness }));
vi.mock("../../../../../api/brain", () => api);
const form = vi.hoisted(() => ({ state: { status: "idle" } as unknown }));
vi.mock("react", async (original) => ({
  ...(await original<typeof import("react")>()),
  useActionState: () => [form.state, "ACTION"],
}));
vi.mock("../../../../../business/publish-action", () => ({ publishAction: vi.fn() }));
vi.mock("next-intl/server", () => ({
  getTranslations: async ({ locale, namespace }: { locale: "he" | "en"; namespace: "Details" }) => {
    const group = catalogues[locale][namespace] as unknown as Record<string, string>;
    return (key: string) => group[key];
  },
}));

import DetailsPage, { generateMetadata } from "./page";

const brain = (over: Partial<Record<keyof Brain, unknown>> = {}) => ({
  business_id: ID,
  services: [],
  employees: [],
  faqs: [],
  hours: [],
  policies: [],
  location: null,
  preferences: null,
  ...over,
});
const params = (locale: string) => ({ params: Promise.resolve({ locale, id: ID }) });
const draw = async (locale: "he" | "en") => html(locale, await DetailsPage(params(locale)));
const shows = (
  role: string,
  read: object = brain(),
  live: object | null = null,
  time_zone = "Asia/Jerusalem",
) => {
  api.getBusiness.mockResolvedValue({ status: "ok", business: view({ role, time_zone }) });
  api.readBrain.mockResolvedValue({ status: "ok", brain: read });
  api.readLiveVersion.mockResolvedValue({ status: "ok", live });
};
// The text of each section's row, by its link.
const rows = (out: string) =>
  [...out.matchAll(/<li class="group[^>]*><a href="([^"]*)"[^>]*>(.*?)<\/a>/gs)].map((row) => ({
    href: row[1]!,
    text: row[2]!.replace(/<[^>]*>/g, "|"),
  }));

beforeEach(() => {
  vi.clearAllMocks();
  form.state = { status: "idle" };
  session.requireUser.mockResolvedValue({ claims: {}, accessToken: "tok" });
});

describe.each(["he", "en"] as const)("the details landing page in %s", (locale) => {
  const m = catalogues[locale];
  const details = `${locale === "he" ? "" : "/en"}/businesses/${ID}/details`;

  it("nothing filled in, never published: every section says so, and so does the banner", async () => {
    shows("owner");
    const out = await draw(locale);
    expect(rows(out).map((row) => row.href)).toEqual(SECTIONS.map((name) => `${details}/${name}`));
    for (const [index, row] of rows(out).entries()) {
      expect(row.text).toContain(m.Details.sections[SECTIONS[index]!].title);
      expect(row.text).toContain(`|${m.Details.notFilled}|`);
    }
    expect(out).toContain(esc(m.Details.draftNever));
    expect(out).toContain(m.Publish.never);
    expect(out).not.toContain(`>${m.Publish.live}<`);
  });

  it("the live version is in the banner and the panel, with its time in the business's time zone", async () => {
    // 22:30 UTC is 7:30 of the next day in Tokyo. The page's own zone is Jerusalem, where it is 0:30.
    shows("owner", brain(), { version: 7, created_at: "2026-12-03T22:30:00Z" }, "Asia/Tokyo");
    const out = await draw(locale);
    expect(out).toContain(esc(m.Details.draftLive.replace("{version}", "7")));
    expect(out).toContain(m.Publish.liveVersion.replace("{version}", "7"));
    expect(out).toMatch(/4[^<]*2026[^<]*\s0?7:30/);
  });

  // Criterion 19: what each role is drawn. The API decides.
  it.each([
    ["owner", true, "intro"],
    ["administrator", false, "intro"],
    ["operator", false, "readOnly"],
    ["viewer", false, "readOnly"],
  ] as const)("%s: publish button %s", async (role, button, line) => {
    shows(role);
    const out = await draw(locale);
    expect(out.includes("<button")).toBe(button);
    expect(out.includes(m.Publish.ownerOnly)).toBe(!button);
    expect(out).toContain(esc(m.Details[line]));
  });

  it.each(["readBrain", "readLiveVersion"] as const)(
    "%s fails: the error state, named after this page, with a retry of it",
    async (call) => {
      shows("owner");
      api[call].mockResolvedValue({ status: "error" });
      const out = await draw(locale);
      expect(out).toContain(`<h1 class="text-2xl font-medium">${m.Details.title}</h1>`);
      expect(out).toMatch(/<p role="alert"[^>]*>[^<]+<\/p>/);
      expect(out).toContain(`<a href="${details}"`);
      expect(rows(out)).toEqual([]);
    },
  );

  it("a refusal says each reason and links to where it is put right", async () => {
    shows("owner");
    form.state = {
      status: "refused",
      reasons: ["no_services", "no_weekly_hours", "document_too_large"],
    };
    const alert = /<div role="alert".*?<\/ul><\/div>/s.exec(await draw(locale))![0];
    expect([...alert.matchAll(/<li>/g)]).toHaveLength(3);
    expect([...alert.matchAll(/href="([^"]*)"/g)].map((link) => link[1])).toEqual([
      `${details}/services`,
      `${details}/hours`,
    ]);
    expect(alert).toContain(esc(m.Publish.reasons.document_too_large));
  });

  it.each([
    [{ status: "published", version: 2 }, "status", m.Publish.done.replace("{version}", "2")],
    [{ status: "unchanged", version: 2 }, "status", m.Publish.unchanged.replace("{version}", "2")],
    [{ status: "forbidden" }, "alert", m.Publish.ownerOnly],
    [{ status: "unavailable" }, "alert", m.Publish.errorUnavailable],
    [{ status: "error" }, "alert", m.Publish.errorGeneric],
  ])("after %j the %s region says so, and the other is empty", async (state, role, text) => {
    shows("owner");
    form.state = state;
    const regions = [
      ...(await draw(locale)).matchAll(/<(?:div|p) role="(alert|status)"[^>]*>(.*?)<\//g),
    ].map((region) => [region[1], region[2]]);
    expect(regions).toEqual(
      ["alert", "status"].map((name) => [name, name === role ? esc(text) : ""]),
    );
  });

  it("has its own page title", async () => {
    expect(await generateMetadata(params(locale))).toEqual({ title: m.Details.pageTitle });
  });
});

describe("what a section's row counts", () => {
  const day = (over: object) => ({ id: "x", is_closed: false, ...over });

  it("counts lists, and says a one-row section is filled in", async () => {
    shows(
      "owner",
      brain({
        location: { city: "חולון" },
        hours: [day({ weekday: 0 }), day({ weekday: 1 }), day({ on_date: "2026-12-04" })],
        services: [{}],
        employees: [{}, {}],
        policies: [{}, {}, {}],
        faqs: [{}],
        preferences: { tone: "חם", languages: ["he"] },
      }),
    );
    const out = rows(await draw("he")).map((row) => row.text.split("|").filter(Boolean).at(-1));
    expect(out).toEqual([
      "מולא",
      "2 מתוך 7 ימים · תאריך מיוחד אחד",
      "שירות אחד",
      "שני אנשי צוות",
      "3 נושאים",
      "שאלה אחת",
      "מולא",
    ]);
  });

  // Criterion 13: a form that was saved empty is "not filled in", although its row exists.
  it.each([
    [{ languages: ["he"], tone: null, reply_length: null }, "לא מולא"],
    [{ languages: ["he", "en"], tone: null, reply_length: null }, "מולא"],
    [{ languages: ["he"], handoff_rules: "תלונה" }, "מולא"],
  ])("preferences %j: %s", async (preferences, text) => {
    shows("owner", brain({ preferences }));
    expect(rows(await draw("he")).at(-1)!.text).toContain(`|${text}`);
    expect(
      rows(await draw("he"))
        .at(-1)!
        .text.includes("לא מולא"),
    ).toBe(text === "לא מולא");
  });

  it("dated days alone are not a week", async () => {
    shows("owner", brain({ hours: [day({ on_date: "2026-12-04", weekday: null })] }));
    expect(rows(await draw("en"))[1]!.text).toContain("0 of 7 days · 1 special date");
  });
});
