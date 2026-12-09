import "server-only";
import type { components } from "@aibos/api-contracts";
import { UUID_PATTERN } from "../business/id";
import { isRecord, logShape, read, send, type ReadFailure, type WriteFailure } from "./call";
import { apiRequest, errorDetails, logFailure, type Options } from "./request";

// The setup agent's plain calls (T203): its session and the moves between steps, "לא עכשיו", how ready the Brain
// is, the interview as stored, and the undo of something the owner said there is none of. The send, which
// streams, is `chat/relay.ts`. Types come from the contract; the guards are shallow: the API checked every field.
type Schemas = components["schemas"];
export type OnboardingSession = Schemas["OnboardingSession"];
export type OnboardingState = Schemas["OnboardingState"];
export type OnboardingStatus = Schemas["OnboardingStatus"];
export type InterviewTurn = Schemas["InterviewTurn"];
export type InterviewView = Schemas["InterviewView"];
export type Chapter = Schemas["Chapter"];
export type ChapterMove = Schemas["ChapterMove"];

const CHAPTERS: readonly Chapter[] = [
  "sources",
  "business",
  "hours",
  "services",
  "policies",
  "later",
  "review",
  "ready",
] satisfies Chapter[];

const STATES: readonly OnboardingState[] = [
  "created",
  "sources",
  "discovery",
  "review",
  "ready",
] satisfies OnboardingState[];

const base = (businessId: string) => `/v1/businesses/${businessId}`;

function toSession(value: unknown): OnboardingSession | null {
  if (!isRecord(value) || !STATES.includes(value.state as OnboardingState)) return null;
  const ids = (list: unknown) => Array.isArray(list) && list.every((id) => typeof id === "string");
  if (!ids(value.skipped) || !ids(value.passed) || !CHAPTERS.includes(value.chapter as Chapter)) {
    return null;
  }
  return value as OnboardingSession;
}

function toStatus(value: unknown): OnboardingStatus | null {
  if (!isRecord(value) || !Number.isInteger(value.percent)) return null;
  const lists = [
    value.groups,
    value.missing,
    value.missing_critical,
    value.critical_by_none,
    value.chapters,
  ];
  return lists.every(Array.isArray) ? (value as OnboardingStatus) : null;
}

function toInterview(value: unknown): InterviewView | null {
  if (!isRecord(value) || typeof value.running !== "boolean" || !Array.isArray(value.turns)) {
    return null;
  }
  const turns = value.turns.every(
    (turn) => isRecord(turn) && Number.isInteger(turn.turn) && typeof turn.owner_text === "string",
  );
  const question = value.open_question;
  const asks =
    question === null ||
    (isRecord(question) &&
      typeof question.requirement === "string" &&
      (question.text === null || typeof question.text === "string"));
  return turns && asks && Array.isArray(value.moves) ? (value as InterviewView) : null;
}

export async function readSession(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; session: OnboardingSession } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const result = await read(
    `${base(businessId)}/onboarding/session`,
    accessToken,
    options,
    toSession,
  );
  return result.status === "ok" ? { status: "ok", session: result.value } : result;
}

export async function readStatus(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; readiness: OnboardingStatus } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const result = await read(
    `${base(businessId)}/onboarding-status`,
    accessToken,
    options,
    toStatus,
  );
  return result.status === "ok" ? { status: "ok", readiness: result.value } : result;
}

export async function readInterview(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; interview: InterviewView } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const result = await read(
    `${base(businessId)}/onboarding/messages`,
    accessToken,
    options,
    toInterview,
  );
  return result.status === "ok" ? { status: "ok", interview: result.value } : result;
}

// A write whose answer is the session.
async function sessionWrite(
  route: string,
  accessToken: string,
  options: Options,
  body?: unknown,
): Promise<{ status: "ok"; session: OnboardingSession } | WriteFailure> {
  const result = await send("POST", route, accessToken, options, 200, body);
  if (result.status === "refused") return { status: "error" };
  if (result.status !== "ok") return result;
  const session = toSession(result.body);
  if (session !== null) return { status: "ok", session };
  logShape("POST", route, 200);
  return { status: "error" };
}

