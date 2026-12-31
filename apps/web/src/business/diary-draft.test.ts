import { describe, expect, it } from "vitest";
import file from "../../../../packages/domain-schemas/booking-templates.v1.json";
import type { DraftStatus, DraftView } from "../api/diary-draft";
import { WEEKDAYS, type DayDraft } from "./diary-form";
import {
  cancelHoursText,
  cancelMinutesOf,
  daysOfShifts,
  draftRequestOf,
  draftRules,
  fillSalonHours,
  groupDays,
  openNames,
  shiftsOfDays,
  staffFill,
  weekOf,
} from "./diary-draft";
import { rulesOf, type Rules, type Template } from "./diary-settings";

const templates = file.templates.map((template) => ({
  ...template,
  rules: { ...template.rules, template: null },
})) as unknown as Template[];
const DEFAULTS: Rules = {
  template: null,
  min_notice_minutes: 120,
  horizon_days: 30,
  gap_minutes: 0,
  step_minutes: 15,
  cancel_until_minutes: 1440,
  customer_picks_staff: true,
  approval: "never",
  questions: [],
};

describe("the request a draft is made with", () => {
  const services = [
    { id: "a", name: "תספורת אישה", duration: null },
    { id: "b", name: "פן", duration: 45 },
    { id: "c", name: "ייעוץ", duration: null },
  ];

  it("takes the first template that suits the category, and its minutes for treatments with no length", () => {
    expect(draftRequestOf("hair_salon", templates, services)).toEqual({
      template: "hair_salon",
      lengths: [{ service_id: "a", minutes: 60 }],
    });
  });

  it("takes no template and no length for another kind of business", () => {
    expect(draftRequestOf("other", templates, services)).toEqual({ template: null, lengths: [] });
  });
});

const day = (weekday: number, starts_at: string | null, ends_at: string | null, part = false) => ({
  weekday,
  starts_at,
  ends_at,
  part_of_day: part,
});
const entry = (weekday: number, opens: string | null, closes: string | null) => ({
  weekday,
  on_date: null,
  is_closed: opens === null,
  opens_at: opens,
  closes_at: closes,
  break_starts_at: null,
  break_ends_at: null,
});
const on = (days: DayDraft[]) => WEEKDAYS.filter((one) => days[one]!.on);

describe("the same hours as the salon's", () => {
  const week = weekOf([
    entry(0, "09:00:00", "19:00:00"),
    entry(1, "09:00", "19:00"),
    entry(2, "10:00", "18:00"),
    entry(6, null, null),
  ] as never);

  it("fills the days said without times, and skips a part of a day and a closed day", () => {
    const said = daysOfShifts([day(1, null, null, true), day(2, null, null), day(6, null, null)]);
    const { days, skipped } = fillSalonHours(said, [1], week);
    expect([days[2]!.from, days[2]!.to]).toEqual(["10:00", "18:00"]);
    expect([days[1]!.from, days[1]!.to]).toEqual(["", ""]);
    expect([days[6]!.on, days[6]!.from]).toEqual([true, ""]);
    expect(skipped).toEqual([1, 6]);
  });

  it("keeps times that were said", () => {
    const said = daysOfShifts([day(2, "12:00", "14:00"), day(0, null, null)]);
    const { days } = fillSalonHours(said, [], week);
    expect([days[2]!.from, days[2]!.to]).toEqual(["12:00", "14:00"]);
    expect([days[0]!.from, days[0]!.to]).toEqual(["09:00", "19:00"]);
  });

  it("takes every open day when no day was said", () => {
    const { days, skipped } = fillSalonHours(daysOfShifts([]), [], week);
    expect(on(days)).toEqual([0, 1, 2]);
    expect(skipped).toEqual([]);
  });

  it("splits a day with a break, and goes back to the same shifts", () => {
    const withBreak = weekOf([
      { ...entry(0, "09:00", "19:00"), break_starts_at: "13:00", break_ends_at: "14:00" },
    ] as never);
    const { days } = fillSalonHours(daysOfShifts([]), [], withBreak);
    expect(shiftsOfDays(days)).toEqual([
      { weekday: 0, starts_at: "09:00", ends_at: "13:00" },
      { weekday: 0, starts_at: "14:00", ends_at: "19:00" },
    ]);
  });
});

it("groups the days that have the same times", () => {
  expect(
    groupDays([
      day(0, "09:00", "17:00"),
      day(1, "09:00", "17:00"),
      day(2, null, null, true),
      day(3, "09:00", "13:00"),
      day(3, "14:00", "17:00"),
    ]),
  ).toEqual([
    { weekdays: [0, 1], times: [["09:00", "17:00"]], part: false },
    { weekdays: [2], times: [], part: true },
    {
      weekdays: [3],
      times: [
        ["09:00", "13:00"],
        ["14:00", "17:00"],
      ],
      part: false,
    },
  ]);
});

