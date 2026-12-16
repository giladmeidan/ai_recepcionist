// "חיוב" (T452) rendered to markup in both locales: the trial and its period, who sees the details form, and the
// note that the prices are invented. The app has no DOM test environment: `useActionState` is a stand-in.
import { beforeEach, describe, expect, it, vi } from "vitest";
import { catalogues, esc, html, view } from "../test-support/businesses";
import type { AccountView, BillingView } from "../api/billing";

// The form's last answer, and whether it is running: set by a test, given back by `useActionState`.
const form = vi.hoisted(() => ({ state: null as unknown, pending: false }));
vi.mock("react", async (original) => {
  const real = await original<typeof import("react")>();
  return {
    ...real,
    useActionState: (action: unknown, start: unknown) => [
      form.state ?? start,
      action,
      form.pending,
    ],
  };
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
  usage: [
    { metric: "whatsapp.outbound_part", unit: "message", used: 42, included: 1000 },
    { metric: "receptionist.turn", unit: "turn", used: 21, included: 300 },
    { metric: "booking.confirmed", unit: "booking", used: 1, included: 0 },
  ],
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

beforeEach(() => {
  form.state = null;
  form.pending = false;
});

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
      m.subscription.trialIncludes,
      m.subscription.period,
      m.subscription.kinds.plan,
      m.placeholder.title,
      m.subscription.beforeVat,
    ]) {
      expect(out).toContain(esc(text));
    }
    // The trial ends at the start of the 30th in Jerusalem (22:00 UTC on the 29th): the last day it includes
    // is the 29th, not the 30th the instant falls on.
    expect(out).toMatch(/data-trial-last-day[^>]*>[^<]*(29|٢٩)/);
    expect(out).not.toMatch(/data-trial-last-day[^>]*>[^<]*(30|٣٠)/);
    expect(out).toMatch(/data-period[^>]*>[^<]*16[^<]*15/);
    expect(out).toContain("data-placeholder-prices");
  });

  it("shows this period's usage against what is included, and a metric the plan does not include", () => {
    const out = draw();
    expect(out).toContain("data-usage");
    for (const text of [
      m.usage.title,
      m.usage.metrics.whatsappPart,
      m.usage.metrics.turn,
      m.usage.metrics.booking,
      m.usage.notIncluded,
      m.usage.notCounted,
    ]) {
      expect(out).toContain(esc(text));
    }
    const counted = (metric: string) =>
      new RegExp(`data-metric="${metric}"[\\s\\S]*?data-used="\\d+"[^>]*>([^<]*)<`).exec(out)![1]!;
    // "{used} of {included}", the numbers in the locale's own digits.
    const digits = (text: string) => text.replace(/[^\d٠-٩]/g, "").length;
    expect(digits(counted("whatsapp\\.outbound_part"))).toBe(6); // 42 and 1000
    expect(digits(counted("receptionist\\.turn"))).toBe(5); // 21 and 300
    expect(counted("booking\\.confirmed")).toMatch(/^(1|١)$/); // used only
    expect(out).not.toContain("data-allowance-unknown");
  });

  it("a subscription whose allowance could not be worked out says so, and still shows what was used", () => {
    const usage = TRIAL.usage.map((line) => ({ ...line, included: null }));
    const out = draw({ subscription: { ...TRIAL, usage } });
    expect(out).toContain("data-allowance-unknown");
    expect(out).toContain(esc(m.usage.unknownAllowance));
    expect(out).not.toContain(esc(m.usage.notIncluded));
    expect(out).toMatch(/data-used="42"[^>]*>(42|٤٢)</);
  });

  it("an unknown metric is shown by its code, never hidden", () => {
    const usage = [{ metric: "voice.minute", unit: "minute", used: 5, included: 60 }];
    expect(draw({ subscription: { ...TRIAL, usage } })).toContain("voice.minute");
  });

  it("shows no usage without a subscription", () => {
    expect(draw({ subscription: null })).not.toContain("data-usage");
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
  it.each(["trialing", "active", "past_due", "suspended", "canceled"] as const)(
    "%s: its badge, and one line of what to do next",
    (status) => {
      const out = draw({
        subscription: {
          ...TRIAL,
          status,
          trial_ends_at: status === "trialing" ? TRIAL.trial_ends_at : null,
        },
      });
      expect(out).toContain(`data-subscription="${status}"`);
      expect(out).toContain(`>${esc(m.subscription.status[status])}</span>`);
      expect(out).toContain(`data-next-step="true">${esc(m.subscription.next[status])}<`);
      // The trial's last day is only for a trial.
      expect(out.includes("data-trial-last-day")).toBe(status === "trialing");
    },
  );

  it("no subscription says there is nothing to do", () => {
    const out = draw({ subscription: null });
    expect(out).toContain(`data-next-step="true">${esc(m.subscription.next.none)}<`);
  });

  it("an item whose price the catalog no longer holds shows its id and no amount", () => {
    const item = { ...TRIAL.items[0]!, price: null, price_id: "plan.retired.monthly.ils.v1" };
    const out = draw({ subscription: { ...TRIAL, items: [item] } });
    expect(out).toContain("plan.retired.monthly.ils.v1");
    expect(out).not.toContain("₪");
    expect(out).not.toContain(esc(m.subscription.kinds.plan));
  });

  it("a priced item shows its kind, its id and the amount; a closed item is not listed", () => {
    const closed = {
      ...TRIAL.items[0]!,
      id: "7f7f7f7f-7f7f-4f7f-8f7f-7f7f7f7f7f7f",
      active_to: "2026-12-20",
    };
    const out = draw({ subscription: { ...TRIAL, items: [TRIAL.items[0]!, closed] } });
    expect(out).toContain(esc(m.subscription.kinds.plan));
    expect(out.split("plan.placeholder.monthly.ils.v1")).toHaveLength(2);
    expect(out).toMatch(/₪|ILS/);
  });

  it("the fields are for the browser's autofill, and the tax number has its format hint", () => {
    const out = draw();
    for (const token of ["organization", "street-address", "email"]) {
      expect(out).toContain(`autoComplete="${token}"`);
    }
    expect(out).toContain(esc(m.account.taxNumberHint));
    expect(out).toMatch(/-tax_number"[^>]*aria-describedby="[^"]*-tax_number-hint"/);
  });

  describe("the form's answers", () => {
    const typed = {
      legal_name: "x",
      tax_number: "12",
      address: "",
      billing_email: "nope",
    };

    it("a refusal keeps what was typed, marks the fields the API named, and says nothing is saved", () => {
      form.state = { status: "invalid", values: typed, fields: ["tax_number", "billing_email"] };
      const out = draw();
      expect(out).toContain('value="12"');
      expect(out).toContain('value="nope"');
      expect(out).toContain(esc(m.account.problems.tax_number));
      expect(out).toContain(esc(m.account.problems.billing_email));
      expect(out).not.toContain(esc(m.account.problems.legal_name));
      expect(out.match(/aria-invalid="true"/g)).toHaveLength(2);
      expect(out).not.toContain(esc(m.account.saved));
    });

    it("a save shows the kit's success alert and the values that were stored", () => {
      form.state = { status: "saved", values: { ...typed, tax_number: "123456789" } };
      const out = draw();
      expect(out).toContain(esc(m.account.saved));
      expect(out).toMatch(
        /data-slot="alert"[^>]*data-tone="success"|data-tone="success"[^>]*data-slot="alert"/,
      );
      expect(out).toContain('value="123456789"');
    });

    it("a save that is running again shows no old notice", () => {
      form.state = { status: "saved", values: typed };
      form.pending = true;
      expect(draw()).not.toContain(esc(m.account.saved));
    });

    it.each(["forbidden", "gone", "unavailable", "error"] as const)(
      "%s: an alert with its line, and what was typed stays",
      (status) => {
        form.state = { status, values: typed };
        const out = draw();
        expect(out).toContain(esc(m.account.problems[status]));
        expect(out).toContain('value="nope"');
        expect(out).not.toContain(esc(m.account.saved));
      },
    );
  });
});
