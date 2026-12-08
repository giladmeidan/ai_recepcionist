// The receptionist's settings (T211): what the page draws for each role and language, the suggestion of the setup
// agent beside the values, and what each answer of its two buttons says. The real browser is
// `tests/e2e/receptionist-settings.spec.ts`.
import { beforeEach, describe, expect, it, vi } from "vitest";
import { FORMS } from "../../../../../business/details-forms";
import { BRAIN, EMPTY_BRAIN } from "../../../../../test-support/brain";
import { catalogues, esc, html, ID, view } from "../../../../../test-support/businesses";
import { ME, proposalId, proposals, waiting } from "../../../../../test-support/proposals";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../../../../../auth/session", async (original) => ({
  ...(await original<typeof import("../../../../../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({
  getBusiness: vi.fn(),
  readBrain: vi.fn(),
  readLiveVersion: vi.fn(),
  readProposals: vi.fn(),
  readPreferenceDefaults: vi.fn(),
}));
vi.mock("../../../../../api/businesses", () => ({ getBusiness: api.getBusiness }));
vi.mock("../../../../../api/brain", () => api);
vi.mock("../../../../../api/proposals", () => ({
  readProposals: api.readProposals,
  countWaiting: vi.fn(),
}));
vi.mock("../../../../../api/preferences", () => ({
  readPreferenceDefaults: api.readPreferenceDefaults,
}));
const actions = vi.hoisted(() => ({
  suggest: vi.fn(),
  decide: vi.fn(),
  save: vi.fn(),
  states: new Map<unknown, unknown>(),
}));
vi.mock("../../../../../business/preferences-actions", () => ({
  suggestPreferencesAction: actions.suggest,
}));
vi.mock("../../../../../business/suggestion-actions", () => ({ decideAction: actions.decide }));
vi.mock("../../../../../business/details-actions", () => ({
  saveDetailsAction: actions.save,
  deleteEntryAction: vi.fn(),
}));
vi.mock("../../../../../business/undo-action", () => ({ undoAction: vi.fn() }));
// What each action's last answer was: a button's own state, by its action.
vi.mock("react", async (original) => ({
  ...(await original<typeof import("react")>()),
  useActionState: (action: unknown) => [
    actions.states.get(action) ?? { status: "idle" },
    action,
    false,
  ],
}));
const jar = vi.hoisted(() => ({ approved: false }));
vi.mock("next/headers", () => ({
  cookies: async () => ({
    get: (name: string) =>
      name === "approved-suggestion" && jar.approved ? { value: "1" } : undefined,
  }),
}));
vi.mock("next-intl/server", () => ({
  getTranslations: async ({
    locale,
    namespace,
  }: {
    locale: "he" | "en";
    namespace: "Receptionist";
  }) => {
    const group = catalogues[locale][namespace] as unknown as Record<string, string>;
    return (key: string) => group[key];
  },
}));

import ReceptionistPage, { generateMetadata } from "./page";

const DEFAULTS = { handoff_rules: "כשלקוח מבקש אדם, או מתלונן", topics_to_avoid: "ייעוץ רפואי" };
const params = (locale: string) => ({ params: Promise.resolve({ locale, id: ID }) });
const draw = async (locale: "he" | "en" = "he") =>
  html(locale, await ReceptionistPage(params(locale)));
const shows = (
  role = "owner",
  brain = BRAIN,
  over: {
    live?: object | null;
    waiting?: object[];
    review?: object | null;
    defaults?: object | null;
  } = {},
) => {
  api.getBusiness.mockResolvedValue({ status: "ok", business: view({ role }) });
  api.readBrain.mockResolvedValue({ status: "ok", brain });
  api.readLiveVersion.mockResolvedValue({ status: "ok", live: over.live ?? null });
  const review =
    over.review === undefined ? proposals({ waiting: over.waiting as never }) : over.review;
  api.readProposals.mockResolvedValue(
    review ? { status: "ok", proposals: review } : { status: "error" },
  );
  api.readPreferenceDefaults.mockResolvedValue(
    over.defaults === null
      ? { status: "error" }
      : { status: "ok", defaults: over.defaults ?? DEFAULTS },
  );
};
const ask = (over: object = {}) =>
  waiting({
    kind: "preferences",
    source: "interview",
    source_name: null,
    source_place: null,
    source_date: null,
    source_date_kind: null,
    confidence: null,
    before: null,
    after: { greeting: "שלום מהמזכירה הדיגיטלית" },
    quote: "תלונות תעבירו אליי",
    suggested: {
      greeting: "שלום מהמזכירה הדיגיטלית",
      handoff_rules: DEFAULTS.handoff_rules,
      topics_to_avoid: "תספורות בלבד",
    },
    ...over,
  });
