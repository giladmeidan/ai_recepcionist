import { describe, expect, it, vi } from "vitest";
import { catalogues, esc, html, ID } from "../test-support/businesses";
import type { InterviewTurn } from "../setup/state";
import type { OnboardingSession, OnboardingStatus } from "../setup/view";

vi.mock("../setup/actions", () => ({
  readSetupAction: vi.fn(),
  startSetupAction: vi.fn(),
  moveStepAction: vi.fn(),
  skipAction: vi.fn(),
  undoRecordedAction: vi.fn(),
}));
vi.mock("../sources/actions", () => ({ readSourcesAction: vi.fn() }));
vi.mock("../business/publish-action", () => ({ publishAction: vi.fn() }));

import { SetupScreen, type SetupScreenProps } from "./setup-screen";

const CHANGE = "22222222-2222-4222-8222-222222222222";
const NONE = "33333333-3333-4333-8333-333333333333";
const session = (over: Partial<OnboardingSession> = {}): OnboardingSession => ({
  state: "discovery",
  started_at: "2026-12-06T10:00:00Z",
  has_sources: false,
  skipped: [],
  ...over,
});
const readiness = (over: Partial<OnboardingStatus> = {}): OnboardingStatus => ({
  percent: 41,
  done: 14,
  total: 34,
  groups: [
    { group: "business", done: 2, total: 6 },
    { group: "hours", done: 7, total: 7 },
  ],
  missing: [
    {
      id: "location.phone",
      tier: "critical",
      group: "business",
      status: "missing",
      blocked_by: [],
    },
    { id: "location.city", tier: "critical", group: "business", status: "waiting", blocked_by: [] },
  ],
  missing_critical: ["location.phone", "location.city"],
  critical_by_none: [],
  candidates: ["location.phone", "location.street"],
  ...over,
});
const turn = (over: Partial<InterviewTurn> = {}): InterviewTurn => ({
  turn: 1,
  owner_text: "תספורת נשים 120 ש״ח, ואין לנו אתר",
  state: "replied",
  reply: "מה מספר הטלפון של העסק?",
  asked: "location.phone",
  changes: [
    {
      change_id: CHANGE,
      kind: "service",
      entry_id: "44444444-4444-4444-8444-444444444444",
      after: { name: "תספורת נשים", price_kind: "fixed", price_amount: "120.00" },
      quote: "תספורת נשים 120 <b>",
      undone: false,
    },
  ],
  nones: [
    {
      id: NONE,
      kind: "location",
      field: "website",
      entry_id: null,
      quote: "אין לנו אתר",
      undone: false,
    },
  ],
  suggestions: 2,
  refused: 1,
  ...over,
});
// The server's open question when the last turn's question stands.
const PHONE = { requirement: "location.phone", text: "מה מספר הטלפון של העסק?" };
const draw = (locale: "he" | "en", over: Partial<SetupScreenProps> = {}) =>
  html(
    locale,
    <SetupScreen
      businessId={ID}
      writes
      publishes
      session={session()}
      readiness={readiness()}
      turns={[]}
      question={null}
      waiting={3}
      sources={[]}
      {...over}
    />,
  );
const buttons = (out: string) =>
  [...out.matchAll(/<button[^>]*>(.*?)<\/button>/gs)].map((b) => b[1]!.replace(/<[^>]*>/g, ""));

