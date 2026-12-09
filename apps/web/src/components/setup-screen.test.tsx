import { describe, expect, it, vi } from "vitest";
import { catalogues, esc, html, ID } from "../test-support/businesses";
import type { InterviewTurn } from "../setup/state";
import type { OnboardingSession, OnboardingStatus } from "../setup/view";
import type { SourceView } from "../sources/view";

vi.mock("../setup/actions", () => ({
  readSetupAction: vi.fn(),
  startSetupAction: vi.fn(),
  moveStepAction: vi.fn(),
  chooseSourcesAction: vi.fn(),
  skipAction: vi.fn(),
  undoRecordedAction: vi.fn(),
}));
vi.mock("../sources/actions", () => ({ readSourcesAction: vi.fn() }));
vi.mock("../business/publish-action", () => ({ publishAction: vi.fn() }));

import { SetupScreen, type SetupScreenProps } from "./setup-screen";
import { ThinkingStages } from "./setup-parts";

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
      timeZone="Asia/Jerusalem"
      website=""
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

  // T221 (ux minors b, g): the problem line is a live region in the page from the start; empty, it cancels the stack's
  // gap above it (no doubled space under the stepper), and filled it holds the kit's danger Alert.
  // T221 (ux minor h): the chat and the Brain's panel side by side from lg (1024 px), 3 to 2, so at a laptop's width
  // they are not far down the page.
  it("puts the chat and the panel side by side from lg, 3 to 2", () => {
    const out = draw(locale, { turns: [turn()], question: PHONE });
    expect(out).toMatch(/<div class="grid items-start gap-4 lg:grid-cols-5">/);
    expect(out).toMatch(/<section aria-labelledby="[^"]+" class="[^"]*\blg:col-span-3\b/);
    expect(out).toMatch(/<aside [^>]*class="min-w-0 lg:col-span-2"/);
    expect(out).not.toMatch(/\bxl:(?:grid-cols|col-span)-/);
  });

  it("keeps the empty problem region in the page without a gap of its own", () => {
    const region = /<div role="alert" class="([^"]*)"><\/div>/.exec(draw(locale))!;
    expect(region[1]!.split(" ")).toContain("empty:-mt-5");
  });

  // T212 (ux major 1): with no refusal and no notice the composer's problem region is empty, not a red Alert with no text.
  it("draws no danger Alert above the message box when there is nothing to say", () => {
    const out = draw(locale, { turns: [turn()], question: PHONE });
    expect(out).toMatch(/<div role="alert" class="not-empty:mb-2"><\/div>/);
    expect(out).not.toContain('data-slot="alert"');
  });

  it("the stepper has the plan's four steps, sources first, the current one marked; a step back from the second, next from it", () => {
    const out = draw(locale, { session: session({ state: "sources" }) });
    const steps = /<ol aria-label="([^"]*)"[^>]*>(.*?)<\/ol>/s.exec(out)!;
    expect(steps[1]).toBe(s.stepsLabel);
    const items = [...steps[2]!.matchAll(/<li[^>]*>/g)].map((li) => li[0]);
    expect(items).toHaveLength(4);
    expect(items.map((li) => li.includes('aria-current="step"'))).toEqual([
      true,
      false,
      false,
      false,
    ]);
    expect(steps[2]).not.toContain(s.steps.preferences);
    expect(out).toContain(esc(s.stepOf.replace("{step}", "1").replace("{total}", "4")));
    // No way forward or back from the header on the first step: its two buttons are the card's.
    expect(buttons(out)).not.toContain(s.next);
    expect(buttons(out)).not.toContain(s.back);
    const discovery = draw(locale);
    expect(/<li[^>]*aria-current="step"[^>]*>.*?<\/li>/s.exec(discovery)![0]).toContain(
      s.steps.discovery,
    );
    expect(buttons(discovery)).toEqual(expect.arrayContaining([s.back, s.next]));
    const review = draw(locale, { session: session({ state: "review" }) });
    expect(/<li[^>]*aria-current="step"[^>]*>.*?<\/li>/s.exec(review)![0]).toContain(
      s.steps.review,
    );
    expect(buttons(review)).toEqual(expect.arrayContaining([s.back, s.next]));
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
    expect(out).not.toContain('data-chat="problem"');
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

  it("one primary per view: send while the step asks, the next step when it asks nothing (T219)", () => {
    const variantOf = (out: string, label: string) =>
      new RegExp(`<button[^>]*data-variant="([a-z]+)"[^>]*>${esc(label)}</button>`).exec(out)![1];
    const asking = draw(locale, { question: PHONE });
    expect(variantOf(asking, s.next)).toBe("secondary");
    expect(variantOf(asking, s.send)).toBe("default");
    const quiet = draw(locale, { session: session({ state: "review" }), question: null });
    expect(quiet).not.toContain("<textarea");
    expect(variantOf(quiet, s.next)).toBe("default");
  });

  it("a group's bar is cobalt when the group is complete and amber otherwise, on a muted track (T219)", () => {
    const out = draw(locale, {
      readiness: readiness({
        groups: [
          { group: "business", done: 2, total: 6 },
          { group: "hours", done: 7, total: 7 },
          { group: "services", done: 0, total: 3 },
        ],
      }),
    });
    const bars = [...out.matchAll(/<div data-tone="([a-z]+)" class="([^"]*)"/g)].map(
      ([, tone, classes]) => [tone, classes!.split(" ").filter((c) => c.startsWith("bg-"))],
    );
    expect(bars).toEqual([
      ["partial", ["bg-warning"]],
      ["done", ["bg-brand"]],
      ["empty", ["bg-warning"]],
    ]);
    expect(out.match(/aria-hidden="true" class="h-1\.5 rounded-sm bg-muted"/g)).toHaveLength(3);
  });

  it("the stepper tells done, current and upcoming apart by more than colour (T219)", () => {
    const out = draw(locale, { session: session({ state: "review" }) });
    const steps = /<ol aria-label="[^"]*"[^>]*>(.*?)<\/ol>/s.exec(out)![1]!;
    const marks = [...steps.matchAll(/<li[^>]*>.*?<\/li>/gs)].map(([li]) => li);
    // Done: cobalt with a check, no number. Current: navy ring, its number and its name heavier. Upcoming: a number.
    for (const done of marks.slice(0, 2)) {
      expect(done).toContain("bg-brand");
      expect(done).toContain("<svg");
      expect(done).not.toMatch(/>\d</);
    }
    expect(marks[2]).toContain('aria-current="step"');
    expect(marks[2]).toContain("border-2 border-primary font-semibold text-primary");
    expect(marks[2]).toContain("font-medium text-foreground");
    expect(marks[2]).toContain(">3<");
    for (const upcoming of marks.slice(3)) {
      expect(upcoming).not.toContain("<svg");
      expect(upcoming).not.toContain("bg-brand");
      expect(upcoming).toContain("text-muted-foreground");
    }
  });

  it("READY offers the owner publish, which warns first when critical facts are missing", () => {
    const out = draw(locale, { session: session({ state: "ready" }) });
    expect(out).toContain(esc(s.stepText.ready));
    const publish = /<button[^>]*aria-expanded="false"[^>]*>([^<]*)<\/button>/.exec(out)!;
    expect(publish[1]).toBe(m.Publish.submit);
    expect(buttons(out)).not.toContain(s.next);
  });

  // T223 (spec 3.7): what is still missing, each with its fix; then the settings card, then publish.
  describe("READY, what is still missing", () => {
    const item = (id: string, over: Partial<OnboardingStatus["missing"][number]> = {}) => ({
      id,
      tier: "critical" as const,
      group: "business",
      status: "missing" as const,
      blocked_by: [],
      ...over,
    });
    const gaps = [
      item("hours.sunday", { tier: "useful" }),
      item("location.phone"),
      item("location.city", { status: "waiting" }),
      item("preferences.handoff_rules"),
      item("preferences.tone", { tier: "useful" }),
    ];
    const ready = (over: Partial<SetupScreenProps> = {}) =>
      draw(locale, {
        session: session({ state: "ready" }),
        readiness: readiness({
          missing: gaps,
          missing_critical: gaps.slice(1, 4).map((g) => g.id),
        }),
        ...over,
      });
    const rows = (out: string) => {
      const list = out.slice(out.indexOf(esc(m.Setup.readyStep.missingTitle)));
      return [...list.matchAll(/<li class="flex flex-wrap items-center[^>]*>(.*?)<\/li>/gs)].map(
        (row) => row[1]!,
      );
    };

    it("lists the critical ones first, each with its fix, and then the settings card and publish", () => {
      const out = ready();
      expect(out).toContain(`>${esc(m.Setup.readyStep.missingTitle)}<`);
      const list = rows(out);
      expect(list).toHaveLength(5);
      const labels = list.map((row) => /^<span[^>]*>([^<]*)/.exec(row)![1]);
      expect(labels).toEqual([
        esc(m.Catalog.location.phone.label),
        esc(m.Catalog.location.city.label),
        esc(m.Catalog.preferences.handoff_rules.label),
        esc(m.Catalog.hours.sunday.label),
        esc(m.Catalog.preferences.tone.label),
      ]);
      // Asked by the agent: a button back to the interview.
      expect(list[0]).toContain(`>${esc(m.Publish.warning.toSetup)}</button>`);
      // Each button names its item, so two of them are not the same words to a screen reader (U4).
      expect(list[0]).toContain(
        `aria-label="${esc(
          s.readyStep.completeItem.replace("{item}", m.Catalog.location.phone.label),
        )}"`,
      );
      // Waiting: to "מוח עסקי" (the suggestions).
      expect(list[1]).toContain(`href="${prefix}/businesses/${ID}/details?view=suggestions"`);
      expect(list[1]).toContain(esc(s.panel.waiting));
      // A setting: its card on the receptionist's screen.
      const settings = `href="${prefix}/businesses/${ID}/receptionist#receptionist-boundaries"`;
      expect(list[2]).toContain(settings);
      // It names the settings screen's own way to fill them (T227's label), and never the interview.
      expect(list[2]).toContain(
        esc(s.readyStep.toSettings.replace("{describe}", m.Receptionist.suggest.describe.label)),
      );
      expect(list[4]).toContain(`/receptionist#receptionist-speech"`);
      expect(list[2]).not.toContain("<button");
      const text = out.indexOf(esc(m.Receptionist.setupCard.text));
      expect(text).toBeGreaterThan(out.indexOf(esc(s.readyStep.missingTitle)));
      expect(out.indexOf(esc(s.stepText.ready))).toBeGreaterThan(text);
    });

    it("a reader gets the links and no button to go back", () => {
      const out = ready({ writes: false, publishes: false });
      expect(rows(out)).toHaveLength(5);
      expect(buttons(out)).not.toContain(m.Publish.warning.toSetup);
      expect(out).toContain("#receptionist-boundaries");
    });

    it("with nothing missing it says so, and there is no list", () => {
      const out = draw(locale, {
        session: session({ state: "ready" }),
        readiness: readiness({ missing: [], missing_critical: [] }),
      });
      expect(out).toContain(esc(s.readyStep.nothingMissing));
      expect(rows(out)).toHaveLength(0);
    });
  });

  // T223 (spec 4.2): the chat opens on the sources: the intro, the website and files, and two buttons.
  it("SOURCES is in the chat: the intro, the card, no composer, 'not now' or header 'next'; the owner has two buttons", () => {
    const out = draw(locale, { session: session({ state: "sources", has_sources: null }) });
    expect(out).toContain(esc(s.sourcesStep.intro));
    expect(out).toContain(esc(m.Documents.empty));
    expect(out).toContain(esc(m.Website.title));
    expect(out).toContain('type="file"');
    expect(out).not.toContain("<textarea");
    expect(out).not.toContain(esc(s.stepText.sources));
    expect(buttons(out)).toEqual(
      expect.arrayContaining([m.Documents.upload, s.sourcesStep.continue, esc(s.sourcesStep.none)]),
    );
    expect(buttons(out)).not.toEqual(expect.arrayContaining([s.skip]));
    expect(buttons(out)).not.toContain(s.next);
    expect(out).not.toContain(esc(s.nothingLeft));
    // The intro and the card are in the chat, which ends with them.
    const opening = out.indexOf(esc(s.opening));
    const chat = out.slice(opening, out.indexOf("</ol>", opening));
    expect(chat).toContain(esc(s.sourcesStep.intro));
    expect(chat).toContain('type="file"');
    expect(chat).toContain(esc(s.sourcesStep.none));
  });

  it("SOURCES: 'ממשיכים' is the primary once the list holds a source, the other button never", () => {
    const variantOf = (out: string, label: string) =>
      new RegExp(`<button[^>]*data-variant="([a-z]+)"[^>]*>${esc(label)}</button>`).exec(out)![1];
    const none = draw(locale, { session: session({ state: "sources" }), sources: [] });
    expect(variantOf(none, s.sourcesStep.continue)).toBe("secondary");
    expect(variantOf(none, s.sourcesStep.none)).toBe("secondary");
    const one = draw(locale, { session: session({ state: "sources" }), sources: [source()] });
    expect(variantOf(one, s.sourcesStep.continue)).toBe("default");
    expect(variantOf(one, s.sourcesStep.none)).toBe("secondary");
  });

  it("SOURCES: with the list not read, neither button can be pressed (an unread list never sends 'false')", () => {
    const disabledOf = (out: string, label: string) =>
      new RegExp(`<button[^>]*\\sdisabled=""[^>]*>${esc(label)}</button>`).test(out);
    const unread = draw(locale, { session: session({ state: "sources" }), sources: null });
    expect(disabledOf(unread, s.sourcesStep.continue)).toBe(true);
    expect(disabledOf(unread, s.sourcesStep.none)).toBe(true);
    const read = draw(locale, { session: session({ state: "sources" }), sources: [] });
    expect(disabledOf(read, s.sourcesStep.continue)).toBe(false);
    expect(disabledOf(read, s.sourcesStep.none)).toBe(false);
  });

  it("SOURCES: 'ממשיכים' is not primary for a list of only failed or stuck sources", () => {
    const variantOf = (out: string, label: string) =>
      new RegExp(`<button[^>]*data-variant="([a-z]+)"[^>]*>${esc(label)}</button>`).exec(out)![1];
    const failed = draw(locale, {
      session: session({ state: "sources" }),
      sources: [source({ status: "failed" }), source({ status: "stalled" })],
    });
    expect(variantOf(failed, s.sourcesStep.continue)).toBe("secondary");
  });

  it("SOURCES: a reader sees the intro and the list, no website form, no upload, no button", () => {
    const viewer = draw(locale, {
      writes: false,
      publishes: false,
      session: session({ state: "sources" }),
      sources: [source()],
    });
    expect(viewer).toContain(esc(s.sourcesStep.intro));
    expect(viewer).toContain(esc(s.stepText.sourcesReadOnly));
    expect(viewer).toContain(esc("dana-salon.example"));
    expect(viewer).toContain(esc(m.Documents.hintReadOnly));
    expect(viewer).not.toContain('type="file"');
    expect(viewer).not.toContain(esc(m.Website.title));
    expect(buttons(viewer).filter((label) => label !== m.Documents.listTitle)).toEqual([]);
  });

  // M2: a step that asks nothing (the server has no open question) has no "not now" and no composer; the agent says
  // so, with the step's own words.
  it.each([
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
    const out = draw(locale, { question: PHONE });
    expect(out).toContain("<textarea");
    const named = s.announce.step
      .replace("{step}", "2")
      .replace("{total}", "4")
      .replace("{name}", s.steps.discovery);
    expect(out).toContain(`<span class="sr-only">${esc(named)}</span>`);
    expect(out).toMatch(/<p tabindex="-1"[^>]*><span aria-hidden="true">/);
  });

  // T223: the receptionist's settings are not a step; their card is on the READY step, and only there.
  it("the settings card is on the READY step only, linking to the receptionist's screen", () => {
    const out = draw(locale, { session: session({ state: "ready" }) });
    expect(out).toContain(esc(m.Receptionist.setupCard.text));
    expect(out).toMatch(
      new RegExp(
        `<a href="${prefix}/businesses/${ID}/receptionist"[^>]*>${esc(m.Receptionist.setupCard.link)}</a>`,
      ),
    );
    for (const state of ["sources", "discovery", "review"] as const) {
      expect(draw(locale, { session: session({ state }) })).not.toContain(
        esc(m.Receptionist.setupCard.text),
      );
    }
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

// --- what a reading found, said in the chat (T207) ---

const source = (over: Partial<SourceView> = {}): SourceView => ({
  id: "55555555-5555-4555-8555-555555555555",
  kind: "website",
  name: "dana-salon.example",
  file_type: null,
  size_bytes: null,
  status: "done",
  failure_code: null,
  pages: 4,
  characters: 3000,
  pages_without_text: 0,
  suggested_count: 6,
  known_count: 0,
  dropped_count: 0,
  over_cap_count: 0,
  rejected_before_count: 0,
  address: "https://dana-salon.example/",
  pages_not_read: 0,
  suggested_kinds: { service: 5, hours: 1 },
  finished_at: "2026-12-06T10:30:00Z",
  created_at: "2026-12-06T10:29:00Z",
  updated_at: "2026-12-06T10:30:00Z",
  ...over,
});
const bubbles = (out: string) =>
  [...out.matchAll(/<ol class="flex list-none[^>]*>(.*?)<\/ol>/gs)][0]![1]!
    .replace(/<[^>]*>/g, "|")
    .replace(/\|+/g, "|");

describe.each(["he", "en"] as const)("the agent's bubbles for what was read, in %s", (locale) => {
  const b = catalogues[locale].Setup.source;
  const prefix = locale === "he" ? "" : "/en";
  const said = (over: Partial<SourceView>, props: Partial<SetupScreenProps> = {}) =>
    draw(locale, { sources: [source(over)], ...props });

  it("a website read: the host, the pages, the kinds with their counts, and the link to what waits", () => {
    const out = said({});
    const kinds =
      locale === "he"
        ? "יום אחד של שעות פתיחה ו-5 שירותים"
        : "1 day of opening hours and 5 services";
    const plain = bubbles(out);
    expect(plain).toContain(
      locale === "he"
        ? "קראתי 4 עמודים באתר |dana-salon.example|."
        : "I read 4 pages of the website |dana-salon.example|.",
    );
    expect(plain).toContain(kinds);
    expect(out).toContain(`href="${prefix}/businesses/${ID}/details?view=suggestions"`);
    expect(out).toContain(`>${b.review}<`);
    expect(out).toContain(
      '<bdi class="inline-block max-w-full font-medium wrap-anywhere">dana-salon.example</bdi>',
    );
  });

  it("a file read says 'file', a reading that found nothing says so and has no link", () => {
    const file = bubbles(
      said({ kind: "file", name: "מחירון.pdf", file_type: "pdf", address: null }),
    );
    expect(file).toContain(locale === "he" ? "קראתי את הקובץ" : "I read the file");
    const nothing = said({ suggested_count: 0, suggested_kinds: {} });
    expect(bubbles(nothing)).toContain(b.nothing);
    expect(nothing).not.toContain(`>${b.review}<`);
  });

  it("pages of the site that were not read are said", () => {
    expect(bubbles(said({ pages_not_read: 3 }))).toContain(
      locale === "he" ? "3 עמודים באתר לא נקראו" : "3 pages of the website were not read",
    );
  });

  it.each([
    ["website_no_text", "noText"],
    ["website_robots", "robots"],
    ["website_unreachable", "unreachable"],
  ] as const)("a website that failed with %s: why, and what to do", (code, key) => {
    const out = said({ status: "failed", failure_code: code, suggested_count: 0 });
    const plain = bubbles(out);
    expect(plain).toContain(
      esc(locale === "he" ? "לא הצלחתי לקרוא את האתר" : "I couldn't read the website"),
    );
    expect(plain).toContain(esc(catalogues[locale].Website.failure[key]));
    expect(out).not.toContain(`>${b.review}<`);
  });

  it("a file that failed has a file's words", () => {
    const out = said({
      kind: "file",
      name: "x.pdf",
      status: "failed",
      failure_code: "model_cut_off",
      suggested_count: 0,
    });
    expect(bubbles(out)).toContain(esc(catalogues[locale].Documents.failure.modelCutOff));
  });

  it("one still being read, or stuck, has no bubble; and the bubbles are the same for a viewer", () => {
    for (const status of ["queued", "reading", "stalled"] as const) {
      expect(bubbles(said({ status, finished_at: null }))).not.toContain("dana-salon.example");
    }
    expect(bubbles(said({}, { writes: false, publishes: false }))).toContain("dana-salon.example");
  });

  it("the bubbles come among the turns by the time they ended, with their sources' names as plain text", () => {
    const turns = [turnAt(1, "2026-12-06T10:10:00Z"), turnAt(2, "2026-12-06T10:40:00Z")];
    const out = said({ name: "<b>x</b>.example" }, { turns });
    const plain = bubbles(out);
    const first = plain.indexOf("אנחנו בחולון 1");
    expect(first).toBeGreaterThan(-1);
    expect(plain.indexOf("&lt;b&gt;x&lt;/b&gt;.example")).toBeGreaterThan(first);
    expect(plain.indexOf("&lt;b&gt;x&lt;/b&gt;.example")).toBeLessThan(
      plain.indexOf("אנחנו בחולון 2"),
    );
    expect(out).not.toContain("<b>x");
  });
});

function turnAt(n: number, at: string): InterviewTurn {
  return {
    turn: n,
    owner_text: `אנחנו בחולון ${n}`,
    state: "replied",
    reply: "מה מספר הטלפון של העסק?",
    asked: "location.phone",
    changes: [],
    nones: [],
    suggestions: 0,
    refused: 0,
    at,
  };
}

// T224: the running turn's bubble moves by real events: reading, then what was recorded with the next question being
// prepared, then the question itself (not a stage). A reload in the middle has one generic line.
describe.each(["he", "en"] as const)("the thinking stages in %s", (locale) => {
  const stages = catalogues[locale].Setup.chapters.stage;
  const recorded = (changes: number, nones = 0) => ({
    type: "recorded" as const,
    changes,
    nones,
    suggestions: 0,
    refused: 0,
  });

  it("starts at reading, with a spinner that stops under reduced motion and no other stage", () => {
    const out = html(locale, <ThinkingStages recorded={null} />);
    expect(out).toContain(esc(stages.reading));
    expect(out).not.toContain(esc(stages.preparing));
    expect(out).not.toContain(esc(stages.nothing));
    expect(out).toMatch(/<svg aria-hidden="true"[^>]*class="[^"]*\bmotion-safe:animate-spin\b/);
    expect(out).not.toMatch(/(^|[\s"])animate-spin/);
  });

  it("after recorded: the count, with the next question being prepared and the reading gone", () => {
    const out = html(locale, <ThinkingStages recorded={recorded(2, 1)} />);
    const words = locale === "he" ? "רשמתי 3 פרטים" : "Recorded 3 details";
    expect(out).toContain(esc(words));
    expect(out).toContain(esc(stages.preparing));
    expect(out).not.toContain(esc(stages.reading));
    expect(html(locale, <ThinkingStages recorded={recorded(1)} />)).toContain(
      esc(locale === "he" ? "רשמתי פרט אחד" : "Recorded one detail"),
    );
  });

  it("recorded with nothing says it found nothing, and still prepares the question", () => {
    const out = html(locale, <ThinkingStages recorded={recorded(0)} />);
    expect(out).toContain(esc(stages.nothing));
    expect(out).toContain(esc(stages.preparing));
    expect(out).not.toMatch(/Recorded 0|רשמתי 0/);
  });

  it("after a reload in the middle of a turn: one generic line, until the turn ends", () => {
    const running = turn({ state: "running", reply: null, asked: null, changes: [], nones: [] });
    const out = draw(locale, { turns: [running] });
    expect(out).toContain(esc(stages.working));
    expect(out).not.toContain(esc(stages.reading));
    expect(out).not.toContain(esc(stages.preparing));
    expect(draw(locale, { turns: [turn()], question: PHONE })).not.toContain(esc(stages.working));
  });
});