describe("the rules a confirm will write, as the API merges them", () => {
  const hair = templates[0]!;
  const rules = rulesOf(hair.rules);
  const of = (stored: Rules, template: Template | null, cancel: number | null) =>
    Object.fromEntries(
      draftRules(template, stored, templates, DEFAULTS, cancel).map((row) => [row.key, row]),
    );

  it("gives the template's rules where none was set, and the checked cancel limit over them", () => {
    const rows = of(DEFAULTS, hair, 2880);
    expect(rows.questions).toMatchObject({ value: rules.questions, from: "template" });
    expect(rows.cancel_until_minutes).toMatchObject({ value: 2880, from: "cancel" });
  });

  it("never goes over a rule the owner set", () => {
    const rows = of({ ...DEFAULTS, gap_minutes: 7, cancel_until_minutes: 60 }, hair, 2880);
    expect(rows.gap_minutes).toMatchObject({ value: 7, from: "kept" });
    expect(rows.cancel_until_minutes).toMatchObject({ value: 60, from: "kept" });
  });

  it("changes no rule of a template the owner chose: only the cancel limit may", () => {
    const chosen = { ...rules, template: hair.id };
    const rows = draftRules(templates[1]!, chosen, templates, DEFAULTS, 2880);
    expect(rows.filter((row) => row.key !== "cancel_until_minutes")).toEqual(
      rows
        .filter((row) => row.key !== "cancel_until_minutes")
        .map(({ key }) => ({ key, value: chosen[key], from: "kept" })),
    );
    expect(of(chosen, templates[1]!, 2880).cancel_until_minutes).toMatchObject({
      value: 2880,
      from: "cancel",
    });
  });

  it("changes only the cancel limit with no template", () => {
    const rows = of(DEFAULTS, null, 0);
    expect(rows.cancel_until_minutes).toMatchObject({ value: 0, from: "cancel" });
    expect(rows.gap_minutes).toMatchObject({ value: 0, from: "current" });
  });
});

it("shows the cancel limit in hours and keeps it in minutes", () => {
  expect([cancelHoursText(1440), cancelHoursText(90), cancelHoursText(null)]).toEqual([
    "24",
    "1.5",
    "",
  ]);
  expect(["36", " 1.5 ", "0", "336"].map(cancelMinutesOf)).toEqual([2160, 90, 0, 20160]);
  expect(["", "  ", "x", "-1", "337"].map(cancelMinutesOf)).toEqual([null, null, null, null, null]);
});

it("names the open items", () => {
  const view = {
    people: [{ employee_id: "p", name: "נועה" }],
    treatments: [{ service_id: "s", name: "פן" }],
  } as unknown as DraftView;
  expect(openNames(view, ["hours:p", "services:p", "cancel", "length:s", "hours:gone"])).toEqual([
    { id: "hours:p", kind: "hours", name: "נועה" },
    { id: "services:p", kind: "services", name: "נועה" },
    { id: "cancel", kind: "cancel", name: null },
    { id: "length:s", kind: "length", name: "פן" },
    { id: "hours:gone", kind: "hours", name: null },
  ]);
});

describe("the staff screen's link to the draft", () => {
  const status = (over: Partial<DraftStatus>): DraftStatus => ({
    offer: false,
    allowed: true,
    state: null,
    draft: null,
    ...over,
  });
  const noa = { id: "n", name: "נועה" };
  const dana = { id: "d", name: "Dana Levi" };

  it("starts a draft while somebody in the Brain is not in the diary", () => {
    expect(staffFill(status({}), [noa], [])).toBe("start");
    expect(staffFill(status({ state: "declined" }), [noa], [])).toBe("start");
    expect(staffFill(status({ state: "discarded" }), [noa], [])).toBe("start");
    expect(staffFill(status({}), [noa, dana], [{ name: "נועה", employee_id: "n" }])).toBe("start");
  });

  it("is not there when everybody is, by the link or by the name of somebody linked to nobody", () => {
    expect(staffFill(status({}), [], [])).toBeNull();
    expect(staffFill(status({}), [noa], [{ name: "אחרת", employee_id: "n" }])).toBeNull();
    for (const employee_id of [null, "gone"]) {
      expect(staffFill(status({}), [dana], [{ name: " dana  levi", employee_id }])).toBeNull();
    }
    // The name of somebody linked to another person says nothing.
    expect(staffFill(status({}), [noa, dana], [{ name: "Dana Levi", employee_id: "n" }])).toBe(
      "start",
    );
  });

  it("leads to an open draft always, and to nothing once confirmed, not allowed or not read", () => {
    expect(staffFill(status({ state: "open" }), [], [])).toBe("open");
    expect(staffFill(status({ state: "confirmed" }), [noa], [])).toBeNull();
    expect(staffFill(status({ allowed: false }), [noa], [])).toBeNull();
    expect(staffFill(null, [noa], [])).toBeNull();
  });
});
