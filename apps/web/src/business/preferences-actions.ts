"use server";

import { refresh } from "next/cache";
import type { PreferencesSuggestion } from "../api/preferences";
import { suggestPreferences } from "../api/preferences";
import { redirectToSignIn } from "../auth/session";
import { openAction } from "./action-context";
import { receptionistPath } from "./sections";

// The button "הצעה מתוך הראיון" (T211). The decisions on what it makes are `suggestion-actions.ts`'s.

// Keys of `Receptionist.suggest.problems`.
export type SuggestProblem =
  "model_failed" | "model_unavailable" | "busy" | "forbidden" | "gone" | "unavailable" | "generic";

export type SuggestState =
  | { status: "idle" }
  // `reason` is the API's: what the screen says about the press (`Receptionist.suggest.done`).
  | { status: "done"; reason: PreferencesSuggestion["reason"] }
  | { status: "failed"; problem: SuggestProblem };

const failed = (problem: SuggestProblem): SuggestState => ({ status: "failed", problem });

// Asks the setup agent for a suggestion. The page is drawn again where one was made, so the screen shows it. A press
// that fails writes nothing and the button is usable again.
export async function suggestPreferencesAction(
  _previous: SuggestState,
  formData: FormData,
): Promise<SuggestState> {
  const context = await openAction(formData, receptionistPath);
  if (context.status !== "ok")
    return failed(context.status === "unavailable" ? "unavailable" : "generic");
  const result = await suggestPreferences(context.accessToken, context.businessId);
  switch (result.status) {
    case "ok":
      if (result.suggestion.reason === "suggested") refresh();
      return { status: "done", reason: result.suggestion.reason };
    case "unauthenticated":
      return redirectToSignIn(context.locale, context.path);
    case "model":
      return failed(result.code);
    case "busy":
    case "forbidden":
    case "unavailable":
      return failed(result.status);
    case "not_found":
      return failed("gone");
    default:
      return failed("generic");
  }
}
