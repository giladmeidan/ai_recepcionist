import type { components } from "@aibos/api-contracts";
import { endedAt, saidOf, type SourceView } from "../sources/view";
import type { InterviewTurn } from "./state";

// What the setup screen draws from what the API stored (T203): pure, so every rule of the screen is a unit test.
// Nothing here reads the model's words to say what was recorded (decision 3): the echo is built from the turn's
// rows only.
type Schemas = components["schemas"];
export type OnboardingState = Schemas["OnboardingState"];
export type OnboardingSession = Schemas["OnboardingSession"];
export type OnboardingStatus = Schemas["OnboardingStatus"];
export type RecordedChange = Schemas["RecordedChange"];
export type RecordedNone = Schemas["RecordedNone"];
export type EntryKind = Schemas["EntryKind"];
export type OpenQuestion = Schemas["OpenQuestion"];

// The plan's states, in order (product plan 8.1; the design's nine steps are not built, D4). `created` is before
// the start and is not a step of the stepper.
export const STEPS = ["discovery", "sources", "review", "preferences", "ready"] as const;
export type Step = (typeof STEPS)[number];

export const isStep = (state: OnboardingState): state is Step =>
  (STEPS as readonly string[]).includes(state);

// One step forward and one step back: the only moves the screen offers (the API allows any step back).
export function nextStep(state: OnboardingState): Step | null {
  if (!isStep(state)) return null;
  return STEPS[STEPS.indexOf(state) + 1] ?? null;
}

export function previousStep(state: OnboardingState): Step | null {
  if (!isStep(state)) return null;
  return STEPS[STEPS.indexOf(state) - 1] ?? null;
}

// The step that asks a requirement. The catalog (`packages/domain-schemas/salon-template.json`, `state`) asks the
// preferences in PREFERENCES and everything else in DISCOVERY; `view.test.ts` reads the catalog and fails when the two
// disagree.
export function askingStep(requirement: string): Step {
  return requirement.startsWith("preferences.") ? "preferences" : "discovery";
}

// What "complete with the setup agent" goes back for (the publish warning, M3): the first critical requirement still
// missing that the agent can ask (one waiting in "מוח עסקי" is not asked), one put off with "לא עכשיו" last. Null:
// nothing the agent can ask.
export function toComplete(
  status: Pick<OnboardingStatus, "missing" | "missing_critical">,
  session: Pick<OnboardingSession, "skipped">,
): string | null {
  const askable = status.missing_critical.filter((id) =>
    status.missing.some((item) => item.id === id && item.status === "missing"),
  );
  return (
    askable.find((id) => !session.skipped.includes(id)) ??
    askable.find((id) => session.skipped.includes(id)) ??
    null
  );
}

// Where the session moves for it: back to the step that asks it. Null: stay (it is asked here, or later; the API
// allows one step forward only, and the owner moves forward themselves).
export function stepToComplete(state: OnboardingState, requirement: string | null): Step | null {
  if (requirement === null || !isStep(state)) return null;
  const target = askingStep(requirement);
  return STEPS.indexOf(target) < STEPS.indexOf(state) ? target : null;
}

// "עדיין חסר" in the panel's order: the critical ones first, then the useful ones, each in the API's order.
export function missingInOrder<T extends { tier: string }>(missing: readonly T[]): T[] {
  return [
    ...missing.filter((item) => item.tier === "critical"),
    ...missing.filter((item) => item.tier !== "critical"),
  ];
}

// The pseudo requirement of decision 5 (the first question): it has words in the catalog like any other.
export const SOURCES_QUESTION = "setup.sources";

// The agent's question under a turn: its own words; the catalog's hint for what it asked, when the words were not
// kept (a `fallback`); nothing left to ask in this step. A failed turn has none.
export type Question =
  | { kind: "text"; text: string }
  | { kind: "hint"; requirement: string }
  | { kind: "nothingLeft" }
  | null;

export function questionOf(turn: InterviewTurn): Question {
  if (turn.state !== "replied") return null;
  if (turn.reply) return { kind: "text", text: turn.reply };
  if (turn.asked) return { kind: "hint", requirement: turn.asked };
  return { kind: "nothingLeft" };
}

// The open question is the server's (`InterviewView.open_question`, the same one the next answer is read against):
// null when the step asks nothing (SOURCES, REVIEW, READY) or has nothing left. It is drawn at the bottom of the chat
// unless it is already there as the last turn's own question; after a failed turn, a "לא עכשיו" or a move it is
// drawn; when it is the same requirement as the last turn's (a move away and back), the stored words stand,
// so the same thing is never asked twice in a row. Null while a turn runs: its own question comes with it.
export function openBubble(
  turns: readonly InterviewTurn[],
  question: OpenQuestion | null,
): OpenQuestion | null {
  if (question === null) return null;
  const last = turns.at(-1);
  if (last?.state === "running") return null;
  const shownAbove = last?.state === "replied" && last.asked === question.requirement;
  return shownAbove ? null : question;
}

// What the open question is when a turn has just ended, until the server's is read again: the turn's own.
export function questionAfter(
  turn: InterviewTurn,
  before: OpenQuestion | null,
): OpenQuestion | null {
  if (turn.state !== "replied") return before;
  return turn.asked ? { requirement: turn.asked, text: turn.reply ?? null } : null;
}

// May the open question be put off? Only a requirement of the catalog, and only once.
export function skippable(requirement: string | null, session: OnboardingSession): boolean {
  return (
    requirement !== null &&
    requirement !== SOURCES_QUESTION &&
    !session.skipped.includes(requirement)
  );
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

// Did the turn record anything the echo shows?
export const recordedAnything = (turn: InterviewTurn): boolean =>
  turn.changes.length > 0 || turn.nones.length > 0 || turn.suggestions > 0 || turn.refused > 0;

// The meter's colour: done, partly done, nothing yet.
export function groupTone(done: number, total: number): "done" | "partial" | "empty" {
  if (total > 0 && done >= total) return "done";
  return done > 0 ? "partial" : "empty";
}

// The dashboard's card (owner decision 5), for the session's state, whether a version was ever published (null: not
// known) and whether this person may answer: start or continue the setup until READY; at READY, while nothing was
// ever published, publish. A reader (operator, viewer) cannot start or answer: no card.
export function setupCard(
  state: OnboardingState,
  published: boolean | null,
  writes: boolean,
): "start" | "continue" | "publish" | null {
  if (!writes) return null;
  if (state === "created") return "start";
  if (state !== "ready") return "continue";
  return published === false ? "publish" : null;
}

// What the publish warning lists (decision 10, D6): the critical requirements still missing, and apart, the critical
// ones done only because the owner said there is none. No warning when nothing critical is missing.
export function publishWarning(
  status: Pick<OnboardingStatus, "missing_critical" | "critical_by_none"> | null,
): { missing: string[]; saidNone: string[] } | null {
  if (status === null || status.missing_critical.length === 0) return null;
  return { missing: status.missing_critical, saidNone: status.critical_by_none };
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
