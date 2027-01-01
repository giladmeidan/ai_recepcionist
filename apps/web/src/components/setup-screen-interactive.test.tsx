// The setup screen's behaviour over time (T224 review Q2, Q4, Q6, U1, U3): what a click or a stream event changes.
// The app has no DOM test environment (see `focus-after-error.test.tsx`), so this file stands in for the browser the
// same way: `useState`, `useReducer` and `useEffect` keep their cells between renders here (a setter writes the cell,
// the next `draw` reads it), effects are collected and run by the test, and the two components the test needs a
// handle on report their callbacks. Everything else is the real screen, rendered to markup.
import { beforeEach, describe, expect, it, vi } from "vitest";
import { catalogues, esc, html, ID } from "../test-support/businesses";
import type { InterviewEvent, InterviewTurn } from "../setup/state";
import type { OnboardingSession, OnboardingStatus } from "../setup/view";
import type { SourceView } from "../sources/view";

const world = vi.hoisted(() => ({
  cells: [] as unknown[],
  at: 0,
  effects: [] as (() => unknown)[],
  dispatch: null as null | ((action: unknown) => void),
  reducer: null as null | ((state: unknown, action: unknown) => unknown),
  onAnswer: null as null | (() => void),
  onSubmit: null as null | (() => void),
  answer: null as null | { onSend: (text: string) => void; onFree: () => void },
  focus: vi.fn(),
  onSources: null as null | ((sources: unknown[]) => void),
  onEnded: null as null | ((source: unknown) => void),
  onContinue: null as null | (() => void),
  watched: 0,
  // The upload of this tab, as the uploader holds it, and the "try again" the screen was given for it.
  upload: null as unknown,
  retried: vi.fn(),
  onRetry: null as null | (() => void),
}));

vi.mock("react", async (original) => {
  const real = await original<typeof import("react")>();
  return {
    ...real,
    useState: (init: unknown) => {
      const i = world.at++;
      if (!(i in world.cells)) {
        world.cells[i] = typeof init === "function" ? (init as () => unknown)() : init;
      }
      const set = (value: unknown) => {
        world.cells[i] =
          typeof value === "function"
            ? (value as (before: unknown) => unknown)(world.cells[i])
            : value;
      };
      return [world.cells[i], set];
    },
    useReducer: (
      reducer: (state: unknown, action: unknown) => unknown,
      arg: unknown,
      init: (arg: unknown) => unknown,
    ) => {
      const i = world.at++;
      if (!(i in world.cells)) world.cells[i] = init(arg);
      const dispatch = (action: unknown) => {
        world.cells[i] = reducer(world.cells[i], action);
      };
      // The screen's own reducer is the one the tests drive; the answer panel has another one inside it.
      if (reducer.name !== "answerReduce") {
        world.reducer = reducer;
        world.dispatch = dispatch;
      }
      return [world.cells[i], dispatch];
    },
    useEffect: (effect: () => unknown) => void world.effects.push(effect),
    // The server snapshot is what a static render reads; the test stands where the browser does.
    useSyncExternalStore: (_subscribe: unknown, get: () => unknown) => get(),
  };
});
vi.mock("../sources/upload", async (original) => ({
  ...(await original<typeof import("../sources/upload")>()),
  uploader: {
    get: () => world.upload,
    subscribe: () => () => undefined,
    retry: world.retried,
    start: vi.fn(),
    dismiss: vi.fn(),
  },
}));
vi.mock("./sources-panel", async (original) => {
  const real = await original<typeof import("./sources-panel")>();
  return {
    ...real,
    UploadStatus: (props: Parameters<typeof real.UploadStatus>[0]) => {
      world.onRetry = props.onRetry;
      return real.UploadStatus(props);
    },
  };
});
vi.mock("../setup/actions", () => ({
  readSetupAction: vi.fn(),
  startSetupAction: vi.fn(),
  moveChapterAction: vi.fn(),
  chooseSourcesAction: vi.fn(),
  skipAction: vi.fn(),
  undoRecordedAction: vi.fn(),
}));
vi.mock("../sources/actions", () => ({ readSourcesAction: vi.fn() }));
vi.mock("../chat/flow", async (original) => ({
  ...(await original<typeof import("../chat/flow")>()),
  followChat: vi.fn(),
  sendMessage: vi.fn(),
}));
vi.mock("../sources/watch", () => ({
  watchSources: vi.fn(
    (watch: { onSources: (sources: unknown[]) => void; onEnded: (source: unknown) => void }) => {
      world.onSources = watch.onSources;
      world.onEnded = watch.onEnded;
      world.watched += 1;
      return () => undefined;
    },
  ),
}));
vi.mock("./setup-chapter", async (original) => {
  const real = await original<typeof import("./setup-chapter")>();
  return {
    ...real,
    WaitCard: (props: Parameters<typeof real.WaitCard>[0]) => {
      world.onAnswer = props.onAnswer;
      return real.WaitCard(props);
    },
    EndCard: (props: Parameters<typeof real.EndCard>[0]) => {
      world.onContinue = props.onContinue;
      return real.EndCard(props);
    },
  };
});

