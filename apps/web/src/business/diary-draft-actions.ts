"use server";

import { refresh } from "next/cache";
import { readBrain } from "../api/brain";
import { getBusiness } from "../api/businesses";
import { readBookingTemplates, type DiaryFailure } from "../api/diary";
import {
  answerDraftItem,
  confirmDraft,
  declineDraft,
  discardDraft,
  makeDraft,
  readDraftStatus,
  setDraftPerson,
} from "../api/diary-draft";
import { redirectToSignIn } from "../auth/session";
import { openAction, type ActionContext } from "./action-context";
import type { DiaryProblem } from "./diary-actions";
import { draftRequestOf } from "./diary-draft";
import { saveLengths, type LengthsSaved } from "./diary-lengths";
import { parseBusinessId } from "./id";
import { diaryDraftPath } from "./sections";

// The actions of the draft of our diary (T351). Each form holds `locale` and `business`; the API decides who may.
// Nothing here logs: the answers hold names and the owner's own words.

export type Confirmed = {
  added: string[];
  alreadyThere: string[];
  // Keys of the rules the confirm changed.
  rulesChanged: string[];
} & LengthsSaved;

export type DraftActionState =
  | { status: "idle" }
  | { status: "offer"; offer: boolean }
  | { status: "made" }
  | { status: "declined" }
  // The "no" changed nothing: there is a draft already.
  | { status: "drafted" }
  | { status: "discarded" }
  | { status: "answered" }
  | { status: "person" }
  | { status: "confirmed"; result: Confirmed }
  // The confirm waits for these items.
  | { status: "unchecked"; items: string[] }
  | { status: "invalid"; fields: string[] }
  | { status: DiaryProblem };

type Context = Extract<ActionContext, { status: "ok" }>;

const text = (form: FormData, name: string) => {
  const value = form.get(name);
  return typeof value === "string" ? value : "";
};

async function failed(context: Context, result: DiaryFailure): Promise<DraftActionState> {
  switch (result.status) {
    case "unauthenticated":
      return redirectToSignIn(context.locale, context.path);
    case "not_found":
      // The draft is no longer what the page shows: draw it again.
      refresh();
      return { status: "gone" };
    // A 422 or a taken name has no field on these buttons: only an item's editor says more (`answerDraftAction`).
    case "invalid":
    case "duplicate":
      return { status: "error" };
    default:
      return { status: result.status };
  }
}

