import { hasLocale } from "next-intl";
import { routing } from "../i18n/routing";

// Checks shared by the actions that read a form. A form value can be anything, a `File` included,
// so the server checks again whatever the browser checked. Not in `actions.ts`: a `"use server"`
// file may export only async functions.
export const MAX_EMAIL_LENGTH = 254;

export type EmailProblem = "emailRequired" | "emailInvalid";

// Returns the email to show back (trimmed), and the first problem if there is one.
export function checkEmail(raw: unknown): { email: string; problem?: EmailProblem } {
  const email = typeof raw === "string" ? raw.trim() : "";
  if (email === "") return { email, problem: "emailRequired" };
  const parts = email.split("@");
  const wellFormed = parts.length === 2 && parts[0] !== "" && parts[1] !== "";
  if (!wellFormed || email.length > MAX_EMAIL_LENGTH) return { email, problem: "emailInvalid" };
  return { email };
}

// The locale the form was rendered in. It only picks the language of a redirect, so a forged value
// is harmless; anything unknown is Hebrew.
export function localeOf(formData: FormData) {
  const value = formData.get("locale");
  return hasLocale(routing.locales, value) ? value : routing.defaultLocale;
}
