import type { components } from "@aibos/api-contracts";
import { endedAt, saidOf, type SourceView } from "../sources/view";
import { CHAPTER_GROUPS, chapterOf, isAsking, type Chapter } from "./chapters";
import type { InterviewTurn } from "./state";
import type { LiveVersion } from "../api/brain";

// What the setup screen draws from what the API stored (T203): pure, so every rule of the screen is a unit test.
// Nothing here reads the model's words to say what was recorded (decision 3): the echo is built from the turn's
// rows only.
type Schemas = components["schemas"];
export type OnboardingState = Schemas["OnboardingState"];
export type OnboardingSession = Schemas["OnboardingSession"];
export type OnboardingStatus = Schemas["OnboardingStatus"];
export type RecordedChange = Schemas["RecordedChange"];
export type RecordedNone = Schemas["RecordedNone"];
export type EntryKind = Schemas["ReviewKind"];
export type LeftOut = Schemas["LeftOut"];
export type OpenQuestion = Schemas["OpenQuestion"];
export type PanelView = Schemas["PanelView"];
export type ChapterMoveView = Schemas["ChapterMoveView"];
export type ChapterMove = Schemas["ChapterMove"];

// The plan's states, in order (product plan 8.1). The setup screen runs on chapters (T224, `chapters.ts`); the states
// are what the dashboard's card counts. `created` is before the start. The sources come first (T223); the
// receptionist's settings are not a step: they have a screen of their own.
export const STEPS = ["sources", "discovery", "review", "ready"] as const;
export type Step = (typeof STEPS)[number];

export const isStep = (state: OnboardingState): state is Step =>
  (STEPS as readonly string[]).includes(state);

// The state after this one (the dashboard's "next").
export function nextStep(state: OnboardingState): Step | null {
  if (!isStep(state)) return null;
  return STEPS[STEPS.indexOf(state) + 1] ?? null;
}

// A requirement the agent never asks: how the receptionist speaks is set on its own screen (the catalog's state
// `settings`; `view.test.ts` reads the catalog and fails when the two disagree).
export const isSettings = (requirement: string): boolean => requirement.startsWith("preferences.");

// Where a settings requirement is set on the receptionist's screen: the id of its card (T226), so the link lands
// on it. Null: the page top.
const SETTINGS_ANCHOR: Record<string, string> = {
  "preferences.handoff_rules": "receptionist-boundaries",
  "preferences.greeting": "receptionist-greeting",
  "preferences.tone": "receptionist-speech",
};
export const settingsAnchor = (requirement: string): string | null =>
  SETTINGS_ANCHOR[requirement] ?? null;

// What "complete with the setup agent" goes back for (the publish warning, M3): the first critical requirement still
// missing that the agent can ask (one waiting in "מוח עסקי" is not asked), one put off with "לא עכשיו" last. Null:
// nothing the agent can ask.
export function toComplete(
  status: Pick<OnboardingStatus, "missing" | "missing_critical">,
  session: Pick<OnboardingSession, "skipped">,
): string | null {
  const askable = status.missing_critical.filter(
    (id) =>
      !isSettings(id) && status.missing.some((item) => item.id === id && item.status === "missing"),
  );
  return (
    askable.find((id) => !session.skipped.includes(id)) ??
    askable.find((id) => session.skipped.includes(id)) ??
    null
  );
}

// Where the session moves for it: to the chapter that asks it, with the requirement, so it is the open question there
// (T224 D2). Null: nothing to move (it is asked in this very chapter, still to ask; the sources step and a session not
// started cannot move to a question: the API allows one step forward only, and the owner moves forward themselves).
export function completeMove(
  session: Pick<OnboardingSession, "state" | "chapter" | "skipped" | "passed">,
  requirement: string | null,
): ChapterMove | null {
  if (requirement === null || session.state === "created" || session.state === "sources") {
    return null;
  }
  const target = chapterOf(requirement);
  if (target === null) return null;
  const putOff = session.skipped.includes(requirement) || session.passed.includes(requirement);
  if (session.chapter === target && !putOff) return null;
  return { from_chapter: session.chapter, to_chapter: target, requirement };
}

