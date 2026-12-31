import type { ConsentVersion } from "../api/billing";
import { parseBusinessId } from "./id";
import { testCardPath } from "./sections";

// Adding or replacing the card (T460): what the action, the routes and the screens share.

// The wording of `Billing.cardSetup.consent` that the owner ticks. The API owns the version (`CardConsent`) and this
// is typed by its contract, so a new wording changes both or the build fails.
export const CONSENT_VERSION: ConsentVersion = "2026-12-31";

// The sealed attempt, with the business and the language to come back to, in an httpOnly cookie that the start sets
// and the return reads. It lives longer than the attempt (the API's 30 minutes), so that a late return still lands
// on the business and is told that it expired.
export const CARD_COOKIE = "billing-card-setup";
export const CARD_COOKIE_SECONDS = 7200;

export type CardCookie = { locale: "he" | "en"; businessId: string; attempt: string };

export const cardCookieValue = ({ locale, businessId, attempt }: CardCookie) =>
  `${locale}.${businessId}.${attempt}`;

export function parseCardCookie(value: string | undefined): CardCookie | null {
  if (!value) return null;
  const [locale, id, ...rest] = value.split(".");
  const businessId = parseBusinessId(id);
  const attempt = rest.join(".");
  if (businessId === null || attempt === "" || (locale !== "he" && locale !== "en")) return null;
  return { locale, businessId, attempt };
}

// The browser is sent only to the provider over https, or to this business's own test page when the API says it is
// the test one.
export function isCardPageAddress(url: string, testPage: boolean, businessId: string): boolean {
  if (testPage) return url === testCardPath(businessId);
  try {
    return new URL(url).protocol === "https:";
  } catch {
    return false;
  }
}

// What the billing page says after a return (`?card=<notice>`). `saving` comes with `&setup=<attempt id>`, and the
// page asks the API where that attempt stands: "saved", "superseded" (a newer card was saved) and "failed" are the
// API's words, never the address's. `unanswered`: the return got no answer, and coming back to it tries again.
// `closed`: the test page was used for a request that is no longer open.
export const CARD_NOTICES = [
  "saving",
  "cancelled",
  "expired",
  "invalid",
  "unavailable",
  "unanswered",
  "closed",
] as const;
export type CardReturnNotice = (typeof CARD_NOTICES)[number];
export type CardNoticeKind = CardReturnNotice | "saved" | "superseded" | "failed";

export const parseCardNotice = (value: unknown): CardReturnNotice | null =>
  CARD_NOTICES.find((notice) => notice === value) ?? null;

export type CardStartState = {
  status: "idle" | "consent_missing" | "forbidden" | "gone" | "unavailable" | "error";
};