// One control of the form: its tag, with what is inside it.
const control = (out: string, name: string) =>
  new RegExp(`<(input|select|textarea)\\b[^>]*name="${name}"[^>]*>([^]*?</\\1>)?`).exec(out)?.[0] ??
  "";
const text = (out: string) => out.replace(/<[^>]*>/g, "|").replace(/\|+/g, "|");

beforeEach(() => {
  vi.clearAllMocks();
  actions.states.clear();
  jar.approved = false;
  session.requireUser.mockResolvedValue({ claims: { sub: ME }, accessToken: "tok" });
  shows();
});

describe.each(["he", "en"] as const)("the receptionist's settings in %s", (locale) => {
  const m = catalogues[locale].Receptionist;

  it("has its name, the banner naming no live version, and a hint for every field", async () => {
    const out = await draw(locale);
    expect(/<h1[^>]*>(.*?)<\/h1>/.exec(out)![1]).toBe(m.title);
    expect(out).toContain(esc(catalogues[locale].Details.draftNever));
    for (const hint of [
      m.style.toneHint,
      m.style.replyLengthHint,
      m.style.greetingHint,
      m.languages.englishHint,
      m.handoff.hint,
      m.topics.hint,
    ]) {
      expect(out, hint).toContain(esc(hint));
    }
    expect(await generateMetadata(params(locale))).toEqual({ title: m.pageTitle });
  });

  it("names the live version when there is one", async () => {
    shows("owner", BRAIN, { live: { version: 7, created_at: "2026-12-03T22:30:00Z" } });
    expect(await draw(locale)).toContain(
      esc(catalogues[locale].Details.draftLive.replace("{version}", "7")),
    );
  });

  it("starts with what is stored, in the form's own fields", async () => {
    const out = await draw(locale);
    expect(out).toContain('name="form" value="preferences"');
    expect(control(out, "tone")).toContain('value="חם"');
    expect(control(out, "greeting")).toContain("");
    // Short is chosen of the three; English is on; Hebrew is always sent first.
    expect(/<input[^>]*value="short"[^>]*>/.exec(out)![0]).toContain('checked=""');
    expect(/<input[^>]*value="detailed"[^>]*>/.exec(out)![0]).not.toContain("checked");
    expect(out).toMatch(/role="switch"[^>]*checked=""|checked=""[^>]*role="switch"/);
    expect(control(out, "languages")).toContain('value="he_en"');
    for (const field of FORMS.preferences.fields) expect(control(out, field), field).not.toBe("");
  });

  it("a Brain with nothing in it shows Hebrew alone and no length chosen", async () => {
    shows("owner", EMPTY_BRAIN);
    const out = await draw(locale);
    expect(control(out, "languages")).toContain('value="he"');
    expect(out).not.toMatch(/<input[^>]*name="reply_length"[^>]*checked/);
    expect(out).not.toMatch(/role="switch"[^>]*checked=""/);
  });

  it("keeps and says another language that is stored", async () => {
    shows("owner", {
      ...BRAIN,
      preferences: { ...BRAIN.preferences!, languages: ["he", "fr", "en"] },
    });
    const out = await draw(locale);
    expect(control(out, "languages")).toContain('value="he_fr_en"');
    expect(out).toContain(m.languages.others.split("{names}")[0]);
  });

  it.each(["operator", "viewer"])(
    "%s sees the values and has nothing to press or save",
    async (role) => {
      shows(role, BRAIN, { waiting: [ask()] });
      const out = await draw(locale);
      expect(out).toContain(esc(m.readOnly));
      expect(out).not.toMatch(/<(form|button|input|select|textarea)\b/);
      expect(out).toContain(">חם</");
      // The suggestion is shown to read, with no decision to make.
      expect(out).toContain("תלונות תעבירו אליי");
      expect(out).not.toContain(`>${m.suggestion.approve}</span>`);
      expect(out).toContain(esc(m.suggest.textReadOnly));
    },
  );
});

