import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  readBilling,
  readBillingAccount,
  readBillingCard,
  readBillingPreview,
  readBillingStatements,
  readCardSetupState,
  saveBillingAccount,
  startCardSetup,
  finishCardSetup,
  chooseTestCard,
} from "./billing";

const ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d";
const TOKEN = "header.payload.SECRET-SIGNATURE";
const ENV = { API_BASE_URL: "http://127.0.0.1:8046" };
const BASE = `http://127.0.0.1:8046/v1/businesses/${ID}/billing`;

const answering = (status: number, body?: unknown) =>
  vi.fn<(url: string, init: RequestInit) => Promise<Response>>(
    async () => new Response(body === undefined ? null : JSON.stringify(body), { status }),
  );
const options = (fetcher: unknown) => ({ fetch: fetcher as typeof fetch, env: ENV });

beforeEach(() => {
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.restoreAllMocks());

const SUBSCRIPTION = {
  id: ID,
  status: "trialing",
  cycle: "monthly",
  anchor_date: "2026-12-16",
  catalog_version: 1,
  trial_ends_at: "2026-12-30T22:00:00Z",
  period: {
    first_day: "2026-12-16",
    end_day: "2027-01-16",
    start: "2026-12-15T22:00:00Z",
    end: "2027-01-15T22:00:00Z",
  },
  items: [],
  usage: [{ metric: "receptionist.turn", unit: "turn", used: 3, included: 300 }],
  trial_end_day: "2026-12-31",
  trial_usage: [{ metric: "receptionist.turn", unit: "turn", used: 2 }],
};
const ACCOUNT = {
  legal_name: "Dana Ltd",
  tax_number: "123456789",
  address: null,
  billing_email: null,
  currency: "ILS",
};

describe("readBilling", () => {
  it("gives the view, with or without a subscription", async () => {
    const view = { subscription: SUBSCRIPTION, can_edit_account: true, placeholder_prices: true };
    const fetcher = answering(200, view);
    expect(await readBilling(TOKEN, ID, options(fetcher))).toEqual({ status: "ok", view });
    expect(fetcher.mock.calls[0]![0]).toBe(BASE);
    const none = { subscription: null, can_edit_account: false, placeholder_prices: true };
    expect(await readBilling(TOKEN, ID, options(answering(200, none)))).toEqual({
      status: "ok",
      view: none,
    });
  });

  it.each([
    ["no flag", { subscription: null, placeholder_prices: true }],
    [
      "an unknown status",
      {
        subscription: { ...SUBSCRIPTION, status: "odd" },
        can_edit_account: true,
        placeholder_prices: true,
      },
    ],
    [
      "a subscription with no trial usage list",
      {
        subscription: { ...SUBSCRIPTION, trial_usage: undefined },
        can_edit_account: true,
        placeholder_prices: true,
      },
    ],
    [
      "a subscription whose trial end is not a day",
      {
        subscription: { ...SUBSCRIPTION, trial_end_day: 5 },
        can_edit_account: true,
        placeholder_prices: true,
      },
    ],
    [
      "a subscription with no usage list",
      {
        subscription: { ...SUBSCRIPTION, usage: undefined },
        can_edit_account: true,
        placeholder_prices: true,
      },
    ],
  ])("is an error for %s", async (_name, body) => {
    expect(await readBilling(TOKEN, ID, options(answering(200, body)))).toEqual({
      status: "error",
    });
  });

  it("tells a 401 and a 404 apart, and refuses an id that is not one", async () => {
    expect(await readBilling(TOKEN, ID, options(answering(401)))).toEqual({
      status: "unauthenticated",
    });
    expect(await readBilling(TOKEN, ID, options(answering(404)))).toEqual({ status: "not_found" });
    expect(await readBilling(TOKEN, "../x", options(answering(200)))).toEqual({ status: "error" });
  });
});

describe("the billing details", () => {
  it("reads them", async () => {
    const fetcher = answering(200, ACCOUNT);
    expect(await readBillingAccount(TOKEN, ID, options(fetcher))).toEqual({
      status: "ok",
      account: ACCOUNT,
    });
    expect(fetcher.mock.calls[0]![0]).toBe(`${BASE}/account`);
  });

  it("saves them with a PUT of the four fields and gives what was stored", async () => {
    const fetcher = answering(200, ACCOUNT);
    const sent = {
      legal_name: "Dana Ltd",
      tax_number: "123456789",
      address: null,
      billing_email: null,
    };
    expect(await saveBillingAccount(TOKEN, ID, sent, options(fetcher))).toEqual({
      status: "ok",
      account: ACCOUNT,
    });
    const [url, init] = fetcher.mock.calls[0]!;
    expect(url).toBe(`${BASE}/account`);
    expect(init.method).toBe("PUT");
    expect(JSON.parse(init.body as string)).toEqual(sent);
  });

  it.each([
    [422, { status: "invalid", fields: [] }],
    [403, { status: "forbidden" }],
    [404, { status: "not_found" }],
    [503, { status: "unavailable" }],
  ])("answers %s as a result, not a throw", async (status, expected) => {
    expect(await saveBillingAccount(TOKEN, ID, {}, options(answering(status)))).toEqual(expected);
  });
});

const LINE = {
  kind: "proration",
  price_id: "plan.placeholder.monthly.ils.v1",
  metric: null,
  quantity: 1,
  amount_minor: 10913,
  currency: "ILS",
  reason: null,
};
const TOTALS = {
  currency: "ILS",
  lines: [LINE],
  net_minor: 10913,
  vat_minor: 1964,
  gross_minor: 12877,
  vat_basis_points: 1800,
  carry_forward_minor: 0,
  limits_exceeded: [],
  period: {
    first_day: "2027-01-10",
    end_day: "2027-02-10",
    start: "2027-01-09T22:00:00Z",
    end: "2027-02-09T22:00:00Z",
  },
};
const PREVIEW = {
  ...TOTALS,
  as_of: "2027-01-30T10:00:00Z",
  status: "trialing",
  trial_end_day: "2027-01-24",
  usage: [],
  trial_usage: [],
  placeholder_prices: true,
};

describe("the preview (T455)", () => {
  it("reads it, or null before a subscription", async () => {
    const fetcher = answering(200, { preview: PREVIEW });
    expect(await readBillingPreview(TOKEN, ID, options(fetcher))).toEqual({
      status: "ok",
      preview: PREVIEW,
      rateable: true,
    });
    expect(fetcher.mock.calls[0]![0]).toBe(`${BASE}/preview`);
    expect(await readBillingPreview(TOKEN, ID, options(answering(200, { preview: null })))).toEqual(
      {
        status: "ok",
        preview: null,
        rateable: true,
      },
    );
  });

  it("a subscription that cannot be priced is a state of the page, not a failure of it", async () => {
    const body = { error: { code: "billing_not_rateable", message: "x", request_id: "r" } };
    expect(await readBillingPreview(TOKEN, ID, options(answering(409, body)))).toEqual({
      status: "ok",
      preview: null,
      rateable: false,
    });
    const other = { error: { code: "something_else", message: "x", request_id: "r" } };
    expect(await readBillingPreview(TOKEN, ID, options(answering(409, other)))).toEqual({
      status: "error",
    });
  });

  it.each([
    ["a missing wrapper", {}],
    ["money that is not whole", { preview: { ...PREVIEW, gross_minor: 12.5 } }],
    ["a line without an amount", { preview: { ...PREVIEW, lines: [{ kind: "base" }] } }],
    ["no usage list", { preview: { ...PREVIEW, usage: undefined } }],
  ])("is an error for %s", async (_name, body) => {
    expect(await readBillingPreview(TOKEN, ID, options(answering(200, body)))).toEqual({
      status: "error",
    });
  });

  it("tells a 401, a 403 and a 404 apart from a failure, and refuses an id that is not one", async () => {
    expect(await readBillingPreview(TOKEN, ID, options(answering(401)))).toEqual({
      status: "unauthenticated",
    });
    expect(await readBillingPreview(TOKEN, ID, options(answering(404)))).toEqual({
      status: "not_found",
    });
    expect(await readBillingPreview(TOKEN, ID, options(answering(403)))).toEqual({
      status: "error",
    });
    expect(await readBillingPreview(TOKEN, "../x", options(answering(200)))).toEqual({
      status: "error",
    });
  });
});

describe("the closed statements (T455)", () => {
  const PAYMENT = {
    state: "waiting",
    reason: null,
    next_try_at: null,
    paid_at: null,
    document_number: null,
    attempts: 0,
    no_tries_left: false,
    new_card: false,
  };
  const STATEMENT = {
    id: ID,
    period_number: 0,
    created_at: "2027-02-10T00:00:00Z",
    payment: PAYMENT,
    ...TOTALS,
  };

  it("reads them", async () => {
    const view = { statements: [STATEMENT], placeholder_prices: true };
    const fetcher = answering(200, view);
    expect(await readBillingStatements(TOKEN, ID, options(fetcher))).toEqual({
      status: "ok",
      view,
    });
    expect(fetcher.mock.calls[0]![0]).toBe(`${BASE}/statements`);
  });

  it.each([
    ["no list", { placeholder_prices: true }],
    [
      "a statement with no id",
      { statements: [{ ...STATEMENT, id: undefined }], placeholder_prices: true },
    ],
    [
      "a payment that is not a known state",
      {
        statements: [{ ...STATEMENT, payment: { ...PAYMENT, state: "maybe" } }],
        placeholder_prices: true,
      },
    ],
    [
      "a statement with no payment",
      { statements: [{ ...STATEMENT, payment: undefined }], placeholder_prices: true },
    ],
    [
      "a total that is not a number",
      { statements: [{ ...STATEMENT, net_minor: "1" }], placeholder_prices: true },
    ],
  ])("is an error for %s", async (_name, body) => {
    expect(await readBillingStatements(TOKEN, ID, options(answering(200, body)))).toEqual({
      status: "error",
    });
  });
});

describe("the card on file (T457)", () => {
  const CARD = {
    provider: "demo",
    last_four: "4242",
    expiry_month: 3,
    expiry_year: 2030,
    added_at: "2027-02-01T00:00:00Z",
  };

  it("reads it, or none, and whether one can be added here", async () => {
    const fetcher = answering(200, { card: CARD, adding: "test" });
    expect(await readBillingCard(TOKEN, ID, options(fetcher))).toEqual({
      status: "ok",
      card: CARD,
      adding: "test",
    });
    expect(fetcher.mock.calls[0]![0]).toBe(`${BASE}/card`);
    const none = { card: null, adding: "unavailable" };
    expect(await readBillingCard(TOKEN, ID, options(answering(200, none)))).toEqual({
      status: "ok",
      ...none,
    });
  });

  it.each([
    ["no card key", { adding: "test" }],
    ["no word on adding", { card: CARD }],
    ["an adding it does not know", { card: CARD, adding: "maybe" }],
    ["a card with no last four", { adding: "test", card: { ...CARD, last_four: undefined } }],
    ["an expiry that is not a number", { adding: "test", card: { ...CARD, expiry_year: "2030" } }],
  ])("is an error for %s", async (_name, body) => {
    expect(await readBillingCard(TOKEN, ID, options(answering(200, body)))).toEqual({
      status: "error",
    });
  });

  it("is an error for a refused role and for an id that is not one", async () => {
    expect(await readBillingCard(TOKEN, ID, options(answering(403)))).toEqual({
      status: "error",
    });
    expect(await readBillingCard(TOKEN, "../x", options(answering(200)))).toEqual({
      status: "error",
    });
  });
});

describe("adding a card (T460)", () => {
  const SEALED = "0a1b.k1.nonce.SECRET-SEALED";
  const sent = (fetcher: ReturnType<typeof answering>) => ({
    url: fetcher.mock.calls[0]![0],
    body: JSON.parse(String(fetcher.mock.calls[0]![1].body)) as unknown,
  });

  it("start posts the consent's version and gives the provider's address and the attempt", async () => {
    const fetcher = answering(200, { redirect_url: "/x", attempt: SEALED, test_page: true });
    expect(await startCardSetup(TOKEN, ID, "2026-12-31", options(fetcher))).toEqual({
      status: "ok",
      value: { redirectUrl: "/x", attempt: SEALED, testPage: true },
    });
    expect(sent(fetcher)).toEqual({
      url: `${BASE}/card/setup`,
      body: { consent_version: "2026-12-31" },
    });
  });

  it("finish and the test page's choice send the attempt in the body, never in the address", async () => {
    const attempt = "7a7a7a7a-7a7a-4a7a-8a7a-7a7a7a7a7a7a";
    const done = answering(200, { status: "saving", attempt_id: attempt });
    expect(await finishCardSetup(TOKEN, ID, SEALED, options(done))).toEqual({
      status: "ok",
      value: { status: "saving", attemptId: attempt },
    });
    expect(sent(done)).toEqual({ url: `${BASE}/card/finish`, body: { attempt: SEALED } });
    const chosen = answering(200, { status: "chosen", attempt: "next" });
    expect(await chooseTestCard(TOKEN, ID, SEALED, "decline", options(chosen))).toEqual({
      status: "ok",
      value: { status: "chosen", attempt: "next" },
    });
    expect(sent(chosen)).toEqual({
      url: `${BASE}/card/test`,
      body: { attempt: SEALED, outcome: "decline" },
    });
  });

  it.each(["expired", "invalid"])("%s is an answer, not a failure", async (status) => {
    const body = { status, attempt_id: null };
    expect(await finishCardSetup(TOKEN, ID, SEALED, options(answering(200, body)))).toEqual({
      status: "ok",
      value: { status },
    });
  });

  it("a refusal or a wrong shape is never taken for an answer, and nothing logs the attempt", async () => {
    const answers = [
      [503, "unavailable"],
      [403, "forbidden"],
      [404, "not_found"],
      [401, "unauthenticated"],
    ] as const;
    for (const [code, status] of answers) {
      expect(await finishCardSetup(TOKEN, ID, SEALED, options(answering(code, {})))).toEqual({
        status,
      });
    }
    for (const body of [{}, { status: "saving", attempt_id: "x" }, { redirect_url: "/x" }]) {
      expect(await finishCardSetup(TOKEN, ID, SEALED, options(answering(200, body)))).toEqual({
        status: "error",
      });
      expect(await startCardSetup(TOKEN, ID, "2026-12-31", options(answering(200, body)))).toEqual({
        status: "error",
      });
    }
    expect(JSON.stringify(vi.mocked(console.error).mock.calls)).not.toContain("SECRET");
  });

  it("reads where one attempt stands, and only for two ids", async () => {
    const attempt = "7a7a7a7a-7a7a-4a7a-8a7a-7a7a7a7a7a7a";
    const fetcher = answering(200, { state: "failed" });
    expect(await readCardSetupState(TOKEN, ID, attempt, options(fetcher))).toEqual({
      status: "ok",
      state: "failed",
    });
    expect(fetcher.mock.calls[0]![0]).toBe(`${BASE}/card/setup/${attempt}`);
    expect(await readCardSetupState(TOKEN, ID, "../x", options(fetcher))).toEqual({
      status: "error",
    });
  });
});