// "עדיין חסר" in the panel's order: the critical ones first, then the useful ones, each in the API's order.
export function missingInOrder<T extends { tier: string }>(missing: readonly T[]): T[] {
  return [
    ...missing.filter((item) => item.tier === "critical"),
    ...missing.filter((item) => item.tier !== "critical"),
  ];
}

// The reply a chapter with nothing left to ask carries as its `fallback` (T224 D3).
export const CHAPTER_DONE = "chapter_done";

// The agent's question under a turn: its own words; the catalog's hint for what it asked, when the words were not
// kept (a `fallback`); nothing left to ask in this step. A failed turn has none.
export type Question =
  | { kind: "text"; text: string }
  | { kind: "hint"; requirement: string }
  | { kind: "nothingLeft" }
  | null;

export function questionOf(turn: InterviewTurn): Question {
  if (turn.state !== "replied") return null;
  // A chapter with nothing left asks no question (T224 D3): the chapter's end card says so.
  if (turn.fallback === CHAPTER_DONE) return null;
  if (turn.reply) return { kind: "text", text: turn.reply };
  if (turn.asked) return { kind: "hint", requirement: turn.asked };
  return { kind: "nothingLeft" };
}

// A v2 reply that asks nothing (a thanks, an answer, an acknowledgement; T233): text, no question, no fallback. The
// open question stays the server's, but it is not drawn under this reply, and the chapter is not done.
const answersOnly = (turn: InterviewTurn | undefined): boolean =>
  turn?.state === "replied" && Boolean(turn.reply) && !turn.asked && !turn.fallback;

// A reply that is an OFFER (T235): it asks nothing of its own (`answersOnly`) and its text ends with a question mark.
// A reply that asks nothing can only hold one "?" when code wrote it (the API refuses a question under `asks: none`),
// so the screen needs no word of the template to tell: the last line is code's line, "<name>: ... לאשר?".
export const isOffer = (turn: InterviewTurn | undefined): boolean =>
  answersOnly(turn) && /[?\u061f]\s*$/.test(turn?.reply ?? "");

// The offer's text as two parts: what comes before code's line, and the line (the last one), which is always Hebrew
// and gets a direction of its own (T235 U3: an English lead-in would make the whole bubble left-to-right and put the
// line's ":" "." "?" "₪" on the wrong side).
export function offerParts(text: string): { lead: string; line: string } {
  const cut = text.lastIndexOf("\n");
  return cut < 0
    ? { lead: "", line: text }
    : { lead: text.slice(0, cut), line: text.slice(cut + 1) };
}

// The open question is the server's (`InterviewView.open_question`, the same one the next answer is read against):
// null when the step asks nothing (SOURCES, REVIEW, READY) or has nothing left. It is drawn at the bottom of the chat
// unless it is already there as the last turn's own question; after a failed turn it is drawn again under it; when it
// is the same requirement as the last turn's (a move away and back), the stored words stand, so the same thing is
// never asked twice in a row. Null while a turn runs: its own question comes with it.
// After a reply that asks nothing (T233) it is NOT drawn, and the screen does not offer to put it off or to answer it
// by a panel: the owner has not been asked anything. It is drawn again when the owner moves it themselves: a move
// between chapters, or a start, makes the server's question a new one, and the screen passes it as `redrawn`.
export function openBubble(
  turns: readonly InterviewTurn[],
  question: OpenQuestion | null,
  redrawn: string | null = null,
): OpenQuestion | null {
  if (question === null) return null;
  const last = turns.at(-1);
  if (last?.state === "running") return null;
  if (answersOnly(last)) return question.requirement === redrawn ? question : null;
  const shownAbove = last?.state === "replied" && last.asked === question.requirement;
  return shownAbove ? null : question;
}

// The open question stands but the owner cannot see it: the last turn is a reply that asks nothing and nothing has
// drawn the question again. Then "לא עכשיו" and the answer panel (whose legend is that question) are not offered.
export function questionHidden(
  turns: readonly InterviewTurn[],
  question: OpenQuestion | null,
  redrawn: string | null = null,
): boolean {
  return question !== null && answersOnly(turns.at(-1)) && question.requirement !== redrawn;
}

