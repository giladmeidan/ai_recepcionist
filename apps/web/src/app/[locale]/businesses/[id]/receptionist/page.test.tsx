// The receptionist's settings (T211): what the page draws for each role and language, the suggestion of the setup
// agent beside the values, and what each answer of its two buttons says. The real browser is
// `tests/e2e/receptionist-settings.spec.ts`.
import { beforeEach, describe, expect, it, vi } from "vitest";
import { FORMS } from "../../../../../business/details-forms";
import { BRAIN, EMPTY_BRAIN } from "../../../../../test-support/brain";
import { catalogues, esc, html, ID, view } from "../../../../../test-support/businesses";
import { change, ME, proposalId, proposals, waiting } from "../../../../../test-support/proposals";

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
  decideFieldsAction: actions.decide,
}));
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
const times = (out: string, part: string) => out.split(part).length - 1;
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

  it("has its name, the status naming no live version, and a hint for every field", async () => {
    const out = await draw(locale);
    expect(/<h1[^>]*>(.*?)<\/h1>/.exec(out)![1]).toBe(m.title);
    expect(out).toContain(esc(m.status.never));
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
    const out = await draw(locale);
    expect(out).toContain(esc(m.status.live.replace("{version}", "7")));
    expect(out).not.toContain(esc(m.status.never));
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
    // The English switch is off (the others are the configuration's: the message is on and locked).
    expect(control(out, "languages")).not.toContain("he_en");
    const english = /<input[^>]*role="switch"[^>]*english-hint[^>]*>/.exec(out);
    expect(english?.[0]).toBeTruthy();
    expect(english![0]).not.toContain(`checked=""`);
  });

  // T301: what the receptionist may do, its own form with one Save.
  describe("what she may do", () => {
    const c = m.configuration;
    const form = (out: string) => out.slice(out.indexOf('name="form" value="configuration"'));
    const on = (out: string, name: string) => /checked=""/.test(control(out, name));

    it("starts with what is stored: the switches, outside hours, the rules and a locked message", async () => {
      const out = form(await draw(locale));
      expect(out).toContain(esc(c.permissions.title));
      expect(["handoff", "capture_lead", "book", "upselling"].map((n) => on(out, n))).toEqual([
        true,
        true,
        true,
        false,
      ]);
      expect(control(out, "handoff")).toContain('value="true"');
      expect(/<input[^>]*value="message_only"[^>]*>/.exec(out)![0]).toContain('checked=""');
      expect(/<input[^>]*value="as_usual"[^>]*>/.exec(out)![0]).not.toContain("checked");
      expect(control(out, "handoff_rules")).toContain(
        'value="complaint:take_message,asks_for_person:hand_off"',
      );
      // The message is on and locked, and sends nothing.
      expect(out).toContain(esc(c.message.hint));
      expect(out).toContain(esc(c.always));
      expect(control(out, "take_message")).toBe("");
      // Locked, not dimmed: `aria-disabled` and not `disabled`, which the kit draws at half strength (review M1).
      const locked = /<input[^>]*aria-label="[^"]*"[^>]*>/.exec(
        out.slice(out.indexOf('role="switch"') - 200),
      )![0];
      expect(locked).toContain('aria-disabled="true"');
      expect(locked).toContain('checked=""');
      expect(locked).not.toContain('disabled=""');
    });

    it("says no calendar is there, so that booking cannot be mistaken for possible", async () => {
      const out = await draw(locale);
      expect(out).toContain(esc(c.calendar.none.line));
      expect(out).toContain('data-calendar="none"');
    });

    it("says the demo calendar is there when the API says so", async () => {
      shows("owner", { ...BRAIN, calendar: "demo" });
      const out = await draw(locale);
      expect(out).toContain(esc(c.calendar.demo.line));
      expect(out).toContain('data-calendar="demo"');
      expect(out).not.toContain(esc(c.calendar.none.line));
    });

    it("says our own diary is behind booking (T352)", async () => {
      shows("owner", { ...BRAIN, calendar: "diary" });
      const out = await draw(locale);
      expect(out).toContain('data-calendar="diary"');
      expect(out).toContain(esc(c.calendar.diary.badge));
      expect(out).toContain(esc(c.calendar.diary.line));
      expect(out).not.toContain(esc(c.calendar.toIntegrations));
    });

    it("says the Google Calendar is behind booking, or that it needs reconnecting with a way there (T303)", async () => {
      shows("owner", { ...BRAIN, calendar: "google" });
      const google = await draw(locale);
      expect(google).toContain('data-calendar="google"');
      expect(google).toContain(esc(c.calendar.google.line));
      expect(google).not.toContain(esc(c.calendar.toIntegrations));
      shows("owner", { ...BRAIN, calendar: "needs_reconnect" });
      const stuck = await draw(locale);
      expect(stuck).toContain('data-calendar="needs_reconnect"');
      expect(stuck).toContain(esc(c.calendar.needs_reconnect.line));
      const prefix = locale === "he" ? "" : "/en";
      expect(stuck).toMatch(
        new RegExp(
          `<a href="${prefix}/businesses/${ID}/integrations"[^>]*>${esc(c.calendar.toIntegrations)}</a>`,
        ),
      );
    });

    it("with no row stored starts from the defaults", async () => {
      shows("owner", EMPTY_BRAIN);
      const out = form(await draw(locale));
      expect(["handoff", "capture_lead", "book", "upselling"].map((n) => on(out, n))).toEqual([
        true,
        false,
        false,
        false,
      ]);
      expect(/<input[^>]*value="as_usual"[^>]*>/.exec(out)![0]).toContain('checked=""');
      expect(control(out, "handoff_rules")).toContain(
        'value="asks_for_person:hand_off,complaint:hand_off"',
      );
    });

    it("a viewer reads the values and has no control of it", async () => {
      shows("viewer");
      const out = await draw(locale);
      expect(out).toContain(esc(c.book.label));
      expect(out).toContain(esc(c.rules.conditions.complaint));
      expect(out).toContain(esc(c.rules.actions.take_message));
      expect(out).toContain(esc(c.outside.options.message_only));
      expect(out).not.toContain('name="form" value="configuration"');
      for (const name of ["handoff", "capture_lead", "book", "upselling", "handoff_rules"]) {
        expect(control(out, name), name).toBe("");
      }
    });

    it("has a label for every condition, action and outside-hours choice", () => {
      expect(Object.keys(c.rules.conditions).sort()).toEqual(
        ["asks_for_person", "booking_failed", "complaint", "unknown_answer"].sort(),
      );
      expect(Object.keys(c.rules.actions).sort()).toEqual(["hand_off", "take_message"]);
      expect(Object.keys(c.outside.options).sort()).toEqual(["as_usual", "message_only"]);
    });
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

  // Review U1: the owner's own words, in either language, go by their first letter. A field with nothing in it has no
  // letter to follow (it would fall back to left to right), so its placeholder stays with the page's direction.
  it("a text field that has text follows its direction, and an empty one the page's", async () => {
    const out = await draw(locale);
    expect(control(out, "tone")).toContain('dir="auto"');
    for (const name of ["greeting", "handoff_rules", "topics_to_avoid"]) {
      expect(control(out, name), name).not.toContain("dir=");
    }
  });

  // Review U2: in the list of facts a role that may not edit reads, every child is a group of a name and its value.
  it.each(["operator", "viewer"])("%s reads the other stored languages as a fact", async (role) => {
    shows(role, {
      ...BRAIN,
      preferences: { ...BRAIN.preferences!, languages: ["he", "fr", "en"] },
    });
    const out = await draw(locale);
    expect(out).toContain(esc(m.languages.othersLabel));
    expect(out).not.toContain(m.languages.others.split("{names}")[0]);
    for (const [, list] of out.matchAll(/<dl\b[^>]*>([^]*?)<\/dl>/g)) {
      expect(list, "no paragraph directly in a list of facts").not.toMatch(
        /^\s*<p\b|<\/div>\s*<p\b/,
      );
    }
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
      // No box to describe the receptionist in, no choice, no save.
      for (const control of [
        m.suggest.describe.button,
        m.suggest.button,
        m.suggestion.save,
        m.suggestion.approveAll,
        m.suggestion.choice.approve,
      ]) {
        expect(out, control).not.toContain(esc(control));
      }
      expect(out).toContain(esc(m.suggest.textReadOnly));
    },
  );
});

