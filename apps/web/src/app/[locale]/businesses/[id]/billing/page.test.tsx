// The billing page (T452): which reads it makes for which role (the details only for a member who may edit them: the
// API answers 403 to anyone else), and its error state when any read fails.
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
}));
vi.mock("../../../../../api/businesses", () => ({ getBusiness: api.getBusiness }));
vi.mock("../../../../../api/billing", () => ({
  readBilling: api.readBilling,
  readBillingAccount: api.readBillingAccount,
}));
vi.mock("../../../../../business/billing-actions", () => ({
  BILLING_FIELDS: ["legal_name", "tax_number", "address", "billing_email"],
  saveBillingAccountAction: vi.fn(),
}));
vi.mock("next-intl/server", () => ({
  getTranslations: async ({ locale, namespace }: { locale: "he" | "en"; namespace: "Billing" }) => {
    const group = catalogues[locale][namespace] as unknown as Record<string, string>;
    return (key: string) => group[key];
  },
}));

import BillingPage from "./page";

const params = (locale: string) => ({ params: Promise.resolve({ locale, id: ID }) });
const draw = async (locale: "he" | "en") => html(locale, await BillingPage(params(locale)));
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

beforeEach(() => {
  vi.clearAllMocks();
  session.requireUser.mockResolvedValue({ claims: { sub: "u" }, accessToken: "tok" });
  api.getBusiness.mockResolvedValue({ status: "ok", business: business() });
  api.readBilling.mockResolvedValue(view());
  api.readBillingAccount.mockResolvedValue(account);
});

describe.each(["he", "en"] as const)("the billing page in %s", (locale) => {
  const m = catalogues[locale].Billing;

  it("an owner or administrator gets the screen and the details read for them", async () => {
    const out = await draw(locale);
    expect(out).toContain(esc(m.title));
    expect(out).toContain('name="tax_number"');
    expect(out).toContain('value="Dana"');
    expect(api.readBillingAccount).toHaveBeenCalledTimes(1);
  });

  it("anyone else gets no details read (it would be a 403) and a line instead of the form", async () => {
    api.readBilling.mockResolvedValue(view({ can_edit_account: false }));
    const out = await draw(locale);
    expect(api.readBillingAccount).not.toHaveBeenCalled();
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
});
