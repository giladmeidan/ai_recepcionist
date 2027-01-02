// The waiting list's days (T394): the presses on each kind of day, how a stored range is said, and what the form sends.
import { describe, expect, it } from "vitest";
import { localDay } from "./diary-time";
import {
  daysOf,
  draftProblems,
  presetsFor,
  rangeOf,
  refusedProblems,
  requestOf,
  sinceOf,
  type WaitDraft,
} from "./diary-waitlist";

const ZONE = "Asia/Jerusalem";
const worksOn = (...weekdays: number[]) => [
  {
    hours: weekdays.map((weekday) => ({
      weekday: weekday as 0,
      starts_at: "09:00",
      ends_at: "17:00",
    })),
  },
];

describe("the presses", () => {
  it.each([
    // A Saturday, the last day of its week.
    [
      "2027-01-02",
      ["2027-01-02", "2027-01-02"],
      ["2027-01-03", "2027-01-09"],
      ["2027-01-02", "2027-02-01"],
    ],
    // A Sunday, the first.
    [
      "2027-01-03",
      ["2027-01-03", "2027-01-09"],
      ["2027-01-10", "2027-01-16"],
      ["2027-01-03", "2027-02-02"],
    ],
    // Across a month's end, and a leap year's February.
    [
      "2028-02-28",
      ["2028-02-28", "2028-03-04"],
      ["2028-03-05", "2028-03-11"],
      ["2028-02-28", "2028-03-29"],
    ],
    // Across a year's end.
    [
      "2026-12-30",
      ["2026-12-30", "2027-01-02"],
      ["2027-01-03", "2027-01-09"],
      ["2026-12-30", "2027-01-29"],
    ],
  ])("on %s", (today, thisWeek, nextWeek, nextMonth) => {
    const days = (preset: Parameters<typeof rangeOf>[0]) => Object.values(rangeOf(preset, today));
    expect([days("thisWeek"), days("nextWeek"), days("nextMonth")]).toEqual([
      thisWeek,
      nextWeek,
      nextMonth,
    ]);
  });

  it("are the salon's week, not the server's: Saturday night in UTC is Sunday in Israel", () => {
    const now = new Date("2027-01-02T22:30:00Z");
    expect(rangeOf("thisWeek", localDay(now, ZONE)).last).toBe("2027-01-09");
    expect(rangeOf("thisWeek", localDay(now, "UTC")).last).toBe("2027-01-02");
  });

  it("do not offer this week when nobody works until Saturday", () => {
    // A Friday.
    expect(presetsFor("2027-01-08", worksOn(0, 1, 2, 3, 4))).toEqual(["nextWeek", "nextMonth"]);
    expect(presetsFor("2027-01-08", worksOn(5))).toEqual(["thisWeek", "nextWeek", "nextMonth"]);
    expect(presetsFor("2027-01-07", worksOn(4))).toContain("thisWeek");
    expect(presetsFor("2027-01-07", [])).not.toContain("thisWeek");
  });
});

describe("how a stored range is said", () => {
  // A Wednesday.
  const today = "2027-01-06";
  const row = (first: string, last: string, over = {}) => ({
    any_time: false,
    first_day: first,
    last_day: last,
    appointment: null,
    ...over,
  });
  const said = (...args: Parameters<typeof row>) => daysOf(row(...args), today, ZONE).kind;

  it.each([
    ["2027-01-06", "2027-01-09", "thisWeek"],
    // Written on Sunday: still this week.
    ["2027-01-03", "2027-01-09", "thisWeek"],
    ["2027-01-10", "2027-01-16", "nextWeek"],
    ["2027-01-06", "2027-02-05", "until"],
    ["2027-01-10", "2027-01-15", "range"],
    ["2027-01-08", "2027-01-08", "day"],
    // Its last day came.
    ["2027-01-03", "2027-01-06", "day"],
  ])("%s to %s is %s", (first, last, kind) => expect(said(first, last)).toBe(kind));

  it("says of any time its last day, or the appointment it must come before", () => {
    const any = { any_time: true };
    const there = (starts_at: string) => ({ ...any, appointment: { starts_at } as never });
    const say = (over: object) => daysOf(row(today, "2027-02-05", over), today, ZONE);
    expect(say(any)).toEqual({ kind: "any", first: today, last: "2027-02-05" });
    // 23:30 UTC on Thursday is Friday in Israel.
    expect(say(there("2027-01-07T23:30:00Z"))).toEqual({ kind: "anyBefore", day: "2027-01-08" });
    expect(say(there("2027-03-07T10:00:00Z")).kind).toBe("any");
  });

  it.each([
    ["2027-01-06T05:00:00Z", "today"],
    // 23:30 UTC on Monday is Tuesday in Israel.
    ["2027-01-04T23:30:00Z", "yesterday"],
    ["2026-12-31T10:00:00Z", "weekday"],
    ["2026-12-30T10:00:00Z", "date"],
  ])("waits since %s: %s", (at, kind) => expect(sinceOf(at, today, ZONE).kind).toBe(kind));
});

describe("the form", () => {
  const today = "2027-01-06";
  const draft = (over: Partial<WaitDraft> = {}): WaitDraft => ({
    name: "מיכל",
    phone: "052-555-0118",
    serviceId: "cut",
    staffId: "",
    anyTime: false,
    first: "2027-01-10",
    last: "2027-01-16",
    from: "",
    until: "",
    weekdays: [],
    ...over,
  });

  it.each([
    [{}, {}],
    [
      { name: " ", phone: "", serviceId: "" },
      { name: "nameRequired", phone: "phoneRequired", service: "serviceRequired" },
    ],
    [{ last: "" }, { days: "daysRequired" }],
    [{ last: "2027-01-09" }, { days: "daysOrder" }],
    [{ first: "2027-01-01", last: "2027-01-05" }, { days: "daysPast" }],
    [{ first: "2027-02-06", last: "2027-02-10" }, { days: "daysFar" }],
    // The API cuts a last day that is too far, and the answer says so.
    [{ last: "2027-04-01" }, {}],
    [{ anyTime: true, first: "", last: "" }, {}],
    [{ from: "16:00", until: "16:00" }, { hours: "hoursOrder" }],
  ])("%j: %j", (over, problems) => {
    expect(draftProblems(draft(over), today)).toEqual(problems);
  });

  it("sends no days for any time, and no weekdays for all of them", () => {
    expect(requestOf(draft({ anyTime: true, weekdays: [0, 1, 2, 3, 4, 5, 6] }))).toMatchObject({
      any_time: true,
      first_day: null,
      last_day: null,
      weekdays: null,
      staff_id: null,
      from_time: null,
    });
    expect(requestOf(draft({ weekdays: [5, 1], staffId: "noa", until: "11:00" }))).toMatchObject({
      first_day: "2027-01-10",
      last_day: "2027-01-16",
      weekdays: [1, 5],
      staff_id: "noa",
      until_time: "11:00",
    });
  });

  it.each([
    [["phone"], false, { phone: "phone" }],
    [["first_day"], true, { days: "nobodyWorks" }],
    [["last_day"], false, { days: "daysPast" }],
    [["staff_id"], false, { person: "person" }],
    [[""], false, { form: "form" }],
  ])("says the API's refusal of %j at its field", (fields, any, problems) => {
    expect(refusedProblems(fields, any)).toEqual(problems);
  });
});
