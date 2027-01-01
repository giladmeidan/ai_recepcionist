// The billing page (T452, T455): which reads it makes for which role (the details, the preview and the statements only
// for a member who may edit them: the API answers 403 to anyone else), and its error state when any read fails.
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  catalogues,
  esc,
  html,
  ID,
  view as business,
} from "../../../../../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../../../../../auth/session", async (original) => ({
  ...(await original<typeof import("../../../../../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({
  getBusiness: vi.fn(),
  readBilling: vi.fn(),
  readBillingAccount: vi.fn(),
  readBillingCard: vi.fn(),
  readBillingPreview: vi.fn(),
  readBillingStatements: vi.fn(),
  readCardSetupState: vi.fn(),
}));
// The notice after the card page (T460) redraws itself while a card is being saved.
vi.mock("next/navigation", async (original) => ({
  ...(await original<typeof import("next/navigation")>()),
  useRouter: () => ({ refresh: vi.fn() }),
}));
vi.mock("../../../../../api/businesses", () => ({ getBusiness: api.getBusiness }));
vi.mock("../../../../../api/billing", () => ({
  readBilling: api.readBilling,
  readBillingAccount: api.readBillingAccount,
  readBillingCard: api.readBillingCard,
  readBillingPreview: api.readBillingPreview,
  readBillingStatements: api.readBillingStatements,
  readCardSetupState: api.readCardSetupState,
}));
vi.mock("../../../../../business/billing-actions", () => ({
  saveBillingAccountAction: vi.fn(),
}));
vi.mock("next-intl/server", () => ({
  getTranslations: async ({ locale, namespace }: { locale: "he" | "en"; namespace: "Billing" }) => {
    const group = catalogues[locale][namespace] as unknown as Record<string, string>;
    return (key: string) => group[key];
  },
}));

import BillingPage from "./page";

const params = (locale: string, query: { card?: string; setup?: string } = {}) => ({
  params: Promise.resolve({ locale, id: ID }),
  searchParams: Promise.resolve(query),
});
const draw = async (locale: "he" | "en", query?: { card?: string; setup?: string }) =>
  html(locale, await BillingPage(params(locale, query)));
const view = (over: object = {}) => ({
  status: "ok",
  view: { subscription: null, can_edit_account: true, placeholder_prices: true, ...over },
});
const account = {
  status: "ok",
  account: {
    legal_name: "Dana",
    tax_number: null,
    address: null,
    billing_email: null,
    currency: "ILS",
  },
};

const preview = { status: "ok", preview: null, rateable: true };
const statements = { status: "ok", view: { statements: [], placeholder_prices: true } };

beforeEach(() => {
  vi.clearAllMocks();
  session.requireUser.mockResolvedValue({ claims: { sub: "u" }, accessToken: "tok" });
  api.getBusiness.mockResolvedValue({ status: "ok", business: business() });
  api.readBilling.mockResolvedValue(view());
  api.readBillingAccount.mockResolvedValue(account);
  api.readBillingPreview.mockResolvedValue(preview);
  api.readBillingStatements.mockResolvedValue(statements);
  api.readBillingCard.mockResolvedValue({ status: "ok", card: null, adding: "unavailable" });
  api.readCardSetupState.mockResolvedValue({ status: "ok", state: "saving" });
});

describe.each(["he", "en"] as const)("the billing page in %s", (locale) => {
  const m = catalogues[locale].Billing;

  it("an owner or administrator gets the screen and the details read for them", async () => {
    const out = await draw(locale);
    expect(out).toContain(esc(m.title));
    expect(out).toContain('name="tax_number"');
    expect(out).toContain('value="Dana"');
    expect(api.readBillingAccount).toHaveBeenCalledTimes(1);
    expect(api.readBillingPreview).toHaveBeenCalledTimes(1);
    expect(api.readBillingStatements).toHaveBeenCalledTimes(1);
    expect(api.readBillingCard).toHaveBeenCalledTimes(1);
    expect(out).toContain("data-card-none");
    expect(out).toContain("data-preview");
    expect(out).toContain("data-statements-empty");
  });

  it("anyone else gets no money and no details read (each would be a 403) and a line instead of the form", async () => {
    api.readBilling.mockResolvedValue(view({ can_edit_account: false }));
    const out = await draw(locale);
    expect(api.readBillingAccount).not.toHaveBeenCalled();
    expect(api.readBillingPreview).not.toHaveBeenCalled();
    expect(api.readBillingStatements).not.toHaveBeenCalled();
    expect(api.readBillingCard).not.toHaveBeenCalled();
    expect(out).not.toContain("data-preview");
    expect(out).not.toContain("data-statements");
    expect(out).toContain(esc(m.account.ownersOnly));
    expect(out).not.toContain('name="tax_number"');
  });

  it.each(["getBusiness", "readBilling", "readBillingAccount"] as const)(
    "%s failing is the page's error state, not a half screen",
    async (read) => {
      api[read].mockResolvedValue({ status: "error" });
      const out = await draw(locale);
      expect(out).toContain(esc(m.loadError));
      expect(out).not.toContain('name="tax_number"');
    },
  );

  it("the preview failing is that card's error, and the details form and the statements stay", async () => {
    api.readBillingPreview.mockResolvedValue({ status: "error" });
    const out = await draw(locale);
    expect(out).not.toContain(esc(m.loadError));
    expect(out).toContain("data-preview-error");
    expect(out).toContain(esc(m.money.preview.errorTitle));
    expect(out).toContain("data-statements-empty");
    expect(out).toContain('name="tax_number"');
  });

  it("the statements failing is that card's error, and the details form and the preview stay", async () => {
    api.readBillingStatements.mockResolvedValue({ status: "error" });
    const out = await draw(locale);
    expect(out).not.toContain(esc(m.loadError));
    expect(out).toContain("data-statements-error");
    expect(out).toContain(esc(m.money.statements.errorTitle));
    expect(out).toContain('data-preview="none"');
    expect(out).toContain('name="tax_number"');
  });

  it("the card failing is that card's own error, and nothing else on the page goes", async () => {
    api.readBillingCard.mockResolvedValue({ status: "error" });
    const out = await draw(locale);
    expect(out).not.toContain(esc(m.loadError));
    expect(out).toContain("data-card-error");
    expect(out).toContain(esc(m.money.card.errorTitle));
    expect(out).toContain("data-statements-empty");
    expect(out).toContain('name="tax_number"');
  });

  it("a subscription the API cannot price is the preview's own warning, with a next step", async () => {
    api.readBillingPreview.mockResolvedValue({ status: "ok", preview: null, rateable: false });
    const out = await draw(locale);
    expect(out).toContain("data-preview-unavailable");
    expect(out).toContain(esc(m.money.preview.unavailableTitle));
    expect(out).toContain(esc(m.money.preview.unavailable));
    expect(out).toContain('name="tax_number"');
  });
});

// What the page says after the owner comes back from the card page (T460).
describe.each(["he", "en"] as const)("the card notice in %s", (locale) => {
  const m = catalogues[locale].Billing.cardNotice;
  const SETUP = "7a7a7a7a-7a7a-4a7a-8a7a-7a7a7a7a7a7a";

  it.each(["saved", "failed", "saving"] as const)(
    "an attempt the API says is %s is told as that, and asked before the card is read",
    async (state) => {
      api.readCardSetupState.mockResolvedValue({ status: "ok", state });
      const out = await draw(locale, { card: "saving", setup: SETUP });
      expect(api.readCardSetupState).toHaveBeenCalledWith("tok", ID, SETUP);
      expect(api.readCardSetupState.mock.invocationCallOrder[0]!).toBeLessThan(
        api.readBillingCard.mock.invocationCallOrder[0]!,
      );
      expect(out).toContain(`data-card-notice="${state}"`);
      expect(out).toContain(esc(m[state].title));
      expect(out).toContain(esc(m[state].text));
    },
  );

  it.each(["cancelled", "expired", "invalid", "unavailable"] as const)(
    "a return that ended %s says so",
    async (card) => {
      const out = await draw(locale, { card });
      expect(out).toContain(`data-card-notice="${card}"`);
      expect(out).toContain(esc(m[card].text));
      expect(api.readCardSetupState).not.toHaveBeenCalled();
    },
  );

  it("an address cannot say a card was saved, and an attempt that is not an id says nothing", async () => {
    for (const query of [{ card: "saved" }, { card: "saving", setup: "x" }, {}]) {
      expect(await draw(locale, query)).not.toContain("data-card-notice");
    }
    expect(api.readCardSetupState).not.toHaveBeenCalled();
  });

  it("a state that cannot be read is told as unknown, and anyone without the money sees no notice", async () => {
    api.readCardSetupState.mockResolvedValue({ status: "error" });
    expect(await draw(locale, { card: "saving", setup: SETUP })).toContain(
      'data-card-notice="unavailable"',
    );
    api.readCardSetupState.mockClear();
    api.readBilling.mockResolvedValue(view({ can_edit_account: false }));
    expect(await draw(locale, { card: "cancelled" })).not.toContain("data-card-notice");
    expect(api.readCardSetupState).not.toHaveBeenCalled();
  });
});
