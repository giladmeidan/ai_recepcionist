"use server";

import { readBrain, saveBrain } from "../api/brain";
import { redirectToSignIn } from "../auth/session";
import { setupPath } from "../setup/paths";
import { openAction } from "./action-context";
import type { GoLive } from "./go-live";
import { loadGoLive } from "./overview-load";
import { DEFAULTS } from "./receptionist-configuration";

// The go-live checklist's two calls (T365). The API decides who may.

export type GoLiveRead = { status: "ok"; data: GoLive } | { status: "unavailable" };
export type BookingAnswer = { status: "saved" | "forbidden" | "unavailable" | "error" };

// What is left, asked when the setup's last chapter is drawn and when its tab is seen again. A single read that fails is
// a null inside the data.
export async function readGoLiveAction(form: FormData): Promise<GoLiveRead> {
  const context = await openAction(form, setupPath);
  if (context.status !== "ok") return { status: "unavailable" };
  return { status: "ok", data: await loadGoLive(context.locale, context.businessId, "ready") };
}

// Whether she books: the switch of "הגדרות המזכירה", for a business that never chose anything, so the rest is the defaults
// it already has. The Brain is read first and what was already chosen stands: the row is saved whole, and an old page
// must not undo it (a save in the moment between the two calls still would; the API has no conditional write here). The
// checklist then shows what is stored. `on` is the page the question was on, for the way back from sign-in.
export async function answerBookingAction(form: FormData): Promise<BookingAnswer> {
  const context = await openAction(form, (id) =>
    form.get("on") === "overview" ? `/businesses/${id}` : setupPath(id),
  );
  if (context.status !== "ok") return { status: context.status };
  const { accessToken, businessId } = context;
  const answer = form.get("book");
  if (answer !== "yes" && answer !== "no") return { status: "error" };

  const read = await readBrain(accessToken, businessId);
  if (read.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  if (read.status !== "ok") return { status: "unavailable" };
  if (read.brain.configuration != null) return { status: "saved" };

  const result = await saveBrain(accessToken, businessId, {
    method: "PUT",
    section: "configuration",
    body: { ...DEFAULTS, book: answer === "yes" },
  });
  switch (result.status) {
    case "ok":
      return { status: "saved" };
    case "unauthenticated":
      return redirectToSignIn(context.locale, context.path);
    case "forbidden":
    case "unavailable":
      return { status: result.status };
    default:
      return { status: "error" };
  }
}
