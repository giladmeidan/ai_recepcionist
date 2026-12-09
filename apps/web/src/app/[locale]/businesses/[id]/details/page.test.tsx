import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Brain } from "../../../../../api/brain";
import { SECTIONS, type Section } from "../../../../../business/sections";
import { BRAIN, ENTRY } from "../../../../../test-support/brain";
import { catalogues, esc, html, ID, view } from "../../../../../test-support/businesses";
import {
  change,
  CHANGE,
  ME,
  origin,
  proposalId,
  proposals,
  replaced,
  waiting,
} from "../../../../../test-support/proposals";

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
const sourcesApi = vi.hoisted(() => ({ readSources: vi.fn() }));
vi.mock("../../../../../api/sources", () => sourcesApi);
vi.mock("../../../../../sources/actions", () => ({ readSourcesAction: vi.fn() }));
const onboardingApi = vi.hoisted(() => ({ readStatus: vi.fn(), readSession: vi.fn() }));
vi.mock("../../../../../api/onboarding", () => onboardingApi);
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
// The page at an address: `query` is its search params (`?view=facts&section=hours`).
const draw = async (locale: "he" | "en", query: Record<string, string | string[]> = {}) =>
  html(locale, await DetailsPage({ ...params(locale), searchParams: Promise.resolve(query) }));
// The facts tab, showing one section.
const facts = (section: Section, locale: "he" | "en" = "he") =>
  draw(locale, { view: "facts", section });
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
const uploaded = (over: object = {}) => ({
  id: "55555555-5555-4555-8555-555555555555",
  kind: "file",
  name: "מחירון.pdf",
  file_type: "pdf",
  size_bytes: 1000,
  status: "done",
  failure_code: null,
  pages: 2,
  characters: 800,
  pages_without_text: 0,
  suggested_count: 3,
  known_count: 0,
  dropped_count: 0,
  over_cap_count: 0,
  rejected_before_count: 0,
  created_at: "2026-12-06T10:00:00Z",
  updated_at: "2026-12-06T10:01:00Z",
  ...over,
});
const plain = (out: string) => out.replace(/<[^>]*>/g, "|");
// The card of the section that is shown: its link, its facts and its text.
const rows = (out: string) =>
  out
    .split('<div data-slot="card"')
    .filter((card) => card.includes("<h3"))
    .map((card) => ({
      href: /<a href="([^"]*)" aria-label=/.exec(card)![1]!,
      name: /aria-label="([^"]*)"/.exec(card)![1]!,
      facts: [...card.matchAll(/<tr class="border-t.*?<\/tr>/gs)].map((fact) => fact[0]),
      text: plain(card.slice(card.indexOf("<h3"))),
    }));
const cardOf = async (section: Section, locale: "he" | "en" = "he") =>
  rows(await facts(section, locale))[0]!;

beforeEach(() => {
  vi.clearAllMocks();
  form.state = { status: "idle" };
  session.requireUser.mockResolvedValue({ claims: { sub: ME }, accessToken: "tok" });
  reviews({});
  readiness([], []);
  sourcesApi.readSources.mockResolvedValue({ status: "ok", sources: [] });
});

// How ready the Brain is (T203): what critical requirements are missing, and which were said to be none.
const readiness = (missing: string[], saidNone: string[]) =>
  onboardingApi.readStatus.mockResolvedValue({
    status: "ok",
    readiness: {
      percent: 50,
      done: 17,
      total: 34,
      groups: [],
      missing: [],
      missing_critical: missing,
      critical_by_none: saidNone,
      candidates: [],
    },
  });

