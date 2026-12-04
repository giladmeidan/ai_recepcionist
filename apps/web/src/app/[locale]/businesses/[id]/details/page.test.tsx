import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Brain } from "../../../../../api/brain";
import { SECTIONS } from "../../../../../business/sections";
import { BRAIN, ENTRY } from "../../../../../test-support/brain";
import { catalogues, esc, html, ID, view } from "../../../../../test-support/businesses";
import { change, CHANGE, ME, origin, proposals } from "../../../../../test-support/proposals";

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
const reviewApi = vi.hoisted(() => ({ readProposals: vi.fn(), countWaiting: vi.fn() }));
vi.mock("../../../../../api/proposals", () => reviewApi);
const form = vi.hoisted(() => ({ state: { status: "idle" } as unknown }));
vi.mock("react", async (original) => ({
  ...(await original<typeof import("react")>()),
  useActionState: () => [form.state, "ACTION"],
}));
vi.mock("../../../../../business/publish-action", () => ({ publishAction: vi.fn() }));
vi.mock("../../../../../business/undo-action", () => ({ undoAction: vi.fn() }));
vi.mock("../../../../../business/suggestion-actions", () => ({ decideAction: vi.fn() }));
vi.mock("next/headers", () => ({ cookies: async () => ({ get: () => undefined }) }));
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
// What was suggested and changed, or that it cannot be read.
const reviews = (over: object | null) =>
  reviewApi.readProposals.mockResolvedValue(
    over === null ? { status: "error" } : { status: "ok", proposals: proposals(over) },
  );
const plain = (out: string) => out.replace(/<[^>]*>/g, "|");
// The card of each section: its link, its facts and its text.
const rows = (out: string) =>
  out
    .split('<div data-slot="card"')
    .filter((card) => card.includes("<h3"))
    .map((card) => ({
      href: /<a href="([^"]*)" aria-label=/.exec(card)![1]!,
      name: /aria-label="([^"]*)"/.exec(card)![1]!,
      facts: [...card.matchAll(/<li .*?<\/li>/gs)].map((fact) => fact[0]),
      text: plain(card.slice(card.indexOf("<h3"))),
    }));

