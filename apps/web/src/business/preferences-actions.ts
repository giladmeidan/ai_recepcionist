"use server";

import type { components } from "@aibos/api-contracts";
import { refresh } from "next/cache";
import type { PreferencesSuggestion } from "../api/preferences";
import { suggestPreferences } from "../api/preferences";
import {
  approveProposal,
  rejectProposal,
  type DecisionResult,
  type EditedEntry,
} from "../api/proposals";
import { redirectToSignIn } from "../auth/session";
import { openAction } from "./action-context";
import { UUID_PATTERN } from "./id";
import { PREFERENCE_FIELDS, type PreferenceField } from "./receptionist-view";
import { receptionistPath } from "./sections";

// The two buttons that ask the setup agent for a suggestion, "הצעה מהתיאור" and "הצעה מתוך הראיון" (T211, T227), and the
// one that commits the owner's decisions on what it made, field by field. The decisions of the Business Brain's own
// pages are `suggestion-actions.ts`'s; this one goes through the same routes (T201).

// Keys of `Receptionist.suggest.problems`.
export type SuggestProblem =
  | "model_failed"
  | "model_unavailable"
  | "busy"
  | "forbidden"
  | "gone"
  | "unavailable"
  | "generic"
  // The description is too short (nothing is asked), too long (nothing is asked), or the API said 422.
  | "descriptionEmpty"
  | "descriptionLong"
  | "invalid";

export type SuggestState =
  | { status: "idle" }
  // `reason` is the API's: what the screen says about the press (`Receptionist.suggest.done`).
  | { status: "done"; reason: PreferencesSuggestion["reason"] }
  | { status: "failed"; problem: SuggestProblem };

const failed = (problem: SuggestProblem): SuggestState => ({ status: "failed", problem });

// The API's own limits of a description (2 to 2,000 characters after trimming), counted in characters as it counts
// them: a letter outside the basic plane is one. Checked here so that a plain mistake never costs a call.
const MIN_DESCRIPTION = 2;
const MAX_DESCRIPTION = 2000;

// Asks the setup agent for a suggestion: from the form's `description` when it has the field (even empty: the owner
// pressed the box's button), else from the interview. The page is drawn again where one was made, so the screen shows
// it. A press that fails writes nothing and the button is usable again.
export async function suggestPreferencesAction(
  _previous: SuggestState,
  formData: FormData,
): Promise<SuggestState> {
  const context = await openAction(formData, receptionistPath);
  if (context.status !== "ok")
    return failed(context.status === "unavailable" ? "unavailable" : "generic");
  const asked = formData.get("description");
  const description = typeof asked === "string" ? asked.trim() : null;
  if (description !== null) {
    const length = [...description].length;
    if (length < MIN_DESCRIPTION) return failed("descriptionEmpty");
    if (length > MAX_DESCRIPTION) return failed("descriptionLong");
  }
  const result = await suggestPreferences(context.accessToken, context.businessId, description);
  switch (result.status) {
    case "ok":
      if (result.suggestion.reason === "suggested") refresh();
      return { status: "done", reason: result.suggestion.reason };
    case "unauthenticated":
      return redirectToSignIn(context.locale, context.path);
    case "model":
      return failed(result.code);
    case "busy":
    case "forbidden":
    case "unavailable":
    case "invalid":
      return failed(result.status);
    case "not_found":
      return failed("gone");
    default:
      return failed("generic");
  }
}

// What came of "שמירת ההחלטות" (and of "אישור הכול"). "partly": some fields were approved or edited and some rejected,
// which is one approval with the chosen values (the owner's, as T201 says of an edit). A decision that was refused
// writes nothing.
export type CommitProblem =
  | "changed"
  | "incomplete"
  | "forbidden"
  | "gone"
  | "unavailable"
  | "generic"
  // A field has no choice yet / a field chosen to edit is empty / the API refused a value.
  | "unchosen"
  | "editEmpty"
  | "invalid";
export type CommitState =
  | { status: "idle" }
  | { status: "approved" | "partly" | "rejected" | "decided" }
  // `fields` and `proposal` come with "unchosen": which fields still have no choice, in which suggestion.
  | { status: "kept"; problem: CommitProblem; fields?: PreferenceField[]; proposal?: string };

type Prefs = components["schemas"]["PreferencesData"];
const LENGTHS = ["short", "balanced", "detailed"] as const;
const CODE = /^[a-z]{2}$/;
const REDRAWS: readonly CommitProblem[] = ["changed", "incomplete", "forbidden", "gone"];
const kept = (problem: CommitProblem): CommitState => ({ status: "kept", problem });
const text = (value: FormDataEntryValue | null) => (typeof value === "string" ? value : "");
const isField = (name: string): name is PreferenceField =>
  (PREFERENCE_FIELDS as readonly string[]).includes(name);

const textOf = (value: unknown) =>
  typeof value === "string" && value.trim() !== "" ? value : null;
const lengthOf = (value: unknown) => LENGTHS.find((length) => length === value) ?? null;
const codesOf = (value: unknown): string[] | null =>
  Array.isArray(value) &&
  value.length > 0 &&
  value.every((c) => typeof c === "string" && CODE.test(c))
    ? (value as string[])
    : null;

