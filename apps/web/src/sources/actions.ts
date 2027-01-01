"use server";

import { addWebsite, readSources, type SourceView } from "../api/sources";
import {
  AuthUnavailableError,
  currentSession,
  redirectToSignIn,
  type Session,
} from "../auth/session";
import { openAction } from "../business/action-context";
import { parseBusinessId } from "../business/id";
import { detailsPath } from "../business/sections";

// The one call the sources list makes from the browser besides the upload (which has routes of its own,
// `upload-routes.ts`): reading the list again, every 2 seconds while a document is on its way. A server action in the style of the setup
// screen's: the form holds `locale` and `business`, the session is checked on the server, and what comes back is
// plain data. Every member may read; the API decides. Signed out goes to sign-in, unless the form asks to `stay`
// (`upload.ts`, `listForm`): then it is answered `signed_out`.
export type SourcesRead =
  | { status: "ok"; sources: SourceView[] }
  | { status: "signed_out" | "not_found" | "unavailable" | "error" };

// Not `openAction`, which redirects by itself when there is no session.
async function readStaying(formData: FormData): Promise<SourcesRead> {
  const businessId = parseBusinessId(formData.get("business"));
  if (businessId === null) return { status: "error" };
  let session: Session | null;
  try {
    session = await currentSession();
  } catch (error) {
    if (error instanceof AuthUnavailableError) return { status: "unavailable" };
    throw error;
  }
  if (session === null) return { status: "signed_out" };
  const result = await readSources(session.accessToken, businessId);
  if (result.status === "unauthenticated") return { status: "signed_out" };
  return result.status === "ok" ? result : { status: result.status };
}

export async function readSourcesAction(formData: FormData): Promise<SourcesRead> {
  if (formData.get("stay") === "1") return readStaying(formData);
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