beforeEach(() => {
  vi.clearAllMocks();
  form.state = { status: "idle" };
  session.requireUser.mockResolvedValue({ claims: { sub: ME }, accessToken: "tok" });
  reviews({});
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
      expect(row.name).toContain(m.Details.fill);
      expect(row.facts).toEqual([]);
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

describe("what a section counts", () => {
  const { hours } = BRAIN;

  it("counts lists", async () => {
    shows(
      "owner",
      brain({ ...BRAIN, employees: [BRAIN.employees[0], { ...BRAIN.employees[0], id: "x" }] }),
    );
    const out = rows(await draw("he")).map((row) => row.text.split("|").filter(Boolean)[1]);
    expect(out.slice(1, 6)).toEqual([
      "2 מתוך 7 ימים · תאריך מיוחד אחד",
      "שירות אחד",
      "שני אנשי צוות",
      "שני נושאים",
      "שאלה אחת",
    ]);
  });

  // T102 criterion 13: a form that was saved empty is "not filled in", although its row exists.
  it.each([
    [{ languages: ["he"], tone: null, reply_length: null }, 0],
    [{ languages: ["he", "en"], tone: null, reply_length: null }, 1],
    [{ languages: ["he"], handoff_rules: "תלונה" }, 1],
  ])("preferences %j: %i facts", async (preferences, facts) => {
    shows("owner", brain({ preferences: { ...BRAIN.preferences, ...preferences } }));
    const row = rows(await draw("he")).at(-1)!;
    expect(row.facts).toHaveLength(facts);
    expect(row.text.includes("לא מולא")).toBe(facts === 0);
  });

  it("dated days alone are not a week", async () => {
    shows("owner", brain({ hours: hours.filter((day) => day.on_date !== null) }));
    expect(rows(await draw("en"))[1]!.text).toContain("0 of 7 days · 1 special date");
  });
});

// T201 criterion 15.
describe("the facts", () => {
  const cards = async () => rows(await draw("he"));

  it("every row of the Brain is there, with its name, its value and its own form's link", async () => {
    shows("owner", BRAIN);
    const all = await cards();
    const texts = all.map((card) => card.facts.map((fact) => plain(fact).replace(/\|+/g, "|")));
    expect(texts.map((facts) => facts.length)).toEqual([1, 3, 1, 1, 2, 1, 1]);
    for (const [section, fact, parts] of [
      [0, 0, ["חולון", "סוקולוב 10", "03-5550000", "קומה ב"]],
      [1, 0, ["יום ראשון", "09:00–18:00", "13:00–14:00"]],
      [1, 1, ["יום שבת", "סגור", "שבת"]],
      [1, 2, ["21 באפריל 2027", "סגור", "ערב חג"]],
      [2, 0, ["תספורת", "180.50", "45 דקות"]],
      [3, 0, ["נועה", "ספרית"]],
      [4, 0, ["ביטולים", "עד 24 שעות מראש."]],
      [4, 1, ["החזרים כספיים", "אין החזרים."]],
      [5, 0, ["יש חניה?", "כן, ברחוב."]],
      [6, 0, ["חם", "קצר", "עברית ואנגלית"]],
    ] as [number, number, string[]][]) {
      for (const part of [...parts, "אתם", "מאושר"]) expect(texts[section]![fact]).toContain(part);
    }
    const links = all.flatMap((card) =>
      card.facts.flatMap((fact) => [...fact.matchAll(/<a href="([^"]*)"/g)].map((link) => link[1])),
    );
    const details = `/businesses/${ID}/details`;
    expect(links).toEqual([
      `${details}/hours/${ENTRY.dates}`,
      `${details}/services/${ENTRY.services}`,
      `${details}/staff/${ENTRY.staff}`,
      `${details}/faqs/${ENTRY.faqs}`,
    ]);
  });

  const source = async (over: object | null, entry: object = {}) => {
    shows("owner", brain({ services: [{ ...BRAIN.services[0], ...entry }] }));
    reviews(over);
    return (await cards())[2]!.facts[0]!;
  };

  it("an approved one says its source and opens its quote, by a control with the fact's name", async () => {
    const fact = await source({ origins: [origin()] }, { source: "website" });
    expect(plain(fact)).toMatch(/האתר\|* · \|*salon\.example\|/);
    expect(/<details><summary[^>]*>(.*?)<\/summary>/.exec(fact)![1]!.replace(/<[^>]*>/g, "")).toBe(
      "הציטוט מהמקור: תספורת",
    );
    expect(fact).toMatch(/<blockquote dir="auto"[^>]*>תספורת – 180\.50 ₪<\/blockquote>/);
    expect(fact).toContain("נקרא ב־4 בדצמבר 2026");
  });

  it("one that was edited says both", async () => {
    const fact = await source({ origins: [origin({ edited: true })] });
    expect(fact).toContain("נערך על ידכם, במקור מהאתר");
    expect(fact).toContain("<blockquote");
  });

  it("a source with no quote has nothing to open", async () => {
    const file = { source: "file", source_name: null, quote: null, source_date_kind: "document" };
    const fact = await source({ origins: [origin(file)] }, { source: "file" });
    expect(fact).not.toContain("<details");
    expect(fact).toContain("תאריך המסמך: 4 בדצמבר 2026");
  });

  it("an origin of another entry is not this one's", async () => {
    const fact = await source({ origins: [origin({ entry_id: ENTRY.staff })] });
    expect(plain(fact)).toContain("|אתם|");
  });

  // Criterion 17.
  it("what came from a page is text: no markup, no link, its address left to right", async () => {
    const quote = '<b>x</b> <a href="https://evil.example">כאן</a> \u202E054';
    const fact = await source({ origins: [origin({ quote, source_name: "<i>y</i>" })] });
    expect(fact).toContain(`<blockquote dir="auto"`);
    expect(fact).toContain(esc(quote));
    expect(fact).toContain("<bdi>&lt;i&gt;y&lt;/i&gt;</bdi>");
    expect(fact).toContain('<bdi dir="ltr">https://salon.example/prices</bdi>');
    expect(fact.match(/<a /g)).toHaveLength(1);
  });

  // Criterion 16: what was suggested cannot be read. That is not "there is none".
  it("without the suggestions the facts are there, with who stands behind them, and a note", async () => {
    const fact = await source(null, { source: "website" });
    expect(plain(fact)).toContain("|האתר|");
    const out = await draw("he");
    expect(out).toContain(catalogues.he.Details.reviewError);
    expect(out).toContain(`<a href="/businesses/${ID}/details"`);
    expect(out).not.toContain(catalogues.he.Changes.title);
    reviews({});
    expect(await draw("he")).not.toContain(catalogues.he.Details.reviewError);
  });

  it.each(["operator", "viewer"])("%s: the facts and sources, and no control", async (role) => {
    shows(role, BRAIN);
    reviews({ origins: [origin()], changes: [change()] });
    const out = await draw("he");
    expect(out).not.toMatch(/<(form|button|input)\b/);
    expect(out).toContain("<blockquote");
    expect(out).toContain(catalogues.he.Changes.title);
    for (const row of rows(out)) expect(row.name).toContain(catalogues.he.Details.view);
  });
});

describe("the last changes", () => {
  const list = async (changes: object[], live: object | null = null) => {
    shows("owner", BRAIN, live, "Asia/Tokyo");
    reviews({ changes });
    const out = await draw("he");
    return [...out.slice(out.indexOf("שינויים אחרונים")).matchAll(/<li .*?<\/li>/gs)].map(
      (item) => item[0],
    );
  };

  it("none: there is no card", async () => {
    shows("owner", BRAIN);
    expect(await draw("he")).not.toContain("שינויים אחרונים");
  });

  it("each says what, when in the business's time zone and who, with an undo of its own name", async () => {
    const [item] = await list([change({ changed_at: "2026-12-03T22:30:00Z" })]);
    expect(plain(item!)).toMatch(/שירותים ומחירים\|+עריכה\|+ · \|+תספורת\|/);
    expect(item).toMatch(/4 בדצמבר 2026[^<]*\s0?7:30/);
    expect(plain(item!)).toContain("אתם");
    expect(item).toContain(`name="change" value="${CHANGE}"`);
    expect(item).toContain('aria-label="ביטול השינוי: תספורת"');
    expect(item).not.toContain('name="published"');
  });

  it("a week is one change, by what happened to each day", async () => {
    const entries = [
      { entry_id: "a", what: "changed", weekday: 0 },
      { entry_id: "b", what: "deleted", weekday: 5 },
      { entry_id: "c", what: "changed", weekday: 2 },
    ];
    const [item] = await list([change({ kind: "hours", entries, changed_by: "x" })]);
    const text = plain(item!).replace(/\|+/g, "|");
    expect(text).toContain("|שעות פעילות|עריכה| · |יום ראשון| · |יום שלישי|מחיקה| · |יום שישי|");
    expect(text).toContain("מישהו אחר בצוות");
  });

  it("one that was changed again has no button, and says why", async () => {
    const [item] = await list([change({ undoable: false })]);
    expect(item).not.toContain("<button");
    expect(item).toContain(catalogues.he.Changes.changedAgain);
  });

  it.each([
    ["2026-12-04T07:59:00Z", false],
    ["2026-12-04T08:01:00Z", true],
  ])("published at %s: the undo of a change of 8:00 says so: %s", async (created_at, published) => {
    const [item] = await list([change()], { version: 2, created_at });
    expect(item!.includes('<input type="hidden" name="published" value="1"/>')).toBe(published);
  });

  it.each([
    [{ status: "undone", published: false }, "done"],
    [{ status: "undone", published: true }, "donePublished"],
  ] as const)("%j is said above the list, also when the list is empty now", async (state, key) => {
    shows("owner", BRAIN);
    form.state = { ...state, change: CHANGE };
    expect(await draw("he")).toMatch(
      new RegExp(`<p tabindex="-1"[^>]*>${catalogues.he.Undo[key]}</p>`, "i"),
    );
  });

  it.each(Object.entries(catalogues.he.Undo.problems))(
    "a refusal (%s) is said, and the button stays only when a second try can help",
    async (problem, text) => {
      form.state = { status: "kept", change: CHANGE, problem };
      const [item] = await list([change()]);
      expect(await draw("he")).toContain(text);
      const again = ["key_taken", "list_full", "unavailable", "generic"].includes(problem);
      expect(item!.includes("<button")).toBe(again);
    },
  );
});
