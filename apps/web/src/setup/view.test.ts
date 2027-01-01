import { describe, expect, it } from "vitest";
import type { InterviewTurn } from "./state";
import type { SourceView } from "../sources/view";
import {
  alwaysOpen,
  chatItems,
  CHAPTER_DONE,
  chapterAt,
  chapterItems,
  chapterOfTurns,
  chapterProgress,
  isOffer,
  offerParts,
  chapterToAsk,
  endsAfterReply,
  completeMove,
  optionalOf,
  missingInOrder,
  settingsAnchor,
  setupCard,
  toComplete,
  changesOf,
  closingLine,
  nextStep,
  openBubble,
  questionAfter,
  questionHidden,
  redrawnOnLoad,
  questionOf,
  skippable,
  sourcesAnswer,
  STEPS,
  type OnboardingSession,
} from "./view";

const session = (over: Partial<OnboardingSession> = {}): OnboardingSession => ({
  state: "discovery",
  started_at: "2026-12-06T10:00:00Z",
  chapter: "business",
  has_sources: false,
  skipped: [],
  passed: [],
  ...over,
});
const turn = (over: Partial<InterviewTurn> = {}): InterviewTurn => ({
  turn: 1,
  owner_text: "אנחנו בחולון",
  state: "replied",
  reply: "מה מספר הטלפון?",
  asked: "location.phone",
  changes: [],
  nones: [],
  suggestions: 0,
  suggestions_later: false,
  refused: 0,
  left_out: [],
  ...over,
});
const CHANGE = "11111111-1111-4111-8111-111111111111";

describe("the states", () => {
  it("are the plan's four, sources first; next is one forward, none past the ends or before the start", () => {
    expect(STEPS).toEqual(["sources", "discovery", "review", "ready"]);
    expect(nextStep("sources")).toBe("discovery");
    expect(nextStep("review")).toBe("ready");
    expect(nextStep("ready")).toBeNull();
    expect(nextStep("created")).toBeNull();
  });
});

describe("the line under an answer no reply follows (T370)", () => {
  const change = (undone: boolean) => ({
    change_id: CHANGE,
    kind: "service" as const,
    entry_id: null,
    after: null,
    quote: null,
    undone,
  });
  const ended = (over: Partial<InterviewTurn>) =>
    turn({ reply: null, asked: null, fallback: CHAPTER_DONE, at: "2027-01-01T10:00:00Z", ...over });

  it("is what the rows say: recorded, waiting, nothing; none for an undone one or a question", () => {
    expect(closingLine(ended({ changes: [change(false)], suggestions: 1 }), null, true)).toBe(
      "recorded",
    );
    expect(closingLine(ended({ changes: [change(false)] }), null, false)).toBe("ownerPublishes");
    expect(closingLine(ended({ suggestions: 1 }), null, true)).toBe("waiting");
    expect(closingLine(ended({ suggestions: 1, suggestions_later: true }), null, true)).toBe(
      "waitingLater",
    );
    expect(closingLine(ended({ refused: 1 }), null, true)).toBe("nothing");
    expect(closingLine(ended({ changes: [change(true)] }), null, true)).toBeNull();
    expect(closingLine(turn(), null, true)).toBeNull();
  });

  it("says 'after the publish' only for what came after the live version", () => {
    const at = (created_at: string) =>
      closingLine(ended({ changes: [change(false)] }), { version: 1, created_at }, true);
    expect(at("2027-01-01T09:00:00Z")).toBe("recorded");
    expect(at("2027-01-01T11:00:00Z")).toBe("published");
  });

  it("the box: the last two chapters always, the others but the sources once live", () => {
    const live = { version: 1, created_at: "2027-01-01T09:00:00Z" };
    const open = (from: typeof live | null) =>
      (["sources", "business", "later", "review", "ready"] as const).filter((one) =>
        alwaysOpen(one, from),
      );
    expect(open(null)).toEqual(["review", "ready"]);
    expect(open(live)).toEqual(["business", "later", "review", "ready"]);
  });
});

