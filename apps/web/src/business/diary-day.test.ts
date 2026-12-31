// The diary's day (T349): which day the address means, where things stand in the grid (also on the two days the clock
// changes and over midnight), who is offered a free time, the life of an add's key and the words of a refusal.
import { describe, expect, it } from "vitest";
import type { AppointmentView, StaffView, TimeOffView } from "../api/diary";
import {
  closedOn,
  freeChoices,
  keysOfForm,
  layoutDay,
  parseDay,
  startsThatFit,
  weekOf,
  type DatedDay,
} from "./diary-day";

const ZONE = "Asia/Jerusalem";
const NOA = "noa";
const MAYA = "maya";

const person = (over: Partial<StaffView> = {}): StaffView => ({
  id: NOA,
  name: "נועה",
  is_active: true,
  employee_id: null,
  service_ids: ["cut"],
  // 2027-01-05 is a Tuesday (2).
  hours: [
    { weekday: 2, starts_at: "09:00", ends_at: "13:00" },
    { weekday: 2, starts_at: "13:30", ends_at: "18:00" },
  ],
  upcoming_appointments: 0,
  ...over,
});
const appointment = (
  id: string,
  starts_at: string,
  ends_at: string,
  over: Partial<AppointmentView> = {},
): AppointmentView => ({
  id,
  staff_id: NOA,
  service_id: "cut",
  service_name: "תספורת",
  starts_at,
  ends_at,
  customer_name: id,
  phone: "+972500000000",
  status: "booked",
  answers: [],
  customer_change: null,
  ...over,
});
const off = (staff_id: string | null, starts_at: string, ends_at: string): TimeOffView => ({
  id: starts_at,
  staff_id,
  starts_at,
  ends_at,
});

const lay = (
  over: {
    day?: string;
    staff?: StaffView[];
    appointments?: AppointmentView[];
    timeOff?: TimeOffView[];
    dated?: DatedDay[];
  } = {},
) =>
  layoutDay({
    day: "2027-01-05",
    timeZone: ZONE,
    staff: [person()],
    appointments: [],
    timeOff: [],
    dated: [],
    ...over,
  });

describe("the day of the address", () => {
  it("takes a real date, and today for anything else", () => {
    expect(parseDay("2027-01-05", "2026-12-30")).toBe("2027-01-05");
    for (const bad of [undefined, "", "yesterday", "2027-02-30", "2027-1-5", "1999-01-01"]) {
      expect(parseDay(bad, "2026-12-30"), String(bad)).toBe("2026-12-30");
    }
    expect(parseDay(["2027-01-05", "2027-01-06"], "2026-12-30")).toBe("2026-12-30");
  });

  it("gives the week it is in, from Sunday", () => {
    expect(weekOf("2027-01-05")).toEqual([
      "2027-01-03",
      "2027-01-04",
      "2027-01-05",
      "2027-01-06",
      "2027-01-07",
      "2027-01-08",
      "2027-01-09",
    ]);
  });
});

describe("the grid", () => {
  it("places an appointment in minutes from the first hour, and draws the break as not free", () => {
    const { columns, ticks, length } = lay({
      // 10:00 to 11:00 in Israel.
      appointments: [appointment("a", "2027-01-05T08:00:00Z", "2027-01-05T09:00:00Z")],
    });
    expect(ticks.map((tick) => tick.clock)).toEqual([
      "09:00",
      "10:00",
      "11:00",
      "12:00",
      "13:00",
      "14:00",
      "15:00",
      "16:00",
      "17:00",
    ]);
    expect(length).toBe(9 * 60);
    expect(columns).toHaveLength(1);
    expect(columns[0]!.hours).toEqual({ from: "09:00", to: "18:00" });
    expect(columns[0]!.items).toEqual([
      expect.objectContaining({ kind: "appointment", top: 60, height: 60, lane: 0, lanes: 1 }),
      { kind: "break", top: 240, height: 30, from: "13:00", to: "13:30" },
    ]);
  });

  it("draws the hours not worked and the time off, one person's or everyone's", () => {
    const short = person({
      id: MAYA,
      hours: [{ weekday: 2, starts_at: "12:00", ends_at: "15:00" }],
    });
    const { columns } = lay({
      staff: [person(), short],
      timeOff: [
        off(MAYA, "2027-01-05T11:00:00Z", "2027-01-05T12:00:00Z"),
        off(null, "2027-01-05T14:00:00Z", "2027-01-05T15:00:00Z"),
      ],
    });
    const maya = columns[1]!.items.map((item) =>
      item.kind === "appointment" ? "?" : [item.kind, item.from, item.to],
    );
    expect(maya).toEqual([
      ["off", "09:00", "12:00"],
      ["blocked", "13:00", "14:00"],
      ["off", "15:00", "18:00"],
      ["blocked", "16:00", "17:00"],
    ]);
    expect(columns[0]!.items.map((item) => item.kind)).toEqual(["break", "blocked"]);
  });

  it("narrows the hours on a date the Brain describes, and says a closed one", () => {
    const short: DatedDay = {
      on_date: "2027-01-05",
      is_closed: false,
      opens_at: "10:00",
      closes_at: "14:00",
    };
    expect(lay({ dated: [short] }).columns[0]!.hours).toEqual({ from: "10:00", to: "14:00" });
    const closed: DatedDay = { on_date: "2027-01-05", is_closed: true };
    expect(closedOn([closed], "2027-01-05")).toBe(true);
    expect(closedOn([short], "2027-01-05")).toBe(false);
    expect(closedOn([closed], "2027-01-06")).toBe(false);
    const { columns } = lay({ dated: [closed] });
    expect(columns[0]!.hours).toBeNull();
    expect(columns[0]!.items.map((item) => item.kind)).toEqual(["off"]);
  });

  it("shows a column for an active person, and for an inactive one only with an appointment", () => {
    const gone = person({ id: MAYA, is_active: false });
    expect(lay({ staff: [person(), gone] }).columns.map((c) => c.person.id)).toEqual([NOA]);
    const theirs = appointment("a", "2027-01-05T08:00:00Z", "2027-01-05T09:00:00Z", {
      staff_id: MAYA,
    });
    expect(lay({ staff: [person(), gone], appointments: [theirs] }).columns).toHaveLength(2);
    const cancelled = { ...theirs, status: "cancelled" as const };
    expect(lay({ staff: [person(), gone], appointments: [cancelled] }).columns).toHaveLength(1);
  });

  it("leaves a cancelled one out, and puts a no-show beside what was booked over it", () => {
    const at = (id: string, status: AppointmentView["status"]) =>
      appointment(id, "2027-01-05T08:00:00Z", "2027-01-05T09:00:00Z", { status });
    const { columns } = lay({
      appointments: [at("gone", "cancelled"), at("missed", "no_show"), at("next", "booked")],
    });
    const drawn = columns[0]!.items.flatMap((item) =>
      item.kind === "appointment" ? [[item.appointment.id, item.lane, item.lanes]] : [],
    );
    expect(drawn).toEqual([
      ["missed", 0, 2],
      ["next", 1, 2],
    ]);
  });

  it("clamps an appointment over midnight to the day", () => {
    const night = appointment("a", "2027-01-04T21:30:00Z", "2027-01-04T22:30:00Z");
    const { columns, ticks } = lay({ appointments: [night] });
    expect(ticks[0]!.clock).toBe("00:00");
    expect(columns[0]!.items.find((item) => item.kind === "appointment")).toMatchObject({
      top: 0,
      height: 30,
      before: true,
      after: false,
    });
  });

  // The grid is measured in real minutes: an hour that is skipped has no room, one that comes twice has two.
  it.each([
    ["2027-03-26", ["00:00", "01:00", "03:00", "04:00"], "2027-03-26T02:00:00Z"],
    ["2027-10-31", ["00:00", "01:00", "01:00", "02:00"], "2027-10-31T01:00:00Z"],
  ])("labels the hours of %s as the clock shows them", (day, clocks, end) => {
    const start = day === "2027-03-26" ? "2027-03-25T22:00:00Z" : "2027-10-30T21:00:00Z";
    const night = person({ hours: [] });
    const { ticks } = lay({
      day,
      staff: [night],
      appointments: [appointment("a", start, end)],
    });
    expect(ticks.slice(0, 4).map((tick) => tick.clock)).toEqual(clocks);
    expect(ticks.map((tick) => tick.top).slice(0, 3)).toEqual([0, 60, 120]);
  });
});