// A page opened after the owner moved the setup (a chapter move later than the last reply, which asked nothing): the
// question the server has now is a new one, so it is drawn.
export function redrawnOnLoad(
  turns: readonly InterviewTurn[],
  moves: readonly ChapterMoveView[],
  question: OpenQuestion | null,
): string | null {
  const last = turns.at(-1);
  if (question === null || !answersOnly(last) || !last?.at) return null;
  const at = Date.parse(last.at);
  return moves.some((move) => Date.parse(move.at) > at) ? question.requirement : null;
}

// A chapter's end that was answered (T237, v2 only: v1 ends a chapter with `chapter_done`, which has no text): the last
// turn is a reply that asks nothing and the owner has not moved the setup since. With no open question left, the end card
// is drawn under that reply and keeps the message box (the owner may keep typing: the agent answers, the card stays); a
// move makes the chapter's own card the one to draw. The server's question is what says there is none left.
export function endsAfterReply(
  turns: readonly InterviewTurn[],
  moves: readonly ChapterMoveView[],
): boolean {
  const last = turns.at(-1);
  // T364: a follow-up asked where the chapter has nothing left keeps the message box too, so it can be answered.
  const asksMore = last?.state === "replied" && isFollowUp(last.asked);
  if (!answersOnly(last) && !asksMore) return false;
  if (!last?.at) return true;
  const at = Date.parse(last.at);
  return !moves.some((move) => Date.parse(move.at) > at);
}

// What the open question is when a turn has just ended, until the server's is read again: the turn's own.
export function questionAfter(
  turn: InterviewTurn,
  before: OpenQuestion | null,
): OpenQuestion | null {
  if (turn.state !== "replied" || answersOnly(turn)) return before;
  return turn.asked ? { requirement: turn.asked, text: turn.reply ?? null } : null;
}

// The question that settles what the owner just said (which date, which treatment; T364): the API's own, not a
// requirement of the catalog, so it is never put off and never missing. Its words are `Catalog.clarify.*`.
const isFollowUp = (requirement: string | null | undefined): boolean =>
  requirement?.startsWith("clarify.") ?? false;

// May the open question be put off? Only a requirement of the catalog, and only once.
export function skippable(requirement: string | null, session: OnboardingSession): boolean {
  return requirement !== null && !isFollowUp(requirement) && !session.skipped.includes(requirement);
}

// One owner's change, as the echo shows it: the rows a change wrote (a week is one change of several days), its
// words, and whether it was undone.
export type ChangeEcho = {
  changeId: string;
  kind: EntryKind;
  entries: Record<string, unknown>[];
  quotes: string[];
  undone: boolean;
};

export function changesOf(turn: InterviewTurn): ChangeEcho[] {
  const out: ChangeEcho[] = [];
  for (const change of turn.changes) {
    let echo = out.find((one) => one.changeId === change.change_id);
    if (echo === undefined) {
      echo = {
        changeId: change.change_id,
        kind: change.kind,
        entries: [],
        quotes: [],
        undone: false,
      };
      out.push(echo);
    }
    if (change.after !== null) echo.entries.push(change.after);
    if (change.quote && !echo.quotes.includes(change.quote)) echo.quotes.push(change.quote);
    echo.undone ||= change.undone;
  }
  return out;
}

// The screen's own line under a turn that no reply follows (T370): by what the rows say, never the model's words.
// `recorded`: customers see it only after the next publish; `published`: it was there before the live version was made;
// `ownerPublishes`: the same for who may not publish; `waiting`: only suggestions, and `waitingLater` when what was
// written says it starts later; `nothing`. Null: a turn that asked or failed, and one whose every change was undone.
export type ClosingLine =
  "recorded" | "ownerPublishes" | "published" | "waiting" | "waitingLater" | "nothing";

export function closingLine(
  turn: InterviewTurn,
  live: LiveVersion | null,
  publishes: boolean,
): ClosingLine | null {
  if (turn.state !== "replied" || turn.fallback !== CHAPTER_DONE) return null;
  const written = [...changesOf(turn), ...turn.nones];
  if (written.some((one) => !one.undone)) {
    const before = live !== null && turn.at && Date.parse(turn.at) <= Date.parse(live.created_at);
    if (before) return "published";
    return publishes ? "recorded" : "ownerPublishes";
  }
  if (turn.suggestions > 0) return turn.suggestions_later ? "waitingLater" : "waiting";
  return written.length > 0 ? null : "nothing";
}

