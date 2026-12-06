"use server";

import { readSources, type SourceView } from "../api/sources";
import { redirectToSignIn } from "../auth/session";
import { openAction } from "../business/action-context";
import { detailsPath } from "../business/sections";

// The one call the sources list makes from the browser besides the upload (which is the relay's, `sources/relay.ts`):
// reading the list again, every 2 seconds while a document is being read. A server action in the style of the setup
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
