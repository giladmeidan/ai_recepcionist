// The consent step and the demo's test card page (T460): who sees them, what they say, and that the test page has no
// field a card could be typed into.
import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../../../../../auth/test-support";
import { catalogues, esc, html, ID } from "../../../../../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../../../../../auth/session", async (original) => ({
  ...(await original<typeof import("../../../../../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({ readBilling: vi.fn(), readBillingCard: vi.fn() }));
vi.mock("../../../../../api/billing", () => api);
vi.mock("../../../../../business/card-actions", () => ({ startCardSetupAction: vi.fn() }));
vi.mock("next-intl/server", () => ({
  getTranslations: async () => (key: string) => key,
}));

import CardPage from "./card/page";
import TestCardPage from "./test-card/page";

const params = (locale: string) => ({ params: Promise.resolve({ locale, id: ID }) });
const billing = (status: string | null = null, canEdit = true) => ({
  status: "ok",
  view: {
    subscription: status === null ? null : { status },
    can_edit_account: canEdit,
    placeholder_prices: true,
  },
});
const card = (adding: string, held: object | null = null) => ({
  status: "ok",
  card: held,
  adding,
});

beforeEach(() => {
  vi.clearAllMocks();
  session.requireUser.mockResolvedValue({ claims: { sub: "u" }, accessToken: "tok" });
  api.readBilling.mockResolvedValue(billing());
  api.readBillingCard.mockResolvedValue(card("test"));
});

describe.each(["he", "en"] as const)("the consent step in %s", (locale) => {
  const m = catalogues[locale].Billing.cardSetup;
  const draw = async () => html(locale, await CardPage(params(locale)));
  const prefix = locale === "he" ? "" : "/en";

  it("says what is charged and when, and asks for the tick before anything", async () => {
    const out = await draw();
    for (const text of [m.addTitle, m.charge, m.provider, m.consent, m.continue]) {
      expect(out).toContain(esc(text));
    }
    expect(out).toMatch(/<input[^>]*type="checkbox"[^>]*required=""[^>]*name="consent"/);
    expect(out).not.toContain(esc(m.trial));
    expect(out).not.toContain(esc(m.replaced));
  });

  it("speaks of the trial, of the failed charge and of the old card when they are there", async () => {
    api.readBilling.mockResolvedValue(billing("trialing"));
    expect(await draw()).toContain(esc(m.trial));
    api.readBilling.mockResolvedValue(billing("past_due"));
    api.readBillingCard.mockResolvedValue(card("test", { last_four: "4242" }));
    const out = await draw();
    for (const text of [m.replaceTitle, m.unpaid, m.replaced]) expect(out).toContain(esc(text));
  });

  it("sends back to billing where no card can be added, and a member who may not", async () => {
    api.readBillingCard.mockResolvedValue(card("unavailable"));
    expect(await redirectTarget(() => CardPage(params(locale)))).toBe(
      `${prefix}/businesses/${ID}/billing`,
    );
    api.readBillingCard.mockClear();
    api.readBilling.mockResolvedValue(billing(null, false));
    expect(await redirectTarget(() => CardPage(params(locale)))).toBe(
      `${prefix}/businesses/${ID}/billing`,
    );
    expect(api.readBillingCard).not.toHaveBeenCalled();
  });
});

describe.each(["he", "en"] as const)("the test card page in %s", (locale) => {
  const m = catalogues[locale].Billing.testCard;

  it("says it is a test, offers the four choices and has no field to type into", async () => {
    const out = html(locale, await TestCardPage(params(locale)));
    for (const text of [m.warningTitle, m.warning]) expect(out).toContain(esc(text));
    for (const value of ["approve", "decline", "insufficient", "cancel"]) {
      expect(out).toContain(`value="${value}"`);
    }
    const inputs = out.match(/<input\b[^>]*>/g) ?? [];
    expect(inputs).toHaveLength(1);
    expect(inputs[0]).toContain('type="hidden"');
    expect(out).not.toMatch(/<(textarea|select)\b/);
    expect(out).toContain('method="post"');
    expect(out).toContain(`action="${locale === "he" ? "" : "/en"}/auth/billing-card/test"`);
  });

  it.each([
    ["a real provider", card("provider")],
    ["no provider", card("unavailable")],
    ["a role the API refuses, or no answer", { status: "error" }],
  ])("is not found with %s", async (_name, read) => {
    api.readBillingCard.mockResolvedValue(read);
    await expect(TestCardPage(params(locale))).rejects.toMatchObject({
      digest: expect.stringContaining("404"),
    });
  });
});
