"use server";

import { refresh } from "next/cache";
import { rollbackVersion } from "../api/snapshots";
import { redirectToSignIn } from "../auth/session";
import { openAction } from "./action-context";
import { publishPath } from "./sections";

// What the history shows after a restore. `version` is the one asked for.
export type RollbackState =
  | { status: "idle" }
  | { status: "restored" | "already"; version: number }
  // That version is not there (the API's 404).
  | { status: "gone" | "forbidden" | "unavailable" | "error" };

// Makes an earlier version live (never gated: it was published once). Nothing is copied, the pointer moves; the
// page is drawn again, so the live version is the restored one.
export async function rollbackAction(
  _previous: RollbackState,
  formData: FormData,
): Promise<RollbackState> {
  const context = await openAction(formData, (id) => publishPath(id));
  if (context.status !== "ok") return context;
  const version = Number(formData.get("version"));
  const result = await rollbackVersion(context.accessToken, context.businessId, version);
  switch (result.status) {
    case "ok":
      refresh();
      return { status: result.changed ? "restored" : "already", version: result.version };
    case "unauthenticated":
      return redirectToSignIn(context.locale, context.path);
    case "not_found":
      return { status: "gone" };
    case "forbidden":
    case "unavailable":
      return result;
    default:
      return { status: "error" };
  }
}
