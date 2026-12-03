import { describe, expect, it } from "vitest";
import en from "../../messages/en.json";
import he from "../../messages/he.json";
import {
  CATEGORIES,
  describeFact,
  FACT_FIELDS,
  FACT_SECTIONS,
  POLICY_TOPICS,
  WEEKDAYS,
  type FactView,
} from "./facts";

const fact = (section: string, fields: FactView["fields"], key = `${section}/1`): FactView => ({
  key,
  section,
  id: "11111111-1111-4111-8111-111111111111",
  fields,
});

describe("describeFact", () => {
  it("describes a service in the order of its fields, its price as a kind and an amount", () => {
    expect(
      describeFact(
        fact("services", {
          name: "תספורת אישה",
          description: null,
          price: "fixed 120.00 ILS",
          duration_minutes: 45,
        }),
      ),
    ).toEqual({
      section: "services",
      rows: [
        { field: "name", value: { kind: "text", text: "תספורת אישה" } },
        { field: "price", value: { kind: "price", price: "fixed", amount: 120 } },
        { field: "duration_minutes", value: { kind: "minutes", minutes: 45 } },
      ],
    });
  });

  it.each([
    ["from 180.50 ILS", { kind: "price", price: "from", amount: 180.5 }],
    ["on_consultation", { kind: "price", price: "on_consultation", amount: null }],
  ])("reads the price %s", (raw, value) => {
    expect(describeFact(fact("services", { price: raw })).rows).toEqual([
      { field: "price", value },
    ]);
  });

  it("leaves out a price it cannot read, rather than show raw text", () => {
    expect(describeFact(fact("services", { price: "weird 5" })).rows).toEqual([]);
  });

  it("leaves out a field it does not know, and a value that is not known (null)", () => {
    const out = describeFact(
      fact("faqs", { question: "יש חניה?", answer: null, internal_id: "x" }),
    );
    expect(out.rows).toEqual([{ field: "question", value: { kind: "text", text: "יש חניה?" } }]);
  });

  it("describes an opening day: a weekday or a date, closed or the times", () => {
    const out = describeFact(
      fact("hours", {
        day: "sunday",
        closed: false,
        opens_at: "09:00",
        closes_at: "18:00",
        break_starts_at: null,
      }),
    );
    expect(out.rows.map((row) => [row.field, row.value.kind])).toEqual([
      ["day", "day"],
      ["closed", "yesno"],
      ["opens_at", "ltr"],
      ["closes_at", "ltr"],
    ]);
    expect(
      describeFact(fact("hours", { date: "2027-04-21", closed: true })).rows[1]!.value,
    ).toEqual({
      kind: "yesno",
      yes: true,
    });
  });

  it("takes a special day's date as a date, and keeps anything that is not one as plain text", () => {
    const value = (date: string) => describeFact(fact("hours", { date })).rows[0]!.value;
    expect(value("2026-12-25")).toEqual({ kind: "date", date: "2026-12-25" });
    expect(value("2026-02-30")).toEqual({ kind: "ltr", text: "2026-02-30" });
    expect(value("25 בדצמבר")).toEqual({ kind: "ltr", text: "25 בדצמבר" });
  });

  it("joins a list of text, and takes a policy topic and a category by code", () => {
    expect(
      describeFact(fact("employees", { specialties: ["צבע", "גוונים"] })).rows[0]!.value,
    ).toEqual({
      kind: "text",
      text: "צבע, גוונים",
    });
    expect(
      describeFact(fact("policies", { topic: "refunds", statement: "אין." })).rows[0]!.value,
    ).toEqual({
      kind: "topic",
      topic: "refunds",
    });
    expect(describeFact(fact("policies", { topic: "nope" })).rows).toEqual([]);
    expect(describeFact(fact("business", { category: "hair_salon" })).rows[0]!.value).toEqual({
      kind: "category",
      category: "hair_salon",
    });
  });

  it("files a section it does not know under `other`", () => {
    expect(describeFact(fact("pets", { name: "x" })).section).toBe("other");
    expect(describeFact(fact("constructor", { name: "x" })).section).toBe("other");
  });

  it("never carries the key or the id of the entry", () => {
    expect(JSON.stringify(describeFact(fact("services", { name: "x" })))).not.toMatch(
      /11111111|services\/1/,
    );
  });
});

describe("the words for facts", () => {
  it.each([
    ["he", he],
    ["en", en],
  ])(
    "%s has a label for every section, field value and code the page can show",
    (_l, catalogue) => {
      const facts = catalogue.Playground.facts as unknown as Record<string, Record<string, string>>;
      for (const section of [...FACT_SECTIONS, "other"])
        expect(facts.sections![section], section).toBeTruthy();
      for (const day of WEEKDAYS) expect(facts.days![day], day).toBeTruthy();
      for (const topic of POLICY_TOPICS) expect(facts.topics![topic], topic).toBeTruthy();
      for (const code of CATEGORIES) expect(catalogue.Categories[code]).toBeTruthy();
      for (const field of FACT_FIELDS) expect(facts.fields![field], field).toBeTruthy();
    },
  );
});