describe("an offer (T235)", () => {
  const OFFER = "יש פרט אחד שמחכה לאישור שלכם:\nפן: מחיר 130 ₪ (מהאתר). לאשר?";

  it("is a reply that asks nothing and ends with a question mark, nothing else", () => {
    expect(isOffer(turn({ reply: OFFER, asked: null }))).toBe(true);
    expect(isOffer(turn({ reply: OFFER, asked: "location.phone" }))).toBe(false);
    expect(isOffer(turn({ reply: "בבקשה.", asked: null }))).toBe(false);
    expect(isOffer(turn({ reply: null, asked: null, fallback: "two_questions" }))).toBe(false);
    expect(isOffer(turn({ reply: OFFER, asked: null, state: "failed" }))).toBe(false);
    expect(isOffer(undefined)).toBe(false);
  });

  it("splits into the lead-in and code's line, which is the last line", () => {
    expect(offerParts(OFFER)).toEqual({
      lead: "יש פרט אחד שמחכה לאישור שלכם:",
      line: "פן: מחיר 130 ₪ (מהאתר). לאשר?",
    });
    expect(offerParts("פן: מחיר 130 ₪. לאשר?")).toEqual({
      lead: "",
      line: "פן: מחיר 130 ₪. לאשר?",
    });
  });
});

describe("the question under a turn", () => {
  it("is the stored words; the catalog's hint when the words were not kept; nothing left; none for a failure", () => {
    expect(questionOf(turn())).toEqual({ kind: "text", text: "מה מספר הטלפון?" });
    expect(questionOf(turn({ reply: null, fallback: "claims_a_record" }))).toEqual({
      kind: "hint",
      requirement: "location.phone",
    });
    expect(questionOf(turn({ reply: null, asked: null }))).toEqual({ kind: "nothingLeft" });
    expect(questionOf(turn({ state: "failed", reply: null, failure_code: "model_timeout" }))).toBe(
      null,
    );
    expect(questionOf(turn({ state: "running", reply: null }))).toBe(null);
  });

  it("is none for a chapter with nothing left (no model was asked): the chapter's end card says it", () => {
    expect(questionOf(turn({ reply: null, asked: null, fallback: CHAPTER_DONE }))).toBeNull();
  });
});