// The answer panel and the composer report what the screen gave them: the panel's two callbacks, and the composer's
// text box, which here is a stand-in with a `focus` spy (there is no DOM).
vi.mock("./setup-answer", async (original) => {
  const real = await original<typeof import("./setup-answer")>();
  return {
    ...real,
    SetupAnswer: (props: Parameters<typeof real.SetupAnswer>[0]) => {
      world.answer = props;
      return real.SetupAnswer(props);
    },
  };
});
vi.mock("./chat-parts", async (original) => {
  const real = await original<typeof import("./chat-parts")>();
  return {
    ...real,
    ChatComposer: (props: Parameters<typeof real.ChatComposer>[0]) => {
      (props.inputRef as { current: unknown }).current = { focus: world.focus };
      world.onSubmit = props.onSubmit;
      return real.ChatComposer(props);
    },
  };
});
import { createTranslator } from "next-intl";
import { sendMessage } from "../chat/flow";
import { moveChapterAction, readSetupAction, type SetupRead } from "../setup/actions";

import { SetupScreen, type SetupScreenProps } from "./setup-screen";

const session = (over: Partial<OnboardingSession> = {}): OnboardingSession => ({
  state: "discovery",
  chapter: "hours",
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
  groups: [{ group: "hours", done: 1, total: 7 }],
  missing: [
    { id: "hours.sunday", tier: "critical", group: "hours", status: "missing", blocked_by: [] },
  ],
  missing_critical: ["hours.sunday"],
  critical_by_none: [],
  candidates: ["hours.sunday"],
  chapters: [{ chapter: "hours", to_ask: 1, to_ask_critical: 1 }],
  next_chapter: "services",
  previous_chapter: "business",
  focus: null,
  ...over,
});
const source = (over: Partial<SourceView> = {}): SourceView => ({
  id: "55555555-5555-4555-8555-555555555555",
  kind: "website",
  name: "dana-salon.example",
  file_type: null,
  size_bytes: null,
  status: "reading",
  failure_code: null,
  pages: 0,
  characters: 0,
  pages_without_text: 0,
  suggested_count: 0,
  known_count: 0,
  dropped_count: 0,
  over_cap_count: 0,
  rejected_before_count: 0,
  address: "https://dana-salon.example/",
  pages_not_read: 0,
  suggested_kinds: {},
  finished_at: null,
  created_at: "2026-12-06T10:29:00Z",
  updated_at: "2026-12-06T10:29:00Z",
  ...over,
});
const turn = (over: Partial<InterviewTurn> = {}): InterviewTurn => ({
  turn: 1,
  owner_text: "פתוחים בראשון עד חמישי",
  state: "replied",
  reply: "ובשישי?",
  asked: "hours.friday",
  changes: [],
  nones: [],
  suggestions: 0,
  suggestions_later: false,
  refused: 0,
  left_out: [],
  ...over,
});
// The "one" form of an ICU plural message, with its trailing full stop.
const one = (message: string) => /one \{(.*?)\}/.exec(message)![1]!;
const QUESTION = { requirement: "hours.sunday", text: null };

