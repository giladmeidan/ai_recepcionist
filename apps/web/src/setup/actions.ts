"use server";

import {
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
  };
}

export async function startSetupAction(formData: FormData): Promise<SessionResult> {
  const context = await openAction(formData, setupPath);
  if (context.status !== "ok") return context;
  const result = await startSession(context.accessToken, context.businessId);
  if (result.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  return result.status === "ok" ? result : { status: problemOf(result.status) };
}

const STATES: readonly OnboardingState[] = [
  "created",
  "discovery",
  "sources",
  "review",
  "preferences",
  "ready",
];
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
