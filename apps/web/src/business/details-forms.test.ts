import { describe, expect, it } from "vitest";
import { BRAIN, EMPTY_BRAIN, ENTRY } from "../test-support/brain";
import { FORMS, formOf, storedValues, type FormName } from "./details-forms";

const NAMES = Object.keys(FORMS) as FormName[];
const entryOf = (name: FormName) => (name in ENTRY ? ENTRY[name as keyof typeof ENTRY] : null);
// The body a form sends for these values over an empty form.
const sent = (name: FormName, values: Record<string, string>) => {
  const write = formOf(name).write({ ...storedValues(name, EMPTY_BRAIN), ...values }, null);
  return "body" in write ? (write.body as Record<string, unknown>) : null;
};
// A stored row as a caller writes it: without what the server makes.
const data = (row: object) =>
  Object.fromEntries(
    Object.entries(row).filter(([key]) => !["id", "source", "updated_at"].includes(key)),
  );

describe("what a form starts with is what it sends", () => {
  it.each([
    ["contact", { method: "PUT", section: "location" }, data(BRAIN.location!)],
    ["services", { method: "PUT", list: "services" }, data(BRAIN.services[0]!)],
    ["staff", { method: "PUT", list: "employees" }, data(BRAIN.employees[0]!)],
    ["faqs", { method: "PUT", list: "faqs" }, data(BRAIN.faqs[0]!)],
    ["dates", { method: "PUT", list: "hours" }, { ...data(BRAIN.hours[2]!), weekday: undefined }],
    [
      "week",
      { method: "PUT", section: "weekly-hours" },
      { days: BRAIN.hours.slice(0, 2).map((d) => ({ ...data(d), on_date: undefined })) },
    ],
    ["policies", { method: "PUT", section: "policies" }, { policies: BRAIN.policies.map(data) }],
    ["preferences", { method: "PUT", section: "preferences" }, data(BRAIN.preferences!)],
    ["configuration", { method: "PUT", section: "configuration" }, data(BRAIN.configuration!)],
  ] as const)("%s", (name, target, body) => {
    const entryId = entryOf(name);
    const values = storedValues(name, BRAIN, entryId)!;
    expect(Object.keys(values).sort()).toEqual([...FORMS[name].fields].sort());
    const write = formOf(name).write(values, entryId);
    expect(write).toEqual({ ...target, ...(entryId && { entryId }), body });
  });

  it("a list entry with no id is a new one", () => {
    expect(formOf("faqs").write({ question: "a", answer: "b" }, null)).toEqual({
      method: "POST",
      list: "faqs",
      body: { question: "a", answer: "b" },
    });
  });

  it("shows a whole price without its decimals", () => {
    const services = [{ ...BRAIN.services[0]!, price_amount: "180.00" }];
    const values = storedValues("services", { ...BRAIN, services }, ENTRY.services);
    expect(values!.price_amount).toBe("180");
  });

  it("a new date starts as closed, and a day of the week as not known", () => {
    expect(storedValues("dates", EMPTY_BRAIN)).toMatchObject({ on_date: "", state: "closed" });
    expect(storedValues("week", EMPTY_BRAIN)).toMatchObject({ "0.state": "" });
  });

  it("knows no entry of another list, and no weekday among the dates", () => {
    expect(storedValues("services", BRAIN, ENTRY.staff)).toBeNull();
    expect(storedValues("dates", BRAIN, ENTRY.weekday)).toBeNull();
  });
});

// Criterion 13: empty is "not known", and never 0, "free" or "closed".
describe("an empty field is sent as null", () => {
  it.each(
    NAMES.filter((name) => !["week", "policies", "preferences", "configuration"].includes(name)),
  )("%s", (name) => {
    const required = ["city", "name", "question", "answer", "is_closed"];
    const body = sent(name, {});
    const optional = Object.entries(body!).filter(([key]) => !required.includes(key));
    expect(optional.map(([, value]) => value)).toEqual(optional.map(() => null));
  });

  it("a weekday or a topic that is empty is not sent, and the languages are Hebrew", () => {
    expect(sent("week", {})).toEqual({ days: [] });
    expect(sent("policies", { deposit: " ‏ " })).toEqual({ policies: [] });
    expect(sent("preferences", {})).toMatchObject({ reply_length: null, languages: ["he"] });
  });

  // T301: nothing typed is the safe side. The message is on whatever the form says, and no rule is sent for a text
  // that is not a rule of the lists.
  it("a configuration form with nothing in it switches everything off, as usual outside hours", () => {
    expect(formOf("configuration").write({}, null)).toEqual({
      method: "PUT",
      section: "configuration",
      body: {
        take_message: true,
        handoff: false,
        capture_lead: false,
        book: false,
        upselling: false,
        outside_hours: "as_usual",
        handoff_rules: [],
      },
    });
    expect(
      sent("configuration", {
        outside_hours: "x",
        handoff_rules: "complaint:x,nope:hand_off,complaint:hand_off,complaint:take_message",
      }),
    ).toMatchObject({
      outside_hours: "as_usual",
      handoff_rules: [{ condition: "complaint", action: "hand_off" }],
    });
  });

  it("no configuration row starts the form from the defaults the compiler publishes", () => {
    expect(storedValues("configuration", EMPTY_BRAIN)).toEqual({
      handoff: "true",
      capture_lead: "",
      book: "",
      upselling: "",
      outside_hours: "as_usual",
      handoff_rules: "asks_for_person:hand_off,complaint:hand_off",
    });
  });

  it("spaces and invisible marks are empty too", () => {
    expect(sent("contact", { city: "חולון", street: " ‏‎ " })).toMatchObject({
      street: null,
    });
  });
});

describe("what goes with a choice", () => {
  it.each([
    ["", null, null],
    ["on_consultation", "on_consultation", null],
    ["fixed", "fixed", "180"],
    ["from", "from", "180"],
  ])("price kind %j", (kind, price_kind, price_amount) => {
    const body = sent("services", { name: "x", price_kind: kind, price_amount: " 180 " });
    expect(body).toMatchObject({ price_kind, price_amount });
  });

  it.each([
    ["45", 45],
    ["0", 0],
    ["שעה", "שעה"],
    ["1.5", "1.5"],
  ])("minutes typed as %j are not lost: the API refuses what is not a number", (typed, minutes) => {
    const body = sent("services", { name: "x", duration_minutes: typed });
    expect(body!.duration_minutes).toBe(minutes);
  });

  it("a closed day has no times, and keeps its note", () => {
    const day = { state: "closed", opens_at: "09:00", closes_at: "18:00", note: "חג" };
    expect(sent("dates", { on_date: "2027-04-21", ...day })).toEqual({
      on_date: "2027-04-21",
      is_closed: true,
      opens_at: null,
      closes_at: null,
      break_starts_at: null,
      break_ends_at: null,
      note: "חג",
    });
  });
});