function props(over: Partial<SetupScreenProps> = {}): SetupScreenProps {
  return {
    businessId: ID,
    writes: true,
    publishes: true,
    session: session(),
    readiness: readiness(),
    turns: [],
    question: QUESTION,
    moves: [],
    waiting: 0,
    sources: [],
    timeZone: "Asia/Jerusalem",
    live: null,
    website: "",
    ...over,
  };
}

// What a read of the setup gives after the page was opened.
const fresh = (over: Partial<Extract<SetupRead, { status: "ok" }>> = {}) =>
  ({
    status: "ok",
    session: session(),
    readiness: readiness(),
    turns: [],
    running: false,
    question: null,
    moves: [],
    waiting: 3,
    ...over,
  }) as Extract<SetupRead, { status: "ok" }>;
// The calls behind a click or a poll are answered, and their `then`s have run.
const settle = () => new Promise((done) => setTimeout(done, 0));

// One page load: the cells start empty.
function open() {
  world.cells = [];
  world.watched = 0;
  world.onAnswer = null;
  world.answer = null;
  world.upload = null;
  world.onRetry = null;
  world.retried.mockClear();
  world.focus.mockClear();
  vi.mocked(sendMessage)
    .mockReset()
    .mockResolvedValue(undefined as never);
}

// Renders twice, as React does when a render sets state (the second sees what the first set), and runs the effects.
function draw(locale: "he" | "en", over: Partial<SetupScreenProps> = {}) {
  let out = "";
  for (let pass = 0; pass < 2; pass += 1) {
    world.at = 0;
    world.effects.length = 0;
    out = html(locale, <SetupScreen {...props(over)} />);
  }
  for (const effect of [...world.effects]) effect();
  return out;
}
const status = (out: string) =>
  [...out.matchAll(/<div role="status" class="sr-only">(.*?)<\/div>/gs)].map((one) => one[1]!);
const disabled = (attrs: string) => /\sdisabled(=|\s|$)/.test(attrs);
const allButtons = (out: string) =>
  [...out.matchAll(/<button([^>]*)>(.*?)<\/button>/gs)].map((b) => ({
    attrs: b[1]!,
    words: b[2]!.replace(/<[^>]*>/g, ""),
  }));

beforeEach(() => {
  open();
  world.effects.length = 0;
});