describe.each(["he", "en"] as const)("the details landing page in %s", (locale) => {
  const m = catalogues[locale];
  const details = `${locale === "he" ? "" : "/en"}/businesses/${ID}/details`;

  it("nothing filled in, never published: every section says so, and so does the banner", async () => {
    shows("owner");
    for (const section of SECTIONS) {
      const row = await cardOf(section, locale);
      // The preferences have a screen of their own (T211).
      expect(row.href).toBe(
        section === "preferences"
          ? details.replace("/details", "/receptionist")
          : `${details}/${section}`,
      );
      expect(row.text).toContain(m.Details.sections[section].title);
      expect(row.text).toContain(`|${m.Details.notFilled}|`);
      expect(row.name).toContain(m.Details.fill);
      expect(row.facts).toEqual([]);
    }
    const out = await draw(locale);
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
      expect(out).toContain(`<h1 class="text-h1">${m.Details.title}</h1>`);
      expect(out).toMatch(/<p role="alert"[^>]*>[^<]+<\/p>/);
      expect(out).toContain(`<a href="${details}"`);
      expect(out).not.toContain("<nav");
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
      // T221: a status message has the cue's decorative info icon before its words.
      ...(await draw(locale)).matchAll(
        /<(?:div|p) role="(alert|status)"[^>]*>(?:<svg aria-hidden="true".*?<\/svg>)?(.*?)<\//g,
      ),
    ].map((region) => [region[1], region[2]]);
    expect(regions).toEqual(
      ["alert", "status"].map((name) => [name, name === role ? esc(text) : ""]),
    );
  });

  it("has its own page title", async () => {
    expect(await generateMetadata(params(locale))).toEqual({ title: m.Details.pageTitle });
  });

  // T203 criterion 13: with critical facts missing the button opens the warning first; with none (or when how ready
  // the Brain is could not be read) it publishes at once.
  it.each([
    ["critical facts missing", () => readiness(["location.phone"], []), false],
    ["none missing", () => readiness([], ["location.phone"]), true],
    [
      "readiness unreadable",
      () => onboardingApi.readStatus.mockResolvedValue({ status: "error" }),
      true,
    ],
  ] as const)("%s: the publish button submits at once: %s", async (_name, arrange, submits) => {
    shows("owner");
    arrange();
    const button = /<button[^>]*>/.exec(await draw(locale))![0];
    expect(button.includes('type="submit"')).toBe(submits);
    expect(button.includes('aria-expanded="false"')).toBe(!submits);
  });
});

