"use server";

import { refresh } from "next/cache";
import {
  saveGiftRule,
  suggestGiftTerms,
  type PressFailure,
  type SuggestedGift,
} from "../api/diary-gift";
import { redirectToSignIn } from "../auth/session";
import { openAction, type ActionContext } from "./action-context";
import { giftProblems, visitsOf } from "./diary-gift";
import { giftPath } from "./sections";

// The actions of the gift's page (T373): the save and the AI's suggestion. Each form holds `locale` and `business`; the
// API decides who may. Nothing here logs: the forms and the answers hold the owner's own words. The press of "given" is
// the diary's (`diary-appointment-actions.ts`).

export type GiftState =
  | { status: "idle" }
  | { status: "saved" }
  | { status: "invalid"; fields: string[] }
  // The AI's answer; null: it did not suggest this time. Nothing was saved.
  | { status: "suggested"; suggestion: SuggestedGift | null }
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

// The whole rule: the number, the words, and on or off.
export async function saveGiftAction(_previous: GiftState, form: FormData): Promise<GiftState> {
  const context = await openAction(form, giftPath);
  if (context.status !== "ok") return context;
  const [visits, words, on] = ["visits", "gift", "on"].map((name) => {
    const value = form.get(name);
    return typeof value === "string" ? value : "";
  }) as [string, string, string];
  const problems = giftProblems(visits, words);
  if (problems.length > 0) return { status: "invalid", fields: problems };
  const result = await saveGiftRule(context.accessToken, context.businessId, {
    visits: visitsOf(visits)!,
    gift: words.trim(),
    on: on === "true",
  });
  if (result.status !== "ok") return failed(context, result);
  refresh();
  return { status: "saved" };
}

// One press: one call of the model at most. Nothing is saved, so the page is not read again.
export async function suggestGiftAction(_previous: GiftState, form: FormData): Promise<GiftState> {
  const context = await openAction(form, giftPath);
  if (context.status !== "ok") return context;
  const result = await suggestGiftTerms(context.accessToken, context.businessId, context.locale);
  if (result.status !== "ok") return failed(context, result);
  return { status: "suggested", suggestion: result.suggestion };
}
