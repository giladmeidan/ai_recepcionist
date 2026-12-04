"use server";

import { refresh } from "next/cache";
import { undoChange, type UndoRefusal } from "../api/proposals";
import { redirectToSignIn } from "../auth/session";
import { openAction } from "./action-context";
import { detailsPath, parseSection } from "./sections";

// Keys of `Undo.problems`.
export type UndoProblem = UndoRefusal | "forbidden" | "gone" | "unavailable" | "generic";

// What came of an undo. `change` is the one it was about: a page can offer several.
export type UndoState =
  | { status: "idle" }
  // `published`: customers are answered from a version that has the change.
  | { status: "undone"; change: string; published: boolean }
  | { status: "kept"; change: string; problem: UndoProblem };

const text = (value: FormDataEntryValue | null) => (typeof value === "string" ? value : "");

// Takes back one save. The hidden field `change` says which; `section` is the page the form is on (none is the
// first page) and `published` comes back as it was sent: it only picks the words.
export async function undoAction(_previous: UndoState, formData: FormData): Promise<UndoState> {
  const change = text(formData.get("change"));
  const section = parseSection(text(formData.get("section")));
  const kept = (problem: UndoProblem): UndoState => ({ status: "kept", change, problem });

  const context = await openAction(formData, (id) => detailsPath(id, section ?? undefined));
  if (context.status !== "ok") {
    return kept(context.status === "unavailable" ? "unavailable" : "generic");
  }
  const result = await undoChange(context.accessToken, context.businessId, change);
  switch (result.status) {
    case "ok":
      refresh();
      return { status: "undone", change, published: formData.get("published") === "1" };
    case "unauthenticated":
      return redirectToSignIn(context.locale, context.path);
    case "refused":
      // The first page draws the change as it is now. A section's page has a form that may hold what was typed.
      if (section === null) refresh();
      return kept(result.reason);
    case "not_found":
      return kept("gone");
    case "forbidden":
    case "unavailable":
      return kept(result.status);
    default:
      return kept("generic");
  }
}
