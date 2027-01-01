"use server";

import { refresh } from "next/cache";
import { readGiftRule, saveGiftRule, type PressFailure } from "../api/diary-gift";
import { redirectToSignIn } from "../auth/session";
import { openAction, type ActionContext } from "./action-context";
import { giftProblems, ruleKey, visitsOf } from "./diary-gift";
import { giftPath } from "./sections";

// The save of the gift's page (T373). The form holds `locale` and `business`; the API decides who may. Nothing here
// logs: the form holds the owner's own words. The press of "given" is the diary's (`diary-appointment-actions.ts`); the
// AI's suggestion is no action (`diary-gift-route.ts`).

export type GiftState =
  | { status: "idle" }
  | { status: "saved" }
  | { status: "invalid"; fields: string[] }
  // Turned off or changed elsewhere since the page was drawn: nothing was written.
  | { status: "changed" }
  | { status: "too_many" | "forbidden" | "gone" | "unavailable" | "diary_off" | "error" };

type Context = Extract<ActionContext, { status: "ok" }>;

async function failed(context: Context, result: PressFailure): Promise<GiftState> {
  switch (result.status) {
    case "unauthenticated":
      return redirectToSignIn(context.locale, context.path);
    case "not_found":
      refresh();
      return { status: "gone" };
    case "diary_off":
      refresh();
      return { status: "diary_off" };
    case "invalid":
      return result;
    case "too_many":
    case "forbidden":
    case "unavailable":
      return { status: result.status };
    default:
      return { status: "error" };
  }
}

// The whole rule: the number, the words, and on or off. `was` is what the page started from: the rule is read again
// first, so a page left open never turns on again, or writes over, what was changed elsewhere.
export async function saveGiftAction(_previous: GiftState, form: FormData): Promise<GiftState> {
  const context = await openAction(form, giftPath);
  if (context.status !== "ok") return context;
  const [visits, words, on, was] = ["visits", "gift", "on", "was"].map((name) => {
    const value = form.get(name);
    return typeof value === "string" ? value : "";
  }) as [string, string, string, string];
  const problems = giftProblems(visits, words);
  if (problems.length > 0) return { status: "invalid", fields: problems };
  const stored = await readGiftRule(context.accessToken, context.businessId);
  if (stored.status !== "ok") return failed(context, stored);
  if (ruleKey(stored.rule) !== was) {
    refresh();
    return { status: "changed" };
  }
  const result = await saveGiftRule(context.accessToken, context.businessId, {
    visits: visitsOf(visits)!,
    gift: words.trim(),
    on: on === "true",
  });
  if (result.status !== "ok") return failed(context, result);
  refresh();
  return { status: "saved" };
}