describe.each(["he", "en"] as const)("the setup screen over time, in %s", (locale) => {
  const m = catalogues[locale];
  const s = m.Setup;

  // Q2, criterion 11.
  it("the wait card: 'answer myself' brings the composer; the card goes when the polled reading ends", () => {
    const reading = source();
    const waiting = draw(locale, { sources: [reading] });
    expect(waiting).toContain('data-card="wait"');
    expect(waiting).not.toContain("<textarea");

    // The owner presses "לענות בעצמכם".
    world.onAnswer!();
    const answered = draw(locale, { sources: [reading] });
    expect(answered).not.toContain('data-card="wait"');
    expect(answered).toContain("<textarea");

    // Another page load: the poll (an effect, started because a reading is going on) tells the screen it ended.
    open();
    expect(draw(locale, { sources: [reading] })).toContain('data-card="wait"');
    expect(world.watched).toBeGreaterThan(0);
    world.onSources!([source({ status: "done", finished_at: "2026-12-06T10:30:00Z" })]);
    const finished = draw(locale, { sources: [reading] });
    expect(finished).not.toContain('data-card="wait"');
    expect(finished).toContain("<textarea");
  });

  // Q4 and U1, spec 3.3: one announcement of the count, at stage 2; the question after it, with no second count.
  it("the stage 'recorded' is read once, and the finished turn then says only the question", () => {
    draw(locale);
    world.dispatch!({ type: "send", chat: ID, key: "k1", text: "פתוחים בראשון" });
    expect(status(draw(locale))).toEqual(["", ""]);

    const recorded: InterviewEvent = {
      type: "recorded",
      changes: 2,
      nones: 1,
      suggestions: 0,
      refused: 0,
      confirmations: 0,
    };
    world.dispatch!({ type: "event", chat: ID, key: "k1", event: recorded });
    const stage = s.chapters.stage.recorded.replace(
      /\{count, plural, one \{(.*?)\} other \{(.*?)\}\}/,
      (_, _one: string, other: string) => other.replace("#", "3"),
    );
    const staged = draw(locale);
    expect(status(staged).filter(Boolean)).toEqual([esc(stage)]);
    // Drawn again with nothing new: not read again.
    expect(status(draw(locale)).filter(Boolean)).toEqual([esc(stage)]);

    const ended = turn({
      changes: [
        {
          change_id: "22222222-2222-4222-8222-222222222222",
          kind: "service",
          entry_id: "44444444-4444-4444-8444-444444444444",
          after: { name: "תספורת", price_kind: "fixed", price_amount: "120.00" },
          quote: "תספורת 120",
          undone: false,
        },
      ],
      reply: "ובשישי?",
    });
    world.dispatch!({ type: "event", chat: ID, key: "k1", event: { type: "done", turn: ended } });
    const said = status(draw(locale)).filter(Boolean);
    expect(said).toHaveLength(1);
    expect(said[0]).toContain(esc("ובשישי?"));
    // The count is in the stage only: the finished turn does not say "N details recorded" again.
    expect(said[0]).not.toContain(esc(one(s.announce.recorded)));
  });

  it("a stage that confirmed a suggestion says so, in its own words (T235)", () => {
    draw(locale);
    world.dispatch!({ type: "send", chat: ID, key: "k3", text: "כן" });
    world.dispatch!({
      type: "event",
      chat: ID,
      key: "k3",
      event: { type: "recorded", changes: 0, nones: 0, suggestions: 0, refused: 0 },
    });
    expect(status(draw(locale)).filter(Boolean)).toEqual([esc(s.chapters.stage.nothing)]);
    world.dispatch!({
      type: "event",
      chat: ID,
      key: "k3",
      event: {
        type: "recorded",
        changes: 0,
        nones: 0,
        suggestions: 0,
        suggestions_later: false,
        refused: 0,
        left_out: [],
        confirmations: 1,
      },
    });
    expect(status(draw(locale)).filter(Boolean)).toEqual([esc(s.chapters.stage.confirmed)]);
  });

  it("a stage that found nothing says so, in its own words", () => {
    draw(locale);
    world.dispatch!({ type: "send", chat: ID, key: "k2", text: "שלום" });
    world.dispatch!({
      type: "event",
      chat: ID,
      key: "k2",
      event: {
        type: "recorded",
        changes: 0,
        nones: 0,
        suggestions: 0,
        suggestions_later: false,
        refused: 0,
        left_out: [],
        confirmations: 0,
      },
    });
    expect(status(draw(locale)).filter(Boolean)).toEqual([esc(s.chapters.stage.nothing)]);
  });

  it("a turn that ended while the page was away keeps its count in the announcement", () => {
    const running = turn({ state: "running", reply: null, asked: null });
    draw(locale, { turns: [running] });
    const ended = turn({
      nones: [
        {
          id: "33333333-3333-4333-8333-333333333333",
          kind: "location",
          field: "website",
          entry_id: null,
          quote: "אין לנו אתר",
          undone: false,
        },
      ],
    });
    world.dispatch!({ type: "read", chat: ID, key: null, turns: [ended] });
    const said = status(draw(locale, { turns: [running] })).filter(Boolean);
    expect(said).toHaveLength(1);
    expect(said[0]).toContain(
      esc(
        s.announce.recorded
          .replace(/\{.*\}/, "")
          .trim()
          .split(" ")[0]!,
      ),
    );
  });

  // Q6, spec 3.6: while a turn runs, the ways on are disabled (shown, not hidden).
  it("while a turn runs 'ממשיכים' (under a put-off question) and the way back are disabled", () => {
    const later = {
      session: session({ chapter: "later", skipped: ["hours.sunday"] }),
      readiness: readiness({ chapters: [{ chapter: "later", to_ask: 1, to_ask_critical: 0 }] }),
    };
    const idle = allButtons(draw(locale, later));
    expect(idle.map((b) => b.words)).toContain(s.chapters.end.continue);
    expect(disabled(idle.find((b) => b.words === s.chapters.end.continue)!.attrs)).toBe(false);
    world.dispatch!({ type: "send", chat: ID, key: "k3", text: "שלום" });
    const busy = allButtons(draw(locale, later));
    const found = busy.filter(
      (b) => b.words === s.chapters.end.continue || b.words === s.chapters.back,
    );
    expect(found.map((b) => b.words).sort()).toEqual(
      [s.chapters.back, s.chapters.end.continue].sort(),
    );
    for (const button of found) expect(disabled(button.attrs)).toBe(true);
  });

  it("the optional card's two buttons are disabled while a turn runs", () => {
    const useful = {
      readiness: readiness({
        missing: [
          { id: "hours.monday", tier: "useful", group: "hours", status: "missing", blocked_by: [] },
        ],
        missing_critical: [],
        chapters: [{ chapter: "hours", to_ask: 1, to_ask_critical: 0 }],
      }),
      question: { requirement: "hours.monday", text: null },
    };
    const idle = allButtons(draw(locale, useful));
    expect(idle.map((b) => b.words)).toEqual(
      expect.arrayContaining([s.chapters.end.answer, s.chapters.end.continue]),
    );
    world.dispatch!({ type: "send", chat: ID, key: "k4", text: "שלום" });
    const busy = allButtons(draw(locale, useful)).filter(
      (b) => b.words === s.chapters.end.answer || b.words === s.chapters.end.continue,
    );
    expect(busy).toHaveLength(2);
    for (const button of busy) expect(disabled(button.attrs)).toBe(true);
  });

  it("once live, a message sent beside the optional or the wait card leaves the card (T370)", () => {
    const live = { version: 1, created_at: "2026-12-06T09:00:00Z" };
    const optional: Partial<SetupScreenProps> = {
      live,
      readiness: readiness({
        missing: [
          { id: "hours.monday", tier: "useful", group: "hours", status: "missing", blocked_by: [] },
        ],
        missing_critical: [],
        chapters: [{ chapter: "hours", to_ask: 1, to_ask_critical: 0 }],
      }),
      question: { requirement: "hours.monday", text: null },
    };
    const cards: [string, Partial<SetupScreenProps>][] = [
      ["optional", optional],
      ["wait", { live, sources: [source()] }],
    ];
    for (const [card, over] of cards) {
      open();
      expect(draw(locale, over)).toContain(`data-card="${card}"`);
      world.dispatch!({ type: "type", text: "תודה רבה" });
      draw(locale, over);
      world.onSubmit!();
      const out = draw(locale, over);
      expect(out).not.toContain(`data-card="${card}"`);
      expect(allButtons(out).map((b) => b.words)).toContain(s.skip);
    }
  });

  // T345: the number of suggestions that wait is read with the setup, not once with the page.
  describe("an upload of this tab, on a step other than the sources", () => {
    const d = catalogues[locale].Documents;
    const row = (over: Partial<SourceView> = {}) =>
      source({ kind: "file", name: "prices.pdf", address: null, status: "uploading", ...over });
    const words = (message: string) =>
      esc(message.replace(/<\/?(file|link)>/g, "").split("{name}")[0]!);

    it("lost: why, and a way to try it again", () => {
      world.upload = { phase: "interrupted", name: "prices.pdf", why: "lost", source: row() };
      const out = draw(locale, { sources: [row()] });
      expect(out).toMatch(/<p role="alert"[^>]*>(?:(?!<\/p>).)*prices\.pdf/);
      expect(out).toContain(words(d.interrupted.lost));
      expect(out).toContain(`>${esc(d.tryUpload)}</button>`);
      world.onRetry!();
      expect(world.retried).toHaveBeenCalledWith(ID);
    });

    it("signed out: the list is not asked, which would leave for the sign-in page and take the words along", () => {
      world.upload = { phase: "interrupted", name: "prices.pdf", why: "lost", source: row() };
      draw(locale, { sources: [row()] });
      expect(world.watched).toBeGreaterThan(0);
      open();
      world.upload = { phase: "interrupted", name: "prices.pdf", why: "signedOut", source: row() };
      const out = draw(locale, { sources: [row()] });
      expect(out).toContain(words(d.interrupted.signedOut));
      expect(world.watched).toBe(0);
    });

    it("refused: why, with nothing to try again", () => {
      world.upload = { phase: "refused", name: "prices.pdf", code: "upload_limit", source: null };
      const out = draw(locale);
      expect(out).toContain(esc(d.refusal.uploadLimit.replace("{count}", "50")));
      expect(out).not.toContain(`>${esc(d.tryUpload)}</button>`);
    });

    it("on its way: how far it got; once its reading has ended, nothing", () => {
      world.upload = { phase: "sending", name: "prices.pdf", percent: 40, source: row() };
      expect(draw(locale, { sources: [row()] })).toContain('aria-valuenow="40"');
      open();
      world.upload = { phase: "done", name: "prices.pdf", source: row({ status: "queued" }) };
      expect(draw(locale, { sources: [row({ status: "done" })] })).not.toContain("data-upload");
      open();
      expect(draw(locale)).not.toContain("data-upload");
    });
  });

  describe("the waiting count", () => {
    const t = createTranslator({ locale, messages: m });
    const inReview = session({ state: "review", chapter: "review", has_sources: true });
    const read = source({ status: "done", finished_at: "2026-12-06T10:30:00Z" });
    const cardSays = (count: number) => esc(t("Setup.stepText.review", { count }));
    const recapOf = (out: string) =>
      /data-recap="sources">.*?<p[^>]*>(.*?)<\/p>/s.exec(out)![1]!.replace(/<[^>]*>/g, "");
    const recapSays = (waiting: number) =>
      esc(t("Setup.chapters.recap.sources", { n: 1, waiting }));
    // The policies chapter with nothing left: its end card is the way into "review".
    const leaving = {
      session: session({ chapter: "policies", has_sources: true }),
      question: null,
      sources: [read],
    };
    async function moveOn(over: Partial<SetupScreenProps>) {
      vi.mocked(moveChapterAction).mockResolvedValue({ status: "ok", session: inReview });
      draw(locale, over);
      world.onContinue!();
      await settle();
      return draw(locale, over);
    }

    it("'continue' into review shows what waits now, on the card and on the sources line", async () => {
      vi.mocked(readSetupAction).mockResolvedValue(fresh({ session: inReview }));
      expect(recapOf(draw(locale, leaving))).toContain(recapSays(0));
      const out = await moveOn(leaving);
      expect(out).toContain(cardSays(3));
      expect(out).not.toContain(cardSays(0));
      expect(recapOf(out)).toContain(recapSays(3));
    });

    it("a reading that ends while review is open reads the count again", async () => {
      const reading = { session: inReview, question: null, sources: [source()] };
      vi.mocked(readSetupAction).mockResolvedValue(fresh({ session: inReview }));
      expect(draw(locale, reading)).toContain(cardSays(0));
      world.onEnded!(read);
      world.onSources!([read]);
      await settle();
      const out = draw(locale, reading);
      expect(out).toContain(cardSays(3));
      expect(recapOf(out)).toContain(recapSays(3));
    });

    it("that read changes the count only: the open question stays", async () => {
      const asking = { session: session({ has_sources: true }), sources: [source()] };
      vi.mocked(readSetupAction).mockResolvedValue(
        fresh({ question: { requirement: "hours.monday", text: "ובשני?" } }),
      );
      draw(locale, asking);
      world.onAnswer!();
      draw(locale, asking);
      world.onEnded!(read);
      world.onSources!([read]);
      await settle();
      const out = draw(locale, asking);
      expect(recapOf(out)).toContain(recapSays(3));
      expect(out).toContain(esc(m.Catalog.hours.sunday.hint));
      expect(out).not.toContain("ובשני?");
    });

    const unknown = (out: string) => {
      for (const count of [0, 3]) expect(out).not.toContain(cardSays(count));
      expect(recapOf(out)).toContain(esc(t("Setup.chapters.recap.sourcesOnly", { n: 1 })));
      expect(recapOf(out)).not.toMatch(/[03]/);
    };

    it.each([
      ["an error", () => Promise.resolve({ status: "error" } as const)],
      ["a lost call", () => Promise.reject(new Error("offline"))],
    ])("a reading that ends, then %s: the old count is not kept", async (_name, answer) => {
      const reading = { session: inReview, question: null, sources: [source()] };
      vi.mocked(readSetupAction).mockImplementation(answer);
      expect(draw(locale, reading)).toContain(cardSays(0));
      world.onEnded!(read);
      world.onSources!([read]);
      await settle();
      unknown(draw(locale, reading));
    });

    it("a count that cannot be read is no number, never 'none waiting'; the setup still works", async () => {
      vi.mocked(readSetupAction).mockResolvedValue(fresh({ session: inReview, waiting: null }));
      const out = await moveOn(leaving);
      unknown(out);
      expect(out).toContain(m.Setup.stepText.reviewLink);
    });

    it("a move after which nothing could be read does not keep the old number", async () => {
      vi.mocked(readSetupAction).mockRejectedValue(new Error("offline"));
      unknown(await moveOn(leaving));
    });

    it("a viewer keeps no count, whatever a read says", async () => {
      const viewer = { session: inReview, question: null, sources: [source()], writes: false };
      vi.mocked(readSetupAction).mockResolvedValue(fresh({ session: inReview }));
      draw(locale, { ...viewer, waiting: null });
      world.onEnded!(read);
      world.onSources!([read]);
      await settle();
      unknown(draw(locale, { ...viewer, waiting: null }));
    });
  });

  // T225 criterion 10: the answer panel under the open question.
  describe("the answer panel", () => {
    const WEEK = {
      kind: "week" as const,
      options: [],
      extra_options: [],
      week: [{ weekday: 0, state: "open" as const, opens_at: "09:00", closes_at: "19:00" }],
    };
    const asking = { question: { requirement: "hours.sunday", text: null, panel: WEEK } };
    const PANEL = 'data-testid="answer-panel"';

    it("is drawn under the open question, once, and not before the question", () => {
      const out = draw(locale, asking);
      expect(out.split(PANEL)).toHaveLength(2);
      expect(out.indexOf(m.Catalog.hours.sunday.hint)).toBeLessThan(out.indexOf(PANEL));
      // The question's panel is its legend's name: the catalog's hint, for a question with no words of the model's.
      expect(out).toContain(`<legend class="sr-only">${esc(m.Catalog.hours.sunday.hint)}</legend>`);
    });

    it("is drawn under the last turn's own question when that is the open one, once", () => {
      const last = turn({ asked: "hours.sunday", reply: "מה שעות הפתיחה?" });
      const out = draw(locale, {
        turns: [last],
        moves: [{ at: "2026-12-06T10:00:00Z", chapter: "hours" }],
        question: { requirement: "hours.sunday", text: "מה שעות הפתיחה?", panel: WEEK },
      });
      expect(out.split(PANEL)).toHaveLength(2);
      expect(out.indexOf("מה שעות הפתיחה?")).toBeLessThan(out.indexOf(PANEL));
    });

    it("is not drawn without a panel, for an operator or viewer, or while a turn runs", () => {
      // Each is its own page load: the stand-in for state keeps its cells by position, and a different page has
      // different hooks.
      expect(draw(locale, { question: QUESTION })).not.toContain(PANEL);
      open();
      expect(draw(locale, { ...asking, writes: false })).not.toContain(PANEL);
      open();
      expect(draw(locale, asking)).toContain(PANEL);
      world.dispatch!({ type: "send", chat: ID, key: "p1", text: "שלום" });
      expect(draw(locale, asking)).not.toContain(PANEL);
    });

    it("typing in the composer hides it; the field emptied shows it again, as it was", () => {
      expect(draw(locale, asking)).not.toMatch(/<form hidden/);
      world.dispatch!({ type: "type", text: "ר" });
      expect(draw(locale, asking)).toMatch(/<form hidden=""[^>]*><fieldset data-testid/);
      world.dispatch!({ type: "type", text: "" });
      expect(draw(locale, asking)).not.toMatch(/<form hidden/);
    });

    it("the composer is one row tall while a panel is open, so it does not cover half of it (review UX2)", () => {
      const open = draw(locale, asking);
      expect(open).toContain("flex-row items-center gap-2");
      expect(open).not.toContain("flex-col items-stretch");
      expect(open).toContain(`placeholder="${m.Setup.answer.free}"`);
      expect(open).not.toContain(esc(m.Setup.composerPlaceholder));
    });

    it("'or type your own' gives the cursor to the composer", () => {
      draw(locale, asking);
      world.focus.mockClear();
      world.answer!.onFree();
      expect(world.focus).toHaveBeenCalledOnce();
    });

    it("sends its sentence through the composer's own send, as plain text", () => {
      draw(locale, asking);
      world.focus.mockClear();
      world.answer!.onSend("ראשון עד שבת 10:00 עד 20:00");
      // A tap is not typing: the composer is not given the cursor (a phone would open its keyboard; review UX3).
      expect(world.focus).not.toHaveBeenCalled();
      expect(sendMessage).toHaveBeenCalledOnce();
      expect(vi.mocked(sendMessage).mock.calls[0]![1]).toMatchObject({
        chat: ID,
        text: "ראשון עד שבת 10:00 עד 20:00",
      });
    });

    it("sends the newest turn it shows as after_turn, and none before the first turn (T235)", () => {
      draw(locale, { ...asking, turns: [turn({ turn: 3 }), turn({ turn: 4 })] });
      world.answer!.onSend("ראשון עד שבת 10:00 עד 20:00");
      expect(vi.mocked(sendMessage).mock.calls[0]![1]).toMatchObject({ afterTurn: 4 });
      open();
      draw(locale, asking);
      world.answer!.onSend("ראשון עד שבת 10:00 עד 20:00");
      expect(vi.mocked(sendMessage).mock.calls[0]![1]).not.toHaveProperty("afterTurn");
    });

    it("once sent the panel is gone; refused, the sentence is back in the composer and the panel waits", () => {
      const sentence = "ראשון עד שבת 10:00 עד 20:00";
      draw(locale, asking);
      world.dispatch!({ type: "send", chat: ID, key: "p2", text: sentence });
      expect(draw(locale, asking)).not.toContain(PANEL);
      world.dispatch!({
        type: "refused",
        chat: ID,
        key: "p2",
        refusal: "unavailable",
        reuse: true,
      });
      const refused = draw(locale, asking);
      expect(refused).toContain(`>${sentence}</textarea>`);
      expect(refused).toMatch(/<form hidden=""/);
    });
  });
});
