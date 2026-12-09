"use server";

import {
  chooseSources,
  moveState,
  readInterview,
  readSession,
  readStatus,
  skipRequirement,
  startSession,
  undoNone,
  type MoveRefusal,
  type OnboardingSession,
  type OnboardingState,
  type OnboardingStatus,
} from "../api/onboarding";
import { undoChange } from "../api/proposals";
import { redirectToSignIn } from "../auth/session";
import { openAction } from "../business/action-context";
import { parseBusinessId } from "../business/id";
import type { UndoProblem } from "../business/undo-action";
import { setupPath } from "./paths";
import type { InterviewTurn } from "./state";
import { stepToComplete, toComplete, type OpenQuestion } from "./view";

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
  const [session, readiness, interview] = await Promise.all([
    readSession(accessToken, businessId),
    readStatus(accessToken, businessId),
    readInterview(accessToken, businessId),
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
  };
}

export async function startSetupAction(formData: FormData): Promise<SessionResult> {
  const context = await openAction(formData, setupPath);
  if (context.status !== "ok") return context;
  const result = await startSession(context.accessToken, context.businessId);
  if (result.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  return result.status === "ok" ? result : { status: problemOf(result.status) };
}

const STATES: readonly OnboardingState[] = ["created", "sources", "discovery", "review", "ready"];
const stateOf = (value: FormDataEntryValue | null): OnboardingState | null =>
  STATES.find((state) => state === value) ?? null;

export async function moveStepAction(formData: FormData): Promise<MoveResult> {
  const from = stateOf(formData.get("from"));
  const to = stateOf(formData.get("to"));
  if (from === null || to === null) return { status: "error" };
  const context = await openAction(formData, setupPath);
  if (context.status !== "ok") return context;
  const result = await moveState(context.accessToken, context.businessId, from, to);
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

// The id is the catalog's (`location.city`): the API checks it is one.
const REQUIREMENT = /^[a-z][a-z_]*\.[a-z][a-z_]*$/;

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

// "להשלמה עם סוכן ההקמה" (the publish warning, M3): moves the session back to the step that asks the first critical
// requirement still missing, so the setup screen opens on that question. Nothing to move (it is asked here, or later,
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
  const target = stepToComplete(
    session.session.state,
    toComplete(readiness.readiness, session.session),
  );
  if (target === null) return { status: "ok" };
  const result = await moveState(accessToken, businessId, session.session.state, target);
  if (result.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  return result.status === "ok" ? result : { status: problemOf(result.status) };
}
