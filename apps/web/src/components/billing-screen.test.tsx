// "חיוב" (T452) rendered to markup in both locales: the trial and its period, who sees the details form, and the
// note that the prices are invented. The app has no DOM test environment: `useActionState` is a stand-in.
import { describe, expect, it, vi } from "vitest";
import { catalogues, esc, html, view } from "../test-support/businesses";
import type { AccountView, BillingView } from "../api/billing";

vi.mock("react", async (original) => {
  const real = await original<typeof import("react")>();
  return { ...real, useActionState: (action: unknown, start: unknown) => [start, action, false] };
});
vi.mock("../business/billing-actions", async (original) => ({
  ...(await original<typeof import("../business/billing-actions")>()),
  saveBillingAccountAction: vi.fn(),
}));

import { BillingScreen } from "./billing-screen";

const TRIAL: NonNullable<BillingView["subscription"]> = {
  id: "5d5d5d5d-5d5d-4d5d-8d5d-5d5d5d5d5d5d",
  status: "trialing",
  cycle: "monthly",
  anchor_date: "2026-12-16",
  catalog_version: 1,
  trial_ends_at: "2026-12-29T22:00:00Z",
  period: {
    first_day: "2026-12-16",
    end_day: "2027-01-16",
    start: "2026-12-15T22:00:00Z",
    end: "2027-01-15T22:00:00Z",
  },
  items: [
    {
      id: "6e6e6e6e-6e6e-4e6e-8e6e-6e6e6e6e6e6e",
      price_id: "plan.placeholder.monthly.ils.v1",
      quantity: 1,
      active_from: "2026-12-16",
      active_to: null,
      price: {
        id: "plan.placeholder.monthly.ils.v1",
        kind: "plan",
        cycle: "monthly",
        currency: "ILS",
        amount_minor: 10000,
      },
    },
  ],
};
const ACCOUNT: AccountView = {
  legal_name: "דנה בע״מ",
  tax_number: "123456789",
  address: null,
  billing_email: "billing@example.com",
  currency: "ILS",
};

describe.each(["he", "en"] as const)("the billing screen in %s", (locale) => {
  const m = catalogues[locale].Billing;
  const draw = (
    over: Partial<BillingView> = {},
    account: AccountView | null = ACCOUNT,
    role = "owner",
  ) =>
    html(
      locale,
      <BillingScreen
        business={view({ role })}
        view={{ subscription: TRIAL, can_edit_account: true, placeholder_prices: true, ...over }}
        account={account}
      />,
    );

  it("shows the trial, when it ends, its period and what it holds, with the prices called examples", () => {
    const out = draw();
    expect(out).toContain('data-subscription="trialing"');
    for (const text of [
      m.title,
      m.subscription.status.trialing,
      m.subscription.trialEnds,
      m.subscription.period,
      m.subscription.kinds.plan,
      m.placeholder.title,
      m.subscription.beforeVat,
    ]) {
      expect(out).toContain(esc(text));
    }
    // 14 days in the business's zone: the evening of the 29th in UTC is the 30th in Jerusalem.
    expect(out).toMatch(/data-trial-ends[^>]*>[^<]*(30|٣٠)/);
    expect(out).toMatch(/data-period[^>]*>[^<]*16[^<]*15/);
    expect(out).toContain("data-placeholder-prices");
  });

  it("shows no subscription as such", () => {
    const out = draw({ subscription: null });
    expect(out).toContain('data-subscription="none"');
    expect(out).toContain(esc(m.subscription.none));
  });

  it("gives the owner the details to edit, filled in, and saves with a locale and the business", () => {
    const out = draw();
    for (const label of Object.values(m.account.fields)) expect(out).toContain(esc(label));
    expect(out).toContain('value="123456789"');
    expect(out).toContain('value="billing@example.com"');
    expect(out).toContain('name="business"');
    expect(out).toContain(`value="${locale}"`);
    expect(out).toContain(esc(m.account.save));
    expect(out).not.toContain("data-account-hidden");
  });

  it("gives anyone else the subscription and a line instead of the details", () => {
    const out = draw({ can_edit_account: false }, null, "viewer");
    expect(out).toContain('data-subscription="trialing"');
    expect(out).toContain("data-account-hidden");
    expect(out).toContain(esc(m.account.ownersOnly));
    expect(out).not.toContain('name="tax_number"');
  });
});
