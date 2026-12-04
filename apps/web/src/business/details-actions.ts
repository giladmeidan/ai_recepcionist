"use server";

import { refresh } from "next/cache";
import { saveBrain } from "../api/brain";
import type { WriteFailure } from "../api/call";
import { redirectToSignIn } from "../auth/session";
import { getPathname, redirect } from "../i18n/navigation";
import { openAction, type ActionContext } from "./action-context";
import {
  formOf,
  isFormName,
  problemOf,
  typedValues,
  type FieldProblem,
  type FormValues,
} from "./details-forms";
import { KIND_OF } from "./entries";
import { rememberChange, withChange, type SavedNote } from "./saved-change";
import { detailsPath } from "./sections";

// Keys of `DetailsForm.problems`, for what is about no field.
export type FormProblem = "limit" | "limitHours" | "forbidden" | "gone" | "unavailable" | "generic";

export type SaveState =
  | { status: "idle" }
  // `change` is what the save changed, to undo; none when that is nothing, or not certain.
  | { status: "saved"; change?: string }
  // `values` is everything that was typed: React 19 resets a form after its action, and the fields start
  // again from these.
  | {
      status: "refused";
      values: FormValues;
      fields: Record<string, FieldProblem>;
      problem: FormProblem | null;
    };

export type DeleteState = { status: "idle" } | { status: "refused"; problem: FormProblem };

const text = (value: FormDataEntryValue | null) => (typeof value === "string" ? value : "");

function problemOfAnswer(result: WriteFailure, hours: boolean): FormProblem {
  switch (result.status) {
    case "limit":
      return hours ? "limitHours" : "limit";
    case "forbidden":
    case "unavailable":
      return result.status;
    default:
      return "generic";
  }
}

// Ends on the list of the entry, drawn again, with the change it can undo there.
async function backToList(
  context: Extract<ActionContext, { status: "ok" }>,
  what: SavedNote["what"],
  change: string | null,
): Promise<never> {
  const { path: href, locale } = context;
  if (change !== null) await rememberChange(getPathname({ href, locale }), { what, change });
  refresh();
  return redirect({ href, locale });
}

// Saves one form of the details pages. The hidden field `form` says which, `entry` which entry of a list
// (none is a new one). Only the form's own fields are read. A list entry then goes back to its list;
// the other forms stay and say so. `refresh()` draws the layout and the page again, so the sidebar's city and
// the fields are what is stored now.
export async function saveDetailsAction(
  _previous: SaveState,
  formData: FormData,
): Promise<SaveState> {
  const name = formData.get("form");
  if (!isFormName(name)) {
    return { status: "refused", values: {}, fields: {}, problem: "generic" };
  }
  const form = formOf(name);
  const values = typedValues(form, formData);
  const refused = (problem: FormProblem | null, fields: Record<string, FieldProblem> = {}) => ({
    status: "refused" as const,
    values,
    fields,
    problem,
  });

  const context = await openAction(formData, (id) => detailsPath(id, form.section));
  if (context.status !== "ok") {
    return refused(context.status === "unavailable" ? "unavailable" : "generic");
  }
  const entryId = form.list && formData.has("entry") ? text(formData.get("entry")) : null;
  const entry = form.list && (entryId === null ? "added" : { id: entryId });
  const { result, change } = await withChange(context, { kind: KIND_OF[name], entry }, () =>
    saveBrain(context.accessToken, context.businessId, form.write(values, entryId)),
  );

  switch (result.status) {
    case "ok":
      if (form.list) return backToList(context, "saved", change);
      refresh();
      return { status: "saved", change: change ?? undefined };
    case "unauthenticated":
      return redirectToSignIn(context.locale, context.path);
    case "not_found":
      return refused(entryId === null ? "generic" : "gone");
    case "invalid":
    case "duplicate": {
      const taken = result.status === "duplicate";
      const fields: Record<string, FieldProblem> = {};
      for (const path of taken ? [result.field] : result.fields) {
        const field = form.fieldOf ? form.fieldOf(path, values) : path;
        if (!form.fields.includes(field)) continue;
        fields[field] = !taken
          ? problemOf(field, values[field])
          : field === "on_date"
            ? "dateTaken"
            : "nameTaken";
      }
      // A place the form does not have is an error about no field.
      return refused(Object.keys(fields).length > 0 ? null : "generic", fields);
    }
    default:
      return refused(problemOfAnswer(result, form.section === "hours"));
  }
}

// Deletes one entry of a list. One that is already gone ends the same way, at the list.
export async function deleteEntryAction(
  _previous: DeleteState,
  formData: FormData,
): Promise<DeleteState> {
  const name = formData.get("form");
  const list = isFormName(name) ? formOf(name).list : undefined;
  if (!isFormName(name) || !list) return { status: "refused", problem: "generic" };
  const context = await openAction(formData, (id) => detailsPath(id, formOf(name).section));
  if (context.status !== "ok") {
    return {
      status: "refused",
      problem: context.status === "unavailable" ? "unavailable" : "generic",
    };
  }
  const entryId = text(formData.get("entry"));
  const saved = { kind: KIND_OF[name], entry: { id: entryId } };
  const { result, change } = await withChange(context, saved, () =>
    saveBrain(context.accessToken, context.businessId, { method: "DELETE", list, entryId }),
  );
  if (result.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  if (result.status !== "ok" && result.status !== "not_found") {
    return { status: "refused", problem: problemOfAnswer(result, false) };
  }
  return backToList(context, "deleted", change);
}
