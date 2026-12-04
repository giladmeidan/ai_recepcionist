"use server";

import { refresh } from "next/cache";
import {
  approveMany,
  approveProposal,
  rejectProposal,
  type DecisionRefusal,
  type DecisionResult,
  type NotApproved,
} from "../api/proposals";
import { redirectToSignIn } from "../auth/session";
import { getPathname, redirect } from "../i18n/navigation";
import { openAction, type ActionContext } from "./action-context";
import { fieldProblems, typedValues, type FieldProblem, type FormValues } from "./details-forms";
import { parseBusinessId as parseId } from "./id";
import { rememberApproval } from "./saved-change";
import { detailsPath, suggestionPath } from "./sections";
import { changedValues, isSuggestionForm, SUGGESTION_FORMS } from "./suggestion-forms";

// The decisions on what was suggested: on the first page (`decideAction`) and on a suggestion's own page
// (`approveEditedAction`). Everything is checked again by the API, under its lock.

// Keys of `Suggestions.problems`. "Already decided" is not one: it is what came of it.
export type SuggestionProblem =
  | Exclude<DecisionRefusal, "decided">
  | "duplicate"
  | "limit"
  | "forbidden"
  | "gone"
  | "unavailable"
  | "generic";

// What came of a decision on the first page. The suggestion that was decided leaves the list, so the form says where
// it was (`group`, and `previous`, the suggestion before it), which comes back as it was sent.
type Where = { id: string; group: string; previous: string };
export type DecisionState =
  | { status: "idle" }
  | ({ status: "approved" | "rejected" | "decided" } & Where)
  | ({ status: "kept"; problem: SuggestionProblem } & Where)
  | { status: "many"; approved: number; notApproved: NotApproved[] }
  | { status: "manyKept"; problem: SuggestionProblem };

const text = (value: FormDataEntryValue | null) => (typeof value === "string" ? value : "");

const problemOfContext = (context: Exclude<ActionContext, { status: "ok" }>) =>
  context.status === "unavailable" ? "unavailable" : "generic";

function problemOf(
  result: Exclude<DecisionResult, { status: "ok" | "unauthenticated" }>,
): SuggestionProblem | "decided" {
  switch (result.status) {
    case "refused":
      return result.reason;
    case "not_found":
      return "gone";
    case "duplicate":
    case "limit":
    case "forbidden":
    case "unavailable":
      return result.status;
    default:
      return "generic";
  }
}

// After these the page is drawn again, so it shows what is so now. After the others the API may not answer.
const redraws = (problem: SuggestionProblem) => problem !== "unavailable" && problem !== "generic";

// The field `decision` is the button: `approve` or `reject` for the one `proposal`, or `many`, which approves every
// `proposal` that was sent. `seen` is what an approval says it was shown.
export async function decideAction(
  _previous: DecisionState,
  formData: FormData,
): Promise<DecisionState> {
  const decision = text(formData.get("decision"));
  const context = await openAction(formData, (id) => detailsPath(id));
  if (decision === "many") return decideMany(context, formData);

  const where = {
    id: text(formData.get("proposal")),
    group: text(formData.get("group")),
    previous: text(formData.get("previous")),
  };
  const kept = (problem: SuggestionProblem) => ({ status: "kept" as const, problem, ...where });
  if (context.status !== "ok") return kept(problemOfContext(context));
  if (decision !== "approve" && decision !== "reject") return kept("generic");
  const { accessToken, businessId } = context;
  const result =
    decision === "approve"
      ? await approveProposal(accessToken, businessId, where.id, text(formData.get("seen")))
      : await rejectProposal(accessToken, businessId, where.id);
  if (result.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  if (result.status === "ok") {
    refresh();
    return { status: decision === "approve" ? "approved" : "rejected", ...where };
  }
  const problem = problemOf(result);
  if (problem === "decided") {
    refresh();
    return { status: "decided", ...where };
  }
  if (redraws(problem)) refresh();
  return kept(problem);
}

async function decideMany(context: ActionContext, formData: FormData): Promise<DecisionState> {
  if (context.status !== "ok") return { status: "manyKept", problem: problemOfContext(context) };
  const ids = formData.getAll("proposal").map(text);
  const result = await approveMany(context.accessToken, context.businessId, ids);
  if (result.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  if (result.status === "ok") {
    refresh();
    const { approved, notApproved } = result;
    return { status: "many", approved: approved.length, notApproved };
  }
  // A whole call is never "already decided": that is a reason of one suggestion.
  const problem = problemOf(result);
  if (problem === "decided") return { status: "manyKept", problem: "generic" };
  if (redraws(problem)) refresh();
  return { status: "manyKept", problem };
}

// What came of the form on a suggestion's own page. `changed` is what the person changed in it (`changedValues`).
export type EditedState =
  | { status: "idle" }
  | { status: "decided" }
  | {
      status: "refused";
      changed: FormValues;
      fields: Record<string, FieldProblem>;
      problem: SuggestionProblem | null;
    };

// Approves one suggestion with what is in its form, and ends on the first page. Already decided: the page itself
// then says so. After the problem `changed` the page is drawn again: what the person changed stays, and everything else
// in the form, and beside it, is the entry as it is now.
export async function approveEditedAction(
  _previous: EditedState,
  formData: FormData,
): Promise<EditedState> {
  const name = formData.get("form");
  if (!isSuggestionForm(name)) {
    return { status: "refused", changed: {}, fields: {}, problem: "generic" };
  }
  const form = SUGGESTION_FORMS[name];
  const values = typedValues(form, formData);
  const changed = changedValues(form, formData);
  const refused = (
    problem: SuggestionProblem | null,
    fields: Record<string, FieldProblem> = {},
  ): EditedState => ({ status: "refused", changed, fields, problem });

  const proposalId = parseId(formData.get("proposal"));
  if (proposalId === null) return refused("generic");
  const context = await openAction(formData, (id) => suggestionPath(id, proposalId));
  if (context.status !== "ok") return refused(problemOfContext(context));
  const { accessToken, businessId, locale } = context;
  const seen = text(formData.get("seen"));
  const result = await approveProposal(
    accessToken,
    businessId,
    proposalId,
    seen,
    form.write(values),
  );
  switch (result.status) {
    case "ok": {
      const href = detailsPath(businessId);
      await rememberApproval(getPathname({ href, locale }));
      refresh();
      return redirect({ href, locale });
    }
    case "unauthenticated":
      return redirectToSignIn(locale, context.path);
    case "invalid":
    case "duplicate": {
      const fields = fieldProblems(form, values, result);
      return refused(Object.keys(fields).length > 0 ? null : "generic", fields);
    }
  }
  const problem = problemOf(result);
  if (problem === "decided") {
    refresh();
    return { status: "decided" };
  }
  if (problem === "changed") refresh();
  return refused(problem);
}