// The Brain's row as the screen showed it, whatever else it held: the entry a partial approval is laid on.
function storedOf(sent: string): Prefs {
  let row: Record<string, unknown> = {};
  try {
    const parsed: unknown = JSON.parse(sent);
    if (typeof parsed === "object" && parsed !== null) row = parsed as Record<string, unknown>;
  } catch {
    // an entry that was not there
  }
  return {
    tone: textOf(row.tone),
    reply_length: lengthOf(row.reply_length),
    greeting: textOf(row.greeting),
    languages: codesOf(row.languages) ?? ["he"],
    topics_to_avoid: textOf(row.topics_to_avoid),
    handoff_rules: textOf(row.handoff_rules),
  };
}

// One field's value as the owner chose it: the one that was suggested (`value.<field>`, as it was shown) or the one
// typed (`<field>`). A string for a text, a code for the length, the codes of the languages (`he_en`).
function chosenValue(
  field: PreferenceField,
  choice: "approve" | "edit",
  formData: FormData,
): Partial<Prefs> | CommitProblem {
  let raw: unknown;
  if (choice === "edit") {
    raw = text(formData.get(field));
    if (field === "languages") raw = (raw as string).split("_");
    else if (field !== "reply_length" && (raw as string).trim() === "") return "editEmpty";
  } else {
    try {
      raw = JSON.parse(text(formData.get(`value.${field}`)));
    } catch {
      return "generic";
    }
  }
  if (field === "reply_length") {
    const length = lengthOf(raw);
    return length === null ? "generic" : { reply_length: length };
  }
  if (field === "languages") {
    const codes = codesOf(raw);
    return codes === null ? "generic" : { languages: codes };
  }
  const value = textOf(raw);
  return value === null ? "generic" : { [field]: (raw as string).trim() };
}

function committed(result: DecisionResult, done: CommitState): CommitState {
  if (result.status === "ok") return done;
  switch (result.status) {
    case "refused":
      return result.reason === "decided" ? { status: "decided" } : kept(result.reason);
    case "invalid":
      return kept("invalid");
    case "not_found":
      return kept("gone");
    case "forbidden":
    case "unavailable":
      return kept(result.status);
    default:
      return kept("generic");
  }
}

// Commits the owner's choices on one open suggestion of the receptionist's settings. `decision` is `all` ("אישור הכול":
// the whole approval, as it is) or `save`: every field of the suggestion (`field`, repeated) has a `choice.<field>`.
// All approved as suggested is the approval as it is; all rejected is the rejection; anything else is one approval
// with the entry `edited` = what the Brain holds (`stored`) with the chosen values laid on it. `seen` is what the
// owner was shown: the API refuses when the Brain moved, and nothing is written.
export async function decideFieldsAction(
  _previous: CommitState,
  formData: FormData,
): Promise<CommitState> {
  const context = await openAction(formData, receptionistPath);
  if (context.status !== "ok")
    return kept(context.status === "unavailable" ? "unavailable" : "generic");
  const { accessToken, businessId } = context;
  const proposal = text(formData.get("proposal"));
  const also = formData.getAll("also").map(text);
  if (![proposal, ...also].every((id) => UUID_PATTERN.test(id))) return kept("generic");
  const seen = text(formData.get("seen"));

  let result: DecisionResult;
  let done: CommitState = { status: "approved" };
  const decision = text(formData.get("decision"));
  if (decision === "all") {
    result = await approveProposal(accessToken, businessId, proposal, seen, null, also);
  } else if (decision === "save") {
    const fields = formData.getAll("field").map(text);
    if (fields.length === 0 || !fields.every(isField)) return kept("generic");
    const choices = fields.map((field) => text(formData.get(`choice.${field}`)));
    const open = fields.filter(
      (_field, i) => !["approve", "edit", "reject"].includes(choices[i] as string),
    );
    if (open.length > 0) {
      return { status: "kept", problem: "unchosen", fields: open, proposal };
    }
    if (choices.every((choice) => choice === "reject")) {
      result = await rejectProposal(accessToken, businessId, proposal, { alsoClose: also });
      done = { status: "rejected" };
    } else if (
      choices.every((choice) => choice === "approve") &&
      text(formData.get("whole")) === "1"
    ) {
      result = await approveProposal(accessToken, businessId, proposal, seen, null, also);
    } else {
      const body = storedOf(text(formData.get("stored")));
      for (const [i, field] of fields.entries()) {
        if (choices[i] === "reject") continue;
        const value = chosenValue(
          field as PreferenceField,
          choices[i] as "approve" | "edit",
          formData,
        );
        if (typeof value === "string") return kept(value);
        Object.assign(body, value);
      }
      const edited: EditedEntry = { kind: "preferences", body };
      result = await approveProposal(accessToken, businessId, proposal, seen, edited, also);
      if (choices.includes("reject")) done = { status: "partly" };
    }
  } else {
    return kept("generic");
  }
  if (result.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  const state = committed(result, done);
  // What was decided, or is not what was shown, is drawn again; after the others the API may not have answered.
  if (state.status !== "kept" || REDRAWS.includes(state.problem)) refresh();
  return state;
}