describe("the open question", () => {
  const phone = { requirement: "location.phone", text: "מה מספר הטלפון?" };

  it("is drawn at the bottom unless it is the last turn's own question", () => {
    expect(openBubble([], { requirement: "location.city", text: null })).toEqual({
      requirement: "location.city",
      text: null,
    });
    expect(openBubble([turn()], phone)).toBeNull();
    // After "not now" or a move the server asks another thing in the catalog's words: drawn.
    expect(openBubble([turn()], { requirement: "location.street", text: null })).not.toBeNull();
    // The same thing after a move away and back: the stored words stand, never asked twice in a row.
    expect(openBubble([turn()], { requirement: "location.phone", text: null })).toBeNull();
    // A reply that fell back shows the hint itself.
    expect(
      openBubble([turn({ reply: null, fallback: "two_questions" })], {
        requirement: "location.phone",
        text: null,
      }),
    ).toBeNull();
  });

  it("after a failed turn is the question it was answering, drawn again under it; none while a turn runs", () => {
    expect(openBubble([turn(), turn({ turn: 2, state: "failed", reply: null })], phone)).toEqual(
      phone,
    );
    expect(openBubble([turn({ state: "running", reply: null })], phone)).toBeNull();
    expect(openBubble([turn()], null)).toBeNull();
  });

  it("when a turn has just ended is the turn's own until the server's is read", () => {
    expect(questionAfter(turn(), null)).toEqual(phone);
    expect(questionAfter(turn({ reply: null, asked: null }), phone)).toBeNull();
    expect(questionAfter(turn({ state: "failed", reply: null }), phone)).toBe(phone);
  });

  it("a no-question reply keeps the open question and shows no bubble under the answer", () => {
    const thanks = turn({ reply: "בבקשה.", asked: null });
    expect(questionAfter(thanks, phone)).toBe(phone);
    expect(questionAfter(thanks, null)).toBeNull();
    expect(openBubble([turn(), thanks], phone)).toBeNull();
    // The answer is the agent's text under the turn, as any reply.
    expect(questionOf(thanks)).toEqual({ kind: "text", text: "בבקשה." });
    // What is not a no-question reply is read as before: a chapter's end, nothing said, a refused reply, a failure.
    expect(
      questionAfter(turn({ reply: null, asked: null, fallback: CHAPTER_DONE }), phone),
    ).toBeNull();
    expect(questionAfter(turn({ reply: null, asked: null }), phone)).toBeNull();
    expect(openBubble([thanks, turn({ turn: 2, state: "failed", reply: null })], phone)).toEqual(
      phone,
    );
  });

  it("after a reply that asks nothing is drawn again once the owner moves the setup or starts it, never by itself", () => {
    const thanks = turn({ reply: "בבקשה.", asked: null, at: "2026-12-12T10:00:00Z" });
    const city = { requirement: "location.city", text: null };
    // No move: hidden, whatever the question (it is what the owner has not been asked).
    expect(openBubble([thanks], phone)).toBeNull();
    expect(openBubble([thanks], city)).toBeNull();
    // A move (or a skip after one) made the server's question a new one: the screen passes it as redrawn.
    expect(openBubble([thanks], city, "location.city")).toEqual(city);
    expect(openBubble([thanks], phone, "location.city")).toBeNull();
    // A reply that asks something is read as before, whatever `redrawn` says.
    expect(openBubble([turn()], phone, "location.phone")).toBeNull();
  });

  it("is not offered to put off, nor as a panel, while it is hidden", () => {
    const thanks = turn({ reply: "בבקשה.", asked: null });
    expect(questionHidden([thanks], phone)).toBe(true);
    expect(questionHidden([thanks], phone, "location.phone")).toBe(false);
    expect(questionHidden([turn()], phone)).toBe(false);
    expect(questionHidden([thanks, turn({ turn: 2, state: "failed", reply: null })], phone)).toBe(
      false,
    );
    expect(questionHidden([thanks], null)).toBe(false);
    expect(questionHidden([], phone)).toBe(false);
  });

  it("a page opened after a move that followed a reply that asked nothing draws the question", () => {
    const thanks = turn({ reply: "בבקשה.", asked: null, at: "2026-12-12T10:00:00Z" });
    const move = (at: string) => ({ at, chapter: "services" as const });
    expect(redrawnOnLoad([thanks], [move("2026-12-12T10:05:00Z")], phone)).toBe("location.phone");
    expect(redrawnOnLoad([thanks], [move("2026-12-12T09:00:00Z")], phone)).toBeNull();
    expect(redrawnOnLoad([thanks], [], phone)).toBeNull();
    expect(redrawnOnLoad([turn()], [move("2026-12-12T10:05:00Z")], phone)).toBeNull();
    expect(redrawnOnLoad([thanks], [move("2026-12-12T10:05:00Z")], null)).toBeNull();
  });

  // T237 (v2, R4): the chapter's last answer got a reply that asks nothing, and the server has no question left.
  it("a chapter's end after a reply that asked nothing is told from the data: the end card keeps the composer", () => {
    const answered = turn({ reply: "נרשם: העיר חולון.", asked: null, at: "2026-12-12T10:00:00Z" });
    const move = (at: string) => ({ at, chapter: "hours" as const });
    expect(endsAfterReply([turn(), answered], [])).toBe(true);
    // a reload after other messages in the same chapter: still the newest reply that decides
    expect(endsAfterReply([answered], [move("2026-12-12T09:00:00Z")])).toBe(true);
    // v1's chapter end (`chapter_done`, no text) has no composer, as today
    expect(endsAfterReply([turn({ reply: null, asked: null, fallback: CHAPTER_DONE })], [])).toBe(
      false,
    );
    // a reply that asks, a refused reply, a failure, no turn at all
    expect(endsAfterReply([turn()], [])).toBe(false);
    expect(endsAfterReply([turn({ reply: null, fallback: "ungrounded" })], [])).toBe(false);
    expect(endsAfterReply([answered, turn({ turn: 2, state: "failed", reply: null })], [])).toBe(
      false,
    );
    expect(endsAfterReply([], [])).toBe(false);
    // the owner moved the setup after it ("ממשיכים", "לפרק הקודם"): that chapter's own card, not this reply's
    expect(endsAfterReply([answered], [move("2026-12-12T10:05:00Z")])).toBe(false);
    // a follow-up asked where nothing else is left (T364): the box stays, so it can be answered
    const followUp = turn({ reply: null, asked: "clarify.date", fallback: "follow_up" });
    expect(endsAfterReply([followUp], [])).toBe(true);
    // a turn made up in memory has no time: it is the newest
    expect(endsAfterReply([{ ...answered, at: null }], [move("2026-12-12T10:05:00Z")])).toBe(true);
  });

  it("a question of another chapter is the open question as any: its bubble is drawn, it may be put off", () => {
    const friday = { requirement: "hours.friday", text: "מה שעות הפתיחה ביום שישי?" };
    const asking = turn({ asked: "hours.friday", reply: friday.text });
    expect(openBubble([asking], friday)).toBeNull(); // the reply's own question, shown above
    expect(openBubble([turn({ asked: null, reply: "בבקשה." }), asking], friday)).toBeNull();
    expect(openBubble([turn()], friday)).toEqual(friday); // after a move or a "לא עכשיו"
    expect(questionHidden([asking], friday)).toBe(false);
    expect(skippable(friday.requirement, session())).toBe(true);
  });

  it("may be put off once", () => {
    expect(skippable("location.phone", session({ skipped: ["location.phone"] }))).toBe(false);
    expect(skippable("location.street", session())).toBe(true);
    expect(skippable(null, session())).toBe(false);
    expect(skippable("clarify.date", session())).toBe(false); // no requirement: never put off (T364)
  });
});

