"use server";

import { refresh } from "next/cache";
import { publishVersion, type PublishRefusal } from "../api/snapshots";
import { redirectToSignIn } from "../auth/session";
import { openAction } from "./action-context";
import { publishPath } from "./sections";

// What the publish screen shows after an attempt: never text, the screen looks it up.
export type PublishState =
  | { status: "idle" }
  | { status: "published" | "unchanged"; version: number }
  // 409: the draft is not the one that was approved (`changed`), or a gate is not passed.
  | { status: "refused"; refusal: PublishRefusal }
  | { status: "forbidden" | "unavailable" | "error" };

// Publishes the draft whose hash the owner approved (the hidden field `hash`, the one the screen was drawn with).
// Sending it twice is safe: the second one finds nothing changed. `refresh()` draws the page again, so the live
// version, the gates and the hash are the new ones, also after a refusal: what was refused is then in front of the
// owner, who approves again.
export async function publishAction(
  _previous: PublishState,
  formData: FormData,
): Promise<PublishState> {
  const context = await openAction(formData, (id) => publishPath(id));
  if (context.status !== "ok") return context;
  const hash = formData.get("hash");
  const result = await publishVersion(
    context.accessToken,
    context.businessId,
    typeof hash === "string" ? hash : "",
  );
  switch (result.status) {
    case "ok":
      refresh();
      return { status: result.created ? "published" : "unchanged", version: result.version };
    case "refused":
      refresh();
      return result;
    case "unauthenticated":
      return redirectToSignIn(context.locale, context.path);
    case "forbidden":
    case "unavailable":
      return result;
    default:
      return { status: "error" };
  }
}
