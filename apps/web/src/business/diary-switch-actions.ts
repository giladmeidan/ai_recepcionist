"use server";

import { refresh } from "next/cache";
import { readDiaryMode, readDiaryStaff } from "../api/diary";
import { readDraftStatus } from "../api/diary-draft";
import {
  copyBack,
  finishBack,
  leaveOwn,
  pressSwitch,
  readBack,
  readSwitchList,
  startBack,
  stayOnOwn,
  type BackChoice,
  type BackStay,
  type BackStep,
  type BackView,
  type SwitchFailure,
  type SwitchPress,
} from "../api/diary-switch";
import { redirectToSignIn } from "../auth/session";
import { openAction, type ActionContext } from "./action-context";
import { openNames } from "./diary-draft";
import { seenOf, type Loaded, type Person, type Seen, type SwitchProblem } from "./diary-switch";
import { parseBusinessId } from "./id";
import { diarySwitchPath } from "./sections";

// The actions of the page that switches diaries (T354). Each form holds `locale` and `business`, and what the owner chose
// as ids in one JSON field; the API checks all of it and decides who may. Nothing here logs: the answers hold names and the
// titles of the owner's events. Each ends where the API's answer ends; reading the state again after a lost one is the
// page's, because the browser may have lost it too.

type Context = Extract<ActionContext, { status: "ok" }>;

async function problem(context: Context, result: SwitchFailure): Promise<SwitchProblem> {
  switch (result.status) {
    case "unauthenticated":
      return redirectToSignIn(context.locale, context.path);
    case "not_found":
      return { status: "gone" };
    case "unchecked": {
      const read = await readDraftStatus(context.accessToken, context.businessId);
      const view = read.status === "ok" ? read.draft.draft : null;
      // With no draft to read, the page still says that something waits, and links to it.
      return { status: "unchecked", items: view ? openNames(view, result.items) : [] };
    }
    default:
      return result;
  }
}

// Ids only, made by the page. A field that is not JSON is the API's to refuse.
function json(form: FormData, name: string): unknown {
  const value = form.get(name);
  if (typeof value !== "string") return null;
  try {
    return JSON.parse(value);
  } catch {
    return null;
  }
}

async function activePeople(context: Context): Promise<Person[] | SwitchProblem> {
  const read = await readDiaryStaff(context.accessToken, context.businessId);
  if (read.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  if (read.status !== "ok") return { status: "error" };
  return read.staff.filter((one) => one.is_active).map(({ id, name }) => ({ id, name }));
}

// Which calendar is used, and then the list of that direction. Writes nothing.
export async function loadSwitchAction(form: FormData): Promise<Loaded> {
  const context = await openAction(form, diarySwitchPath);
  if (context.status !== "ok") return context;
  const { accessToken, businessId } = context;
  const use = await readDiaryMode(accessToken, businessId);
  if (use.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  if (use.status !== "ok") return { status: use.status === "not_found" ? "gone" : "error" };
  if (use.mode === "own") {
    const read = await readBack(accessToken, businessId);
    return read.status === "ok" ? { status: "back", view: read.value } : problem(context, read);
  }
  const [read, people] = await Promise.all([
    readSwitchList(accessToken, businessId),
    activePeople(context),
  ]);
  if (read.status !== "ok") return problem(context, read);
  if (!Array.isArray(people)) return people;
  return { status: "to_own", seen: seenOf(read.value), people };
}

export async function pressSwitchAction(
  form: FormData,
): Promise<
  { status: "switched" } | { status: "changed"; seen: Seen; people: Person[] } | SwitchProblem
> {
  const context = await openAction(form, diarySwitchPath);
  if (context.status !== "ok") return context;
  const press = json(form, "press") as SwitchPress;
  const result = await pressSwitch(context.accessToken, context.businessId, press);
  if (result.status !== "ok") return problem(context, result);
  if (result.changed === null) {
    refresh();
    return { status: "switched" };
  }
  const people = await activePeople(context);
  return Array.isArray(people)
    ? { status: "changed", seen: seenOf(result.changed), people }
    : people;
}

export async function startBackAction(
  form: FormData,
): Promise<{ status: "started"; view: BackView } | SwitchProblem> {
  const context = await openAction(form, diarySwitchPath);
  if (context.status !== "ok") return context;
  const result = await startBack(context.accessToken, context.businessId);
  return result.status === "ok"
    ? { status: "started", view: result.value }
    : problem(context, result);
}

type Choices = BackChoice[];
const choices = (form: FormData) => (json(form, "choices") ?? []) as Choices;

// One batch, from the appointment after `after`; from the first when there is none.
export async function copyBackAction(
  form: FormData,
): Promise<{ status: "copied"; step: BackStep } | SwitchProblem> {
  const context = await openAction(form, diarySwitchPath);
  if (context.status !== "ok") return context;
  const result = await copyBack(context.accessToken, context.businessId, {
    after: parseBusinessId(form.get("after")),
    choices: choices(form),
  });
  return result.status === "ok"
    ? { status: "copied", step: result.value }
    : problem(context, result);
}

export async function finishBackAction(
  form: FormData,
): Promise<{ status: "switched" } | { status: "incomplete"; view: BackView } | SwitchProblem> {
  const context = await openAction(form, diarySwitchPath);
  if (context.status !== "ok") return context;
  const result = await finishBack(context.accessToken, context.businessId, {
    choices: choices(form),
    removals: (json(form, "removals") ?? []) as string[],
  });
  if (result.status !== "ok") return problem(context, result);
  if (result.incomplete !== null) return { status: "incomplete", view: result.incomplete };
  refresh();
  return { status: "switched" };
}

export async function stayAction(
  form: FormData,
): Promise<{ status: "stayed"; stay: BackStay } | SwitchProblem> {
  const context = await openAction(form, diarySwitchPath);
  if (context.status !== "ok") return context;
  const result = await stayOnOwn(context.accessToken, context.businessId);
  return result.status === "ok"
    ? { status: "stayed", stay: result.value }
    : problem(context, result);
}

// With nothing copied. The page asked for the owner's own yes first.
export async function leaveAction(form: FormData): Promise<{ status: "switched" } | SwitchProblem> {
  const context = await openAction(form, diarySwitchPath);
  if (context.status !== "ok") return context;
  const result = await leaveOwn(context.accessToken, context.businessId);
  if (result.status !== "ok") return problem(context, result);
  refresh();
  return { status: "switched" };
}