describe("what a turn recorded", () => {
  it("is one item per change, a week's days together, from the rows", () => {
    const day = (weekday: string, undone = false) => ({
      change_id: CHANGE,
      kind: "hours" as const,
      entry_id: null,
      after: { weekday, opens_at: "09:00", closes_at: "19:00" },
      quote: "א׳–ה׳ 9–19",
      undone,
    });
    const echo = changesOf(turn({ changes: [day("sunday"), day("monday", true)] }));
    expect(echo).toHaveLength(1);
    expect(echo[0]!.entries).toHaveLength(2);
    expect(echo[0]!.quotes).toEqual(["א׳–ה׳ 9–19"]);
    expect(echo[0]!.undone).toBe(true);
  });
});

describe("where a setting is set", () => {
  it("each has its card on the receptionist's screen; an unknown one goes to the page top", () => {
    expect(settingsAnchor("preferences.handoff_rules")).toBe("receptionist-boundaries");
    expect(settingsAnchor("preferences.greeting")).toBe("receptionist-greeting");
    expect(settingsAnchor("preferences.tone")).toBe("receptionist-speech");
    expect(settingsAnchor("preferences.other")).toBeNull();
  });
});

describe("complete with the setup agent", () => {
  const item = (id: string, status: "missing" | "waiting" = "missing") => ({
    id,
    tier: "critical" as const,
    group: "business",
    status,
    blocked_by: [],
  });
  const status = {
    missing: [item("location.city", "waiting"), item("location.phone"), item("hours.sunday")],
    missing_critical: ["location.city", "location.phone", "hours.sunday"],
  };

  it("goes for the first critical one the agent can ask: not a waiting one, a put-off one last", () => {
    expect(toComplete(status, { skipped: [] })).toBe("location.phone");
    expect(toComplete(status, { skipped: ["location.phone"] })).toBe("hours.sunday");
    expect(toComplete(status, { skipped: ["location.phone", "hours.sunday"] })).toBe(
      "location.phone",
    );
    expect(
      toComplete({ missing: [item("a.b", "waiting")], missing_critical: ["a.b"] }, session()),
    ).toBe(null);
  });

  it("never goes for a setting of the receptionist's screen, even when it is the only one missing", () => {
    const settings = {
      missing: [item("preferences.handoff_rules"), item("preferences.tone")],
      missing_critical: ["preferences.handoff_rules", "preferences.tone"],
    };
    expect(toComplete(settings, { skipped: [] })).toBeNull();
    expect(
      toComplete(
        {
          missing: [...settings.missing, item("location.phone")],
          missing_critical: [...settings.missing_critical, "location.phone"],
        },
        { skipped: [] },
      ),
    ).toBe("location.phone");
  });

  it("moves to the chapter that asks it, with it as the question; nowhere when it is asked here or cannot be", () => {
    const at = (chapter: OnboardingSession["chapter"], over: Partial<OnboardingSession> = {}) =>
      session({ state: "discovery", chapter, ...over });
    expect(completeMove(session({ state: "ready", chapter: "ready" }), "location.phone")).toEqual({
      from_chapter: "ready",
      to_chapter: "business",
      requirement: "location.phone",
    });
    expect(completeMove(at("policies"), "hours.sunday")).toEqual({
      from_chapter: "policies",
      to_chapter: "hours",
      requirement: "hours.sunday",
    });
    // asked in this very chapter and still to ask: nothing to move
    expect(completeMove(at("business"), "location.phone")).toBeNull();
    // put off or passed: the same chapter is opened again with it
    expect(completeMove(at("business", { skipped: ["location.phone"] }), "location.phone")).toEqual(
      {
        from_chapter: "business",
        to_chapter: "business",
        requirement: "location.phone",
      },
    );
    expect(completeMove(at("business", { passed: ["location.email"] }), "location.email")).toEqual({
      from_chapter: "business",
      to_chapter: "business",
      requirement: "location.email",
    });
    // a setting is never asked; the sources step and a setup not started cannot jump
    expect(
      completeMove(session({ state: "ready", chapter: "ready" }), "preferences.tone"),
    ).toBeNull();
    expect(
      completeMove(session({ state: "sources", chapter: "sources" }), "location.phone"),
    ).toBeNull();
    expect(
      completeMove(session({ state: "created", chapter: "sources" }), "location.phone"),
    ).toBeNull();
    expect(completeMove(session({ state: "ready", chapter: "ready" }), null)).toBeNull();
  });
});

