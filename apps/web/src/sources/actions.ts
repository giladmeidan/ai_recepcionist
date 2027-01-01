"use server";

import { addWebsite, readSources, type SourceView } from "../api/sources";
import { redirectToSignIn } from "../auth/session";
import { openAction } from "../business/action-context";
import { detailsPath } from "../business/sections";

// The one call the sources list makes from the browser besides the upload (which has routes of its own,
// `upload-routes.ts`): reading the list again, every 2 seconds while a document is on its way. A server action in the style of the setup
// screen's: the form holds `locale` and `business`, the session is checked on the server, and what comes back is
// plain data. Every member may read; the API decides.
export type SourcesRead =
  { status: "ok"; sources: SourceView[] } | { status: "not_found" | "unavailable" | "error" };

export async function readSourcesAction(formData: FormData): Promise<SourcesRead> {
  const context = await openAction(formData, detailsPath);
  if (context.status !== "ok") return context;
  const result = await readSources(context.accessToken, context.businessId);
  if (result.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  return result.status === "ok" ? result : { status: result.status };
}

// Asks for a website to be read (T207): the address the owner typed, as the API gets it (it decides what an address may
// be). A server action: the body is small, and the session is the server's. What comes back is plain data.
export type WebsiteAction =
  | { status: "added"; source: SourceView; duplicate: boolean }
  | { status: "refused"; code: string | null };

const MAX_TYPED = 10_000; // the API's own bound on the field; past it nothing is sent

export async function addWebsiteAction(formData: FormData): Promise<WebsiteAction> {
  const address = formData.get("address");
  if (typeof address !== "string" || address.length > MAX_TYPED) {
    return { status: "refused", code: "address_invalid" };
  }
  const context = await openAction(formData, detailsPath);
  if (context.status !== "ok") return { status: "refused", code: null };
  const result = await addWebsite(context.accessToken, context.businessId, address);
  if (result.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  return result.status === "ok"
    ? { status: "added", source: result.source, duplicate: result.duplicate }
    : result;
}
