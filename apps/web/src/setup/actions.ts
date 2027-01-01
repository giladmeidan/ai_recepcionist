"use server";

import {
  chooseSources,
  moveChapter,
  readInterview,
  readSession,
  readStatus,
  skipRequirement,
  startSession,
  undoNone,
  type MoveRefusal,
  type ChapterMove,
  type OnboardingSession,
  type OnboardingStatus,
} from "../api/onboarding";
import { countWaiting, undoChange } from "../api/proposals";
import { redirectToSignIn } from "../auth/session";
import { openAction } from "../business/action-context";
import { readLiveVersion, type LiveVersion } from "../api/brain";
import { parseBusinessId } from "../business/id";
import { COUNT_TIMEOUT_MS } from "../business/load";
import type { UndoProblem } from "../business/undo-action";
import { CHAPTERS, type Chapter } from "./chapters";
import { setupPath } from "./paths";
import type { InterviewTurn } from "./state";
import { completeMove, toComplete, type ChapterMoveView, type OpenQuestion } from "./view";

// The setup screen's calls from the browser besides the send (which streams, `chat/relay.ts`): reading it all again,
// starting, the moves between steps, "לא עכשיו" and the two undos. Server actions in the style of the playground's:
// the form holds `locale` and `business`, the session is checked on the server, and what comes back is plain data
// (never the API's words). The API decides who may do what.
export type Problem = "forbidden" | "not_found" | "unavailable" | "error";

export type SetupRead =
  | {
      status: "ok";
      session: OnboardingSession;
      readiness: OnboardingStatus;
      turns: InterviewTurn[];
      running: boolean;
      // What the owner is asked now, the server's (`InterviewView.open_question`).
      question: OpenQuestion | null;
      // Where the owner moved the setup and when (`InterviewView.moves`): which chapter each turn belongs to.
      moves: ChapterMoveView[];
      // How many suggestions wait for a decision. Null: not read, which is not "none".
      waiting: number | null;
      // The live version (T370); null: none. Absent: not read, and the screen keeps what it knew.
      live?: LiveVersion | null;
    }
  | { status: "not_found" | "unavailable" | "error" };

export type SessionResult = { status: "ok"; session: OnboardingSession } | { status: Problem };
export type MoveResult = SessionResult | { status: "refused"; reason: MoveRefusal };
export type UndoResult = { status: "undone" } | { status: "kept"; problem: UndoProblem };

function problemOf(status: string): Problem {
  return status === "forbidden" || status === "not_found" || status === "unavailable"
    ? status
    : "error";
}

export async function readSetupAction(formData: FormData): Promise<SetupRead> {
  const context = await openAction(formData, setupPath);
  if (context.status !== "ok") return context;
  const { accessToken, businessId } = context;
  const [session, readiness, interview, count, live] = await Promise.all([
    readSession(accessToken, businessId),
    readStatus(accessToken, businessId),
    readInterview(accessToken, businessId),
    // Only a number on the screen: whatever goes wrong with it, the setup is read without it.
    countWaiting(accessToken, businessId, { timeoutMs: COUNT_TIMEOUT_MS }),
    readLiveVersion(accessToken, businessId, { timeoutMs: COUNT_TIMEOUT_MS }),
  ]);
  const all = [session, readiness, interview];
  if (all.some((one) => one.status === "unauthenticated")) {
    return redirectToSignIn(context.locale, context.path);
  }
  if (all.some((one) => one.status === "not_found")) return { status: "not_found" };
  if (session.status !== "ok" || readiness.status !== "ok" || interview.status !== "ok") {
    return { status: "error" };
  }
  return {
    status: "ok",
    session: session.session,
    readiness: readiness.readiness,
    turns: interview.interview.turns,
    running: interview.interview.running,
    question: interview.interview.open_question,
    moves: interview.interview.moves,
    waiting: count.status === "ok" ? count.waiting : null,
    ...(live.status === "ok" ? { live: live.live } : {}),
  };
}