describe("still missing", () => {
  it("lists the critical ones first, then the useful ones, each in the API's order", () => {
    const ids = missingInOrder([
      { id: "u1", tier: "useful" },
      { id: "c1", tier: "critical" },
      { id: "u2", tier: "useful" },
      { id: "c2", tier: "critical" },
    ]).map((item) => item.id);
    expect(ids).toEqual(["c1", "c2", "u1", "u2"]);
  });
});

describe("the dashboard's card", () => {
  it("start, continue until READY; at READY publish while nothing was ever published; a reader none", () => {
    expect(setupCard("created", true)).toBe("start");
    expect(setupCard("review", true)).toBe("continue");
    expect(setupCard("ready", true)).toBeNull();
    expect(setupCard("created", false)).toBeNull();
    expect(setupCard("discovery", false)).toBeNull();
  });
});

// --- what the chat shows between the turns (T207) ---

const src = (id: string, over: Partial<SourceView> = {}): SourceView => ({
  id: `00000000-0000-4000-8000-00000000000${id}`,
  kind: "website",
  name: `site${id}.example`,
  file_type: null,
  size_bytes: null,
  status: "done",
  failure_code: null,
  pages: 3,
  characters: 900,
  pages_without_text: 0,
  suggested_count: 1,
  known_count: 0,
  dropped_count: 0,
  over_cap_count: 0,
  rejected_before_count: 0,
  address: `https://site${id}.example/`,
  pages_not_read: 0,
  suggested_kinds: { service: 1 },
  finished_at: "2026-12-06T10:00:00Z",
  created_at: "2026-12-06T09:59:00Z",
  updated_at: "2026-12-06T10:00:00Z",
  ...over,
});
const at = (n: number, over: Partial<InterviewTurn> = {}) =>
  turn({ turn: n, at: `2026-12-06T10:0${n}:00Z`, ...over });
const shape = (items: ReturnType<typeof chatItems>) =>
  items.map((item) => (item.kind === "turn" ? `turn${item.turn.turn}` : item.source.name));

describe("chatItems: a source that ended is a bubble where it ended among the turns", () => {
  it("before the first turn that ended after it, after the last turn when none did", () => {
    const turns = [at(1), at(3)];
    const items = chatItems(turns, [
      src("1", { finished_at: "2026-12-06T10:00:30Z" }), // before turn 1 ended
      src("2", { finished_at: "2026-12-06T10:02:00Z" }), // between the two turns
      src("3", { finished_at: "2026-12-06T10:09:00Z" }), // after both
    ]);
    expect(shape(items)).toEqual([
      "site1.example",
      "turn1",
      "site2.example",
      "turn3",
      "site3.example",
    ]);
  });

  it("many sources at once come oldest first; the turns keep their own order; a file and a failure count too", () => {
    const items = chatItems(
      [at(1), at(2)],
      [
        src("2", { finished_at: "2026-12-06T10:05:00Z", kind: "file", name: "price.pdf" }),
        src("1", {
          finished_at: "2026-12-06T10:04:00Z",
          status: "failed",
          failure_code: "website_robots",
        }),
      ],
    );
    expect(shape(items)).toEqual(["turn1", "turn2", "site1.example", "price.pdf"]);
  });

  it("one still going on or stuck has no bubble, and a turn with no time is the newest", () => {
    const items = chatItems(
      [at(1), turn({ turn: 2, at: null })],
      [
        src("1", { status: "reading", finished_at: null }),
        src("2", { status: "stalled", finished_at: null }),
        src("3", { finished_at: "2026-12-06T10:30:00Z" }),
      ],
    );
    expect(shape(items)).toEqual(["turn1", "site3.example", "turn2"]);
  });

  it("with no list of sources (it could not be read) the chat is only the turns", () => {
    expect(shape(chatItems([at(1)], null))).toEqual(["turn1"]);
    expect(chatItems([], [src("1")]).length).toBe(1);
  });
});

