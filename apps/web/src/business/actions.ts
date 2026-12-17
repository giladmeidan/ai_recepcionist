"use server";

import { hasLocale } from "next-intl";
import { createBusiness, type CreateField } from "../api/businesses";
import { AuthUnavailableError, redirectToSignIn, requireUser } from "../auth/session";
import { redirect } from "../i18n/navigation";
import { routing } from "../i18n/routing";
import { checkName, isCategory, isKnownTimeZone } from "./rules";

// A key of the `CreateBusiness` message group. The state holds keys, never text (the lint rule does
// not read `.ts` files), and the form looks the text up in the page's locale.
export type CreateBusinessErrorKey =
  | "errorNameRequired"
  | "errorName"
  | "errorTimeZone"
  | "errorCategory"
  | "errorUnavailable"
  | "errorLimit"
  | "errorGeneric";

// What the form shows after an attempt. The values are what the person submitted, so the form can
// show them again (React 19 resets an uncontrolled form once its action ends): the name as typed,
// the zone only when it is on the list, the category only when it is a known code, `""` otherwise.
// `errors.form` is an error that is about no field (unavailable, generic).
export type CreateBusinessState = {
  name: string;
  timeZone: string;
  category: string;
  errors: {
    name: CreateBusinessErrorKey | null;
    timeZone: CreateBusinessErrorKey | null;
    category: CreateBusinessErrorKey | null;
    form: CreateBusinessErrorKey | null;
  };
};

// Always this page's own path, never read from the request: it becomes `next` on the sign-in page.
const PATH = "/businesses/new";

// The locale the form was rendered in. It only picks the language of the redirect, so a forged
// value is harmless; anything unknown is Hebrew.
function localeOf(formData: FormData) {
  const value = formData.get("locale");
  return hasLocale(routing.locales, value) ? value : routing.defaultLocale;
}

// The submitted values as the form shows them again. Nothing here is trusted for anything but being
// echoed into a field's default value.
function echo(formData: FormData): Pick<CreateBusinessState, "name" | "timeZone" | "category"> {
  const name = formData.get("name");
  const timeZone = formData.get("time_zone");
  const category = formData.get("category");
  return {
    name: typeof name === "string" ? name : "",
    timeZone: isKnownTimeZone(timeZone) ? timeZone : "",
    category: isCategory(category) ? category : "",
  };
}

const NO_ERRORS: CreateBusinessState["errors"] = {
  name: null,
  timeZone: null,
  category: null,
  form: null,
};

// What a 422 on a field says. The API's own text is never used.
const FIELD_ERROR: Record<CreateField, "name" | "timeZone" | "category"> = {
  name: "name",
  time_zone: "timeZone",
  category: "category",
};
const FIELD_KEY: Record<CreateField, CreateBusinessErrorKey> = {
  name: "errorName",
  time_zone: "errorTimeZone",
  category: "errorCategory",
};

// Creates a business for the signed-in user. The order matters:
//  1. the session, before anything else is looked at (no session: a redirect; Auth down: an error);
//  2. every field is checked again, whatever the browser checked, and every problem is returned at
//     once without calling the API;
//  3. the API is called with a body built from the three checked values only: the form's other
//     fields (`id`, `role`, Next's own `$ACTION_*` fields) are never read, so none can be forwarded;
//  4. a created business sends the person to its dashboard, with the id the API made.
// Next compares the `Origin` header with the host for server actions, so a form posted from another
// site is refused before this runs. Nothing is logged here: the API client logs a status and a code,
// never an input.
export async function createBusinessAction(
  _previous: CreateBusinessState,
  formData: FormData,
): Promise<CreateBusinessState> {
  const locale = localeOf(formData);

  let accessToken: string;
  try {
    ({ accessToken } = await requireUser(locale, PATH));
  } catch (error) {
    // Auth is down: say so, and keep what was typed. A redirect would look like a sign-out.
    if (error instanceof AuthUnavailableError) {
      return { ...echo(formData), errors: { ...NO_ERRORS, form: "errorUnavailable" } };
    }
    throw error;
  }

  const values = echo(formData);
  const name = checkName(formData.get("name"));
  const timeZone = formData.get("time_zone");
  const category = formData.get("category");
  if (!name.ok || !isKnownTimeZone(timeZone) || !isCategory(category)) {
    return {
      ...values,
      errors: {
        ...NO_ERRORS,
        name: name.ok ? null : name.problem === "required" ? "errorNameRequired" : "errorName",
        timeZone: isKnownTimeZone(timeZone) ? null : "errorTimeZone",
        category: isCategory(category) ? null : "errorCategory",
      },
    };
  }

  const result = await createBusiness(accessToken, {
    name: name.name,
    time_zone: timeZone,
    category,
  });

  // Outside any `try`: `redirect` works by throwing. A new business lands on the setup agent (T203, owner decision 5).
  if (result.status === "ok")
    return redirect({ href: `/businesses/${result.business.id}/setup`, locale });
  if (result.status === "unauthenticated") return redirectToSignIn(locale, PATH);
  if (result.status === "unavailable") {
    return { ...values, errors: { ...NO_ERRORS, form: "errorUnavailable" } };
  }
  // T051: the account is at its most businesses; the typed values stay, the line says why nothing was created.
  if (result.status === "limit") {
    return { ...values, errors: { ...NO_ERRORS, form: "errorLimit" } };
  }
  if (result.status === "invalid" && result.fields.length > 0) {
    const errors = { ...NO_ERRORS };
    for (const field of result.fields) errors[FIELD_ERROR[field]] = FIELD_KEY[field];
    return { ...values, errors };
  }
  return { ...values, errors: { ...NO_ERRORS, form: "errorGeneric" } };
}
