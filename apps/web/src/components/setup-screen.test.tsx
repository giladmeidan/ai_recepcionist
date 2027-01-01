import { createTranslator } from "next-intl";
import { describe, expect, it, vi } from "vitest";
import { catalogues, esc, html, ID } from "../test-support/businesses";
import type { InterviewTurn } from "../setup/state";
import type { OnboardingSession, OnboardingStatus } from "../setup/view";
import type { SourceView } from "../sources/view";

vi.mock("../setup/actions", () => ({
  readSetupAction: vi.fn(),
  startSetupAction: vi.fn(),
  moveChapterAction: vi.fn(),
  chooseSourcesAction: vi.fn(),
  skipAction: vi.fn(),
  undoRecordedAction: vi.fn(),
}));
vi.mock("../business/go-live-actions", () => ({
  answerBookingAction: vi.fn(),
  readGoLiveAction: vi.fn(),
}));
vi.mock("../sources/actions", () => ({ readSourcesAction: vi.fn() }));

import { SetupScreen, type SetupScreenProps } from "./setup-screen";
import { ChapterPanel } from "./setup-panel";
import { ThinkingStages } from "./setup-parts";

const CHANGE = "22222222-2222-4222-8222-222222222222";
const NONE = "33333333-3333-4333-8333-333333333333";
// The chapter a state implies, unless a test says one (the five asking chapters are all `discovery`).
const CHAPTER_OF_STATE = {
  created: "sources",
  sources: "sources",
  discovery: "business",
  review: "review",
  ready: "ready",
} as const;
const session = (over: Partial<OnboardingSession> = {}): OnboardingSession => ({
  state: "discovery",
  chapter: CHAPTER_OF_STATE[over.state ?? "discovery"],
  started_at: "2026-12-06T10:00:00Z",
  has_sources: false,
  skipped: [],
  passed: [],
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
  chapters: [
    { chapter: "business", to_ask: 2, to_ask_critical: 2 },
    { chapter: "hours", to_ask: 0, to_ask_critical: 0 },
  ],
  next_chapter: "hours",
  previous_chapter: "sources",
  focus: null,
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
  suggestions_later: false,
  refused: 1,
  left_out: [],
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
      moves={[]}
      waiting={3}
      sources={[]}
      timeZone="Asia/Jerusalem"
      live={null}
      website=""
      {...over}
    />,
  );
// Every button's words, but the header's "N%" (the phone's way to the panel, which every role has): `phoneButton` has it.
const allButtons = (out: string) =>
  [...out.matchAll(/<button[^>]*>(.*?)<\/button>/gs)].map((b) => b[1]!.replace(/<[^>]*>/g, ""));
const buttons = (out: string) => allButtons(out).filter((words) => !/^\d+%$/.test(words));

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
    // Not under the chat on a phone (T224): hidden there, shown from lg.
    expect(out).toMatch(/<aside [^>]*class="hidden min-w-0 lg:col-span-2 lg:block"/);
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

  // T224: the header says which chapter, of seven, and how long it takes; the bar marks the current one by more than
  // colour; "לפרק הקודם" goes one chapter back and is the owner's only.
  it("the header names the chapter and its place among the seven, with its time; the bar marks the current one", () => {
    const out = draw(locale);
    const ch = s.chapters;
    const position = ch.position
      .replace("{n}", "2")
      .replace("{total}", "7")
      .replace("{estimate}", ch.estimate.business);
    expect(out).toContain(esc(`${ch.name.business} · ${position}`));
    const named = ch.announce
      .replace("{n}", "2")
      .replace("{total}", "7")
      .replace("{name}", ch.name.business);
    expect(out).toContain(`<span class="sr-only">${esc(named)}</span>`);
    // U8: the chapter's name is a heading (the page's one `h1` is the title), and it takes the focus after a move.
    expect(out).toMatch(/<h2 tabindex="-1"[^>]*><span aria-hidden="true">/);
    const bar = /<ol aria-label="([^"]*)"[^>]*data-testid="chapter-bar">(.*?)<\/ol>/s.exec(out)!;
    expect(bar[1]).toBe(ch.barLabel);
    const items = [...bar[2]!.matchAll(/<li[^>]*>.*?<\/li>/gs)].map((li) => li[0]);
    expect(items).toHaveLength(7);
    expect(items.map((li) => li.includes('aria-current="step"'))).toEqual([
      false,
      true,
      false,
      false,
      false,
      false,
      false,
    ]);
    // Each segment is named, with its state in words, for a screen reader (U6: not by colour alone); `later` is not
    // one of the seven.
    const states = ["done", "current", "upcoming", "upcoming", "upcoming", "upcoming", "upcoming"];
    expect(items.map((li) => /sr-only">([^<]*)</.exec(li)![1])).toEqual(
      ["sources", "business", "hours", "services", "policies", "review", "ready"].map((key, i) =>
        esc(
          ch.barItem
            .replace("{name}", ch.name[key as "sources"])
            .replace("{state}", ch.state[states[i] as "done"]),
        ),
      ),
    );
    expect(items.map((li) => /data-state="(\w+)"/.exec(li)![1])).toEqual(states);
    // A check mark only in the done segment.
    expect(items.map((li) => li.includes("<svg"))).toEqual([
      true,
      false,
      false,
      false,
      false,
      false,
      false,
    ]);
    expect(items[0]).toContain("bg-brand");
    expect(items[1]).toContain("bg-primary");
    expect(items[2]).toContain("bg-border");
    // The old stepper and its buttons are gone.
    expect(out).not.toContain(esc(s.stepsLabel));
    expect(buttons(out)).not.toContain(s.next);
    expect(buttons(out)).not.toContain(s.back);
  });

  // Spec 3.1: "עוד כמה פרטים" is not a numbered segment. Its header says its name only (no "פרק N מתוך 7", read or
  // seen), and the bar shows every question chapter done and no segment current.
  it("`later` has no number and no segment of its own: every question chapter is done, none is current", () => {
    const out = draw(locale, { session: session({ state: "discovery", chapter: "later" }) });
    const ch = s.chapters;
    expect(out).not.toContain(
      esc(ch.announce.replace("{n}", "5").replace("{total}", "7").replace("{name}", ch.name.later)),
    );
    expect(out).toMatch(
      new RegExp(
        `<h2 tabindex="-1"[^>]*><span aria-hidden="true">${esc(ch.name.later)}</span><span class="sr-only">${esc(ch.name.later)}</span>`,
      ),
    );
    const bar = /<ol aria-label="[^"]*"[^>]*data-testid="chapter-bar">(.*?)<\/ol>/s.exec(out)!;
    const items = [...bar[1]!.matchAll(/<li[^>]*>.*?<\/li>/gs)].map((li) => li[0]);
    expect(items).toHaveLength(7);
    expect(items.some((li) => li.includes('aria-current="step"'))).toBe(false);
    expect(items.map((li) => li.includes("bg-brand"))).toEqual([
      true,
      true,
      true,
      true,
      true,
      false,
      false,
    ]);
    expect(items.map((li) => li.includes("<svg"))).toEqual([
      true,
      true,
      true,
      true,
      true,
      false,
      false,
    ]);
  });

  it("the way back is the previous chapter, for who writes, and only when there is one", () => {
    expect(buttons(draw(locale))).toContain(s.chapters.back);
    expect(buttons(draw(locale, { writes: false, publishes: false }))).not.toContain(
      s.chapters.back,
    );
    const first = draw(locale, {
      session: session({ state: "sources", has_sources: null }),
      readiness: readiness({ previous_chapter: null, next_chapter: "business" }),
    });
    expect(buttons(first)).not.toContain(s.chapters.back);
    // The first chapter is the sources: "פרק 1 מתוך 7".
    expect(first).toContain(
      esc(
        s.chapters.announce
          .replace("{n}", "1")
          .replace("{total}", "7")
          .replace("{name}", s.chapters.name.sources),
      ),
    );
  });

  it("a session with a website or files orders the chapters business, policies, hours, services", () => {
    const out = draw(locale, {
      session: session({ state: "discovery", chapter: "hours", has_sources: true }),
    });
    const n = s.chapters.announce
      .replace("{n}", "4")
      .replace("{total}", "7")
      .replace("{name}", s.chapters.name.hours);
    expect(out).toContain(esc(n));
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
      suggestions_later: false,
      refused: 0,
      left_out: [],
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

  // T235: under a reply that ends with code's offer ("... לאשר?") the owner answers by typing. The reply asks nothing in
  // the catalog's sense (`asked` null), so the question that stands is hidden, and "לא עכשיו" (which would put THAT off
  // while reading as "no" to the offer) is not drawn; neither is the standing question's answer panel.
  it("draws no 'not now' and no panel under a reply that ends with an offer", () => {
    const offer = turn({
      turn: 2,
      asked: null,
      changes: [],
      nones: [],
      suggestions: 0,
      suggestions_later: false,
      refused: 0,
      left_out: [],
      reply: "יש עוד פרט שמחכה לאישור שלכם:\nתספורת גברים: מחיר 70 ₪ (מחושב ממה שאמרתם). לאשר?",
    });
    const out = draw(locale, { turns: [turn(), offer], question: PHONE });
    expect(out).toContain(esc("תספורת גברים: מחיר 70 ₪ (מחושב ממה שאמרתם). לאשר?"));
    expect(buttons(out)).not.toContain(s.skip);
    expect(out).not.toContain('data-testid="answer-panel"');
    expect(out).toContain("<textarea");
    // A reply with a question of its own keeps the button, as before.
    expect(buttons(draw(locale, { turns: [turn()], question: PHONE }))).toContain(s.skip);
  });

  it("a reader sees it all and has no control: no step moves, composer, undo or skip", () => {
    const out = draw(locale, { writes: false, publishes: false, turns: [turn()] });
    expect(buttons(out)).toEqual([]);
    expect(out).not.toContain("<textarea");
    expect(out).toContain(esc(s.readOnly));
  });

  it("the panel beside the chat shows the current chapter only: its count, its missing items with why, and one small overall line", () => {
    const out = draw(locale);
    const aside = /<aside .*?<\/aside>/s.exec(out)![0];
    expect(aside).toContain(esc(s.chapters.panel.title));
    expect(aside).toContain(esc(s.chapters.name.business));
    expect(aside).toContain(">2/6<");
    expect(aside).toContain(esc(m.Catalog.location.phone.label));
    expect(aside).toContain(esc(m.Catalog.location.phone.why));
    expect(aside).toContain(esc(s.panel.waiting));
    expect(aside).toContain(esc(s.chapters.panel.overall.replace("{percent}", "41")));
    // The other chapters' groups and the full "עדיין חסר" list are not here (chapter 7 has them).
    expect(aside).not.toContain(esc(m.Catalog.groups.hours));
    expect(aside).not.toContain(esc(s.panel.missing));
    const hours = draw(locale, {
      session: session({ chapter: "hours" }),
      readiness: readiness({
        missing: [
          ...readiness().missing,
          {
            id: "hours.sunday",
            tier: "critical",
            group: "hours",
            status: "missing",
            blocked_by: [],
          },
        ],
      }),
    });
    const hoursAside = /<aside .*?<\/aside>/s.exec(hours)![0];
    expect(hoursAside).toContain(esc(m.Catalog.hours.sunday.label));
    expect(hoursAside).not.toContain(esc(m.Catalog.location.phone.label));
    expect(hoursAside).toContain(">7/7<");
  });

  // T224 (spec 3.5): on a phone the header's "N%" is a button named by `panel.open`, for every role; it opens the same
  // panel in the kit's Dialog, which holds nothing while closed.
  it("the header's N% button opens the panel in a dialog, for every role; the dialog is empty while closed", () => {
    for (const roles of [{}, { writes: false, publishes: false }]) {
      const out = draw(locale, roles);
      const phone =
        /<button[^>]*aria-label="([^"]*)"[^>]*aria-haspopup="dialog"[^>]*>(.*?)<\/button>/s.exec(
          out,
        )!;
      expect(phone[1]).toBe(esc(s.chapters.panel.open.replace("{percent}", "41")));
      expect(phone[2]).toContain("41%");
      expect(out).toMatch(/<button[^>]*class="[^"]*\blg:hidden\b/);
      const dialog = /<dialog[^>]*>(.*?)<\/dialog>/s.exec(out)!;
      expect(dialog[1]).toContain(esc(s.panel.title));
      expect(dialog[1]).not.toContain(esc(s.chapters.panel.overall.replace("{percent}", "41")));
      expect(dialog[1]).not.toContain(esc(s.chapters.panel.close));
    }
  });

  it("one primary per view: send while the chapter asks, 'ממשיכים' when it has nothing left (T219)", () => {
    const variantOf = (out: string, label: string) =>
      new RegExp(`<button[^>]*data-variant="([a-z]+)"[^>]*>${esc(label)}</button>`).exec(out)![1];
    const asking = draw(locale, { question: PHONE });
    expect(variantOf(asking, s.send)).toBe("default");
    expect(buttons(asking)).not.toContain(s.chapters.end.continue);
    const quiet = draw(locale, { question: null });
    expect(quiet).not.toContain("<textarea");
    expect(variantOf(quiet, s.chapters.end.continue)).toBe("default");
    const review = draw(locale, { session: session({ state: "review" }) });
    expect(variantOf(review, s.chapters.end.continue)).toBe("default");
  });

  it("the chapter's bar is cobalt when the chapter is complete and amber otherwise, on a muted track (T219)", () => {
    const bar = (out: string) => {
      const aside = /<aside .*?<\/aside>/s.exec(out)![0];
      const found = [...aside.matchAll(/<div data-tone="([a-z]+)" class="([^"]*)"/g)].map(
        ([, tone, classes]) => [tone, classes!.split(" ").filter((c) => c.startsWith("bg-"))],
      );
      expect(aside.match(/aria-hidden="true" class="h-1\.5 rounded-sm bg-muted"/g)).toHaveLength(1);
      return found;
    };
    const groups = [
      { group: "business", done: 2, total: 6 },
      { group: "hours", done: 7, total: 7 },
      { group: "services", done: 0, total: 3 },
    ];
    const at = (chapter: "business" | "hours" | "services") =>
      bar(draw(locale, { session: session({ chapter }), readiness: readiness({ groups }) }));
    expect(at("business")).toEqual([["partial", ["bg-warning"]]]);
    expect(at("hours")).toEqual([["done", ["bg-brand"]]]);
    expect(at("services")).toEqual([["empty", ["bg-warning"]]]);
  });

  // T365: the checklist is read when the chapter is drawn, so its markup before that only says it is checking (what it
  // then shows: `go-live.test.tsx`). It comes first, and nothing here publishes.
  it("READY opens with the go-live checklist, and has no other way to publish", () => {
    const out = draw(locale, { session: session({ state: "ready" }) });
    const checking = out.indexOf(esc(m.GoLive.checking));
    expect(checking).toBeGreaterThan(0);
    expect(checking).toBeLessThan(out.indexOf(`>${esc(s.readyStep.missingTitle)}<`));
    expect(out).toContain('id="setup-missing"');
    expect(out).not.toContain(`/businesses/${ID}/publish"`);
    expect(buttons(out)).not.toContain(s.chapters.end.continue);
    expect(draw(locale, { session: session({ state: "review" }) })).not.toContain(
      esc(m.GoLive.checking),
    );
  });

  // T223 (spec 3.7): what is still missing, each with its fix; then the settings card.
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

    it("lists the critical ones first, each with its fix, and then the settings card", () => {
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
      expect(list[0]).toContain(`>${esc(s.chapters.complete)}</button>`);
      // Each button names its item, so two of them are not the same words to a screen reader (U4), and that name
      // starts with the visible words (WCAG 2.5.3, review U2).
      const name = s.chapters.completeItem.replace("{item}", m.Catalog.location.phone.label);
      expect(list[0]).toContain(`aria-label="${esc(name)}"`);
      expect(name.startsWith(s.chapters.complete)).toBe(true);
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
    });

    it("a reader gets the links and no button to go back", () => {
      const out = ready({ writes: false, publishes: false });
      expect(rows(out)).toHaveLength(5);
      expect(buttons(out)).not.toContain(s.chapters.complete);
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
    const out = draw(locale, {
      session: session({ state: "sources", has_sources: null }),
      readiness: readiness({ previous_chapter: null, next_chapter: "business" }),
    });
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
    expect(buttons(out)).not.toContain(s.chapters.back);
    expect(out).not.toContain('data-card="end"');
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

  // M2 (T224): a chapter that asks nothing (the server has no open question) has no "not now" and no composer; its end
  // card says what it recorded and where the way goes on, and the last two chapters open with their own line.
  it("a chapter with nothing left: its end card with what was recorded and 'ממשיכים', no composer", () => {
    const out = draw(locale, {
      turns: [turn({ reply: null, asked: null, fallback: "chapter_done" })],
      question: null,
    });
    const done = s.chapters.end.done.business.replace("{done}", "2").replace("{total}", "6");
    expect(out).toContain(`>${esc(done)}<`);
    const next = s.chapters.end.next
      .replace("{name}", s.chapters.name.hours)
      .replace("{estimate}", s.chapters.estimate.hours);
    expect(out).toContain(`>${esc(next)}<`);
    expect(buttons(out)).toContain(s.chapters.end.continue);
    expect(buttons(out)).not.toContain(s.skip);
    expect(out).not.toContain("<textarea");
    // The turn that ended it asked nothing in words: no empty bubble, and no "nothing left" line of the old step.
    expect(out).not.toContain(esc(s.nothingLeft));
  });

  // T237 (v2, R4): the chapter's last answer got a reply that asks nothing; the end card is under it and the owner may keep
  // typing. No "לא עכשיו" and no answer panel (nothing is being asked); after v1's `chapter_done` there is no message box.
  it("after a reply that asked nothing at a chapter's end: the end card under it, the message box kept, no 'not now', no panel", () => {
    const answered = turn({
      turn: 2,
      reply: "נרשם: העיר חולון.",
      asked: null,
      changes: [],
      nones: [],
      suggestions: 0,
      suggestions_later: false,
      refused: 0,
      left_out: [],
      at: "2026-12-12T10:00:00Z",
    });
    const out = draw(locale, { turns: [turn(), answered], question: null });
    expect(out).toContain(esc("נרשם: העיר חולון."));
    expect(out).toContain('data-card="end"');
    // UX5: the end of the chapter is announced (a polite live region on the card's first line)
    const done = s.chapters.end.done.business.replace("{done}", "2").replace("{total}", "6");
    expect(out).toContain(`<p role="status" class="font-medium">${esc(done)}</p>`);
    expect(buttons(out)).toContain(s.chapters.end.continue);
    expect(out).toContain("<textarea");
    expect(buttons(out)).toContain(s.send);
    expect(buttons(out)).not.toContain(s.skip);
    expect(out).not.toContain('data-testid="answer-panel"');
    // the owner moved on after it ("ממשיכים", then back): that chapter's own card, with no message box
    const moved = draw(locale, {
      turns: [turn(), answered],
      question: null,
      moves: [{ at: "2026-12-12T10:05:00Z", chapter: "business" }],
    });
    expect(moved).not.toContain("<textarea");
    // a reader has no message box either
    expect(
      draw(locale, { writes: false, publishes: false, turns: [turn(), answered], question: null }),
    ).not.toContain("<textarea");
  });

  it("a question of another chapter has its bubble and its answer panel like any question", () => {
    // the owner is in the hours chapter; the agent went back to a policy it had not got (the move says where they are, so
    // the reply that asked it stays in this chat, not in the policies recap)
    const HOURS_MOVE = [{ at: "2026-12-06T10:00:00Z", chapter: "hours" as const }];
    const walkIns = {
      requirement: "policies.walk_ins",
      text: "מקבלים גם בלי תור?",
      panel: {
        kind: "choice" as const,
        options: [{ id: "yes" }, { id: "no" }],
        extra_options: [],
      },
    };
    const asking = turn({
      asked: "policies.walk_ins",
      reply: walkIns.text,
      changes: [],
      nones: [],
    });
    const out = draw(locale, {
      session: session({ chapter: "hours" }),
      turns: [asking],
      moves: HOURS_MOVE,
      question: walkIns,
    });
    expect(out).toContain(esc(walkIns.text));
    expect(out).toContain('data-testid="answer-panel"');
    expect(buttons(out)).toContain(s.skip);
    expect(out).toContain("<textarea");
    // after a move the same question is drawn as the bottom bubble, under the earlier reply
    const bottom = draw(locale, {
      session: session({ chapter: "hours" }),
      turns: [turn()],
      moves: HOURS_MOVE,
      question: walkIns,
    });
    expect(bottom).toContain(esc(walkIns.text));
  });

  it("the end card names no next chapter after the last, and a reader gets no button", () => {
    const viewer = draw(locale, { writes: false, publishes: false, question: null });
    expect(viewer).toContain('data-card="end"');
    expect(buttons(viewer)).toEqual([]);
    const last = draw(locale, {
      session: session({ state: "discovery", chapter: "later" }),
      readiness: readiness({ next_chapter: "review", previous_chapter: "policies" }),
    });
    expect(last).toContain(`>${esc(s.chapters.end.done.later)}<`);
    expect(last).toContain(
      esc(s.chapters.end.nextNoEstimate.replace("{name}", s.chapters.name.review)),
    );
  });

  it.each([
    ["review", "review"],
    ["ready", "ready"],
  ] as const)(
    "%s opens with its own line, and the owner may write there (T370)",
    (state, chapter) => {
      const out = draw(locale, { session: session({ state }), question: null });
      const line = s.chapters.intro[chapter];
      // U7: the line stands above the chapter's own card, not in the chat under it, and the chapter has no panel.
      expect(out).toContain(`data-testid="chapter-line">${esc(line)}</p>`);
      expect(out).not.toContain(`<p>${esc(line)}</p>`);
      expect(out).not.toContain("<aside");
      expect(allButtons(out).some((words) => /^\d+%$/.test(words))).toBe(false);
      expect(buttons(out)).not.toContain(s.skip);
      expect(out).toContain("<textarea");
      expect(out).toContain(`placeholder="${esc(s.after.placeholder)}"`);
      expect(out).toContain(esc(s.after.invite));
      const reader = draw(locale, { session: session({ state }), question: null, writes: false });
      expect(reader).not.toContain("<textarea");
      expect(reader).not.toContain(esc(s.after.invite));
    },
  );

  it("once live, the last chapter opens with the chat and its own line, and the cards come after", () => {
    const at = (live: SetupScreenProps["live"]) =>
      draw(locale, { session: session({ state: "ready" }), question: null, live });
    const first = (out: string) => out.indexOf("<textarea") < out.indexOf('id="setup-missing"');
    const LIVE = { version: 1, created_at: "2026-12-07T10:00:00Z" };
    expect(first(at(null))).toBe(false);
    expect(first(at(LIVE))).toBe(true);
    expect(at(LIVE)).toContain(`data-testid="chapter-line">${esc(s.after.introLive)}</p>`);
  });

  it("once a version is live, the box is in every chapter but the sources, also beside a card; a reader has none", () => {
    const LIVE = { version: 1, created_at: "2026-12-07T10:00:00Z" };
    const done = {
      question: null,
      turns: [turn({ reply: null, asked: null, fallback: "chapter_done" })],
    };
    expect(draw(locale, done)).not.toContain("<textarea");
    for (const chapter of ["business", "hours", "services", "policies", "later"] as const) {
      const at = { session: session({ chapter }), question: null, live: LIVE };
      expect(draw(locale, at), chapter).toContain("<textarea");
      expect(draw(locale, { ...at, writes: false }), chapter).not.toContain("<textarea");
    }
    expect(draw(locale, { session: session({ state: "sources" }), live: LIVE })).not.toContain(
      "<textarea",
    );
    // The optional card keeps the question and its "not now" off the screen; the box is under it.
    const panel = {
      kind: "choice" as const,
      options: [{ id: "yes" }, { id: "no" }],
      extra_options: [],
    };
    const optional = draw(locale, {
      live: LIVE,
      question: { ...PHONE, panel },
      turns: [],
      readiness: readiness({
        missing: [
          {
            id: "location.phone",
            tier: "useful",
            group: "business",
            status: "missing",
            blocked_by: [],
          },
        ],
        missing_critical: [],
        chapters: [{ chapter: "business", to_ask: 1, to_ask_critical: 0 }],
      }),
    });
    expect(optional).toContain("<textarea");
    expect(buttons(optional)).not.toContain(s.skip);
    expect(optional).not.toContain('data-testid="answer-panel"');
  });

  it("names what was not recorded, with the reason and the link of its kind; the name is text", () => {
    const out = draw(locale, {
      turns: [
        turn({
          refused: 2,
          left_out: [
            {
              kind: "service",
              name: "<b>פן",
              fields: ["price_kind", "price_amount"],
              reason: "unsure",
            },
            { kind: "hours", name: "friday", fields: ["closes_at"], reason: "later" },
            { kind: "policy", name: "deposit", fields: ["statement"], reason: "unclear" },
            { kind: "location", name: null, fields: [], reason: "unclear" },
          ],
        }),
      ],
    });
    const form = catalogues[locale].DetailsForm;
    const sections = catalogues[locale].Details.sections;
    const base = `${locale === "en" ? "/en" : ""}/businesses/${ID}/details`;
    expect(out).not.toContain("<b>פן");
    expect(out).toContain(`&lt;b&gt;פן</bdi> (${esc(form.services.priceKind)})`);
    expect(out).toContain(`(${esc(form.day.closesAt)})`);
    expect(out).toContain(`${esc(form.policies.deposit)}</bdi><span`);
    expect(out).toContain(`${esc(sections.contact.title)}</bdi><span`);
    for (const reason of ["unsure", "unclear", "later"] as const) {
      expect(out).toContain(esc(s.after.reasons[reason]));
    }
    for (const section of ["services", "hours", "policies", "contact"]) {
      expect(out).toContain(`href="${base}/${section}"`);
    }
  });

  it("a waiting change that starts later says to approve it when the time comes (T370)", () => {
    const out = (later: boolean) =>
      draw(locale, { turns: [turn({ suggestions: 1, suggestions_later: later })] });
    expect(out(true)).toContain(esc(s.echo.suggestionsLater));
    expect(out(false)).not.toContain(esc(s.echo.suggestionsLater));
  });

  it("a turn from before the names were kept has its count (T370)", () => {
    const out = draw(locale, { turns: [turn({ refused: 2, left_out: [] })] });
    expect(out).not.toContain('data-testid="left-out"');
    expect(out).toContain(
      esc(createTranslator({ locale, messages: m })("Setup.echo.refused", { count: 2 })),
    );
  });

  it("the line under an answer in the last chapter says what the rows say, and no model's words", () => {
    const line = (over: Partial<InterviewTurn>, live: SetupScreenProps["live"] = null) => {
      const out = draw(locale, {
        session: session({ state: "ready" }),
        question: null,
        live,
        moves: [{ chapter: "ready", at: "2026-12-06T10:00:00Z" }],
        turns: [
          turn({
            reply: null,
            asked: null,
            fallback: "chapter_done",
            at: "2026-12-07T10:00:00Z",
            ...over,
          }),
        ],
      });
      return /data-testid="closing-line">(.*?)<\/p>/.exec(out)?.[1] ?? null;
    };
    const words = (key: keyof typeof s.after.line) => esc(s.after.line[key]).split("&lt;")[0]!;
    expect(line({})).toContain(words("recorded"));
    expect(line({})).toContain(`/businesses/${ID}/publish"`);
    expect(line({}, { version: 2, created_at: "2026-12-07T11:00:00Z" })).toBe(
      esc(s.after.line.published),
    );
    expect(line({}, { version: 1, created_at: "2026-12-07T09:00:00Z" })).toContain("/publish");
    const empty = { changes: [], nones: [] };
    expect(line({ ...empty, suggestions: 1 })).toContain("view=suggestions");
    expect(line({ ...empty, suggestions: 1, suggestions_later: true })).toContain(
      words("waitingLater"),
    );
    expect(line({ ...empty, suggestions: 0 })).toBe(esc(s.after.line.nothing));
    expect(line({ state: "failed", fallback: null, failure_code: "model_error" })).toBeNull();
  });

  it("once live, the lines fit who reads: the owner publishes, a manager cannot, a reader only reads", () => {
    const at = (writes: boolean, publishes: boolean) =>
      draw(locale, {
        writes,
        publishes,
        live: { version: 1, created_at: "2026-12-07T09:00:00Z" },
        session: session({ state: "ready" }),
        question: null,
        moves: [{ chapter: "ready", at: "2026-12-06T10:00:00Z" }],
        turns: [
          turn({ reply: null, asked: null, fallback: "chapter_done", at: "2026-12-07T10:00:00Z" }),
        ],
      });
    const closing = (out: string) => /data-testid="closing-line">(.*?)<\/p>/.exec(out)![1]!;
    expect(at(true, true)).toContain(esc(s.after.introLive));
    expect(closing(at(true, true))).toContain("/publish");
    expect(at(true, false)).toContain(esc(s.after.introLiveManager));
    expect(closing(at(true, false))).toBe(esc(s.after.line.ownerPublishes));
    expect(at(false, false)).toContain(`>${esc(s.after.introReader)}</p>`);
  });

  it("the review chapter goes on to publishing with 'ממשיכים', for who writes", () => {
    const review = (writes: boolean) =>
      draw(locale, {
        writes,
        publishes: writes,
        session: session({ state: "review" }),
        readiness: readiness({ previous_chapter: "policies", next_chapter: "ready" }),
      });
    expect(buttons(review(true))).toContain(s.chapters.end.continue);
    expect(buttons(review(false))).not.toContain(s.chapters.end.continue);
  });

  // T224: the first useful questions are optional once the critical ones are done: the card, not the question.
  it("critical done and useful left: the optional card instead of the question and the composer", () => {
    const useful = (id: string) => ({
      id,
      tier: "useful" as const,
      group: "business",
      status: "missing" as const,
      blocked_by: [],
    });
    const out = draw(locale, {
      question: { requirement: "location.street", text: null },
      readiness: readiness({
        missing: [useful("location.street"), useful("location.website")],
        missing_critical: [],
        chapters: [{ chapter: "business", to_ask: 2, to_ask_critical: 0 }],
      }),
    });
    expect(out).toContain('data-card="optional"');
    const count =
      locale === "he" ? "עוד 2 שאלות קצרות (רשות)" : "2 more short questions (optional)";
    expect(out).toContain(esc(count));
    expect(buttons(out)).toEqual(
      expect.arrayContaining([s.chapters.end.answer, s.chapters.end.continue]),
    );
    expect(out).not.toContain("<textarea");
    expect(out).not.toContain(esc(m.Catalog.location.street.hint));
    expect(buttons(out)).not.toContain(s.skip);
    // A critical question left: no card.
    const critical = draw(locale, { question: PHONE });
    expect(critical).not.toContain('data-card="optional"');
    // `later` never shows it (D4: it shows "ממשיכים" under its question instead).
    const later = draw(locale, {
      session: session({ chapter: "later", skipped: ["location.street"] }),
      question: { requirement: "location.street", text: null },
      readiness: readiness({
        missing: [useful("location.street")],
        chapters: [{ chapter: "later", to_ask: 1, to_ask_critical: 0 }],
      }),
    });
    expect(later).not.toContain('data-card="optional"');
    expect(buttons(later)).toContain(s.chapters.end.continue);
    expect(buttons(later)).not.toContain(s.skip);
    expect(later).toContain("<textarea");
  });

  // T224 criterion 11: while a document or a website is being read, hours and services wait for what it finds.
  it("hours or services with a reading running: the wait card instead of the question; it goes when the reading ends", () => {
    const reading = source({ status: "reading", finished_at: null, name: "dana-salon.example" });
    const hours = (sources: SourceView[], chapter: "hours" | "business" = "hours") =>
      draw(locale, {
        session: session({ chapter }),
        question: { requirement: "hours.sunday", text: null },
        sources,
      });
    const waiting = hours([reading]);
    expect(waiting).toContain('data-card="wait"');
    expect(waiting).toContain("dana-salon.example");
    expect(buttons(waiting)).toContain(s.chapters.wait.answer);
    expect(waiting).not.toContain("<textarea");
    expect(waiting).not.toContain(esc(m.Catalog.hours.sunday.hint));
    expect(buttons(waiting)).not.toContain(s.skip);
    // The reading is over, or nothing is read: the question and the composer.
    for (const sources of [[], [source()]]) {
      const answered = hours(sources);
      expect(answered).not.toContain('data-card="wait"');
      expect(answered).toContain("<textarea");
      expect(answered).toContain(esc(m.Catalog.hours.sunday.hint));
    }
    // Only hours and services wait.
    expect(hours([reading], "business")).not.toContain('data-card="wait"');
    // A reader is told, and has no button.
    const viewer = draw(locale, {
      writes: false,
      publishes: false,
      session: session({ chapter: "services" }),
      question: { requirement: "services.any", text: null },
      sources: [reading],
    });
    expect(viewer).toContain('data-card="wait"');
    expect(buttons(viewer)).not.toContain(s.chapters.wait.answer);
  });

  // T224 criterion 7: the chat shows the current chapter's turns only; the others are recap lines.
  it("shows the current chapter's turns only; the earlier ones are a recap line each, folded, with what they hold", () => {
    const moves = [
      { at: "2026-12-06T10:00:00Z", chapter: "business" as const },
      { at: "2026-12-06T10:30:00Z", chapter: "hours" as const },
    ];
    const old = turnAt(1, "2026-12-06T10:10:00Z");
    const fresh = {
      ...turnAt(2, "2026-12-06T10:40:00Z"),
      owner_text: "ביום שישי פתוחים עד 13:00",
      asked: "hours.sunday",
    };
    const out = draw(locale, {
      session: session({ chapter: "hours" }),
      readiness: readiness({
        groups: [
          { group: "business", done: 5, total: 6 },
          { group: "hours", done: 1, total: 7 },
        ],
        chapters: [
          { chapter: "business", to_ask: 1, to_ask_critical: 0 },
          { chapter: "hours", to_ask: 6, to_ask_critical: 6 },
        ],
        previous_chapter: "business",
        next_chapter: "services",
      }),
      turns: [old, fresh],
      moves,
      question: { requirement: "hours.monday", text: null },
    });
    expect(out).toContain(esc(fresh.owner_text));
    expect(out).not.toContain(esc(old.owner_text));
    const recap = /<li class="flex flex-col gap-2" data-recap="business">(.*?)<\/li>/s.exec(
      out,
    )![1]!;
    expect(recap).toContain(esc(s.chapters.name.business));
    const five = s.chapters.recap.count.replace("{done}", "5").replace("{total}", "6");
    expect(recap).toContain(esc(five));
    expect(recap).toContain(esc(locale === "he" ? "חסר פרט אחד" : "1 missing"));
    expect(recap).toMatch(/aria-expanded="false"/);
    expect(recap).toContain(esc(s.chapters.recap.open));
    // The chapter being asked has no recap of its own.
    expect(out).not.toContain('data-recap="hours"');
    // Its intro, not the sources' opening, and the first chapter's intro with its time.
    const intro = s.chapters.intro.hours.replace("{estimate}", s.chapters.estimate.hours);
    expect(out).toContain(`<p>${esc(intro)}</p>`);
  });

  it("a chapter the owner passed with nothing said still has its recap line, with what it holds; one not reached does not", () => {
    const out = draw(locale, {
      session: session({ chapter: "services" }),
      readiness: readiness({
        groups: [
          { group: "business", done: 6, total: 6 },
          { group: "hours", done: 7, total: 7 },
          { group: "services", done: 0, total: 3 },
          { group: "policies", done: 0, total: 12 },
        ],
        chapters: [
          { chapter: "business", to_ask: 0, to_ask_critical: 0 },
          { chapter: "hours", to_ask: 0, to_ask_critical: 0 },
        ],
      }),
      question: { requirement: "services.any", text: null },
    });
    expect(out).toContain('data-recap="business"');
    expect(out).toContain('data-recap="hours"');
    expect(out).not.toContain('data-recap="policies"');
    expect(out).not.toContain('data-recap="services"');
    // Nothing was said in them: no "open" to press.
    expect(out).not.toContain("aria-expanded");
  });

  it("a source read while the owner was in the sources chapter is in its recap; one read since is in the chat", () => {
    const moves = [{ at: "2026-12-06T10:00:00Z", chapter: "business" as const }];
    const early = source({
      id: "66666666-6666-4666-8666-666666666666",
      name: "early.example",
      finished_at: "2026-12-06T09:00:00Z",
      updated_at: "2026-12-06T09:00:00Z",
    });
    const out = draw(locale, { sources: [early, source()], moves });
    const chat = out.slice(out.indexOf("</header>"));
    // The recap holds the one that ended in the sources chapter (folded), the chat the later one.
    expect(chat).not.toContain("early.example");
    expect(chat).toContain("dana-salon.example");
    expect(out).toContain('data-recap="sources"');
    const sources = locale === "he" ? "2 מקורות נקראו" : "2 sources read";
    expect(out).toContain(esc(sources));
  });

  it("the sources recap does not count an upload still on its way, or lost, as a source that was read", () => {
    const uploading = source({
      id: "77777777-7777-4777-8777-777777777777",
      kind: "file",
      name: "prices.pdf",
      address: null,
      status: "uploading",
      finished_at: null,
    });
    const on = { session: session({ state: "discovery", chapter: "business", has_sources: true }) };
    const only = draw(locale, { ...on, sources: [uploading] });
    expect(only).not.toContain('data-recap="sources"');
    const both = draw(locale, { ...on, sources: [source(), uploading] });
    expect(both).toContain('data-recap="sources"');
    expect(both).toContain(esc(locale === "he" ? "מקור אחד נקרא" : "1 source read"));
  });

  it("the passed ones are marked on the last chapter, and each fix opens the chapter with its question", () => {
    const item = {
      id: "location.email",
      tier: "useful" as const,
      group: "business",
      status: "missing" as const,
      blocked_by: [],
    };
    const out = draw(locale, {
      session: session({ state: "ready", passed: ["location.email"] }),
      readiness: readiness({ missing: [item], missing_critical: [] }),
    });
    const row = /<li class="flex flex-wrap items-center[^>]*>(.*?)<\/li>/s.exec(out)![1]!;
    expect(row).toContain(`>${esc(s.chapters.passed)}<`);
    expect(row).toContain(`>${esc(s.chapters.complete)}</button>`);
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

  it("a chapter that asks has the composer", () => {
    const out = draw(locale, { question: PHONE });
    expect(out).toContain("<textarea");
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
  it("the chapter's missing list: critical first and marked, why named per item, and the whole list behind a button", () => {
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
    ];
    const critical = [
      "policies.cancellation",
      "policies.deposit",
      "policies.no_show",
      "policies.late_arrival",
    ].map((id) => ({
      ...useful(id),
      tier: "critical" as const,
    }));
    const out = draw(locale, {
      session: session({ chapter: "policies" }),
      readiness: readiness({ missing: [...many.map(useful), ...critical] }),
    });
    const card = /<aside .*?<\/aside>/s.exec(out)![0];
    const labels = [...card.matchAll(/<li[^>]*><span[^>]*>([^<]*)/g)].map((li) => li[1]);
    expect(labels.slice(0, 2)).toEqual([
      esc(m.Catalog.policies.cancellation.label),
      esc(m.Catalog.policies.deposit.label),
    ]);
    expect(labels).toHaveLength(8);
    expect(card).toContain(`text-destructive">${esc(s.panel.critical)}</span>`);
    expect(card.split(esc(s.panel.critical)).length - 1).toBe(4);
    expect(card).toContain(
      `<span class="sr-only">${esc(s.panel.whyAbout.replace("{label}", m.Catalog.policies.cancellation.label))}</span>`,
    );
    const more =
      /<button[^>]*aria-expanded="false"[^>]*aria-controls="[^"]+"[^>]*>([^<]*)<\/button>/.exec(
        card,
      )!;
    expect(more[1]).toContain("3");
  });

  // Review R1: "להשלמה" opens a question first; the server says so (`readiness.focus`), so after a reload the optional
  // card does not hide it, and "ממשיכים" does not pass it.
  it("after a reload the focus beats the optional card", () => {
    const useful = (id: string) => ({
      id,
      tier: "useful" as const,
      group: "business",
      status: "missing" as const,
      blocked_by: [],
    });
    const base = {
      session: session(),
      question: { requirement: "location.street", text: null },
      readiness: readiness({
        missing: [useful("location.street"), useful("location.website")],
        missing_critical: [],
        chapters: [{ chapter: "business", to_ask: 2, to_ask_critical: 0 }],
      }),
    };
    expect(draw(locale, base)).toContain('data-card="optional"');
    const focused = draw(locale, {
      ...base,
      readiness: { ...base.readiness, focus: "location.street" },
    });
    expect(focused).not.toContain('data-card="optional"');
    expect(focused).toContain("<textarea");
    expect(focused).toContain(esc(m.Catalog.location.street.hint));
  });

  // Review U3: on a phone the dialog lists three, then "and N more", and scrolls inside, so "סגירה" stays in view.
  it("the panel lists as many as it is given, and says how many more", () => {
    const item = (id: string) => ({
      id,
      tier: "useful" as const,
      group: "business",
      status: "missing" as const,
      blocked_by: [],
    });
    const ids = [
      "location.phone",
      "location.city",
      "location.street",
      "location.website",
      "location.email",
      "location.arrival_notes",
    ];
    const render = (limit?: number) =>
      html(
        locale,
        <ChapterPanel
          readiness={readiness({ missing: ids.map(item) })}
          session={session({ chapter: "business" })}
          chapter="business"
          suggestionsHref="/x"
          limit={limit}
        />,
      );
    const rows = (out: string) => [...out.matchAll(/<li class="flex flex-col gap-1 border-t/g)];
    expect(rows(render(3))).toHaveLength(3);
    expect(rows(render())).toHaveLength(6);
    const more = s.panel.more.replace(/\{count, plural, one \{.*?\} other \{(.*?)\}\}/, (_, o) =>
      o.replace("#", "3"),
    );
    expect(render(3)).toContain(esc(more));
  });

  // Review U4, spec 3.2: one pill under the answer, which unfolds to the list with its undos.
  it("the recorded details are one pill that unfolds to the list", () => {
    const out = draw(locale, { turns: [turn()], question: PHONE });
    const echo = /<details[^>]*data-echo="pill"[^>]*>(.*?)<\/details>/s.exec(out)![1]!;
    const pill = /<summary[^>]*>(.*?)<\/summary>/s.exec(echo)![1]!.replace(/<[^>]*>/g, "");
    expect(pill).toBe(esc(locale === "he" ? "נרשמו 2 פרטים" : "2 details recorded"));
    // Folded, the list is inside the fold; not open on its own.
    expect(echo).toContain("<ul");
    expect(out).not.toMatch(/<details[^>]*\sopen/);
    // The title is the region's name, said once: not also as a visible heading beside the pill.
    expect(out).not.toContain(
      `<h3 class="text-caption font-medium text-brand">${esc(s.echo.title)}`,
    );
  });

  // Review U5: "חסר" is the total less the done, so the line never contradicts its own count.
  it("a recap's missing count is the total less the done", () => {
    const out = draw(locale, {
      session: session({ chapter: "hours" }),
      readiness: readiness({
        groups: [
          { group: "business", done: 2, total: 6 },
          { group: "hours", done: 1, total: 7 },
        ],
        chapters: [
          { chapter: "business", to_ask: 1, to_ask_critical: 0 },
          { chapter: "hours", to_ask: 6, to_ask_critical: 6 },
        ],
        previous_chapter: "business",
        next_chapter: "services",
      }),
      moves: [{ at: "2026-12-06T10:00:00Z", chapter: "hours" }],
    });
    const recap = /<li class="flex flex-col gap-2" data-recap="business">(.*?)<\/li>/s.exec(
      out,
    )![1]!;
    expect(recap).toContain(
      esc(s.chapters.recap.count.replace("{done}", "2").replace("{total}", "6")),
    );
    expect(recap).toContain(esc(locale === "he" ? "חסרים 4 פרטים" : "4 missing"));
  });

  // Review U7: the sources chapter asks nothing, so it has no panel and no "N%" button either.
  it("the sources chapter has no panel and no N% button", () => {
    const out = draw(locale, {
      session: session({ state: "sources", has_sources: null }),
      readiness: readiness({ previous_chapter: null, next_chapter: "business" }),
    });
    expect(out).not.toContain("<aside");
    expect(allButtons(out).some((words) => /^\d+%$/.test(words))).toBe(false);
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
  // The owner moved on to the business chapter before the reading ended: its bubble is in that chapter's chat.
  const moves = [{ at: "2026-12-06T10:00:00Z", chapter: "business" as const }];
  const said = (over: Partial<SourceView>, props: Partial<SetupScreenProps> = {}) =>
    draw(locale, { sources: [source(over)], moves, ...props });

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

  it("a file that was uploaded before is said as that, not as a file that could not be read", () => {
    const out = said({
      kind: "file",
      name: "x.pdf",
      status: "failed",
      failure_code: "duplicate",
      suggested_count: 0,
    });
    expect(bubbles(out)).toContain(locale === "he" ? "כבר קיבלתי בעבר" : "I already had the file");
    expect(bubbles(out)).not.toContain(
      esc(locale === "he" ? "לא הצלחתי לקרוא את הקובץ" : "I couldn't read the file"),
    );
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
    suggestions_later: false,
    refused: 0,
    left_out: [],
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
    suggestions_later: false,
    refused: 0,
    left_out: [],
    confirmations: 0,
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
