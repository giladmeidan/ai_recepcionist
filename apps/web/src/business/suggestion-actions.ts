"use server";

import { refresh } from "next/cache";
import {
  approveMany,
  approveProposal,
  linkProposal,
  rejectProposal,
  type DecisionRefusal,
  type DecisionResult,
  type NotApproved,
} from "../api/proposals";
import { redirectToSignIn } from "../auth/session";
import { getPathname, redirect } from "../i18n/navigation";
import { openAction, type ActionContext } from "./action-context";
import { fieldProblems, typedValues, type FieldProblem, type FormValues } from "./details-forms";
import { parseBusinessId as parseId, UUID_PATTERN } from "./id";
import { rememberApproval } from "./saved-change";
import { detailsPath, receptionistPath, suggestionPath } from "./sections";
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
  // "settled": approved with the others of its set closed (T209); "brainKept": the Brain's value was chosen and the
  // set closed; "linkedEntry" and "linkedSuggestion": a near name was said to be the same as an entry of the Brain or as
  // another suggestion, and nothing was decided.
  | ({
      status:
        | "approved"
        | "rejected"
        | "decided"
        | "settled"
        | "brainKept"
        | "linkedEntry"
        | "linkedSuggestion";
    } & Where)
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

// The field `decision` is the button: `approve`, `reject` or `keep` (reject the whole set, the Brain's value stays) for
// the one `proposal` and the others of its set (`also`, repeated); `link` (to the `entry` or the `suggestion`); or
// `many`, which approves every `line` that was sent, each line the ids of one fact, comma between. `seen` is what an
// approval says it was shown.
export async function decideAction(
  _previous: DecisionState,
  formData: FormData,
): Promise<DecisionState> {
  const decision = text(formData.get("decision"));
  // The settings of the receptionist (T211) say so: a person who signed in again comes back to them. Anything else
  // is the Business Brain's page.
  const back = text(formData.get("return")) === "receptionist" ? receptionistPath : detailsPath;
  const context = await openAction(formData, (id) => back(id));
  if (decision === "many") return decideMany(context, formData);

  const where = {
    id: text(formData.get("proposal")),
    group: text(formData.get("group")),
    previous: text(formData.get("previous")),
  };
  const kept = (problem: SuggestionProblem) => ({ status: "kept" as const, problem, ...where });
  if (context.status !== "ok") return kept(problemOfContext(context));
  const alsoClose = formData.getAll("also").map(text);
  if (alsoClose.some((id) => !UUID_PATTERN.test(id))) return kept("generic");
  const { accessToken, businessId } = context;
  const seen = text(formData.get("seen"));
  let result: DecisionResult;
  let status:
    "approved" | "rejected" | "settled" | "brainKept" | "linkedEntry" | "linkedSuggestion";
  switch (decision) {
    case "approve":
      result = await approveProposal(accessToken, businessId, where.id, seen, null, alsoClose);
      status = alsoClose.length > 0 ? "settled" : "approved";
      break;
    case "reject":
      result = await rejectProposal(accessToken, businessId, where.id, { alsoClose });
      status = "rejected";
      break;
    case "keep":
      result = await rejectProposal(accessToken, businessId, where.id, { alsoClose, seen });
      status = "brainKept";
      break;
    case "link": {
      const entry = text(formData.get("entry"));
      const suggestion = text(formData.get("suggestion"));
      if ((entry === "") === (suggestion === "")) return kept("generic");
      const to = entry === "" ? { proposal_id: suggestion } : { entry_id: entry };
      // `also` is the rest of the line the person answered for: it moves with it.
      result = await linkProposal(accessToken, businessId, where.id, to, alsoClose);
      status = entry === "" ? "linkedSuggestion" : "linkedEntry";
      break;
    }
    default:
      return kept("generic");
  }
  if (result.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  if (result.status === "ok") {
    refresh();
    return { status, ...where };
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
  // A line is a fact found more than once: bulk does not expand it, so every id of it goes (T209).
  const lines = formData.getAll("line").map((line) => text(line).split(",").filter(Boolean));
  const result = await approveMany(context.accessToken, context.businessId, lines.flat());
  if (result.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  if (result.status === "ok") {
    refresh();
    // What is told is by line: one that had any of its ids approved is approved, and a line that stayed is said once.
    const done = new Set(result.approved);
    const stayed = lines.filter((line) => !line.some((id) => done.has(id)));
    const notApproved = stayed.flatMap(
      (line) => result.notApproved.find(({ id }) => line.includes(id)) ?? [],
    );
    return { status: "many", approved: lines.length - stayed.length, notApproved };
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
  // The other values of its set that were shown beside the form: they close with it (T209).
  const alsoClose = formData.getAll("also").map(text);
  if (alsoClose.some((id) => !UUID_PATTERN.test(id))) return refused("generic");
  const result = await approveProposal(
    accessToken,
    businessId,
    proposalId,
    seen,
    form.write(values),
    alsoClose,
  );
  switch (result.status) {
    case "ok": {
      // The preferences are approved on their own screen and come back to it (T211).
      const href = name === "preferences" ? receptionistPath(businessId) : detailsPath(businessId);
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