describe("sourcesAnswer: what each button of the sources step tells the API", () => {
  it("continue with a source that counts is true; with an empty list, false", () => {
    expect(sourcesAnswer("continue", [src("1")])).toBe(true);
    expect(sourcesAnswer("continue", [src("1", { status: "reading" })])).toBe(true);
    // A file still on its way counts: "ממשיכים" does not wait for it (T378).
    expect(sourcesAnswer("continue", [src("1", { status: "uploading" })])).toBe(true);
    expect(sourcesAnswer("continue", [])).toBe(false);
  });

  it("continue with only a failed or stalled source is false; one good source among them is true", () => {
    expect(sourcesAnswer("continue", [src("1", { status: "failed" })])).toBe(false);
    expect(sourcesAnswer("continue", [src("1", { status: "stalled" })])).toBe(false);
    expect(
      sourcesAnswer("continue", [src("1", { status: "failed" }), src("2", { status: "done" })]),
    ).toBe(true);
  });

  it("'none' is false even with sources; continue on an unread list is not decided", () => {
    expect(sourcesAnswer("none", [src("1")])).toBe(false);
    expect(sourcesAnswer("none", null)).toBe(false);
    expect(sourcesAnswer("continue", null)).toBeNull();
  });
});

// --- chapters (T224) ---------------------------------------------------------------------------------------------
const move = (at: string, chapter: "business" | "hours" | "later" | "policies" | null) => ({
  at,
  chapter,
});

describe("chapterAt", () => {
  const moves = [move("2026-12-06T10:00:00Z", "business"), move("2026-12-06T10:10:00Z", "hours")];
  it("is the chapter the last move at or before the time opened", () => {
    expect(chapterAt(moves, Date.parse("2026-12-06T09:59:00Z"))).toBeNull();
    expect(chapterAt(moves, Date.parse("2026-12-06T10:05:00Z"))).toBe("business");
    expect(chapterAt(moves, Date.parse("2026-12-06T10:10:00Z"))).toBe("hours");
    expect(chapterAt(moves, Number.POSITIVE_INFINITY)).toBe("hours");
  });

  it("reads a move of before chapters (its chapter is null) as the business chapter", () => {
    expect(
      chapterAt([move("2026-12-06T10:00:00Z", null)], Date.parse("2026-12-06T11:00:00Z")),
    ).toBe("business");
  });
});

describe("chapterOfTurns", () => {
  const at = (minute: number) => `2026-12-06T10:${String(minute).padStart(2, "0")}:00Z`;
  const answer = (n: number, asked: string | null, minute: number) =>
    turn({ turn: n, asked, at: at(minute), owner_text: `תשובה ${n}` });

  it("puts the turns after a move in the chapter it opened, and the turn that answered a question in that question's chapter", () => {
    const turns = [
      answer(1, "location.street", 2),
      answer(2, "location.email", 3),
      answer(3, "hours.sunday", 12),
    ];
    const moves = [move(at(0), "business"), move(at(10), "hours")];
    expect(chapterOfTurns(turns, moves)).toEqual(["business", "business", "hours"]);
  });

  it("follows the question asked before it when no move came between (a session that never had chapters groups by `asked`)", () => {
    const turns = [
      answer(1, "location.street", 2),
      answer(2, "hours.sunday", 3),
      answer(3, "services.any", 4),
      answer(4, null, 5),
    ];
    // a single move of before chapters: `discovery`, its chapter null
    expect(chapterOfTurns(turns, [move(at(0), null)])).toEqual([
      "business",
      "business",
      "hours",
      "services",
    ]);
  });

  it("puts the first turn after a move in the opened chapter even when the last question asked was another's", () => {
    const turns = [answer(1, "location.street", 2), answer(2, "location.email", 12)];
    const moves = [move(at(0), "business"), move(at(10), "policies")];
    expect(chapterOfTurns(turns, moves)).toEqual(["business", "policies"]);
  });

  it("puts every turn after a move to `later` in `later`, whatever it answers", () => {
    const turns = [answer(1, "hours.sunday", 2), answer(2, "hours.monday", 12)];
    const moves = [move(at(0), "business"), move(at(10), "later")];
    expect(chapterOfTurns(turns, moves)).toEqual(["business", "later"]);
  });

  it("keeps a turn in the chapter the owner was in when a move opened it, whatever question was asked before (v2: a question may be another chapter's)", () => {
    // the policies chapter asked hours.friday (a follow-up); the owner's answer is said in policies, not in the hours recap
    const turns = [answer(1, "hours.friday", 12), answer(2, "policies.cancellation", 13)];
    const moves = [move(at(0), "business"), move(at(10), "policies")];
    expect(chapterOfTurns(turns, moves)).toEqual(["policies", "policies"]);
  });

  it("is business for a turn with no move and no question before it, and none for no turns", () => {
    expect(chapterOfTurns([answer(1, null, 2)], [])).toEqual(["business"]);
    expect(chapterOfTurns([], [])).toEqual([]);
  });

  it("puts a turn with no time (a failure made up in memory) in the chapter of the last move", () => {
    const made = turn({ turn: 3, at: null, state: "failed", reply: null, asked: null });
    expect(chapterOfTurns([answer(1, null, 2), made], [move(at(0), "hours")])).toEqual([
      "hours",
      "hours",
    ]);
  });
});