// The owner's decision of 2026-12-10: the two forms have one Save, at the bottom of the page. What it sends and says is
// `business/receptionist-save.test.ts`; here is where it is.
describe("one Save for the page", () => {
  const save = catalogues.he.DetailsForm.save;

  it("is one button, after both forms and in neither, and starts disabled: nothing is changed", async () => {
    const out = await draw();
    const buttons = [...out.matchAll(/<button\b[^>]*>(?:(?!<\/button>)[^])*<\/button>/g)]
      .map((match) => match[0])
      .filter((button) => button.includes(`>${save}</span>`));
    expect(buttons).toHaveLength(1);
    expect(buttons[0]).toContain('type="button"');
    expect(buttons[0]).toContain('aria-disabled="true"');
    const at = out.indexOf(buttons[0]!);
    expect(at).toBeGreaterThan(out.lastIndexOf("</form>"));
    // Not inside a form: every form that opened before it has closed.
    const before = out.slice(0, at);
    expect(times(before, "<form")).toBe(times(before, "</form>"));
    expect(out.indexOf('name="form" value="preferences"')).toBeLessThan(at);
  });

  it("has no unsaved-changes marker until something is changed", async () => {
    expect(await draw()).not.toContain(esc(catalogues.he.DetailsForm.unsaved));
  });
});

