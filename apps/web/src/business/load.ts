import "server-only";
import { cache } from "react";
import { notFound } from "next/navigation";
import { getBusiness, type BusinessView } from "../api/businesses";
import { AuthUnavailableError, redirectToSignIn, requireUser } from "../auth/session";
import type { AppLocale } from "../i18n/locale";

export type BusinessLoad = { status: "ok"; business: BusinessView } | { status: "error" };

// The one place the dashboard's data is read: the session check, then `GET /v1/businesses/{id}`.
// The segment's layout and its page both call it, and React `cache` makes that one API call per
// request (outside a server render, in the unit tests, it does not cache). It ends the request
// itself where the answer is not a business to show:
//  - no session, or the API refuses the token: a redirect to sign-in, whose `next` is built from the
//    validated id, never from the request path;
//  - the API says 404 (another user's business and an id that does not exist look the same): the
//    not-found page, which the layout can send as a real 404 because no loading boundary is above it.
// Auth or the API being down is a result, not a throw: the caller shows its error state.
export const loadBusiness = cache(async (locale: AppLocale, id: string): Promise<BusinessLoad> => {
  const path = `/businesses/${id}`;
  let accessToken: string;
  try {
    ({ accessToken } = await requireUser(locale, path));
  } catch (error) {
    // Auth is down: say so. A redirect here would look like a sign-out.
    if (error instanceof AuthUnavailableError) return { status: "error" };
    throw error;
  }

  const result = await getBusiness(accessToken, id);
  if (result.status === "unauthenticated") return redirectToSignIn(locale, path);
  if (result.status === "not_found") notFound();
  if (result.status === "error") return { status: "error" };
  return { status: "ok", business: result.business };
});