describe.each(["he", "en"] as const)("the setup screen in %s", (locale) => {
  const m = catalogues[locale];
  const s = m.Setup;
  const prefix = locale === "he" ? "" : "/en";

  it("before the start: an owner gets the start button; a viewer the words, and no control", () => {
    const owner = draw(locale, { session: session({ state: "created", started_at: null }) });
    expect(buttons(owner)).toEqual([s.start.button]);
    const viewer = draw(locale, {
      writes: false,
      publishes: false,
      session: session({ state: "created", started_at: null }),
    });
    expect(buttons(viewer)).toEqual([]);
    expect(viewer).toContain(esc(s.start.notStarted));
  });

  it("the stepper has the plan's five steps, the current one marked; next and no back on the first", () => {
    const out = draw(locale);
    const steps = /<ol aria-label="([^"]*)"[^>]*>(.*?)<\/ol>/s.exec(out)!;
    expect(steps[1]).toBe(s.stepsLabel);
    const items = [...steps[2]!.matchAll(/<li[^>]*>/g)].map((li) => li[0]);
    expect(items).toHaveLength(5);
    expect(items.map((li) => li.includes('aria-current="step"'))).toEqual([
      true,
      false,
      false,
      false,
      false,
    ]);
    expect(out).toContain(esc(s.stepOf.replace("{step}", "1").replace("{total}", "5")));
    expect(buttons(out)).toContain(s.next);
    expect(buttons(out)).not.toContain(s.back);
    const review = draw(locale, { session: session({ state: "review" }) });
    expect(/<li[^>]*aria-current="step"[^>]*>.*?<\/li>/s.exec(review)![0]).toContain(
      s.steps.review,
    );
    expect(buttons(review)).toEqual(expect.arrayContaining([s.back, s.next]));
  });

  it("with no answer yet the agent asks first, from the catalog, with why; the website question cannot be put off", () => {
    const out = draw(locale, {
      session: session({ has_sources: null }),
      readiness: readiness({ candidates: ["setup.sources"] }),
      question: { requirement: "setup.sources", text: null },
    });
    expect(out).toContain(esc(s.opening));
    expect(out).toContain(esc(m.Catalog.setup.sources.hint));
    expect(out).toContain(esc(s.why.replace("{why}", m.Catalog.setup.sources.why)));
    expect(buttons(out)).not.toContain(s.skip);
  });

  it("under an answer: what the rows say was recorded, each with its undo; the quote is text; the counts", () => {
    const out = draw(locale, { turns: [turn()], question: PHONE });
    const echo = /<section aria-label="[^"]*"[^>]*class="[^"]*self-end.*?<\/section>/s.exec(
      out,
    )![0];
    expect(echo).toContain("<bdi>תספורת נשים</bdi>");
    expect(echo).toContain("&lt;b&gt;");
    expect(echo).not.toContain("<b>");
    expect(echo).toContain(esc(s.echo.none.replace("{what}", m.DetailsForm.contact.website)));
    const undo = [...echo.matchAll(/aria-label="([^"]*)"/g)].map((a) => a[1]);
    expect(undo).toEqual([
      s.echo.title,
      esc(s.echo.undoOf.replace("{name}", "תספורת נשים")),
      esc(s.echo.undoOf.replace("{name}", m.DetailsForm.contact.website)),
    ]);
    expect(echo).toContain(`href="${prefix}/businesses/${ID}/details?view=suggestions"`);
    expect(echo).toMatch(/1/);
    // The question, its why, and "not now" under it.
    expect(out).toContain(esc("מה מספר הטלפון של העסק?"));
    expect(out).toContain(esc(s.why.replace("{why}", m.Catalog.location.phone.why)));
    expect(buttons(out)).toContain(s.skip);
  });

  it("an undone change says so, and has no undo", () => {
    const done = turn({ changes: turn().changes.map((c) => ({ ...c, undone: true })), nones: [] });
    const out = draw(locale, { turns: [done] });
    expect(out).toContain(`>${esc(s.echo.undone)}<`);
    expect(buttons(out).filter((b) => b === s.echo.undo)).toEqual([]);
  });

  it("an undone none read again names nothing, and says only that there was one", () => {
    const gone = { id: NONE, kind: null, field: null, entry_id: null, quote: null, undone: true };
    const out = draw(locale, { turns: [turn({ changes: [], nones: [gone] })] });
    expect(out).toContain(`>${esc(s.echo.noneGone)}<`);
    expect(out).not.toContain(`>${esc(s.echo.none.replace("{what}", ""))}<`);
    expect(out).toContain(`>${esc(s.echo.undone)}<`);
  });

  it("a reply whose words were not kept shows the catalog's hint, and nothing that says error", () => {
    const out = draw(locale, { turns: [turn({ reply: null, fallback: "claims_a_record" })] });
    expect(out).toContain(esc(m.Catalog.location.phone.hint));
    expect(out).not.toContain('bg-destructive-soft px-3 py-2.5 text-small text-destructive"><p>');
  });

  it("a failed turn says what to do, keeps the owner's words, offers to try again, and the question stays", () => {
    const failed = turn({
      turn: 2,
      owner_text: "תקלה",
      state: "failed",
      reply: null,
      failure_code: "model_timeout",
      changes: [],
      nones: [],
      suggestions: 0,
      refused: 0,
    });
    const out = draw(locale, { turns: [turn(), failed], question: PHONE });
    expect(out).toContain(esc(s.failure.slow));
    expect(out).toContain(esc(failed.owner_text));
    expect(buttons(out)).toContain(s.tryAgain);
    // ux m1: the question being answered is drawn again under the failure, the last thing in the chat.
    const after = out.slice(out.indexOf(esc(s.failure.slow)));
    expect(after).toContain(esc(PHONE.text));
    expect(after).toContain(esc(s.why.replace("{why}", m.Catalog.location.phone.why)));
  });

  it("a reader sees it all and has no control: no step moves, composer, undo or skip", () => {
    const out = draw(locale, { writes: false, publishes: false, turns: [turn()] });
    expect(buttons(out)).toEqual([]);
    expect(out).not.toContain("<textarea");
    expect(out).toContain(esc(s.readOnly));
  });

  it("the panel: the percent, each group's count, and what is still missing with why", () => {
    const out = draw(locale);
    expect(out).toContain(">41%<");
    expect(out).toContain(">2/6<");
    expect(out).toContain(esc(m.Catalog.groups.hours));
    expect(out).toContain(esc(m.Catalog.location.phone.label));
    expect(out).toContain(esc(m.Catalog.location.phone.why));
    expect(out).toContain(esc(s.panel.waiting));
  });

  it("READY offers the owner publish, which warns first when critical facts are missing", () => {
    const out = draw(locale, { session: session({ state: "ready" }) });
    expect(out).toContain(esc(s.stepText.ready));
    const publish = /<button[^>]*aria-expanded="false"[^>]*>([^<]*)<\/button>/.exec(out)!;
    expect(publish[1]).toBe(m.Publish.submit);
    expect(buttons(out)).not.toContain(s.next);
  });

  it("SOURCES says what to upload, offers the upload to who can and the next step to all (T206)", () => {
    const out = draw(locale, { session: session({ state: "sources" }) });
    expect(out).toContain(esc(s.stepText.sources));
    expect(out).toContain(esc(m.Documents.empty));
    expect(buttons(out)).toEqual(expect.arrayContaining([m.Documents.upload, s.next]));
    expect(out).toContain('type="file"');
    const viewer = draw(locale, {
      writes: false,
      publishes: false,
      session: session({ state: "sources" }),
    });
    expect(buttons(viewer)).not.toContain(m.Documents.upload);
    expect(viewer).not.toContain('type="file"');
    expect(viewer).toContain(esc(m.Documents.hintReadOnly));
    // The step's own line does not offer a viewer what the panel then takes away (review U2).
    expect(viewer).toContain(esc(s.stepText.sourcesReadOnly));
    expect(viewer).not.toContain(esc(s.stepText.sources));
  });

  // M2: a step that asks nothing (the server has no open question) has no "not now" and no composer; the agent says
  // so, with the step's own words.
  it.each([
    ["sources", "nothingLeft"],
    ["review", "nothingLeft"],
    ["ready", "noQuestions"],
    ["discovery", "nothingLeft"],
  ] as const)("%s with no open question: the agent says %s", (state, line) => {
    const out = draw(locale, {
      session: session({ state }),
      turns: [turn({ reply: "ומה הכתובת?", asked: "location.street" })],
      question: null,
    });
    // The chat ends with the agent's line: no question of the catalog after the stored one.
    expect(out).toContain(`<p>${esc(s[line])}</p></div></div></li></ol>`);
    expect(out).not.toContain(esc(m.Catalog.location.phone.hint));
    expect(buttons(out)).not.toContain(s.skip);
    expect(out).not.toContain("<textarea");
  });

  it("after 'not now' or a move the server's question is asked in the catalog's words, under the stored one", () => {
    const out = draw(locale, {
      turns: [turn({ reply: "ומה הכתובת?", asked: "location.street" })],
      question: { requirement: "location.phone", text: null },
    });
    expect(out).toContain(esc(m.Catalog.location.phone.hint));
    expect(buttons(out)).toContain(s.skip);
    expect(out).toContain("<textarea");
  });

  it("a step that asks has the composer, and a step heading for the screen reader with its name", () => {
    const out = draw(locale, {
      session: session({ state: "preferences" }),
      question: { requirement: "preferences.handoff_rules", text: null },
    });
    expect(out).toContain("<textarea");
    const named = s.announce.step
      .replace("{step}", "4")
      .replace("{total}", "5")
      .replace("{name}", s.steps.preferences);
    expect(out).toContain(`<span class="sr-only">${esc(named)}</span>`);
    expect(out).toMatch(/<p tabindex="-1"[^>]*><span aria-hidden="true">/);
  });

  it("headings go h1, h2, then the echo's h3; the chat is named by its own h2", () => {
    const out = draw(locale, { turns: [turn()] });
    const levels = [...out.matchAll(/<h([1-6])\b/g)].map((h) => Number(h[1]));
    expect(levels[0]).toBe(1);
    for (let i = 1; i < levels.length; i++)
      expect(levels[i]! - levels[i - 1]!).toBeLessThanOrEqual(1);
    const chat = /<section aria-labelledby="([^"]+)"/.exec(out)!;
    expect(out).toContain(`<h2 id="${chat[1]}" class="sr-only">${esc(s.chatLabel)}</h2>`);
  });

  it("the undo of a one-row section names the fact, not the section", () => {
    const city = turn({
      nones: [],
      changes: [
        {
          change_id: CHANGE,
          kind: "location",
          entry_id: null,
          after: { city: "חולון", street: null },
          quote: "חולון",
          undone: false,
        },
      ],
    });
    const out = draw(locale, { turns: [city] });
    expect(out).toContain(
      `aria-label="${esc(s.echo.undoOf.replace("{name}", `${m.DetailsForm.contact.city} חולון`))}"`,
    );
  });

  // M4: the critical ones first, marked in words and in the danger colour; the rest behind a control.
  it("still missing: critical first and marked, why named per item, and the whole list behind a button", () => {
    const useful = (id: string) => ({
      id,
      tier: "useful" as const,
      group: "policies",
      status: "missing" as const,
      blocked_by: [],
    });
    const many = [
      "policies.children",
      "policies.walk_ins",
      "policies.refunds",
      "policies.pets",
      "policies.gift_vouchers",
      "policies.product_returns",
      "policies.sensitivity_test",
      "location.street",
    ];
    const out = draw(locale, {
      readiness: readiness({ missing: [...many.map(useful), ...readiness().missing] }),
    });
    const card = out.slice(out.indexOf(esc(s.panel.missing)));
    const labels = [...card.matchAll(/<li[^>]*><span[^>]*>([^<]*)/g)].map((li) => li[1]);
    expect(labels.slice(0, 2)).toEqual([
      esc(m.Catalog.location.phone.label),
      esc(m.Catalog.location.city.label),
    ]);
    expect(labels).toHaveLength(8);
    expect(card).toContain(`text-destructive">${esc(s.panel.critical)}</span>`);
    expect(card.split(esc(s.panel.critical)).length - 1).toBe(2);
    expect(card).toContain(
      `<span class="sr-only">${esc(s.panel.whyAbout.replace("{label}", m.Catalog.location.phone.label))}</span>`,
    );
    const more =
      /<button[^>]*aria-expanded="false"[^>]*aria-controls="[^"]+"[^>]*>([^<]*)<\/button>/.exec(
        card,
      )!;
    expect(more[1]).toContain("2");
  });
});
