// "חיוב" (T452) rendered to markup in both locales: the trial and its period, who sees the details form, and the
// note that the prices are invented. The app has no DOM test environment: `useActionState` is a stand-in.
import { beforeEach, describe, expect, it, vi } from "vitest";
import { catalogues, esc, html, view } from "../test-support/businesses";
import type { AccountView, BillingView, PreviewView, StatementView } from "../api/billing";
import type { Money } from "./billing-money";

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
vi.mock("next/navigation", async (original) => ({
  ...(await original<typeof import("next/navigation")>()),
  useRouter: () => ({ refresh: vi.fn() }),
}));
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
  trial_end_day: "2026-12-30",
  trial_usage: [{ metric: "receptionist.turn", unit: "turn", used: 9 }],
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
    money: Money | null = null,
  ) =>
    html(
      locale,
      <BillingScreen
        business={view({ role })}
        view={{ subscription: TRIAL, can_edit_account: true, placeholder_prices: true, ...over }}
        account={account}
        money={money}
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
      m.banner.planName.monthly,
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

  // T459: a price's id is a technical key, never shown to the owner.
  it("an item whose price the catalog no longer holds says so, with no amount and no id", () => {
    const item = { ...TRIAL.items[0]!, price: null, price_id: "plan.retired.monthly.ils.v1" };
    const out = draw({ subscription: { ...TRIAL, items: [item] } });
    expect(out).toContain(esc(m.money.lines.unknownPrice));
    expect(out).not.toContain("plan.retired");
    expect(out).not.toContain("₪");
  });

  it("the price is what the open items cost, never an id; a closed item is not counted", () => {
    const closed = {
      ...TRIAL.items[0]!,
      id: "7f7f7f7f-7f7f-4f7f-8f7f-7f7f7f7f7f7f",
      price: { ...TRIAL.items[0]!.price!, amount_minor: 55500 },
      active_to: "2026-12-20",
    };
    const out = draw({ subscription: { ...TRIAL, items: [TRIAL.items[0]!, closed] } });
    expect(out).toContain(esc(m.banner.price));
    expect(out).toMatch(/data-items="true">[\s\S]*?(100[.,]00|١٠٠)/);
    expect(out).not.toMatch(/555|655/);
    expect(out).not.toContain("plan.placeholder");
    expect(out).toMatch(/₪|ILS/);
  });

  it("a trial has its own section of what happens when it ends; any other state has none", () => {
    const out = draw();
    expect(out).toContain("data-trial-info");
    expect(out).toContain(esc(m.trial.title));
    // the first billed day is the trial's end day (30 December)
    expect(out).toMatch(/data-trial-info[\s\S]*?(30|٣٠)/);
    const active = draw({ subscription: { ...TRIAL, status: "active", trial_ends_at: null } });
    expect(active).not.toContain("data-trial-info");
    expect(active).toContain(esc(m.banner.periodEnds));
  });

  it("what cannot be done yet is a disabled control marked coming soon, never a working one", () => {
    const out = draw();
    expect(out).toContain("data-soon");
    // its name says why it does nothing
    expect(out).toContain(`aria-label="${esc(m.banner.changePlan)} (${esc(m.soon)})"`);
    // only those who manage the billing see the plan's control
    expect(draw({ can_edit_account: false }, null, "viewer")).not.toContain("data-soon");
    expect(out).toMatch(
      new RegExp(`<button[^>]*disabled=""[^>]*>[^<]*${esc(m.banner.changePlan)}`),
    );
    expect(out).toContain(esc(m.soon));
  });

  it("the fields are for the browser's autofill, and the tax number has its format hint", () => {
    const out = draw();
    for (const token of ["organization", "street-address", "email"]) {
      expect(out).toContain(`autoComplete="${token}"`);
    }
    expect(out).toContain(esc(m.account.taxNumberHint));
    expect(out).toMatch(/-tax_number"[^>]*aria-describedby="[^"]*-tax_number-hint"/);
  });

  describe("the money (T455)", () => {
    const period = {
      first_day: "2027-01-10",
      end_day: "2027-02-10",
      start: "2027-01-09T22:00:00Z",
      end: "2027-02-09T22:00:00Z",
    };
    const PLAN_LINE = {
      kind: "proration",
      price_id: "plan.placeholder.monthly.ils.v1",
      metric: null,
      quantity: 1,
      amount_minor: 10913,
      currency: "ILS",
      reason: null,
    } as const;
    const PREVIEW: PreviewView = {
      as_of: "2027-01-30T10:00:00Z",
      period,
      status: "trialing",
      trial_end_day: "2027-01-24",
      currency: "ILS",
      lines: [
        PLAN_LINE,
        {
          kind: "overage",
          price_id: "plan.placeholder.monthly.ils.v1",
          metric: "whatsapp.outbound_part",
          quantity: 2,
          amount_minor: 3000,
          currency: "ILS",
          reason: null,
        },
        {
          kind: "trial_overage",
          price_id: "plan.placeholder.monthly.ils.v1",
          metric: "receptionist.turn",
          quantity: 1,
          amount_minor: 2900,
          currency: "ILS",
          reason: null,
        },
        {
          kind: "adjustment",
          price_id: null,
          metric: null,
          quantity: 1,
          amount_minor: -500,
          currency: "ILS",
          reason: "carry_forward",
        },
        {
          kind: "adjustment",
          price_id: null,
          metric: null,
          quantity: 1,
          amount_minor: -700,
          currency: "ILS",
          reason: "<b>launch</b>",
        },
      ],
      net_minor: 15613,
      vat_minor: 2810,
      gross_minor: 18423,
      vat_basis_points: 1800,
      carry_forward_minor: 250,
      limits_exceeded: ["booking.confirmed"],
      usage: [],
      trial_usage: [{ metric: "receptionist.turn", unit: "turn", used: 9 }],
      placeholder_prices: true,
    };
    const STATEMENT: StatementView = {
      id: "8a8a8a8a-8a8a-4a8a-8a8a-8a8a8a8a8a8a",
      period_number: 0,
      period,
      currency: "ILS",
      lines: [PLAN_LINE],
      net_minor: 10913,
      vat_minor: 1964,
      gross_minor: 12877,
      vat_basis_points: 1800,
      carry_forward_minor: 0,
      limits_exceeded: [],
      trial_end_day: "2027-01-24",
      created_at: "2027-02-10T00:05:00Z",
      payment: {
        state: "paid",
        reason: null,
        next_try_at: null,
        paid_at: "2027-02-10T00:06:00Z",
        document_number: "INV-1",
        attempts: 1,
        no_tries_left: false,
        new_card: false,
      },
    };
    const CARD = {
      provider: "demo",
      last_four: "4242",
      expiry_month: 3,
      expiry_year: 2030,
      added_at: "2027-02-01T00:00:00Z",
    };
    const PAYMENT = (over: Partial<StatementView["payment"]>): StatementView["payment"] => ({
      state: "retrying",
      reason: "declined",
      next_try_at: "2027-02-11T03:00:00Z",
      paid_at: null,
      document_number: null,
      attempts: 1,
      no_tries_left: false,
      new_card: false,
      ...over,
    });
    const money = (over: Partial<Money> = {}): Money => ({
      preview: { status: "ok", preview: PREVIEW },
      statements: { status: "ok", statements: [STATEMENT] },
      card: { status: "ok", card: CARD, adding: "unavailable" },
      ...over,
    });
    const shown = (preview: PreviewView): Money["preview"] => ({ status: "ok", preview });

    it("the preview says it is not a bill, and has a label per line kind, the totals and the trial", () => {
      const out = draw({}, ACCOUNT, "owner", money());
      expect(out).toContain('data-preview="shown"');
      for (const text of [
        m.money.preview.title,
        m.money.preview.notABill,
        m.money.lines.carryForward,
        m.money.totals.net,
        m.money.totals.gross,
        m.money.totals.carry,
        m.usage.trial,
      ]) {
        expect(out).toContain(esc(text));
      }
      for (const kind of ["proration", "overage", "trial_overage", "adjustment"]) {
        expect(out).toContain(`data-line="${kind}"`);
      }
      expect(out).toContain(esc(m.usage.metrics.whatsappPart));
      // an operator's reason is shown as text, never as markup, and isolated from the figures around it
      expect(out).toContain("<bdi>&lt;b&gt;launch&lt;/b&gt;</bdi>");
      expect(out).not.toContain("<b>launch</b>");
      expect(out).toMatch(/data-gross="18423"/);
      expect(out).toContain("data-limits");
      // the pending VAT note belongs to the subscription's prices, not to the estimate: it is said once
      expect(out.split(esc(m.subscription.beforeVat))).toHaveLength(2);
    });

    it("the trial note is in the present while the trial runs and in the past after it, by the business's day", () => {
      // 23 January is the trial's last day (the first billed day is the 24th).
      const over = draw({}, ACCOUNT, "owner", money());
      expect(over).toMatch(/data-trial-note="over"[^>]*>[^<]*(23|٢٣)/);
      // 22:30 UTC on the 23rd is already the 24th in Jerusalem: the trial is over there.
      const at = (as_of: string) =>
        draw({}, ACCOUNT, "owner", money({ preview: shown({ ...PREVIEW, as_of }) }));
      expect(at("2027-01-23T22:30:00Z")).toContain('data-trial-note="over"');
      expect(at("2027-01-23T21:30:00Z")).toContain('data-trial-note="running"');
    });

    it("the usage is one list: in the preview card, against the allowance the bill uses, and not twice", () => {
      const usage = [
        { metric: "whatsapp.outbound_part", unit: "message", used: 80, included: 700 },
        { metric: "booking.confirmed", unit: "booking", used: 3, included: 0 },
      ];
      const out = draw({}, ACCOUNT, "owner", money({ preview: shown({ ...PREVIEW, usage }) }));
      expect(out.match(/data-usage/g)).toHaveLength(1);
      expect(out).toMatch(
        /data-metric="whatsapp\.outbound_part"[\s\S]*?data-used="80"[^>]*>[^<]*(700|٧٠٠)/,
      );
      expect(out).toContain(esc(m.usage.notIncluded));
      // the trial's own units are listed apart, with no allowance
      expect(out).toMatch(/data-trial-metric="receptionist\.turn"/);
      expect(out).not.toMatch(/data-metric="receptionist\.turn"/);
    });

    it("without a preview the subscription's own usage card stays, trial units apart", () => {
      for (const preview of [
        { status: "ok", preview: null },
        { status: "unavailable" },
        { status: "error" },
      ] as const) {
        const out = draw({}, ACCOUNT, "owner", money({ preview }));
        expect(out.match(/data-usage/g)).toHaveLength(1);
        expect(out).toMatch(/data-metric="receptionist\.turn"/);
        expect(out).toContain("data-trial-usage");
      }
      expect(draw()).toContain("data-trial-metric");
    });

    it("the lines are a table with a caption and headers, and a figure never wraps", () => {
      const out = draw({}, ACCOUNT, "owner", money());
      expect(out).toMatch(/<table[^>]*>\s*<caption class="sr-only">/);
      expect(out).toContain(`<th scope="col">${esc(m.money.lines.item)}</th>`);
      expect(out).toContain(`<th scope="col">${esc(m.money.lines.amount)}</th>`);
      const amounts = out.match(/<bdi dir="ltr" class="[^"]*">/g) ?? [];
      expect(amounts.length).toBeGreaterThan(8);
      for (const tag of amounts) expect(tag).toContain("whitespace-nowrap");
      // a credit shows its sign and a charge on an adjustment line shows its own
      expect(out).toMatch(
        /data-line="adjustment"[\s\S]*?<bdi[^>]*>[^<]*[-\u2212\u200e\u200f]+[^<]*5/,
      );
    });

    it("a line says plan or add-on, never its price id, and an adjustment with no reason is called an adjustment", () => {
      const lines = [
        PLAN_LINE,
        { ...PLAN_LINE, kind: "base", price_id: "addon.placeholder.extra.ils.v1" },
        { ...PLAN_LINE, kind: "adjustment", price_id: null, reason: null, amount_minor: 300 },
      ] as PreviewView["lines"];
      const out = draw({}, ACCOUNT, "owner", money({ preview: shown({ ...PREVIEW, lines }) }));
      expect(out).not.toContain("plan.placeholder");
      expect(out).not.toContain("addon.placeholder");
      expect(out).toContain(esc(m.subscription.kinds.addon));
      expect(out).toContain(esc(m.money.lines.adjustment));
    });

    it("an empty period says so instead of showing all-zero totals", () => {
      const empty = { ...PREVIEW, lines: [], net_minor: 0, vat_minor: 0, gross_minor: 0 };
      const out = draw(
        {},
        ACCOUNT,
        "owner",
        money({ preview: shown({ ...empty, carry_forward_minor: 0 }) }),
      );
      expect(out).toContain("data-preview-empty");
      expect(out).toContain(esc(m.money.preview.empty));
      expect(out).not.toContain(`data-gross="0"`);
    });

    it("a preview with no subscription, and one that cannot be priced, say so and show no numbers", () => {
      const none = draw({}, ACCOUNT, "owner", money({ preview: { status: "ok", preview: null } }));
      expect(none).toContain('data-preview="none"');
      expect(none).toContain(esc(m.money.preview.none));
      const lost = draw(
        {},
        ACCOUNT,
        "owner",
        money({ preview: { status: "unavailable" }, statements: { status: "ok", statements: [] } }),
      );
      expect(lost).toContain("data-preview-unavailable");
      // a short title, and what to do next
      expect(lost).toContain(esc(m.money.preview.unavailableTitle));
      expect(lost).toContain(esc(m.money.preview.unavailable));
      expect(lost).toContain(esc(m.money.preview.notABill));
      expect(lost).not.toContain("data-gross");
    });

    it("a preview or statements read that failed is that card's error, and the rest of the page stays", () => {
      const preview = draw({}, ACCOUNT, "owner", money({ preview: { status: "error" } }));
      expect(preview).toContain("data-preview-error");
      expect(preview).toContain(esc(m.money.preview.errorTitle));
      expect(preview).toContain('data-statement="0"');
      expect(preview).toContain('name="tax_number"');
      const statements = draw({}, ACCOUNT, "owner", money({ statements: { status: "error" } }));
      expect(statements).toContain("data-statements-error");
      expect(statements).toContain(esc(m.money.statements.errorTitle));
      expect(statements).not.toContain("data-statements-empty");
      expect(statements).toContain('data-preview="shown"');
      expect(statements).toContain('name="tax_number"');
    });

    it("closed statements are listed with their lines and totals, and nothing is said of an invoice", () => {
      const out = draw({}, ACCOUNT, "owner", money());
      expect(out).toContain('data-statement="0"');
      expect(out).toContain(esc(m.money.statements.title));
      expect(out).toContain(esc(m.money.statements.lead));
      expect(out).not.toContain("data-statements-empty");
      expect(out).toMatch(/₪|ILS/);
      // when it closed (3 minutes past midnight in Jerusalem on the 10th), and the gross only in the totals
      expect(out).toMatch(/data-closed-on[^>]*>[^<]*(10|١٠)/);
      expect(out.match(/data-gross="12877"/g)).toHaveLength(1);
      expect(out).not.toContain('data-slot="badge"><bdi');
    });

    it("the card on file shows its last four and expiry, never a token, and has its own states", () => {
      const out = draw({}, ACCOUNT, "owner", money());
      expect(out).toContain('data-card-last-four="4242"');
      expect(out).toContain(esc(m.money.card.title));
      expect(out).not.toContain("demo");
      const none = draw(
        {},
        ACCOUNT,
        "owner",
        money({ card: { status: "ok", card: null, adding: "unavailable" } }),
      );
      expect(none).toContain("data-card-none");
      expect(none).toContain(esc(m.money.card.none));
      const failed = draw({}, ACCOUNT, "owner", money({ card: { status: "error" } }));
      expect(failed).toContain("data-card-error");
      expect(failed).toContain(esc(m.money.card.errorTitle));
      expect(failed).toContain('data-statement="0"');
      expect(failed).toContain('data-preview="shown"');
    });

    it.each([
      ["paid", {}],
      ["retrying", {}],
      ["retrying", { next_try_at: null }],
      ["exhausted", { next_try_at: null }],
      ["checking", {}],
      ["refused", { reason: "invalid_amount" }],
      ["held", {}],
      ["waiting", {}],
      ["ready", {}],
      ["nothing_to_charge", {}],
    ] as const)("a statement says where its payment stands: %s", (state, over) => {
      const statement = {
        ...STATEMENT,
        payment: { ...(state === "paid" ? STATEMENT.payment : PAYMENT({})), ...over, state },
      };
      const out = draw(
        {},
        ACCOUNT,
        "owner",
        money({ statements: { status: "ok", statements: [statement] } }),
      );
      expect(out).toContain(`data-payment="${state}"`);
      expect(out).toContain(esc(m.money.payment.state[state]));
      // money keeps its sign and never wraps, the document number is shown as written
      if (state === "paid") expect(out).toContain("INV-1");
      if (state === "retrying") expect(out).toContain(esc(m.money.payment.reasons.declined));
    });

    const withPayment = (payment: StatementView["payment"], over: Partial<Money> = {}) =>
      draw(
        {},
        ACCOUNT,
        "owner",
        money({ statements: { status: "ok", statements: [{ ...STATEMENT, payment }] }, ...over }),
      );

    it("a paid statement with no paid date shows no 1970 and no empty document, and the document is read left to right", () => {
      const out = withPayment({ ...STATEMENT.payment, paid_at: null, document_number: null });
      expect(out).toContain(esc(m.money.payment.paidNoDate));
      expect(out).not.toMatch(/1970|1\.1\.70/);
      expect(out).not.toContain(esc(m.money.payment.document));
      const withDoc = withPayment({ ...STATEMENT.payment, paid_at: null });
      expect(withDoc).toContain(`<bdi dir="ltr">INV-1</bdi>`);
      expect(withDoc).toContain(esc(m.money.statements.documentNote));
    });

    it("the paid date is the day it is in the business's zone, not in UTC", () => {
      // 22:30 UTC on 10 February is already 11 February in Asia/Jerusalem.
      const out = withPayment({ ...STATEMENT.payment, paid_at: "2027-02-10T22:30:00Z" });
      const eleventh = new Intl.DateTimeFormat(locale, {
        dateStyle: "medium",
        timeZone: "Asia/Jerusalem",
      }).format(new Date("2027-02-10T22:30:00Z"));
      const tenth = new Intl.DateTimeFormat(locale, {
        dateStyle: "medium",
        timeZone: "UTC",
      }).format(new Date("2027-02-10T22:30:00Z"));
      expect(out).toContain(eleventh);
      expect(eleventh).not.toBe(tenth);
      expect(out).not.toContain(`>${tenth}`);
    });

    it("the paid badge has the check mark that tells it from the brand colour", () => {
      expect(withPayment(STATEMENT.payment)).toMatch(/data-payment="paid"[^]*?<svg/);
    });

    it("a failed payment is an alert at the top with its cause, the next try in the business's zone and a next step, before the subscription card", () => {
      // 22:30 UTC is the next calendar day in Asia/Jerusalem.
      const out = withPayment(PAYMENT({ next_try_at: "2027-02-10T22:30:00Z" }));
      const retry = new Intl.DateTimeFormat(locale, {
        dateStyle: "medium",
        timeZone: "Asia/Jerusalem",
      }).format(new Date("2027-02-10T22:30:00Z"));
      expect(out).toContain('data-payment-alert="retrying"');
      expect(out.indexOf("data-payment-alert")).toBeLessThan(out.indexOf("data-subscription="));
      expect(out).toContain(esc(m.money.payment.alert.title.retrying));
      expect(out).toContain(esc(m.money.payment.reasons.declined));
      expect(out).toContain(retry);
      expect(out).toContain(esc(m.money.payment.alert.nextCard));
      // no promise of a screen that does not exist
      expect(out).toContain(esc(m.money.card.addNote));
    });

    it("missing invoice details point to the form on this page, not to a new card", () => {
      const out = withPayment(PAYMENT({ reason: "billing_details_missing" }));
      expect(out).toContain('data-payment-alert="retrying"');
      expect(out).toContain('href="#billing-account"');
      expect(out).toContain('id="billing-account"');
      expect(out).not.toContain(esc(m.money.payment.alert.nextCard));
      expect(out).toContain(esc(m.money.payment.reasons.billing_details_missing));
    });

    it("no card saved is the cause, with the way to get one, and a waiting statement says why it was not charged", () => {
      const failed = withPayment(PAYMENT({ reason: "no_payment_method" }), {
        card: { status: "ok", card: null, adding: "unavailable" },
      });
      expect(failed).toContain(esc(m.money.payment.reasons.no_payment_method));
      expect(failed).toContain(esc(m.money.payment.alert.nextCard));
      const waiting = withPayment(PAYMENT({ state: "waiting", reason: null, next_try_at: null }), {
        card: { status: "ok", card: null, adding: "unavailable" },
      });
      expect(waiting).toContain(esc(m.money.payment.waitingNoCard));
      expect(waiting).not.toContain("data-payment-alert");
    });

    it("a statement out of tries does not say the subscription is suspended, and the alert is the worst of several", () => {
      const exhausted = {
        ...STATEMENT,
        id: "9b9b9b9b-9b9b-4b9b-8b9b-9b9b9b9b9b9b",
        payment: PAYMENT({ state: "exhausted", next_try_at: null }),
      };
      const retrying = { ...STATEMENT, payment: PAYMENT({}) };
      const out = draw(
        {},
        ACCOUNT,
        "owner",
        money({ statements: { status: "ok", statements: [retrying, exhausted] } }),
      );
      expect(out).toContain('data-payment-alert="exhausted"');
      expect(out).toContain("data-payment-more");
      // the history line says what happened to that charge, nothing of the subscription
      expect(esc(m.money.payment.exhausted)).not.toMatch(/suspend|מושעה/);
    });

    it("nothing needs the owner when every statement is paid, ready or waiting", () => {
      for (const state of ["ready", "waiting", "nothing_to_charge", "checking"] as const) {
        expect(withPayment(PAYMENT({ state, reason: null, next_try_at: null }))).not.toContain(
          "data-payment-alert",
        );
      }
      expect(withPayment(STATEMENT.payment)).not.toContain("data-payment-alert");
    });

    it("a held or refused charge says there is nothing for the owner to do", () => {
      const held = withPayment(PAYMENT({ state: "held", reason: null, next_try_at: null }));
      expect(held).toContain('data-payment-alert="held"');
      expect(held).not.toContain("data-payment-next");
      const refused = withPayment(PAYMENT({ state: "refused", reason: "invalid_amount" }));
      expect(refused).toContain('data-payment-alert="refused"');
      expect(refused).not.toContain("data-payment-next");
    });

    it("no closed statement yet is an empty state that says when the first appears", () => {
      const out = draw(
        {},
        ACCOUNT,
        "owner",
        money({ statements: { status: "ok", statements: [] } }),
      );
      expect(out).toContain("data-statements-empty");
      expect(out).toContain(esc(m.money.statements.empty));
    });

    it("a preview without a trial has no trial note and no trial usage", () => {
      const out = draw(
        {},
        ACCOUNT,
        "owner",
        money({ preview: shown({ ...PREVIEW, trial_end_day: null, trial_usage: [] }) }),
      );
      expect(out).not.toContain("data-trial-note");
      expect(out).not.toContain("data-trial-usage");
    });

    // T459
    it("a usage row over its allowance is amber and says by how much; the percent is rounded down", () => {
      const usage = [
        { metric: "whatsapp.outbound_part", unit: "message", used: 1200, included: 1000 },
        { metric: "receptionist.turn", unit: "turn", used: 999, included: 1000 },
      ];
      const out = draw({}, ACCOUNT, "owner", money({ preview: shown({ ...PREVIEW, usage }) }));
      const row = (metric: string) => {
        const start = out.indexOf(`data-metric="${metric}"`);
        return out.slice(start, out.indexOf("</li>", start));
      };
      const over = row("whatsapp.outbound_part");
      expect(over).toContain("bg-warning");
      expect(over).toContain(esc(m.usage.over.split("}")[1]!));
      expect(over).toMatch(/200|٢٠٠/);
      const under = row("receptionist.turn");
      expect(under).not.toContain("bg-warning");
      expect(under).not.toContain(esc(m.usage.over.split("}")[1]!));
      expect(under).toMatch(/(99|٩٩)\s*(%|٪)/);
    });

    it("the trial strip says a card is needed when none is saved, and that there is nothing to do when one is", () => {
      const none = draw(
        {},
        ACCOUNT,
        "owner",
        money({ card: { status: "ok", card: null, adding: "unavailable" } }),
      );
      expect(none).toContain('data-trial-action="card"');
      expect(none).toContain(esc(m.trial.needCard));
      const saved = draw({}, ACCOUNT, "owner", money());
      expect(saved).toContain('data-trial-action="none"');
      expect(saved).toContain(esc(m.trial.ready));
      // the price of the plan, from its item
      expect(saved).toMatch(/data-trial-info[\s\S]*?(100[.,]00|١٠٠)/);
      // someone who reads no money is not told about a card
      expect(draw({ can_edit_account: false }, null, "viewer")).not.toContain("data-trial-action");
    });

    it("the banner's estimate is the preview's total, called an estimate and not final", () => {
      const out = draw({}, ACCOUNT, "owner", money());
      const banner = out.slice(out.indexOf("data-subscription="), out.indexOf("</section>"));
      expect(banner).toContain(esc(m.banner.estimate));
      expect(banner).toContain(esc(m.banner.estimateNote));
      expect(banner).toMatch(/184[.,]23|١٨٤/);
      const none = draw({}, ACCOUNT, "owner", money({ preview: { status: "error" } }));
      expect(none).not.toContain(esc(m.banner.estimate));
    });

    it("anyone who reads no money sees neither card", () => {
      const out = draw({ can_edit_account: false }, null, "viewer", null);
      expect(out).not.toContain("data-preview");
      expect(out).not.toContain("data-statements");
    });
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

    // T459: the card reads first; the read view is what is stored, never what was typed.
    const summary = (out: string) => {
      const start = out.indexOf("data-account-summary");
      return out.slice(start, out.indexOf("</dl>", start));
    };

    it("a refusal leaves the read view on what is stored, and opens the form", () => {
      form.state = { status: "invalid", values: typed, fields: ["tax_number"] };
      const out = draw();
      expect(summary(out)).toContain("123456789");
      expect(summary(out)).not.toContain(">12<");
      expect(summary(out)).not.toContain("nope");
      expect(out).toMatch(/<details[^>]*open=""/);
    });

    it("a save shows what it stored in the read view, and keeps the form open", () => {
      form.state = { status: "saved", values: { ...typed, tax_number: "123456789" } };
      const out = draw();
      expect(summary(out)).toContain("nope");
      expect(out).toMatch(/<details[^>]*open=""/);
    });

    it("an empty detail reads as not entered; stored details start with the form folded, none with it open", () => {
      const out = draw();
      expect(summary(out)).toContain(esc(m.account.notEntered));
      expect(out).not.toMatch(/<details[^>]*open=""/);
      expect(out).toContain(esc(m.account.edit));
      const empty = draw(
        {},
        { ...ACCOUNT, legal_name: null, tax_number: null, billing_email: null },
      );
      expect(empty).toMatch(/<details[^>]*open=""/);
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
  // T460: with a payment provider (or the demo's test page) the card is added and replaced from this screen.
  describe("where a card can be added", () => {
    const CARD = {
      provider: "demo",
      last_four: "4242",
      expiry_month: 3,
      expiry_year: 2030,
      added_at: "2027-02-01T00:00:00Z",
    };
    const money = (
      card: typeof CARD | null,
      adding: "unavailable" | "test" = "test",
      reason: string | null = null,
      payment: Partial<StatementView["payment"]> = {},
    ): Money => ({
      preview: { status: "ok", preview: null },
      statements: {
        status: "ok",
        statements:
          reason === null
            ? []
            : [
                {
                  id: "8a8a8a8a-8a8a-4a8a-8a8a-8a8a8a8a8a8a",
                  period_number: 1,
                  period: TRIAL.period,
                  created_at: "2027-01-16T01:00:00Z",
                  currency: "ILS",
                  net_minor: 10000,
                  vat_minor: 1800,
                  gross_minor: 11800,
                  vat_basis_points: 1800,
                  carry_forward_minor: 0,
                  lines: [],
                  limits_exceeded: [],
                  trial_end_day: null,
                  payment: {
                    state: "retrying",
                    reason,
                    next_try_at: null,
                    paid_at: null,
                    document_number: null,
                    attempts: 1,
                    no_tries_left: false,
                    new_card: false,
                    ...payment,
                  },
                },
              ],
      },
      card: { status: "ok", card, adding },
    });
    const failing = (status: "past_due" | "suspended", of: Money) =>
      draw({ subscription: { ...TRIAL, status } }, ACCOUNT, "owner", of);
    const link = (action: "add" | "replace") =>
      new RegExp(`<a data-card-action="${action}"[^>]*href="[^"]*/billing/card"`);
    const links = (out: string) =>
      [...out.matchAll(/data-card-action="(add|replace)"/g)].map((found) => found[1]);
    // A banner sentence, up to its link when it has one.
    const step = (key: keyof typeof m.subscription.step) =>
      esc(m.subscription.step[key].split("<link>")[0]!);

    it("the card's tile leads to the consent step, to add or to replace", () => {
      const none = draw({}, ACCOUNT, "owner", money(null));
      expect(none).toMatch(link("add"));
      expect(none).not.toContain(esc(m.money.card.addNote));
      const saved = draw({}, ACCOUNT, "owner", money(CARD));
      expect(saved).toMatch(link("replace"));
      expect(saved).toContain(esc(m.money.card.replace));
    });

    it("with no payment provider there is no way in, and the screen says to contact us", () => {
      const out = failing("past_due", money(CARD, "unavailable", "declined"));
      expect(out).not.toContain("data-card-action");
      expect(out).toContain(esc(m.money.card.addNote));
      expect(out).toContain(esc(m.money.payment.alert.nextCard));
      expect(out).toContain(step("contactCard"));
    });

    it.each(["past_due", "suspended"] as const)(
      "%s after a declined card: the banner and the alert offer to replace it",
      (status) => {
        const out = failing(status, money(CARD, "test", "declined"));
        // The banner, the alert and the card's tile.
        expect(links(out)).toEqual(["replace", "replace", "replace"]);
        expect(out).toContain(esc(m.subscription.next[status]));
        expect(out).toContain(step("replace"));
        expect(out).toContain(esc(m.money.payment.alert.nextCardHere));
        expect(out).not.toContain(esc(m.money.payment.alert.nextCard));
      },
    );

    it("with no card the banner offers to add one", () => {
      const out = failing("suspended", money(null, "test", "no_payment_method"));
      // The banner, the alert and the card's tile.
      expect(links(out)).toEqual(["add", "add", "add"]);
      expect(out).toContain(step("add"));
      expect(out).not.toContain(step("replace"));
    });

    it.each([
      ["retrying", "details"],
      ["exhausted", "detailsExhausted"],
    ] as const)(
      "missing invoice details (%s): the banner asks for those and for no card",
      (state, key) => {
        const out = failing("suspended", money(CARD, "test", "billing_details_missing", { state }));
        // Only the card's own tile.
        expect(links(out)).toEqual(["replace"]);
        expect(out).toContain(step(key));
        expect(out).not.toContain(step("replace"));
        expect(out).not.toContain(esc(m.money.payment.alert.nextCardHere));
      },
    );

    it("a statement with no try left: contact us, and no promise that a new card is charged", () => {
      const out = failing(
        "suspended",
        money(CARD, "test", "declined", { state: "exhausted", no_tries_left: true }),
      );
      // Adding a card stays possible, from its tile alone.
      expect(links(out)).toEqual(["replace"]);
      expect(out).toContain(step("noTries"));
      expect(out).toContain(esc(m.money.payment.alert.nextNoTries));
      expect(out).toContain(esc(m.money.card.noTries));
      expect(out).toContain(
        esc(m.money.payment.noTries.replace("{reason}", m.money.payment.reasons.declined)),
      );
      expect(out).not.toContain(esc(m.money.payment.alert.nextCardHere));
      expect(out).not.toContain(step("replace"));
    });

    it("with the new card on file, nothing says it failed or asks for another", () => {
      const out = failing("past_due", money(CARD, "test", "declined", { new_card: true }));
      expect(links(out)).toEqual(["replace"]);
      expect(out).toContain(esc(m.money.payment.alert.title.newCard));
      expect(out).toContain(esc(m.money.payment.newCard));
      expect(out).toContain(step("newCard"));
      for (const text of [
        m.money.payment.alert.title.retrying,
        m.money.payment.reasons.declined,
        m.money.payment.alert.nextCardHere,
      ]) {
        expect(out).not.toContain(esc(text));
      }
    });

    it.each(["refused", "held"] as const)("%s: there is nothing for the owner to do", (state) => {
      const out = failing("past_due", money(CARD, "test", "declined", { state }));
      expect(out).toContain(step("ourSide"));
      expect(links(out)).toEqual(["replace"]);
    });

    it("a trial with no card says nothing is charged yet and offers to add one", () => {
      const out = draw({}, ACCOUNT, "owner", money(null));
      expect(out).toContain(esc(m.trial.needCardHere));
      expect(out).not.toContain(esc(m.trial.needCard));
      // The trial's card and the card's tile.
      expect(links(out)).toEqual(["add", "add"]);
    });

    it.each(["past_due", "suspended"] as const)(
      "%s: someone without the money is told no cause and gets no way to the card",
      (status) => {
        const out = draw(
          { subscription: { ...TRIAL, status }, can_edit_account: false },
          null,
          "operator",
          null,
        );
        expect(out).not.toContain("data-card-action");
        expect(out).toContain(esc(m.subscription.next[status]));
        expect(out).not.toContain("data-step");
      },
    );
  });
});
