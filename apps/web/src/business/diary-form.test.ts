// The person's form (T348): what is typed becomes the whole request (the API replaces treatments and hours as a whole),
// what is stored becomes the form again, and a mistake lands on the day or the field it is about.
import { describe, expect, it } from "vitest";
import type { components } from "@aibos/api-contracts";
import {
  checkDraft,
  draftFromForm,
  draftOf,
  problemsOfRefusal,
  staffRequest,
  type StaffDraft,
} from "./diary-form";

const CUT = "11111111-1111-4111-8111-111111111111";
const COLOR = "22222222-2222-4222-8222-222222222222";
const EMPLOYEE = "33333333-3333-4333-8333-333333333333";

const PERSON: components["schemas"]["StaffView"] = {
  id: "44444444-4444-4444-8444-444444444444",
  name: "שירן",
  is_active: false,
  employee_id: EMPLOYEE,
  service_ids: [CUT, COLOR],
  hours: [
    { weekday: 0, starts_at: "09:00", ends_at: "12:30" },
    { weekday: 0, starts_at: "13:00", ends_at: "16:00" },
    { weekday: 4, starts_at: "12:00", ends_at: "20:00" },
  ],
  upcoming_appointments: 2,
};

const off = { on: false, from: "", to: "", breakFrom: "", breakTo: "" };
const day = (from: string, to: string, breakFrom = "", breakTo = "") => ({
  on: true,
  from,
  to,
  breakFrom,
  breakTo,
});
const draft = (over: Partial<StaffDraft> = {}): StaffDraft => ({
  name: "נועה",
  serviceIds: [CUT],
  days: Array.from({ length: 7 }, () => off),
  ...over,
});
const week = (at: Record<number, StaffDraft["days"][number]>) =>
  Array.from({ length: 7 }, (_, i) => at[i] ?? off);

describe("the whole person, to the form and back", () => {
  it("reads two shifts of a day as hours with a break, Sunday first", () => {
    expect(draftOf(PERSON)).toEqual({
      name: "שירן",
      serviceIds: [CUT, COLOR],
      days: week({ 0: day("09:00", "16:00", "12:30", "13:00"), 4: day("12:00", "20:00") }),
    });
    expect(draftOf(null)).toEqual(draft({ name: "", serviceIds: [] }));
  });

  it("sends everything back as it was, the link to the Brain's employee and the state included", () => {
    expect(staffRequest(draftOf(PERSON), PERSON)).toEqual({
      name: "שירן",
      is_active: false,
      employee_id: EMPLOYEE,
      service_ids: [CUT, COLOR],
      hours: PERSON.hours,
    });
    expect(staffRequest(draft(), null)).toMatchObject({ is_active: true, employee_id: null });
  });

  it("leaves out the times of a day that is off", () => {
    const days = week({ 1: { ...day("09:00", "17:00"), on: false } });
    expect(staffRequest(draft({ days }), null).hours).toEqual([]);
  });

  it("reads the form's own fields", () => {
    const form = new FormData();
    form.set("name", "  נועה ");
    form.append("service", CUT);
    form.append("service", "not-an-id");
    form.set("on-5", "on");
    form.set("from-5", "08:30");
    form.set("to-5", "13:00");
    form.set("from-6", "10:00");
    expect(draftFromForm(form)).toEqual(
      draft({ name: "  נועה ", days: week({ 5: day("08:30", "13:00") }) }),
    );
  });
});

describe("what is wrong before it is sent", () => {
  it("has nothing to say about a full day with a break inside it", () => {
    const days = week({ 0: day("09:00", "17:00", "12:00", "12:30") });
    expect(checkDraft(draft({ days }))).toEqual({});
  });

  it.each([
    [day("", "17:00"), "timesRequired"],
    [day("17:00", "09:00"), "timesOrder"],
    [day("09:00", "09:00"), "timesOrder"],
    [day("09:00", "17:00", "12:00", ""), "breakBoth"],
    [day("09:00", "17:00", "09:00", "10:00"), "breakInside"],
    [day("09:00", "17:00", "13:00", "12:00"), "breakInside"],
    [day("09:00", "17:00", "16:00", "18:00"), "breakInside"],
  ])("%j", (value, problem) => {
    expect(checkDraft(draft({ days: week({ 2: value }) }))).toEqual({ "day-2": problem });
  });

  it("asks for a name", () => {
    expect(checkDraft(draft({ name: "   " }))).toEqual({ name: "nameRequired" });
  });
});

describe("a 422 lands where it is about", () => {
  // Shifts in the order sent: Sunday's two, then Thursday's.
  const sent = draftOf(PERSON);

  it.each([
    [["name"], { name: "refused" }],
    [["hours.1.starts_at"], { "day-0": "refused" }],
    [["hours.2"], { "day-4": "refused" }],
    [["service_ids"], { services: "serviceGone" }],
    [["service_ids.1"], { services: "serviceGone" }],
    // The body's own rule, or a place the form does not have.
    [[""], {}],
    [["employee_id"], {}],
    [["hours.9"], {}],
  ])("%j", (fields, problems) => {
    expect(problemsOfRefusal(fields, sent)).toEqual(problems);
  });
});
