"use server";

import { refresh } from "next/cache";
import { saveBrain, type WriteFailure } from "../api/brain";
import { redirectToSignIn } from "../auth/session";
import { redirect } from "../i18n/navigation";
import { openAction } from "./action-context";
import { formOf, isFormName, problemOf, type FieldProblem, type FormValues } from "./details-forms";
import { detailsPath } from "./sections";

// Keys of `DetailsForm.problems`, for what is about no field.
export type FormProblem = "limit" | "limitHours" | "forbidden" | "gone" | "unavailable" | "generic";

export type SaveState =
  | { status: "idle" | "saved" }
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
  const values = Object.fromEntries(form.fields.map((field) => [field, text(formData.get(field))]));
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
  const result = await saveBrain(
    context.accessToken,
    context.businessId,
    form.write(values, entryId),
  );

  switch (result.status) {
    case "ok":
      refresh();
      if (form.list) return redirect({ href: context.path, locale: context.locale });
      return { status: "saved" };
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

// Deletes one entry of a list, for good. One that is already gone ends the same way, at the list.
export async function deleteEntryAction(
  _previous: DeleteState,
  formData: FormData,
): Promise<DeleteState> {
  const name = formData.get("form");
  const form = isFormName(name) ? formOf(name) : null;
  if (!form?.list) return { status: "refused", problem: "generic" };
  const context = await openAction(formData, (id) => detailsPath(id, form.section));
  if (context.status !== "ok") {
    return {
      status: "refused",
      problem: context.status === "unavailable" ? "unavailable" : "generic",
    };
  }
  const result = await saveBrain(context.accessToken, context.businessId, {
    method: "DELETE",
    list: form.list,
    entryId: text(formData.get("entry")),
  });
  if (result.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  if (result.status !== "ok" && result.status !== "not_found") {
    return { status: "refused", problem: problemOfAnswer(result, false) };
  }
  refresh();
  return redirect({ href: context.path, locale: context.locale });
}