describe("who is offered a free time", () => {
  const free = [
    { staff_id: NOA, starts: ["2027-01-06T09:00:00+02:00", "2027-01-06T10:00:00+02:00"] },
    { staff_id: MAYA, starts: ["2027-01-06T09:00:00+02:00", "2027-01-06T08:00:00+02:00"] },
  ];
  const busy = (staff_id: string, status: AppointmentView["status"] = "booked") =>
    appointment("x", "2027-01-06T12:00:00Z", "2027-01-06T13:00:00Z", { staff_id, status });

  it("lists each time once, earliest first, with the one who has the fewest that day", () => {
    expect(freeChoices(free, [busy(NOA), busy(MAYA, "cancelled")], [NOA, MAYA])).toEqual([
      { startsAt: "2027-01-06T08:00:00+02:00", staffId: MAYA },
      { startsAt: "2027-01-06T09:00:00+02:00", staffId: MAYA },
      { startsAt: "2027-01-06T10:00:00+02:00", staffId: NOA },
    ]);
  });

  it("takes the first of the staff's order when they have as many", () => {
    expect(freeChoices(free, [], [MAYA, NOA])[1]!.staffId).toBe(MAYA);
    expect(freeChoices(free, [], [NOA, MAYA])[1]!.staffId).toBe(NOA);
  });
});

describe("the key of an add", () => {
  it("is the same for the same details again, and new for any edit", () => {
    let made = 0;
    const keyFor = keysOfForm(() => `key-${++made}`);
    const details = { name: "דנה", phone: "0500000000", startsAt: "s", staffId: NOA };
    const first = keyFor(details);
    expect(keyFor({ ...details })).toBe(first);
    const edited = keyFor({ ...details, name: "דנה לוי" });
    expect(edited).not.toBe(first);
    // Back to what was sent before: the same request again, which makes no second one.
    expect(keyFor(details)).toBe(first);
    expect(made).toBe(2);
  });
});

// A move keeps the appointment's own length, but the free times are for the treatment's length today.
describe("the starts an appointment longer than its treatment fits at", () => {
  const at = (clock: string) => `2027-01-06T${clock}:00+02:00`;
  // A 30-minute treatment every 15 minutes: work 09:00 to 13:00, another appointment 11:00 to 12:00.
  const starts = [
    ...["09:00", "09:15", "09:30", "09:45", "10:00", "10:15", "10:30"],
    ...["12:00", "12:15", "12:30"],
  ].map(at);
  const fit = (minutes: number) => startsThatFit(starts, 30, minutes);

  it("keeps a start only if the treatment's free times cover the whole appointment", () => {
    expect(fit(60)).toEqual(["09:00", "09:15", "09:30", "09:45", "10:00", "12:00"].map(at));
    expect(fit(90)).toEqual(["09:00", "09:15", "09:30"].map(at));
  });

  it("keeps every start when the appointment is no longer than the treatment", () => {
    expect(fit(30)).toEqual(starts);
    expect(fit(15)).toEqual(starts);
  });
});