describe("the setup agent's suggestion", () => {
  const m = catalogues.he.Receptionist;

  it("has the box to describe the receptionist in and the button for the interview, and says what they do", async () => {
    const out = await draw();
    expect(out).toContain(`>${m.suggest.describe.button}</span>`);
    expect(out).toContain(`>${m.suggest.button}</span>`);
    expect(out).toContain(esc(m.suggest.text));
    expect(out).toContain(esc(m.suggest.interviewText));
    // The box is labelled, has its hint, and is sent under the name the action reads.
    expect(out).toMatch(/<label[^>]*>[^<]*<\/label><textarea[^>]*name="description"/);
    expect(out).toContain(esc(m.suggest.describe.hint));
    expect(out).toContain(`placeholder="${esc(m.suggest.describe.placeholder)}"`);
    // The interview's button sends no description, so the action asks the interview.
    const interview = /<form[^>]*>(?:(?!<\/form>)[^])*?<\/form>/g;
    const forms = [...out.matchAll(interview)].map(([form]) => form);
    expect(forms.filter((form) => form.includes('name="description"'))).toHaveLength(1);
    expect(forms.filter((form) => form.includes(`>${m.suggest.button}</span>`))).toHaveLength(1);
    expect(out).not.toContain(m.suggestion.title);
  });

  it("shows each field with its source, why, the owner's words once, and the three choices; nothing is decided for it", async () => {
    shows("owner", BRAIN, { waiting: [ask()] });
    const out = await draw();
    const one = text(out);
    for (const part of [m.suggestion.title, "שלום מהמזכירה הדיגיטלית", "תספורות בלבד"]) {
      expect(one, part).toContain(part);
    }
    // Greeting, topics, handoff: the form's order, three rows, one heading each.
    expect(out.match(/<h3 id="[^"]*" class="text-small font-medium">/g)).toHaveLength(3);
    expect(out.match(/תלונות תעבירו אליי/g)).toHaveLength(1);
    expect(out).toContain(esc(m.suggestion.quote.interview));
    // Each row says where it came from once, in its source label (by code, not by the model's words); the line under
    // the values is only for what the label does not say, here the standard text.
    expect(times(out, esc(catalogues.he.Sources.interview))).toBe(2);
    expect(times(out, esc(m.suggestion.reason.default))).toBe(1);
    expect(out).not.toContain(esc(m.suggestion.reason.guessed));
    // Three radios for each of the three, approved at the start, as the quiet default for an empty field.
    for (const field of ["greeting", "topics_to_avoid", "handoff_rules"]) {
      const radios = [
        ...out.matchAll(new RegExp(`<input[^>]*name="choice\\.${field}"[^>]*>`, "g")),
      ];
      expect(radios.map(([tag]) => /value="([a-z]+)"/.exec(tag)![1])).toEqual([
        "approve",
        "edit",
        "reject",
      ]);
      expect(radios.filter(([tag]) => tag.includes("checked")).length, field).toBe(1);
    }
    expect(out).toContain(`>${m.suggestion.save}</span>`);
    expect(out).toContain(`>${m.suggestion.approveAll}</span>`);
    expect(out).toContain(`name="proposal" value="${proposalId(1)}"`);
    expect(out).toContain('name="whole" value="1"');
    // The old per-suggestion buttons and the link to the suggestion's own page are gone.
    expect(out).not.toContain(`/details/suggestions/${proposalId(1)}`);
  });

  // Review U5: a field that is empty now is its name and the suggestion, not "written now: not filled in" four times.
  it("an empty field is its name and the suggestion; one that holds a value is shown beside it", async () => {
    shows("owner", BRAIN, { waiting: [ask()] });
    const empty = text(await draw());
    expect(empty).not.toContain(m.suggestion.current);
    expect(empty).not.toContain("לא מולא");
    // The tone is written, so a suggestion for it (a replacing one) shows both.
    shows("owner", BRAIN, { waiting: [ask({ suggested: { tone: "רשמי" } })] });
    const holds = text(await draw());
    expect(holds).toContain(m.suggestion.current);
    expect(holds).toContain(m.suggestion.proposed);
    expect(holds).toContain("חם");
    expect(holds).toContain("רשמי");
  });

  it("a field that replaces what is written says so, starts with no choice, and keeps 'approve all' away", async () => {
    shows("owner", BRAIN, {
      waiting: [
        ask({ source_name: "owner_description", suggested: { tone: "רשמי", greeting: "שלום" } }),
      ],
    });
    const out = await draw();
    expect(out).toContain(esc(m.suggestion.reason.replaces));
    expect(times(out, esc(m.suggestion.reason.replaces))).toBe(1);
    // Of the tone (replacing) none of its radios is chosen; of the greeting (empty now) approve is.
    const checked = (field: string) =>
      [...out.matchAll(new RegExp(`<input[^>]*name="choice\\.${field}"[^>]*>`, "g"))].filter(
        ([tag]) => tag.includes("checked"),
      ).length;
    expect(checked("tone")).toBe(0);
    expect(checked("greeting")).toBe(1);
    expect(out).not.toContain(`>${m.suggestion.approveAll}</span>`);
    expect(out).toContain(`>${m.suggestion.save}</span>`);
  });

  it("a suggestion from the description says so, in the label of each field and the quote", async () => {
    shows("owner", BRAIN, { waiting: [ask({ source_name: "owner_description" })] });
    const out = await draw();
    expect(times(out, esc(catalogues.he.Sources.description))).toBe(2);
    expect(out).toContain(esc(m.suggestion.quote.description));
    expect(out).not.toContain("owner_description");
    // The origin is said once per row, by the label: no second line says it again.
    expect(out).not.toContain(esc(m.suggestion.reason.guessed));
  });

  // Review U2: the message names the fields with no choice, and their rows are marked.
  it("a save that found a field with no choice names it and marks its row, and no other", async () => {
    // The tone is written now, so a suggestion for it starts with no choice; the greeting starts approved.
    const held = ask({ suggested: { tone: "רשמי", greeting: "שלום" } });
    shows("owner", BRAIN, { waiting: [held] });
    actions.states.set(actions.decide, {
      status: "kept",
      problem: "unchosen",
      fields: ["tone"],
      proposal: proposalId(1),
    });
    const out = await draw();
    expect(out).toContain(esc(m.suggestion.problems.unchosen.replace("{fields}", m.fields.tone)));
    expect(times(out, 'aria-invalid="true"')).toBe(1);
    expect(times(out, esc(m.suggestion.rowUnchosen))).toBe(1);
    // Another suggestion's answer marks nothing here.
    actions.states.set(actions.decide, {
      status: "kept",
      problem: "unchosen",
      fields: ["tone"],
      proposal: proposalId(9),
    });
    expect(await draw()).not.toContain('aria-invalid="true"');
  });

  // Review U3, E2: a field the agent guessed (no words of the owner's behind it) never says "from your description".
  it("a field the agent guessed says so, and not that it is from the owner's description", async () => {
    shows("owner", BRAIN, {
      waiting: [ask({ source_name: "owner_description", source_place: "inferred:greeting" })],
    });
    const out = await draw();
    expect(times(out, `>${esc(m.suggestion.guessed)}</`)).toBe(1);
    expect(times(out, esc(m.suggestion.reason.guessed))).toBe(1);
    // The greeting's label is the guess; the handoff keeps "from your description"; the topics are the standard text.
    expect(times(out, esc(catalogues.he.Sources.description))).toBe(1);
    // The fixed code is never shown.
    expect(out).not.toContain("inferred:");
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
    expect(out).not.toContain(`>${m.suggestion.save}</span>`);
    expect(out).not.toContain('name="choice.');
  });

  it("a suggestion that is not a whole entry has no 'approve all'; its decisions are saved as an entry of their own", async () => {
    shows("owner", BRAIN, { waiting: [ask({ after: null, blocks: ["incomplete"] })] });
    const out = await draw();
    expect(out).not.toContain(`>${m.suggestion.approveAll}</span>`);
    expect(out).toContain(`>${m.suggestion.save}</span>`);
    expect(out).toContain('name="whole" value=""');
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
    [{ status: "failed", problem: "busy" }, m.suggest.problems.busy],
    [{ status: "failed", problem: "forbidden" }, m.suggest.problems.forbidden],
    [{ status: "failed", problem: "unavailable" }, m.suggest.problems.unavailable],
    [{ status: "failed", problem: "descriptionEmpty" }, m.suggest.problems.descriptionEmpty],
    [{ status: "failed", problem: "descriptionLong" }, m.suggest.problems.descriptionLong],
    [{ status: "failed", problem: "invalid" }, m.suggest.problems.invalid],
  ])("the button's answer %j is said in words", async (state, words) => {
    actions.states.set(actions.suggest, state);
    const out = await draw();
    expect(out).toContain(esc(words));
    // Both buttons are there to press again, and the form below is not held up.
    expect(out).toContain(`>${m.suggest.button}</span>`);
    expect(out).toContain(`>${m.suggest.describe.button}</span>`);
    expect(out).toContain(`>${catalogues.he.DetailsForm.save}</span>`);
  });

  it("a description that is the trouble marks its box, and no other answer does", async () => {
    actions.states.set(actions.suggest, { status: "failed", problem: "descriptionLong" });
    expect(await draw()).toMatch(
      /<textarea[^>]*name="description"[^>]*aria-invalid="true"|<textarea[^>]*aria-invalid="true"[^>]*name="description"/,
    );
    actions.states.set(actions.suggest, { status: "failed", problem: "model_failed" });
    expect(await draw()).not.toMatch(/<textarea[^>]*name="description"[^>]*aria-invalid/);
  });

  // No key, no model: it is said as information (the settings work without it), not as a fault.
  it("says that no model is wired in as information, and as a fault when it failed", async () => {
    actions.states.set(actions.suggest, { status: "failed", problem: "model_unavailable" });
    const info = await draw();
    expect(info).toContain(esc(m.suggest.problems.model_unavailable));
    expect(info).toContain('data-tone="info"');
    expect(info).not.toContain('data-tone="danger"');
    actions.states.set(actions.suggest, { status: "failed", problem: "model_failed" });
    expect(await draw()).toContain('data-tone="danger"');
    // The same words say that filling the settings in by hand works.
    expect(m.suggest.problems.model_unavailable).toContain("למטה");
  });

  // Review U4: the one answer whose next step is another screen has the way there.
  it("says that nothing was told yet with a link to the setup agent, and only then", async () => {
    actions.states.set(actions.suggest, { status: "done", reason: "no_interview" });
    const out = await draw();
    expect(out).toContain(
      `href="/businesses/${ID}/setup" class="inline-flex min-h-11 items-center font-medium text-brand underline underline-offset-4 hover:text-brand-hover">${m.suggest.done.no_interview_link}</a>`,
    );
    actions.states.set(actions.suggest, { status: "done", reason: "all_set" });
    expect(await draw()).not.toContain(m.suggest.done.no_interview_link);
    actions.states.set(actions.suggest, { status: "done", reason: "no_interview" });
    expect(await draw("en")).toContain(
      `href="/en/businesses/${ID}/setup" class="inline-flex min-h-11 items-center font-medium text-brand underline underline-offset-4 hover:text-brand-hover">${catalogues.en.Receptionist.suggest.done.no_interview_link}</a>`,
    );
  });

  // Review U3: the decision's message is a direct child of the card stack; empty, it takes no room of its own, so the
  // gap under the suggestion button is the stack's one gap. Filled, it keeps the one gap.
  it("keeps the decision's message in the page without a gap of its own", async () => {
    const regions = [
      ...(await draw()).matchAll(/<div tabindex="-1" role="status" class="([^"]*)">/g),
    ];
    expect(regions).toHaveLength(2);
    // The one in the card has its own space above when filled; the one in the stack cancels the stack's gap when empty.
    expect(regions[0]![1]!.split(" ")).toContain("not-empty:mt-4");
    expect(regions[1]![1]!.split(" ")).toContain("empty:-mb-4");
    expect(regions[1]![1]!.split(" ")).not.toContain("not-empty:mt-4");
  });

  it.each([
    [{ status: "approved" }, m.suggestion.approved],
    [{ status: "partly" }, m.suggestion.partly],
    [{ status: "rejected" }, m.suggestion.rejected],
    [{ status: "decided" }, m.suggestion.decided],
    [{ status: "kept", problem: "changed" }, catalogues.he.Suggestions.problems.changed],
    [{ status: "kept", problem: "unavailable" }, catalogues.he.Suggestions.problems.unavailable],
    [{ status: "kept", problem: "editEmpty" }, m.suggestion.problems.editEmpty],
    [{ status: "kept", problem: "invalid" }, m.suggestion.problems.invalid],
  ])("a decision's answer %j is said in words", async (state, words) => {
    shows("owner", BRAIN, { waiting: [ask()] });
    actions.states.set(actions.decide, state);
    expect(await draw()).toContain(esc(words));
  });
});