// Where the owner may always write, also when nothing is asked (T370): the last two chapters, and once a version is
// live every chapter but the sources. Before the first publish a chapter that asks decides by its question.
export const alwaysOpen = (chapter: Chapter, live: LiveVersion | null): boolean =>
  chapter === "review" || chapter === "ready" || (live !== null && chapter !== "sources");

// The meter's colour: done, partly done, nothing yet.
export function groupTone(done: number, total: number): "done" | "partial" | "empty" {
  if (total > 0 && done >= total) return "done";
  return done > 0 ? "partial" : "empty";
}

// The dashboard's card (owner decision 5), for the session's state and whether this person may answer: start or continue
// the setup until READY. A reader (operator, viewer) cannot start or answer: no card. (Before the first publish the
// dashboard has the go-live checklist instead, T365.)
export function setupCard(state: OnboardingState, writes: boolean): "start" | "continue" | null {
  if (!writes) return null;
  if (state === "created") return "start";
  return state === "ready" ? null : "continue";
}

// The sources step's two buttons (T223): what each tells the API about `has_sources`. A source counts once it was
// read or is on its way (being uploaded or read); one that failed (also an upload that never finished, T378) or stalled
// gave the agent nothing, so it does not make the owner's "I gave some" true. Null: the list was not read, so "ממשיכים" cannot be decided (the screen waits for the list).
export const countsAsSource = (source: Pick<SourceView, "status">): boolean =>
  source.status !== "failed" && source.status !== "stalled";

export function sourcesAnswer(
  button: "continue" | "none",
  sources: readonly SourceView[] | null,
): boolean | null {
  if (button === "none") return false;
  return sources === null ? null : sources.some(countsAsSource);
}

// What the chat shows, in time order (T207): the owner's turns, and between them an agent bubble for each source that
// ended, a file or a website, done or failed (ADR-025 decision 6: worded by code from the row, never by a model). A
// bubble comes where its source ended: before the first turn that ended after it, else after the last. A turn has the
// time it ended (`at`); one with none (a failure made up in memory) is the newest. Turns keep their own order. A
// source still going on, or stalled, has no bubble: its row says so.
export type ChatItem =
  { kind: "turn"; turn: InterviewTurn } | { kind: "source"; source: SourceView };

export function chatItems(
  turns: readonly InterviewTurn[],
  sources: readonly SourceView[] | null,
): ChatItem[] {
  const ended = [...(sources ?? [])]
    .filter((source) => saidOf(source) !== null)
    .sort((a, b) => Date.parse(endedAt(a)) - Date.parse(endedAt(b)) || a.id.localeCompare(b.id));
  const items: ChatItem[] = [];
  let next = 0;
  for (const turn of turns) {
    const at = turn.at ? Date.parse(turn.at) : Number.POSITIVE_INFINITY;
    while (next < ended.length && Date.parse(endedAt(ended[next]!)) < at) {
      items.push({ kind: "source", source: ended[next]! });
      next += 1;
    }
    items.push({ kind: "turn", turn });
  }
  for (const source of ended.slice(next)) items.push({ kind: "source", source });
  return items;
}

// --- chapters (T224) --------------------------------------------------------------------------------------------

// The chapter the owner was in at a time, from the session's moves (`InterviewView.moves`, oldest first): the last
// move at or before it. A move of before chapters says `discovery` (null): the business chapter, the first of them.
// Null: before any move.
export function chapterAt(moves: readonly ChapterMoveView[], at: number): Chapter | null {
  let found: Chapter | null = null;
  for (const move of moves) {
    if (Date.parse(move.at) > at) break;
    found = move.chapter ?? "business";
  }
  return found;
}

const lastMoveAt = (moves: readonly ChapterMoveView[], at: number): ChapterMoveView | null => {
  let found: ChapterMoveView | null = null;
  for (const move of moves) {
    if (Date.parse(move.at) > at) break;
    found = move;
  }
  return found;
};

