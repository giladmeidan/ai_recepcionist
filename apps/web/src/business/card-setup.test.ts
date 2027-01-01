// The sentence the owner ticks is recorded by its version only (T460), so each version's words are written here: a
// change of wording fails this until it has a version of its own.
import { describe, expect, it } from "vitest";
import { catalogues } from "../test-support/businesses";
import { CONSENT_VERSION } from "./card-setup";

const WORDING: Record<typeof CONSENT_VERSION, { he: string; en: string }> = {
  "2026-12-31": {
    he: "אנחנו מאשרים לחייב את הכרטיס אוטומטית אחרי כל תקופת חיוב, על החבילה ועל השימוש שמעבר לה, בתוספת מע״מ.",
    en: "We agree that the card is charged automatically after each billing period, for the plan and for usage above it, plus VAT.",
  },
};

describe("the consent to the automatic charge", () => {
  it.each(["he", "en"] as const)("says in %s what its version says", (locale) => {
    expect(catalogues[locale].Billing.cardSetup.consent).toBe(WORDING[CONSENT_VERSION][locale]);
  });
});
