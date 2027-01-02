"use server";

import { refresh } from "next/cache";
import { readBrain } from "../api/brain";
import {
  readBookingTemplates,
  readDiarySettings,
  saveDiaryRules,
  type DiaryFailure,
} from "../api/diary";
import { redirectToSignIn } from "../auth/session";
import { openAction, type ActionContext } from "./action-context";
import { saveLengths, type LengthsSaved } from "./diary-lengths";
import {
  draftFromForm,
  lengthOf,
  planOf,
  rulesFromDraft,
  rulesOf,
  sameRules,
  type Change,
} from "./diary-settings";
import { parseBusinessId } from "./id";
import { diarySettingsPath } from "./sections";

// The actions of "הגדרת התורים" (T350). Each form holds `locale` and `business`; the API decides who may. Nothing
// here logs: the forms hold the business's own words.

export type { LengthProblem } from "./diary-lengths";

export type Applied = {
  status: "applied";
  template: string;
  changes: Change[];
} & LengthsSaved;

export type SettingsState =
  | { status: "idle" }
  | { status: "saved" }
  | { status: "invalid"; fields: string[] }
  // The settings are not those the review showed. Nothing was saved.
  | { status: "changed" }
  | Applied
  | { status: "too_many" | "forbidden" | "gone" | "unavailable" | "mode_refused" | "error" };

type Context = Extract<ActionContext, { status: "ok" }>;

const text = (form: FormData, name: string) => {
  const value = form.get(name);
  return typeof value === "string" ? value : "";
};

async function failed(context: Context, result: DiaryFailure): Promise<SettingsState> {
  switch (result.status) {
    case "unauthenticated":
      return redirectToSignIn(context.locale, context.path);
    case "not_found":
      refresh();
      return { status: "gone" };
    case "invalid":
      return result;
    case "duplicate":
    case "limit":
    case "paused":
      return { status: "error" };
    default:
      return { status: result.status };
  }
}

// The form's own save: every rule, as it stands on the screen.
export async function saveRulesAction(
  _previous: SettingsState,
  form: FormData,
): Promise<SettingsState> {
  const context = await openAction(form, diarySettingsPath);
  if (context.status !== "ok") return context;
  const rules = rulesFromDraft(draftFromForm(form), text(form, "template") || null);
  const result = await saveDiaryRules(context.accessToken, context.businessId, rules);
  if (result.status !== "ok") return failed(context, result);
  refresh();
  return { status: "saved" };
}

// The confirmed review: the template's rules where the owner set none, then the lengths, each only where the
// treatment still has none. `seen` is the rules the review was made from.
export async function applyTemplateAction(
  _previous: SettingsState,
  form: FormData,
): Promise<SettingsState> {
  const context = await openAction(form, diarySettingsPath);
  if (context.status !== "ok") return context;
  const { accessToken, businessId } = context;
  const lengths: [string, number][] = [];
  for (const [name, value] of form.entries()) {
    if (!name.startsWith("length-")) continue;
    const id = parseBusinessId(name.slice("length-".length));
    const minutes = typeof value === "string" ? lengthOf(value) : null;
    if (id === null || minutes === null) return { status: "error" };
    lengths.push([id, minutes]);
  }

  const [list, settings, brain] = await Promise.all([
    readBookingTemplates(accessToken),
    readDiarySettings(accessToken, businessId),
    readBrain(accessToken, businessId),
  ]);
  if ([list, settings, brain].some((read) => read.status === "unauthenticated")) {
    return redirectToSignIn(context.locale, context.path);
  }
  if (list.status !== "ok" || settings.status !== "ok" || brain.status !== "ok") {
    return { status: "error" };
  }
  const template = list.templates.find((one) => one.id === text(form, "template"));
  if (template === undefined) return { status: "error" };
  const stored = rulesOf(settings.settings);
  let seen;
  try {
    seen = rulesOf(JSON.parse(text(form, "seen")));
  } catch {
    return { status: "error" };
  }
  if (!sameRules(stored, seen)) {
    refresh();
    return { status: "changed" };
  }

  const plan = planOf(template, stored, list.templates, rulesOf(list.defaults), []);
  if (plan.writesRules) {
    const result = await saveDiaryRules(accessToken, businessId, plan.rules);
    if (result.status !== "ok") {
      // The API refused what the template holds: there is no field of this form to say it at.
      return result.status === "invalid" ? { status: "error" } : failed(context, result);
    }
  }

  const done = await saveLengths(
    accessToken,
    businessId,
    brain.brain.services,
    lengths.map(([id, minutes]) => ({ id, minutes, name: text(form, `name-${id}`) })),
  );
  if (done.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  const applied: Applied = {
    status: "applied",
    template: template.id,
    changes: plan.changes,
    saved: done.saved,
    failed: done.failed,
    skipped: done.skipped,
  };
  refresh();
  return applied;
}