// The chapter of each turn, in the turns' order (the screen shows the current chapter's turns and folds the others).
// The turn is an answer to the question before it: the last move before it puts it in `later` (put-off questions are
// asked in the chapter that took them); else the chapter of the previous reply's question (so a session that never
// had chapters groups by `asked`), when no move came between; else the chapter the last move opened. A turn with no
// time (a failure made up in memory) is the newest.
export function chapterOfTurns(
  turns: readonly InterviewTurn[],
  moves: readonly ChapterMoveView[],
): Chapter[] {
  const out: Chapter[] = [];
  let previous: InterviewTurn | null = null;
  let previousMove: Chapter | null | undefined;
  for (const turn of turns) {
    const at = turn.at ? Date.parse(turn.at) : Number.POSITIVE_INFINITY;
    const opened = chapterAt(moves, at);
    const movedSince =
      previous === null ||
      opened !== previousMove ||
      moves.some(
        (move) =>
          Date.parse(move.at) <= at &&
          Date.parse(move.at) > (previous?.at ? Date.parse(previous.at) : 0),
      );
    const asked = previous?.asked ? chapterOf(previous.asked) : null;
    // A move that names its chapter says where the owner was; only a session of before chapters (a move with none) groups
    // by the question asked (T237: a v2 question may be another chapter's, and its answer is still said in this one).
    const named = lastMoveAt(moves, at)?.chapter != null;
    let chapter: Chapter;
    if (opened === "later") chapter = "later";
    else if (!movedSince && asked !== null && !named) chapter = asked;
    else chapter = opened ?? asked ?? "business";
    out.push(chapter);
    previous = turn;
    previousMove = opened;
  }
  return out;
}

// What the chat shows: `chatItems` with the chapter each item belongs to. A source's bubble is in the chapter the owner
// was in when it ended; before the first move, the sources chapter.
export type ChapterItem = ChatItem & { chapter: Chapter };

export function chapterItems(
  turns: readonly InterviewTurn[],
  sources: readonly SourceView[] | null,
  moves: readonly ChapterMoveView[],
): ChapterItem[] {
  const chapters = chapterOfTurns(turns, moves);
  const byTurn = new Map(turns.map((turn, index) => [turn.turn, chapters[index]!]));
  return chatItems(turns, sources).map((item) => ({
    ...item,
    chapter:
      item.kind === "turn"
        ? (byTurn.get(item.turn.turn) ?? "business")
        : (chapterAt(moves, Date.parse(endedAt(item.source))) ?? "sources"),
  }));
}

// How much of a chapter is recorded: its groups' done and total, from the readiness. A chapter with no group (`later`,
// the last two) has none.
export function chapterProgress(
  readiness: Pick<OnboardingStatus, "groups">,
  chapter: Chapter,
): { done: number; total: number } {
  const groups =
    chapter in CHAPTER_GROUPS ? CHAPTER_GROUPS[chapter as keyof typeof CHAPTER_GROUPS] : [];
  const mine = readiness.groups.filter((group) => groups.includes(group.group));
  return {
    done: mine.reduce((sum, group) => sum + group.done, 0),
    total: mine.reduce((sum, group) => sum + group.total, 0),
  };
}

// How many questions a chapter still has, and how many of them are critical (the API's count).
export function chapterToAsk(
  readiness: Pick<OnboardingStatus, "chapters">,
  chapter: Chapter,
): { all: number; critical: number } {
  const found = readiness.chapters.find((one) => one.chapter === chapter);
  return { all: found?.to_ask ?? 0, critical: found?.to_ask_critical ?? 0 };
}

// "עוד N שאלות קצרות (רשות)": the useful questions of an asking chapter that are still to ask, when none of its critical
// ones is left. The chapter's "ממשיכים" passes exactly these. Empty: the card is not shown (a chapter with a critical
// question left, `later`, one with nothing).
export function optionalOf(
  readiness: Pick<OnboardingStatus, "missing" | "chapters">,
  session: Pick<OnboardingSession, "skipped" | "passed">,
  chapter: Chapter,
): string[] {
  if (!isAsking(chapter) || chapter === "later" || chapterToAsk(readiness, chapter).critical > 0) {
    return [];
  }
  return readiness.missing
    .filter(
      (item) =>
        item.status === "missing" &&
        item.tier !== "critical" &&
        chapterOf(item.id) === chapter &&
        !session.skipped.includes(item.id) &&
        !session.passed.includes(item.id),
    )
    .map((item) => item.id);
}
