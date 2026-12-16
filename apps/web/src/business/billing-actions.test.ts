import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../auth/test-support";
import { ID } from "../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../auth/session", async (original) => ({
  ...(await original<typeof import("../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({ saveBillingAccount: vi.fn() }));
vi.mock("../api/billing", () => api);
const next = vi.hoisted(() => ({ refresh: vi.fn() }));
vi.mock("next/cache", () => next);

import { AuthUnavailableError } from "../auth/session";
import { saveBillingAccountAction } from "./billing-actions";

const TYPED = {
  legal_name: "דנה בע״מ",
  tax_number: "123-456-789",
  address: "הרצל 1",
  billing_email: "billing@example.com",
};
const formData = (fields: Record<string, string> = TYPED, business: string = ID) => {
  const data = new FormData();
  for (const [name, value] of Object.entries({ locale: "en", business, ...fields })) {
    data.set(name, value);
  }
  return data;
};
const save = (fields?: Record<string, string>, business?: string) =>
  saveBillingAccountAction({ status: "idle" }, formData(fields, business));

beforeEach(() => {
  vi.resetAllMocks();
  session.requireUser.mockResolvedValue({ claims: { sub: "u" }, accessToken: "tok" });
  api.saveBillingAccount.mockResolvedValue({
    status: "ok",
    account: { ...TYPED, tax_number: "123456789", currency: "ILS" },
  });
});

describe("saveBillingAccountAction", () => {
  it("sends the four fields, refreshes the page, and answers with what the API stored", async () => {
    expect(await save()).toEqual({
      status: "saved",
      values: { ...TYPED, tax_number: "123456789" },
    });
    expect(api.saveBillingAccount).toHaveBeenCalledWith("tok", ID, TYPED);
    expect(next.refresh).toHaveBeenCalledTimes(1);
  });

  it("a field the API stored as empty comes back empty", async () => {
    api.saveBillingAccount.mockResolvedValue({
      status: "ok",
      account: { legal_name: null, tax_number: null, address: null, billing_email: null },
    });
    expect(await save({ legal_name: "  " })).toMatchObject({
      status: "saved",
      values: { legal_name: "", tax_number: "", address: "", billing_email: "" },
    });
  });

  it("a 422 keeps everything that was typed and names the fields the API refused", async () => {
    api.saveBillingAccount.mockResolvedValue({
      status: "invalid",
      fields: ["tax_number", "billing_email"],
    });
    expect(await save({ ...TYPED, tax_number: "12" })).toEqual({
      status: "invalid",
      values: { ...TYPED, tax_number: "12" },
      fields: ["tax_number", "billing_email"],
    });
    expect(next.refresh).not.toHaveBeenCalled();
  });

  it.each([
    ["forbidden", "forbidden"],
    ["not_found", "gone"],
    ["unavailable", "unavailable"],
    ["error", "error"],
    ["limit", "error"],
  ])("the API's %s is %s, and what was typed stays", async (answer, status) => {
    api.saveBillingAccount.mockResolvedValue({ status: answer });
    expect(await save()).toEqual({ status, values: TYPED });
    expect(next.refresh).not.toHaveBeenCalled();
  });

  it("a session that has ended goes to sign-in and back to the screen", async () => {
    api.saveBillingAccount.mockResolvedValue({ status: "unauthenticated" });
    const target = `/en/sign-in?next=%2Fbusinesses%2F${ID}%2Fbilling`;
    expect(await redirectTarget(() => save())).toBe(target);
    expect(session.requireUser).toHaveBeenCalledWith("en", `/businesses/${ID}/billing`);
  });

  it("Auth being down saves nothing and keeps what was typed", async () => {
    session.requireUser.mockRejectedValue(new AuthUnavailableError("down"));
    expect(await save()).toEqual({ status: "unavailable", values: TYPED });
    expect(api.saveBillingAccount).not.toHaveBeenCalled();
  });

  it("a business that is not an id saves nothing", async () => {
    expect(await save(TYPED, "../x")).toEqual({ status: "error", values: TYPED });
    expect(api.saveBillingAccount).not.toHaveBeenCalled();
  });
});
