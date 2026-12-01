// The rules for creating a business, which the form and the server action share. A plain module
// (not `"use server"`, not `server-only`) so the client form can import the category codes. The
// server action checks every field again with these, and the API checks once more: this file mirrors
// `apps/api/.../identity/businesses.py` (`_clean_name`, `_known_zone`, `Category`) so a person sees
// the page's own message, not a 422. If the API's rule moves, so does this one.
import type { components } from "@aibos/api-contracts";

export type Category = components["schemas"]["Category"];

// The codes the contract knows, in the order the form shows them. `satisfies Record<Category, true>`
// makes `tsc` fail when the contract gains a code that is not listed here.
export const CATEGORY_CODES = {
  hair_salon: true,
  barbershop: true,
  nail_studio: true,
  beauty_salon: true,
  other: true,
} satisfies Record<Category, true>;

// The zone the form preselects (owner decision W-Q1). It is on the list `timeZoneOptions()` returns.
export const DEFAULT_TIME_ZONE = "Asia/Jerusalem";

export const CATEGORIES = Object.keys(CATEGORY_CODES) as Category[];

// An own key only, so `constructor` and `__proto__` are not categories.
export function isCategory(value: unknown): value is Category {
  return typeof value === "string" && Object.hasOwn(CATEGORY_CODES, value);
}

// The longest a name can be, in code points. One number for `maxLength`, `checkName` and the
// message's `{max}`.
export const NAME_MAX = 120;

// Unicode categories a name must not contain: control (`Cc`, newline and tab too), lone surrogates
// (`Cs`), format characters (`Cf`: bidi marks, zero-width characters, the byte order mark), and the
// line and paragraph separators (`Zl`, `Zp`).
const REFUSED_NAME_CHARACTERS = /[\p{Cc}\p{Cs}\p{Cf}\p{Zl}\p{Zp}]/u;
const LETTER_OR_DIGIT = /[\p{L}\p{N}]/u;

export type NameCheck = { ok: true; name: string } | { ok: false; problem: "required" | "invalid" };

// The API's `_clean_name`, in its order: refuse the characters before trimming (so a Cf mark with
// spaces around it is refused, never trimmed to something shorter), trim, count code points
// (`[...s].length`, not UTF-16 units), then require a letter or digit. A value that is not a string
// (a `File`), or is empty or only spaces, is `required`; anything else that fails is `invalid`. The
// problem never carries the value.
export function checkName(value: unknown): NameCheck {
  if (typeof value !== "string" || value.trim() === "") return { ok: false, problem: "required" };
  if (REFUSED_NAME_CHARACTERS.test(value)) return { ok: false, problem: "invalid" };
  const name = value.trim();
  const length = [...name].length;
  if (length < 1 || length > NAME_MAX) return { ok: false, problem: "invalid" };
  if (!LETTER_OR_DIGIT.test(name)) return { ok: false, problem: "invalid" };
  return { ok: true, name };
}

// The API accepts `UTC` or an `Area/Location` name, and refuses `Etc/*` other than `Etc/UTC`
// (`_known_zone`): no `Factory`, no `EST`, no `Etc/GMT+2`.
export function allowedByPolicy(zone: string): boolean {
  return (zone === "UTC" || zone.includes("/")) && !(zone.startsWith("Etc/") && zone !== "Etc/UTC");
}

// The list the form offers from a raw ICU list: filtered by the policy, plus `UTC`, with duplicates
// removed and sorted. Pure, so a test can give it names that Node's own list never has.
export function buildTimeZoneOptions(raw: readonly string[]): string[] {
  return [...new Set([...raw.filter(allowedByPolicy), "UTC"])].sort();
}

let options: readonly string[] | undefined;

// The zones the form offers: this server's ICU list, filtered by the API's policy, plus `UTC`, which
// Node's list does not have (neither `UTC` nor `Etc/UTC`) and the API accepts. Sorted, no duplicates.
// It is computed on the server only and passed to the form as a prop: the browser's ICU can differ,
// and the action checks against this same list. ICU's older names (`Asia/Calcutta`, `Europe/Kiev`)
// are in it, and the API accepts them.
export function timeZoneOptions(): readonly string[] {
  options ??= buildTimeZoneOptions(Intl.supportedValuesOf("timeZone"));
  return options;
}

// An exact, case-sensitive member of `timeZoneOptions()`. A value that is not a string is not one.
export function isKnownTimeZone(value: unknown): value is string {
  return typeof value === "string" && timeZoneOptions().includes(value);
}