describe("the setup agent's suggestion", () => {
  const m = catalogues.he.Receptionist;

  it("has the button for who may decide, and says what it does", async () => {
    const out = await draw();
    expect(out).toContain(`>${m.suggest.button}</span>`);
    expect(out).toContain(esc(m.suggest.text));
    expect(out).not.toContain(m.suggestion.title);
  });

  it("shows each field beside what is written now, the owner's words once, and the three decisions", async () => {
    shows("owner", BRAIN, { waiting: [ask()] });
    const out = await draw();
    const one = text(out);
    for (const part of [
      m.suggestion.title,
      m.suggestion.current,
      m.suggestion.proposed,
      "שלום מהמזכירה הדיגיטלית",
      "תספורות בלבד",
    ]) {
      expect(one, part).toContain(part);
    }
    // Greeting, topics, handoff: the form's order, three rows.
    expect(out.match(/<dt class="text-small font-medium">/g)).toHaveLength(3);
    expect(out.match(/תלונות תעבירו אליי/g)).toHaveLength(1);
    expect(out).toContain(`>${m.suggestion.approve}</span>`);
    expect(out).toContain(`>${m.suggestion.reject}</span>`);
    expect(out).toContain(`href="/businesses/${ID}/details/suggestions/${proposalId(1)}"`);
    expect(out).toContain(`value="approve" name="decision"`);
    expect(out).toContain(`name="proposal" value="${proposalId(1)}"`);
  });

  it("marks the fixed text as a standard suggestion, and only that", async () => {
    shows("owner", BRAIN, { waiting: [ask()] });
    expect((await draw()).match(new RegExp(m.suggestion.default, "g"))).toHaveLength(1);
    shows("owner", BRAIN, { waiting: [ask()], defaults: null });
    expect(await draw()).not.toContain(m.suggestion.default);
  });

  it("two that disagree are settled on the Business Brain's card, with nothing decided here", async () => {
    const a = ask({
      id: proposalId(2),
      disagrees_with: [proposalId(3)],
      blocks: ["suggestions_differ"],
    });
    const b = ask({
      id: proposalId(3),
      disagrees_with: [proposalId(2)],
      blocks: ["suggestions_differ"],
    });
    shows("owner", BRAIN, { waiting: [a, b] });
    const out = await draw();
    expect(out.match(new RegExp(m.suggestion.settleLink, "g"))).toHaveLength(2);
    expect(out).toContain(`href="/businesses/${ID}/details"`);
    expect(out).not.toContain(`>${m.suggestion.approve}</span>`);
  });

  it("a suggestion that is not a whole entry can only be edited or rejected", async () => {
    shows("owner", BRAIN, { waiting: [ask({ after: null, blocks: ["incomplete"] })] });
    const out = await draw();
    expect(out).toContain(m.suggestion.partial);
    expect(out).not.toContain(`>${m.suggestion.approve}</span>`);
    expect(out).toContain(`>${m.suggestion.edit}</a>`);
  });

  it("what waits that is not about the preferences is not here", async () => {
    shows("owner", BRAIN, { waiting: [waiting()] });
    expect(await draw()).not.toContain(m.suggestion.title);
  });

  it("says so when what waits could not be read, and still draws the settings", async () => {
    shows("owner", BRAIN, { review: null });
    const out = await draw();
    expect(out).toContain(esc(m.reviewError));
    expect(control(out, "tone")).toContain('value="חם"');
  });

  it("says that an approval on the suggestion's own page came back here", async () => {
    jar.approved = true;
    expect(await draw()).toContain(esc(m.suggestion.approved));
    expect(await draw("en")).toContain(esc(catalogues.en.Receptionist.suggestion.approved));
  });

  it.each([
    [{ status: "done", reason: "suggested" }, m.suggest.done.suggested],
    [{ status: "done", reason: "no_interview" }, m.suggest.done.no_interview],
    [{ status: "done", reason: "all_set" }, m.suggest.done.all_set],
    [{ status: "done", reason: "nothing_to_suggest" }, m.suggest.done.nothing_to_suggest],
    [{ status: "failed", problem: "model_failed" }, m.suggest.problems.model_failed],
    [{ status: "failed", problem: "model_unavailable" }, m.suggest.problems.model_unavailable],
    [{ status: "failed", problem: "forbidden" }, m.suggest.problems.forbidden],
    [{ status: "failed", problem: "unavailable" }, m.suggest.problems.unavailable],
  ])("the button's answer %j is said in words", async (state, words) => {
    actions.states.set(actions.suggest, state);
    const out = await draw();
    expect(out).toContain(esc(words));
    // The button is there to press again.
    expect(out).toContain(`>${m.suggest.button}</span>`);
  });

  it.each([
    [{ status: "approved", id: "", group: "", previous: "" }, m.suggestion.approved],
    [{ status: "rejected", id: "", group: "", previous: "" }, m.suggestion.rejected],
    [{ status: "decided", id: "", group: "", previous: "" }, m.suggestion.decided],
    [
      { status: "kept", problem: "changed", id: "", group: "", previous: "" },
      catalogues.he.Suggestions.problems.changed,
    ],
    [
      { status: "manyKept", problem: "unavailable" },
      catalogues.he.Suggestions.problems.unavailable,
    ],
  ])("a decision's answer %j is said in words", async (state, words) => {
    shows("owner", BRAIN, { waiting: [ask()] });
    actions.states.set(actions.decide, state);
    expect(await draw()).toContain(esc(words));
  });
});

describe("when the settings cannot be read", () => {
  it("the Brain: the page's name and a retry of the page itself", async () => {
    api.readBrain.mockResolvedValue({ status: "error" });
    const out = await draw();
    expect(out).toContain(`<h1 class="text-h1">${catalogues.he.Receptionist.title}</h1>`);
    expect(out).toContain(`href="/businesses/${ID}/receptionist"`);
  });
});