describe("chapterItems", () => {
  it("gives each source bubble the chapter the owner was in when it ended; before any move, the sources chapter", () => {
    const source = (id: string, finished: string): SourceView =>
      src(id, { finished_at: finished, updated_at: finished });
    const moves = [move("2026-12-06T10:00:00Z", "business")];
    const items = chapterItems(
      [turn({ at: "2026-12-06T10:20:00Z", asked: "location.street" })],
      [source("a", "2026-12-06T09:00:00Z"), source("b", "2026-12-06T10:10:00Z")],
      moves,
    );
    expect(items.map((item) => [item.kind, item.chapter])).toEqual([
      ["source", "sources"],
      ["source", "business"],
      ["turn", "business"],
    ]);
  });
});

describe("what a chapter holds", () => {
  const readiness = {
    groups: [
      { group: "business", done: 4, total: 6 },
      { group: "hours", done: 7, total: 7 },
      { group: "services", done: 1, total: 3 },
      { group: "staff", done: 0, total: 2 },
      { group: "policies", done: 2, total: 12 },
    ],
    chapters: [
      { chapter: "business" as const, to_ask: 2, to_ask_critical: 0 },
      { chapter: "policies" as const, to_ask: 5, to_ask_critical: 3 },
    ],
  };
  const item = (
    id: string,
    tier: "critical" | "useful",
    status: "missing" | "waiting" = "missing",
  ) => ({
    id,
    tier,
    group: "business",
    status,
    blocked_by: [],
  });

  it("is the sum of its groups' done and total, none for `later` and the last two", () => {
    expect(chapterProgress(readiness, "business")).toEqual({ done: 4, total: 6 });
    expect(chapterProgress(readiness, "services")).toEqual({ done: 1, total: 5 });
    expect(chapterProgress(readiness, "later")).toEqual({ done: 0, total: 0 });
    expect(chapterProgress(readiness, "ready")).toEqual({ done: 0, total: 0 });
  });

  it("counts what is left to ask from the API's chapters", () => {
    expect(chapterToAsk(readiness, "policies")).toEqual({ all: 5, critical: 3 });
    expect(chapterToAsk(readiness, "hours")).toEqual({ all: 0, critical: 0 });
  });

  it("lists the useful questions of a chapter whose critical ones are done: not the put-off, the passed, the waiting or another chapter's", () => {
    const status = {
      ...readiness,
      missing: [
        item("location.street", "useful"),
        item("location.website", "useful"),
        item("location.email", "useful"),
        item("location.arrival_notes", "useful", "waiting"),
        item("hours.sunday", "useful"),
      ],
    };
    expect(
      optionalOf(status, { skipped: ["location.website"], passed: ["location.email"] }, "business"),
    ).toEqual(["location.street"]);
    // a chapter with a critical question left, `later` and the last two list none
    expect(optionalOf(status, { skipped: [], passed: [] }, "policies")).toEqual([]);
    expect(optionalOf(status, { skipped: [], passed: [] }, "later")).toEqual([]);
    expect(optionalOf(status, { skipped: [], passed: [] }, "review")).toEqual([]);
  });
});
