"use server";

import { refresh } from "next/cache";
import { publishBrain, type PublishRefusal } from "../api/brain";
import { redirectToSignIn } from "../auth/session";
import { openAction } from "./action-context";
import { detailsPath } from "./sections";

// What the publish panel shows after an attempt: never text, the form looks it up.
export type PublishState =
  | { status: "idle" }
  | { status: "published" | "unchanged"; version: number }
  | { status: "refused"; reasons: PublishRefusal[] }
  | { status: "forbidden" | "unavailable" | "error" };

// Publishes the business's details as they are now. Sending it twice is safe: the second one finds
// nothing changed. `refresh()` draws the page again, so the live version and the banner are the new ones.
export async function publishAction(
  _previous: PublishState,
  formData: FormData,
): Promise<PublishState> {
  const context = await openAction(formData, (id) => detailsPath(id));
  if (context.status !== "ok") return context;
  const result = await publishBrain(context.accessToken, context.businessId);
  switch (result.status) {
    case "ok":
      refresh();
      return { status: result.created ? "published" : "unchanged", version: result.version };
    case "unauthenticated":
      return redirectToSignIn(context.locale, context.path);
    case "refused":
    case "forbidden":
    case "unavailable":
      return result;
    default:
      return { status: "error" };
  }
}