// Starts the setup, or gives the session that is already there.
export async function startSession(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; session: OnboardingSession } | WriteFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  return sessionWrite(`${base(businessId)}/onboarding/session`, accessToken, options);
}

// Puts one requirement off. Safe to repeat.
export async function skipRequirement(
  accessToken: string,
  businessId: string,
  requirement: string,
  options: Options = {},
): Promise<{ status: "ok"; session: OnboardingSession } | WriteFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  return sessionWrite(`${base(businessId)}/onboarding/session/skip`, accessToken, options, {
    requirement,
  });
}

// Why a move was refused (409 `state_move_refused`): the API's own `type`s.
export type MoveRefusal = "not_started" | "stale" | "not_allowed";
const MOVE_REFUSALS: readonly MoveRefusal[] = ["not_started", "stale", "not_allowed"];

// Moves the setup from one chapter to another (T224 D1): the body names the chapter the screen was in (compare-and-set),
// and may carry the question to open first (`requirement`) and the useful ones the owner passes (`passing`).
export async function moveChapter(
  accessToken: string,
  businessId: string,
  move: ChapterMove,
  options: Options = {},
): Promise<MoveAnswer> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const route = `${base(businessId)}/onboarding/session/state`;
  return refusableWrite(route, accessToken, options, move);
}

// The sources step's answer (T223): whether the owner gave a website or files. The API keeps it and moves the setup
// to `discovery` in one step, only from `sources` (409 `stale` otherwise): the one writer of `has_sources`.
export async function chooseSources(
  accessToken: string,
  businessId: string,
  hasSources: boolean,
  options: Options = {},
): Promise<MoveAnswer> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const route = `${base(businessId)}/onboarding/session/sources`;
  return refusableWrite(route, accessToken, options, { has_sources: hasSources });
}

export type MoveAnswer =
  | { status: "ok"; session: OnboardingSession }
  | { status: "refused"; reason: MoveRefusal }
  | WriteFailure;

// A write whose answer is the session and whose 409 is a `state_move_refused` with a reason.
async function refusableWrite(
  route: string,
  accessToken: string,
  options: Options,
  body: unknown,
): Promise<MoveAnswer> {
  // A 409 here has its own code, which the shared `send` does not read, so this one is looked at first.
  const answer = await apiRequest("POST", route, accessToken, options, body);
  if (answer.kind === "answer" && answer.status === 409) {
    const code = (answer.body as { error?: { code?: unknown } } | null)?.error?.code;
    const reason = errorDetails(answer.body)
      .map(({ type }) => type)
      .find((type): type is MoveRefusal => MOVE_REFUSALS.includes(type as MoveRefusal));
    logFailure("POST", route, answer);
    return code === "state_move_refused" && reason !== undefined
      ? { status: "refused", reason }
      : { status: "error" };
  }
  if (answer.kind === "none") return { status: "unavailable" };
  if (answer.kind === "redirect") return { status: "error" };
  if (answer.status === 200) {
    const session = toSession(answer.body);
    if (session !== null) return { status: "ok", session };
    logShape("POST", route, 200);
    return { status: "error" };
  }
  if (answer.status === 401) return { status: "unauthenticated" };
  logFailure("POST", route, answer);
  if (answer.status === 403) return { status: "forbidden" };
  if (answer.status === 404) return { status: "not_found" };
  if (answer.status === 503) return { status: "unavailable" };
  return { status: "error" };
}

// Takes back "there is none". 404: it is not there any more (undone already, or another business's).
export async function undoNone(
  accessToken: string,
  businessId: string,
  noneId: string,
  options: Options = {},
): Promise<{ status: "ok" } | WriteFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  if (!UUID_PATTERN.test(noneId)) return { status: "not_found" };
  const route = `${base(businessId)}/brain/nones/${noneId}/undo`;
  const result = await send("POST", route, accessToken, options, 204);
  if (result.status === "ok") return { status: "ok" };
  return result.status === "refused" ? { status: "error" } : result;
}