// The profile on top (T226): what is saved, by code, and where the owner can go from it.
describe("the profile of the saved settings", () => {
  const m = catalogues.he.Receptionist;
  const FULL = {
    ...BRAIN,
    preferences: {
      ...BRAIN.preferences!,
      greeting: "שלום, כאן המזכירה",
      topics_to_avoid: "ייעוץ רפואי",
      handoff_rules: "תלונות",
      languages: ["he"],
    },
  };
  const links = (out: string) => [
    ...out.matchAll(/<a href="#(receptionist-[a-z]+)"[^>]*>(.*?)<\/a>/g),
  ];
  // The card with this id, up to the next one.
  const group = (out: string, id: string) => {
    const from = out.indexOf(`id="${id}"`);
    expect(from, id).toBeGreaterThan(-1);
    const next = ["receptionist-speech", "receptionist-greeting", "receptionist-boundaries"]
      .map((other) => out.indexOf(`id="${other}"`))
      .filter((at) => at > from);
    return out.slice(from, Math.min(...next, out.length));
  };

  it("a full Brain: the tone is the headline, the line and labels are the stored values, nothing is missing", async () => {
    shows("owner", FULL);
    const out = await draw();
    expect(out).toContain("<bdi>חם</bdi>");
    expect(out).toContain(esc(m.profile.line.length.short));
    expect(out).toContain(esc(m.profile.line.handoff));
    expect(out).toContain(`>${m.lengths.short}</span>`);
    expect(out).toContain(`>${m.profile.handoffSet}</span>`);
    expect(out).not.toContain(m.profile.incomplete);
    expect(out).not.toContain(m.profile.hintsTitle);
    expect(links(out)).toHaveLength(0);
  });

  it("nothing saved: the invitation, and every empty field named with a link to its group", async () => {
    shows("owner", EMPTY_BRAIN);
    const out = await draw();
    expect(out).toContain(esc(m.profile.emptyTitle));
    expect(out).toContain(esc(m.profile.emptyText));
    expect(out).toContain(m.profile.incomplete);
    expect(
      links(out)
        .slice(0, 5)
        .map(([, id, name]) => [id, name]),
    ).toEqual([
      ["receptionist-speech", m.fields.tone],
      ["receptionist-speech", m.fields.reply_length],
      ["receptionist-greeting", m.fields.greeting],
      ["receptionist-boundaries", m.fields.topics_to_avoid],
      ["receptionist-boundaries", m.fields.handoff_rules],
    ]);
  });

  it("a partly filled Brain names only what is empty, and says what the values point at", async () => {
    // No typed rules saved: the defaults are not the owner's words, so the handoff hint stands.
    shows("owner", { ...BRAIN, configuration: null });
    const out = await draw();
    const names = links(out)
      .slice(0, 3)
      .map(([, , name]) => name);
    expect(names).toEqual([m.fields.greeting, m.fields.topics_to_avoid, m.fields.handoff_rules]);
    expect(out).not.toContain(esc(m.profile.emptyTitle));
    // English is on and there is no greeting: the empty greeting and handoff hints, not the English one.
    expect(out).toContain(esc(m.profile.hints.handoff));
    expect(out).toContain(esc(m.profile.hints.greeting));
    expect(out).not.toContain(esc(m.profile.hints.englishGreeting));
  });

  it("typed handoff rules count as the owner having said when to hand over (review U5)", async () => {
    // BRAIN has a saved configuration with a rule that hands over, and no handoff words.
    shows("owner", BRAIN);
    const out = await draw();
    expect(out).toContain(`>${m.profile.handoffSet}</span>`);
    expect(out).toContain(esc(m.profile.line.handoff));
    expect(out).not.toContain(esc(m.profile.hints.handoff));
    // With handing over switched off, the same rules do not count.
    shows("owner", { ...BRAIN, configuration: { ...BRAIN.configuration!, handoff: false } });
    const off = await draw();
    expect(off).toContain(`>${m.profile.handoffNotSet}</span>`);
    expect(off).toContain(esc(m.profile.hints.handoff));
  });

  it("English on and a greeting with no English asks for an English line", async () => {
    shows("owner", { ...FULL, preferences: { ...FULL.preferences, languages: ["he", "en"] } });
    expect(await draw()).toContain(esc(m.profile.hints.englishGreeting));
  });

  it("the three groups carry their ids, and every field is in its own", async () => {
    const out = await draw();
    const speech = group(out, "receptionist-speech");
    const greeting = group(out, "receptionist-greeting");
    const boundaries = group(out, "receptionist-boundaries");
    for (const name of ["tone", "reply_length", "languages"]) {
      expect(control(speech, name), name).not.toBe("");
    }
    expect(control(greeting, "greeting")).not.toBe("");
    for (const name of ["topics_to_avoid", "handoff_rules"]) {
      expect(control(boundaries, name), name).not.toBe("");
    }
    expect(boundaries).not.toContain('name="greeting"');
  });

  it("the greeting's preview shows what is stored, or says what she opens with", async () => {
    expect(await draw()).toContain(esc(m.greetingPreview.empty));
    shows("owner", FULL);
    const out = await draw();
    expect(out).toContain(esc(m.greetingPreview.label));
    expect(out).toContain('<span dir="auto">שלום, כאן המזכירה</span>');
    // It is the chat's own bubble, with the receptionist's name above it.
    expect(out).toMatch(/data-chat="agent"[^]*?>מזכירה<\/span>/);
    expect(out).not.toContain(esc(m.greetingPreview.empty));
  });

  it("a viewer sees the profile and its status, and no hint, no invitation to fill in and no preview", async () => {
    shows("viewer", EMPTY_BRAIN, { live: { version: 2, created_at: "2026-12-03T22:30:00Z" } });
    const out = await draw();
    expect(out).toContain(esc(m.profile.emptyTitleReadOnly));
    expect(out).not.toContain(esc(m.profile.emptyTitle));
    expect(out).toContain(esc(m.profile.emptyTextReadOnly));
    expect(out).not.toContain(esc(m.profile.emptyText));
    expect(out).toContain(m.profile.incomplete);
    // The version, and no word about saving here: a viewer cannot save.
    expect(out).toContain(esc(m.status.liveReadOnly.replace("{version}", "2")));
    expect(out).not.toContain(esc(m.status.live.replace("{version}", "2")));
    expect(out).not.toContain(m.profile.hintsTitle);
    expect(out).not.toContain(m.greetingPreview.label);
    expect(out).not.toContain(esc(m.groups.speech.hint));
    for (const id of ["speech", "greeting", "boundaries"]) {
      expect(out).toContain(`id="receptionist-${id}"`);
    }
  });
});

describe("saved and published", () => {
  const m = catalogues.he.Receptionist;
  const live = { version: 4, created_at: "2026-12-04T08:00:00Z" };
  const saved = (changed_at: string, kind = "preferences") =>
    proposals({ changes: [change({ kind, changed_at })] });
  const says = async () =>
    (await draw()).includes(esc(m.status.savedAfter.replace("{version}", "4")));

  it("says a save came after the version only when a preferences save is later than it", async () => {
    shows("owner", BRAIN, { live, review: saved("2026-12-05T08:00:00Z") });
    expect(await says()).toBe(true);
    // Never published: there is no version for a save to come after.
    shows("owner", BRAIN, { review: saved("2026-12-05T08:00:00Z") });
    expect(await says()).toBe(false);
  });

  it("says nothing of it for an earlier save, another kind of save, no save, or a review that could not be read", async () => {
    for (const review of [
      saved("2026-12-03T08:00:00Z"),
      saved("2026-12-05T08:00:00Z", "service"),
      proposals(),
      null,
    ]) {
      shows("owner", BRAIN, { live, review });
      const out = await draw();
      expect(await says()).toBe(false);
      expect(out).toContain(esc(m.status.live.replace("{version}", "4")));
    }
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