describe("what a section counts", () => {
  const { hours } = BRAIN;
  const summary = (row: { text: string }) => row.text.split("|").filter(Boolean)[1];

  it("counts lists", async () => {
    shows(
      "owner",
      brain({ ...BRAIN, employees: [BRAIN.employees[0], { ...BRAIN.employees[0], id: "x" }] }),
    );
    const out = [];
    for (const section of SECTIONS.slice(1, 6)) out.push(summary(await cardOf(section)));
    expect(out).toEqual([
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
  ])("preferences %j: %i facts", async (preferences, count) => {
    shows("owner", brain({ preferences: { ...BRAIN.preferences, ...preferences } }));
    const row = await cardOf("preferences");
    expect(row.facts).toHaveLength(count);
    expect(row.text.includes("לא מולא")).toBe(count === 0);
  });

  it("dated days alone are not a week", async () => {
    shows("owner", brain({ hours: hours.filter((day) => day.on_date !== null) }));
    expect((await cardOf("hours", "en")).text).toContain("0 of 7 days · 1 special date");
  });
});

// T201 criterion 15, T213 and T222: one section at a time, no "approved" on every row, the owner's own word says "אתם".
describe("the facts", () => {
  const all = async () => {
    const cards = [];
    for (const section of SECTIONS) cards.push(await cardOf(section));
    return cards;
  };

  it("every row of the Brain is there, with its name, its value and its own form's link", async () => {
    shows("owner", BRAIN);
    const cards = await all();
    const texts = cards.map((card) => card.facts.map((fact) => plain(fact).replace(/\|+/g, "|")));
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
      for (const part of parts) expect(texts[section]![fact]).toContain(part);
      expect(texts[section]![fact]).toContain("|אתם|");
      expect(texts[section]![fact]).not.toContain("מאושר");
    }
    const links = cards.flatMap((card) =>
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

  // The one entry of a section (the contact, the preferences) is a single row named by the card's heading: its column
  // heads are for screen readers only. A list shows them; the columns are as wide either way.
  it("a section of one entry hides its column heads from sight only, a list shows them", async () => {
    shows("owner", BRAIN);
    const heads = async (section: Section) =>
      (await facts(section)).split('<div data-slot="card"').filter((c) => c.includes("<h3"))[0]!;
    for (const section of ["contact", "preferences"] as const) {
      const card = await heads(section);
      expect(card).toContain('<thead class="sr-only">');
      expect(card).toMatch(/<colgroup>(<col class="[^"]+"\/>){3}<\/colgroup>/);
    }
    for (const section of ["hours", "services", "policies"] as const)
      expect(await heads(section)).toContain(`<th scope="col"`);
  });

  const source = async (over: object | null, entry: object = {}) => {
    shows("owner", brain({ services: [{ ...BRAIN.services[0], ...entry }] }));
    reviews(over);
    return (await cardOf("services")).facts[0]!;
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
    expect(fact).toContain("תאריך המסמך: דצמבר 2026");
  });

  it("an origin of another entry is not this one's: the owner's own word says אתם", async () => {
    const fact = await source({ origins: [origin({ entry_id: ENTRY.staff })] });
    expect(plain(fact)).toContain("|אתם|");
    expect(plain(fact)).not.toContain("האתר");
    expect(fact).not.toContain("<details");
  });

  // Criterion 17.
  it("what came from a page is text: no markup, no link, its address left to right", async () => {
    const quote = '<b>x</b> <a href="https://evil.example">כאן</a> \u202E054';
    const fact = await source({ origins: [origin({ quote, source_name: "<i>y</i>" })] });
    expect(fact).toContain(`<blockquote dir="auto"`);
    expect(fact).toContain(esc(quote));
    expect(fact).toContain("<bdi>&lt;i&gt;y&lt;/i&gt;</bdi>");
    expect(fact).toContain('<bdi dir="ltr">salon.example/prices</bdi>');
    expect(fact.match(/<a /g)).toHaveLength(1);
  });

  // Criterion 16: what was suggested cannot be read. That is not "there is none".
  it("without the suggestions the facts are there, with who stands behind them, and a note", async () => {
    const fact = await source(null, { source: "website" });
    expect(plain(fact)).toContain("|האתר|");
    for (const [view, retry] of [
      ["suggestions", ""],
      ["changes", "?view=changes"],
    ]) {
      const out = await draw("he", { view: view! });
      expect(out).toContain(catalogues.he.Details.reviewError);
      // The retry stays on the tab it is on.
      expect(out).toContain(`<a href="/businesses/${ID}/details${retry}" class=`);
      expect(out).not.toContain('id="changes"');
    }
    reviews({});
    expect(await draw("he")).not.toContain(catalogues.he.Details.reviewError);
  });

  it.each(["operator", "viewer"])(
    "%s: every tab, the facts and sources, and no control",
    async (role) => {
      shows(role, BRAIN);
      reviews({ origins: [origin()], waiting: [waiting(), replaced()], changes: [change()] });
      for (const view of ["suggestions", "facts", "changes"]) {
        const out = await draw("he", { view });
        expect(out).not.toMatch(/<(form|button|input)\b/);
        expect([...out.matchAll(/aria-current="page"/g)]).toHaveLength(view === "facts" ? 2 : 1);
      }
      expect(await draw("he", { view: "changes" })).toContain('id="changes"');
      for (const section of SECTIONS)
        expect((await cardOf(section)).name).toContain(catalogues.he.Details.view);
      expect((await facts("services")).match(/<blockquote/g)).toHaveLength(1);
    },
  );

  it("the menu has every section, a dot where a suggestion waits, and how many facts", async () => {
    shows("owner", BRAIN);
    reviews({ waiting: [waiting()] });
    const nav = /<nav aria-label="הקטגוריות[^"]*".*?<\/nav>/s.exec(await facts("hours"))![0];
    const links = [...nav.matchAll(/<a href="([^"]*)"[^>]*>(.*?)<\/a>/g)];
    expect(links.map((link) => link[1])).toEqual(
      SECTIONS.map((section) => `/businesses/${ID}/details?view=facts&amp;section=${section}`),
    );
    expect(
      links.filter((link) => link[0].includes('aria-current="page"')).map((l) => l[1]),
    ).toEqual([`/businesses/${ID}/details?view=facts&amp;section=hours`]);
    const texts = links.map((link) => plain(link[2]!).replace(/\|+/g, "|"));
    expect(texts[1]).toBe("שעות פעילות|3|");
    expect(texts[2]).toBe(`שירותים ומחירים|${catalogues.he.Details.waitingHere}|1|`);
  });
});

describe("the last changes", () => {
  const list = async (changes: object[], live: object | null = null) => {
    shows("owner", BRAIN, live, "Asia/Tokyo");
    reviews({ changes });
    const out = await draw("he", { view: "changes" });
    return [...out.slice(out.indexOf('id="changes"')).matchAll(/<li .*?<\/li>/gs)].map(
      (item) => item[0],
    );
  };

  it("none: the tab says so, in the kit's empty state (T221, ux minor e)", async () => {
    shows("owner", BRAIN);
    const out = await draw("he", { view: "changes" });
    expect(out).toMatch(
      new RegExp(
        `<div data-slot="empty-state"[^>]*>.*?<p[^>]*>${esc(catalogues.he.Changes.empty)}</p>`,
        "s",
      ),
    );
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
    expect(await draw("he", { view: "changes" })).toMatch(
      new RegExp(`<p tabindex="-1"[^>]*>${catalogues.he.Undo[key]}</p>`, "i"),
    );
  });

  it.each(Object.entries(catalogues.he.Undo.problems))(
    "a refusal (%s) is said, and the button stays only when a second try can help",
    async (problem, text) => {
      form.state = { status: "kept", change: CHANGE, problem };
      const [item] = await list([change()]);
      expect(await draw("he", { view: "changes" })).toContain(text);
      const again = ["key_taken", "list_full", "unavailable", "generic"].includes(problem);
      expect(item!.includes("<button")).toBe(again);
    },
  );
});

// T213: the header, the numbers and the tabs.
describe("the tabs", () => {
  const he = catalogues.he.Details;
  const page = `/businesses/${ID}/details`;
  const differ = [
    waiting({ id: proposalId(3), disagrees_with: [proposalId(4)] }),
    waiting({ id: proposalId(4), disagrees_with: [proposalId(3)] }),
  ];
  const tabs = (out: string) => {
    const nav = /<nav [^>]*aria-label="חלקי המוח העסקי".*?<\/nav>/s.exec(out)![0];
    return [...nav.matchAll(/<a ([^>]*)href="([^"]*)"[^>]*>(.*?)<\/a>/g)].map((link) => ({
      href: link[2],
      current: link[1]!.includes('aria-current="page"'),
      text: plain(link[3]!).replace(/\|+/g, "|"),
    }));
  };
  const stats = (out: string) =>
    [
      .../<ul aria-label="המוח העסקי במספרים".*?<\/ul>/s
        .exec(out)![0]
        .matchAll(/<a href="([^"]*)"[^>]*>(.*?)<\/a>/g),
    ].map((link) => [link[1], plain(link[2]!).replace(/\|+/g, "|")]);

  it.each([
    [{}, 0],
    [{ view: "facts" }, 1],
    [{ view: "changes" }, 2],
    [{ view: "sources" }, 3],
    [{ view: "nope" }, 0],
    [{ view: ["facts", "changes"] }, 0],
  ])("%j: the tab shown is the current one, each a link of its own", async (query, current) => {
    shows("owner", BRAIN);
    reviews({ waiting: [waiting(), ...differ], changes: [change()] });
    const out = tabs(await draw("he", query));
    expect(out).toEqual([
      { href: page, current: current === 0, text: `${he.tabs.suggestions}|3|` },
      { href: `${page}?view=facts`, current: current === 1, text: `${he.tabs.facts}|10|` },
      { href: `${page}?view=changes`, current: current === 2, text: `${he.tabs.changes}|1|` },
      { href: `${page}?view=sources`, current: current === 3, text: he.tabs.sources },
    ]);
  });

  it("four tabs with counts wrap onto a second line where they do not fit, each whole", async () => {
    shows("owner", BRAIN);
    const nav = /<nav [^>]*aria-label="חלקי המוח העסקי".*?<\/nav>/s.exec(await draw("he"))![0];
    expect(/<ul class="([^"]*)"/.exec(nav)![1]!.split(" ")).toContain("flex-wrap");
    expect(nav).not.toMatch(/whitespace-normal|grid-cols/);
  });

  it("the numbers: facts, waiting, and sets that differ, each a way to its tab", async () => {
    shows("owner", BRAIN);
    reviews({ waiting: [waiting({ id: proposalId(5) }), ...differ], more: true });
    expect(stats(await draw("he"))).toEqual([
      [`${page}?view=facts`, "|10|עובדות מאושרות|"],
      [page, "|3+|הצעות ממתינות|"],
      [page, "|1|סתירה פתוחה|"],
    ]);
  });

  it("nothing suggested: zeros, and the tab says so", async () => {
    shows("owner");
    const out = await draw("he");
    expect(stats(out)).toEqual([
      [`${page}?view=facts`, "|0|עובדות מאושרות|"],
      [page, "|0|הצעות ממתינות|"],
      [page, "|0|סתירות פתוחות|"],
    ]);
    expect(out).toContain(catalogues.he.Suggestions.empty);
  });

  it("the suggestions could not be read: only the facts are counted, the tabs have no number to guess", async () => {
    shows("owner", BRAIN);
    reviews(null);
    const out = await draw("he");
    expect(stats(out)).toEqual([[`${page}?view=facts`, "|10|עובדות מאושרות|"]]);
    expect(tabs(out).map((tab) => tab.text)).toEqual([
      he.tabs.suggestions,
      `${he.tabs.facts}|10|`,
      he.tabs.changes,
      he.tabs.sources,
    ]);
  });

  it("the sources tab is read only when it is shown (T206)", async () => {
    shows("owner", BRAIN);
    sourcesApi.readSources.mockResolvedValue({ status: "ok", sources: [] });
    await draw("he");
    await draw("he", { view: "facts" });
    expect(sourcesApi.readSources).not.toHaveBeenCalled();
    await draw("he", { view: "sources" });
    expect(sourcesApi.readSources).toHaveBeenCalledTimes(1);
  });

  it.each(["he", "en"] as const)(
    "the sources tab in %s: an owner uploads and sees the list; the facts and the suggestions are not drawn",
    async (locale) => {
      const d = catalogues[locale].Documents;
      shows("owner", BRAIN);
      sourcesApi.readSources.mockResolvedValue({ status: "ok", sources: [uploaded()] });
      const out = await draw(locale, { view: "sources" });
      expect(out).toContain(`>${d.upload}<`);
      expect(out).toContain('type="file"');
      expect(out).toContain("מחירון.pdf");
      expect(out).toContain(esc(d.status.done));
      expect(out).not.toContain(esc(catalogues[locale].Suggestions.empty));
    },
  );

  it("a viewer sees the list and no upload; documents that cannot be read say so, with a retry", async () => {
    shows("viewer", BRAIN);
    sourcesApi.readSources.mockResolvedValue({ status: "ok", sources: [uploaded()] });
    const seen = await draw("he", { view: "sources" });
    const d = catalogues.he.Documents;
    expect(seen).toContain("מחירון.pdf");
    expect(seen).not.toContain('type="file"');
    expect(seen).not.toContain(`>${d.upload}<`);
    expect(seen).toContain(esc(d.hintReadOnly));
    sourcesApi.readSources.mockResolvedValue({ status: "error" });
    const broken = await draw("he", { view: "sources" });
    expect(broken).toContain(esc(d.listError));
    expect(broken).toContain(`>${d.retry}<`);
  });

  it("the version bar: the live version, and the publish button beside it", async () => {
    shows("owner", BRAIN, { version: 3, created_at: "2026-12-03T10:00:00Z" });
    const bar = /<div data-slot="card"[^>]*role="group".*?<\/form>/s.exec(await draw("en"))![0];
    expect(bar).toContain('aria-label="Publish"');
    expect(bar).toContain(catalogues.en.Publish.liveVersion.replace("{version}", "3"));
    expect(bar).toContain(`>${catalogues.en.Publish.submit}<`);
  });
});