export async function startSetupAction(formData: FormData): Promise<SessionResult> {
  const context = await openAction(formData, setupPath);
  if (context.status !== "ok") return context;
  const result = await startSession(context.accessToken, context.businessId);
  if (result.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  return result.status === "ok" ? result : { status: problemOf(result.status) };
}

const chapterOfField = (value: FormDataEntryValue | null): Chapter | null =>
  CHAPTERS.find((chapter) => chapter === value) ?? null;

// The id is the catalog's (`location.city`): the API checks it is one.
const REQUIREMENT = /^[a-z][a-z_]*\.[a-z][a-z_]*$/;

// Moves the setup from one chapter to another (T224): the form has the chapter the screen is in (`from`), the one to go
// to (`to`), and, for a move that opens a question or passes the optional ones, `requirement` and `passing` (ids
// separated by commas). Anything that is not a chapter or a catalog id is refused here, nothing is sent.
export async function moveChapterAction(formData: FormData): Promise<MoveResult> {
  const from = chapterOfField(formData.get("from"));
  const to = chapterOfField(formData.get("to"));
  if (from === null || to === null) return { status: "error" };
  const move: ChapterMove = { from_chapter: from, to_chapter: to };
  const requirement = formData.get("requirement");
  if (requirement !== null) {
    if (typeof requirement !== "string" || !REQUIREMENT.test(requirement)) {
      return { status: "error" };
    }
    move.requirement = requirement;
  }
  const passing = formData.get("passing");
  if (passing !== null) {
    const ids = typeof passing === "string" ? passing.split(",").filter(Boolean) : [];
    if (typeof passing !== "string" || !ids.every((id) => REQUIREMENT.test(id))) {
      return { status: "error" };
    }
    if (ids.length > 0) move.passing = ids;
  }
  const context = await openAction(formData, setupPath);
  if (context.status !== "ok") return context;
  const result = await moveChapter(context.accessToken, context.businessId, move);
  if (result.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  if (result.status === "ok" || result.status === "refused") return result;
  return { status: problemOf(result.status) };
}

// "ממשיכים" and "אין לי, נמשיך" on the sources step (T223): says whether the owner gave a website or files, and moves the
// setup to the interview. The form's `has` is "true" or "false"; anything else is refused here, nothing is sent.
export async function chooseSourcesAction(formData: FormData): Promise<MoveResult> {
  const has = formData.get("has");
  if (has !== "true" && has !== "false") return { status: "error" };
  const context = await openAction(formData, setupPath);
  if (context.status !== "ok") return context;
  const result = await chooseSources(context.accessToken, context.businessId, has === "true");
  if (result.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  if (result.status === "ok" || result.status === "refused") return result;
  return { status: problemOf(result.status) };
}

export async function skipAction(formData: FormData): Promise<SessionResult> {
  const requirement = formData.get("requirement");
  if (typeof requirement !== "string" || !REQUIREMENT.test(requirement)) {
    return { status: "error" };
  }
  const context = await openAction(formData, setupPath);
  if (context.status !== "ok") return context;
  const result = await skipRequirement(context.accessToken, context.businessId, requirement);
  if (result.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  return result.status === "ok" ? result : { status: problemOf(result.status) };
}

// Undoes one change (`kind=change`) or one "there is none" (`kind=none`) the interview recorded. The words of what
// came of it are the details pages' (`Undo.problems`).
export async function undoRecordedAction(formData: FormData): Promise<UndoResult> {
  const kind = formData.get("kind");
  const id = parseBusinessId(formData.get("id"));
  if ((kind !== "change" && kind !== "none") || id === null) {
    return { status: "kept", problem: "generic" };
  }
  const context = await openAction(formData, setupPath);
  if (context.status !== "ok") {
    return {
      status: "kept",
      problem: context.status === "unavailable" ? "unavailable" : "generic",
    };
  }
  const result =
    kind === "change"
      ? await undoChange(context.accessToken, context.businessId, id)
      : await undoNone(context.accessToken, context.businessId, id);
  switch (result.status) {
    case "ok":
      return { status: "undone" };
    case "unauthenticated":
      return redirectToSignIn(context.locale, context.path);
    case "refused":
      return { status: "kept", problem: result.reason };
    case "not_found":
      return { status: "kept", problem: kind === "none" ? "already_undone" : "gone" };
    case "forbidden":
    case "unavailable":
      return { status: "kept", problem: result.status };
    default:
      return { status: "kept", problem: "generic" };
  }
}

// "להשלמה עם סוכן ההקמה" (the publish warning, M3, and chapter 7): moves the session to the chapter that asks the first
// critical requirement still missing, with that requirement, so the setup screen opens on that question (T224 D2). Nothing to move (it is asked here, or later,
// or the session cannot be read): nothing written, and the browser goes to the setup screen all the same. The API
// allows any step back and decides who may move.
export async function completeSetupAction(formData: FormData): Promise<{ status: "ok" | Problem }> {
  const context = await openAction(formData, setupPath);
  if (context.status !== "ok") return context;
  const { accessToken, businessId } = context;
  const [session, readiness] = await Promise.all([
    readSession(accessToken, businessId),
    readStatus(accessToken, businessId),
  ]);
  if (session.status !== "ok" || readiness.status !== "ok") return { status: "error" };
  const target = completeMove(session.session, toComplete(readiness.readiness, session.session));
  if (target === null) return { status: "ok" };
  const result = await moveChapter(accessToken, businessId, target);
  if (result.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  return result.status === "ok" ? result : { status: problemOf(result.status) };
}
