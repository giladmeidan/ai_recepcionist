import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { readBilling, readBillingAccount, saveBillingAccount } from "./billing";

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
