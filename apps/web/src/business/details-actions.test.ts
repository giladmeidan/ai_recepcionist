import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../auth/test-support";
import { ENTRY } from "../test-support/brain";
import { ID } from "../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../auth/session", async (original) => ({
  ...(await original<typeof import("../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({ saveBrain: vi.fn() }));
vi.mock("../api/brain", () => api);
const next = vi.hoisted(() => ({ refresh: vi.fn() }));
vi.mock("next/cache", () => next);

import { AuthUnavailableError } from "../auth/session";
import { deleteEntryAction, saveDetailsAction } from "./details-actions";
import { FORMS, type FormName } from "./details-forms";

const formData = (fields: Record<string, string>) => {
  const data = new FormData();
  for (const [name, value] of Object.entries({ locale: "en", business: ID, ...fields })) {
    data.set(name, value);
  }
  return data;
};
const save = (form: string, fields: Record<string, string> = {}) =>
  saveDetailsAction({ status: "idle" }, formData({ form, ...fields }));
const remove = (form: string, entry: string) =>
  deleteEntryAction({ status: "idle" }, formData({ form, entry }));
const section = (name: string) => `/en/businesses/${ID}/details/${name}`;

beforeEach(() => {
  vi.resetAllMocks();
  session.requireUser.mockResolvedValue({ claims: {}, accessToken: "tok" });
  api.saveBrain.mockResolvedValue({ status: "ok" });
});

describe("saveDetailsAction", () => {
  it.each(["contact", "week", "policies", "preferences"])(
    "%s stays on its page and says so, with the page drawn again",
    async (form) => {
      expect(await save(form)).toEqual({ status: "saved" });
      expect(next.refresh).toHaveBeenCalledTimes(1);
    },
  );

  it.each([
    ["services", "services", "services"],
    ["staff", "employees", "staff"],
    ["faqs", "faqs", "faqs"],
    ["dates", "hours", "hours"],
  ])("%s: an entry goes to list %s and back to its section", async (form, list, path) => {
    expect(await redirectTarget(() => save(form))).toBe(section(path));
    expect(await redirectTarget(() => save(form, { entry: ENTRY.staff }))).toBe(section(path));
    expect(api.saveBrain.mock.calls.map(([, id, write]) => [id, write.method, write.list])).toEqual(
      [
        [ID, "POST", list],
        [ID, "PUT", list],
      ],
    );
    expect(api.saveBrain.mock.calls[1]![2].entryId).toBe(ENTRY.staff);
    expect(next.refresh).toHaveBeenCalledTimes(2);
  });

  it("reads only the form's own fields", async () => {
    await save("contact", { city: "חולון", id: "x", business_id: "x", source: "x" });
    expect(Object.keys(api.saveBrain.mock.calls[0]![2].body)).toEqual(FORMS.contact.fields);
  });

  // Criterion 12: each error at its field, with everything that was typed. An index counts the days or
  // topics that were sent.
  const open = {
    "2.state": "open",
    "2.opens_at": "18:00",
    "2.closes_at": "09:00",
    "4.state": "open",
  };
  it.each<[FormName, Record<string, string>, string, string, string]>([
    ["contact", { city: " " }, "city", "city", "required"],
    ["contact", { city: "חולון", phone: "0".repeat(99) }, "phone", "phone", "text"],
    ["services", { name: "" }, "name", "name", "required"],
    [
      "services",
      { price_kind: "fixed", price_amount: "הרבה" },
      "price_amount",
      "price_amount",
      "amount",
    ],
    ["services", { price_kind: "fixed", price_amount: "" }, "", "price_amount", "amount"],
    ["services", { duration_minutes: "שעה" }, "duration_minutes", "duration_minutes", "minutes"],
    ["staff", { name: "" }, "name", "name", "required"],
    ["faqs", { question: "a", answer: "" }, "answer", "answer", "required"],
    ["dates", { state: "closed" }, "", "on_date", "date"],
    ["dates", { on_date: "1999-01-01", state: "closed" }, "on_date", "on_date", "date"],
    ["dates", { on_date: "2027-01-01", state: "open" }, "", "opens_at", "timesMissing"],
    [
      "dates",
      { on_date: "2027-01-01", state: "open", opens_at: "09:00" },
      "",
      "closes_at",
      "timesMissing",
    ],
    ["week", open, "days.0", "2.opens_at", "times"],
    ["week", open, "days.1", "4.opens_at", "timesMissing"],
    ["week", { "6.state": "closed", "6.note": "a\nb" }, "days.0.note", "6.note", "text"],
    ["policies", { deposit: "א", refunds: "ב" }, "policies.1.statement", "refunds", "text"],
    ["preferences", { tone: "א" }, "tone", "tone", "text"],
  ])("%s %j: the API's %j is an error at %s (%s)", async (form, typed, path, field, problem) => {
    api.saveBrain.mockResolvedValue({ status: "invalid", fields: [path] });
    const all = Object.fromEntries(FORMS[form].fields.map((name) => [name, typed[name] ?? ""]));
    expect(await save(form, typed)).toEqual({
      status: "refused",
      values: all,
      fields: { [field]: problem },
      problem: null,
    });
    expect(next.refresh).not.toHaveBeenCalled();
  });

  it.each([
    ["services", "name", "nameTaken"],
    ["dates", "on_date", "dateTaken"],
  ])("%s: a taken %s is said at the field", async (form, field, problem) => {
    api.saveBrain.mockResolvedValue({ status: "duplicate", field });
    expect(await save(form)).toMatchObject({ fields: { [field]: problem }, problem: null });
  });

  it.each([
    ["staff", { status: "limit" }, "limit"],
    ["dates", { status: "limit" }, "limitHours"],
    ["week", { status: "limit" }, "limitHours"],
    ["contact", { status: "forbidden" }, "forbidden"],
    ["contact", { status: "unavailable" }, "unavailable"],
    ["contact", { status: "not_found" }, "generic"],
    ["contact", { status: "error" }, "generic"],
    ["contact", { status: "invalid", fields: [] }, "generic"],
    ["contact", { status: "invalid", fields: ["languages"] }, "generic"],
    ["week", { status: "invalid", fields: ["days"] }, "generic"],
    ["contact", { status: "duplicate", field: "" }, "generic"],
  ])("%s: %j is %s, about no field", async (form, result, problem) => {
    api.saveBrain.mockResolvedValue(result);
    const state = await save(form);
    expect(state).toMatchObject({ status: "refused", fields: {}, problem });
  });

  it("an entry that was deleted meanwhile is said, and keeps what was typed", async () => {
    api.saveBrain.mockResolvedValue({ status: "not_found" });
    expect(await save("staff", { entry: ENTRY.staff, name: "נועה" })).toMatchObject({
      problem: "gone",
      values: { name: "נועה" },
    });
  });

  it("a session that has ended goes to sign-in and back to the section", async () => {
    api.saveBrain.mockResolvedValue({ status: "unauthenticated" });
    const target = `/en/sign-in?next=%2Fbusinesses%2F${ID}%2Fdetails%2Fhours`;
    expect(await redirectTarget(() => save("week"))).toBe(target);
    expect(session.requireUser).toHaveBeenCalledWith("en", `/businesses/${ID}/details/hours`);
  });

  it("Auth being down keeps what was typed and saves nothing", async () => {
    session.requireUser.mockRejectedValue(new AuthUnavailableError("down"));
    expect(await save("contact", { city: "חולון" })).toMatchObject({
      problem: "unavailable",
      values: { city: "חולון" },
    });
    expect(api.saveBrain).not.toHaveBeenCalled();
  });

  it.each(["", "toString", "nope"])("a form named %j is refused", async (form) => {
    expect(await save(form)).toMatchObject({ status: "refused", problem: "generic" });
    expect(api.saveBrain).not.toHaveBeenCalled();
  });
});

describe("deleteEntryAction", () => {
  it.each(["ok", "not_found"])("%s ends at the list, drawn again", async (status) => {
    api.saveBrain.mockResolvedValue({ status });
    expect(await redirectTarget(() => remove("dates", ENTRY.dates))).toBe(section("hours"));
    expect(api.saveBrain).toHaveBeenCalledExactlyOnceWith("tok", ID, {
      method: "DELETE",
      list: "hours",
      entryId: ENTRY.dates,
    });
    expect(next.refresh).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["forbidden", "forbidden"],
    ["unavailable", "unavailable"],
    ["error", "generic"],
  ])("%s is said", async (status, problem) => {
    api.saveBrain.mockResolvedValue({ status });
    expect(await remove("staff", ENTRY.staff)).toEqual({ status: "refused", problem });
    expect(next.refresh).not.toHaveBeenCalled();
  });

  it("a section that is saved whole has nothing to delete", async () => {
    expect(await remove("contact", ENTRY.staff)).toEqual({ status: "refused", problem: "generic" });
    expect(api.saveBrain).not.toHaveBeenCalled();
  });
});