// Whether to offer our diary now: asked when the setup's last chapter is drawn, since the team may have been told
// during this visit.
export async function readDraftOfferAction(form: FormData): Promise<DraftActionState> {
  const context = await openAction(form, diaryDraftPath);
  if (context.status !== "ok") return context;
  const read = await readDraftStatus(context.accessToken, context.businessId);
  if (read.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  return { status: "offer", offer: read.status === "ok" && read.draft.offer };
}

// A draft from what is known. The template and its lengths are chosen here, by T350's matching. Pressing again after
// a lost answer is safe: an open draft comes back as it is.
export async function makeDraftAction(
  _previous: DraftActionState,
  form: FormData,
): Promise<DraftActionState> {
  const context = await openAction(form, diaryDraftPath);
  if (context.status !== "ok") return context;
  const { accessToken, businessId } = context;
  const [business, list, brain] = await Promise.all([
    getBusiness(accessToken, businessId),
    readBookingTemplates(accessToken),
    readBrain(accessToken, businessId),
  ]);
  if ([business, list, brain].some((read) => read.status === "unauthenticated")) {
    return redirectToSignIn(context.locale, context.path);
  }
  if (business.status !== "ok" || list.status !== "ok" || brain.status !== "ok") {
    return { status: "error" };
  }
  const request = draftRequestOf(
    business.business.category,
    list.templates,
    brain.brain.services.map((one) => ({
      id: one.id,
      name: one.name,
      duration: one.duration_minutes ?? null,
    })),
  );
  const result = await makeDraft(accessToken, businessId, request);
  if (result.status === "unchecked") return { status: "error" };
  if (result.status !== "ok") return failed(context, result);
  refresh();
  return { status: "made" };
}

export async function declineDraftAction(
  _previous: DraftActionState,
  form: FormData,
): Promise<DraftActionState> {
  const context = await openAction(form, diaryDraftPath);
  if (context.status !== "ok") return context;
  const result = await declineDraft(context.accessToken, context.businessId);
  if (result.status === "unchecked") return { status: "error" };
  if (result.status !== "ok") return failed(context, result);
  // The API keeps an open or a confirmed draft, so what was saved is read back.
  const read = await readDraftStatus(context.accessToken, context.businessId);
  if (read.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  if (read.status !== "ok") return { status: "unavailable" };
  return { status: read.draft.state === "declined" ? "declined" : "drafted" };
}

export async function discardDraftAction(
  _previous: DraftActionState,
  form: FormData,
): Promise<DraftActionState> {
  const context = await openAction(form, diaryDraftPath);
  if (context.status !== "ok") return context;
  const result = await discardDraft(context.accessToken, context.businessId);
  if (result.status === "unchecked") return { status: "error" };
  if (result.status !== "ok") return failed(context, result);
  refresh();
  return { status: "discarded" };
}

// "Right" and "fix": `item` is the item's id, `answer` its whole value as JSON, which the API checks.
export async function answerDraftAction(
  _previous: DraftActionState,
  form: FormData,
): Promise<DraftActionState> {
  const context = await openAction(form, diaryDraftPath);
  if (context.status !== "ok") return context;
  let answer: unknown;
  try {
    answer = JSON.parse(text(form, "answer"));
  } catch {
    return { status: "error" };
  }
  const result = await answerDraftItem(
    context.accessToken,
    context.businessId,
    text(form, "item"),
    answer,
  );
  if (result.status === "unchecked") return { status: "error" };
  if (result.status === "invalid") return result;
  if (result.status !== "ok") return failed(context, result);
  refresh();
  return { status: "answered" };
}

export async function setDraftPersonAction(
  _previous: DraftActionState,
  form: FormData,
): Promise<DraftActionState> {
  const context = await openAction(form, diaryDraftPath);
  if (context.status !== "ok") return context;
  const employeeId = parseBusinessId(form.get("employee_id"));
  if (employeeId === null) return { status: "error" };
  const result = await setDraftPerson(
    context.accessToken,
    context.businessId,
    employeeId,
    text(form, "included") === "true",
  );
  if (result.status === "unchecked") return { status: "error" };
  if (result.status !== "ok") return failed(context, result);
  refresh();
  return { status: "person" };
}

// The confirm writes the team and the rules; the lengths the Brain does not hold yet are written after it, and those
// that fail are named. Pressing it again adds nothing and tries the lengths left.
export async function confirmDraftAction(
  _previous: DraftActionState,
  form: FormData,
): Promise<DraftActionState> {
  const context = await openAction(form, diaryDraftPath);
  if (context.status !== "ok") return context;
  const { accessToken, businessId } = context;
  const result = await confirmDraft(accessToken, businessId);
  if (result.status === "unchecked") {
    refresh();
    return result;
  }
  if (result.status !== "ok") return failed(context, result);
  const { added, already_there, rules_changed, lengths } = result.value;
  const wanted = lengths.map(({ service_id, minutes }) => ({
    id: service_id,
    minutes,
    name: text(form, `name-${service_id}`),
  }));
  let done: LengthsSaved = { saved: [], failed: [], skipped: [] };
  if (wanted.length > 0) {
    const brain = await readBrain(accessToken, businessId);
    if (brain.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
    if (brain.status !== "ok") {
      done.failed = wanted.map(({ name }) => ({ name, why: "unavailable" }));
    } else {
      const saved = await saveLengths(accessToken, businessId, brain.brain.services, wanted);
      if (saved.status === "unauthenticated") {
        return redirectToSignIn(context.locale, context.path);
      }
      done = { saved: saved.saved, failed: saved.failed, skipped: saved.skipped };
    }
  }
  refresh();
  return {
    status: "confirmed",
    result: {
      added: added.map((one) => one.name),
      alreadyThere: already_there.map((one) => one.name),
      rulesChanged: rules_changed,
      ...done,
    },
  };
}
