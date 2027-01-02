// What the switch of diaries decides in the browser (T354): which choices a list starts with and keeps, what is sent,
// what a new list changed, and the run of the copy back to Google.
import { describe, expect, it, vi } from "vitest";
import type { BackAppointment, BackStep, BackView, SwitchList } from "../api/diary-switch";
import {
  choicesFor,
  copyToGoogle,
  decisions,
  differenceOf,
  inGoogle,
  keepKey,
  leftToChoose,
  pressOf,
  seenOf,
  undecided,
  unseenIn,
  type CopyCalls,
  type Keeps,
} from "./diary-switch";

const appointment = (id: string, over: object = {}) => ({
  id,
  service_name: "פן",
  customer_name: "רותם לוי",
  phone: "+972501234567",
  starts_at: "2027-01-10T08:00:00Z",
  ends_at: "2027-01-10T08:30:00Z",
  staff_id: null,
  too_long: false,
  ...over,
});
const event = (key: string, over: object = {}) => ({
  key,
  title: "ספק",
  starts_at: "2027-01-11T07:00:00Z",
  ends_at: "2027-01-11T08:00:00Z",
  all_day: false,
  times: 1,
  ...over,
});
const seen = (over: Partial<SwitchList> = {}) =>
  seenOf({
    seen_at: "2027-01-05T08:00:00Z",
    until: "2027-07-04T08:00:00Z",
    fingerprint: "f",
    google_read: true,
    appointments: [],
    events: [],
    removed: [],
    cancelled_here: [],
    already_here: 0,
    gone: [],
    not_read: [],
    blocks_kept: 0,
    ...over,
  });
const TWO = [
  { id: "dana", name: "דנה" },
  { id: "noa", name: "נועה" },
];

describe("to our diary", () => {
  it("drops the phone before anything reaches the browser", () => {
    expect(JSON.stringify(seen({ appointments: [appointment("a")] }))).not.toContain("972");
  });

  it("starts with the API's person only, everyone for an event, and a cancelled one that stays cancelled", () => {
    const list = seen({
      appointments: [appointment("a", { staff_id: "dana" }), appointment("b")],
      cancelled_here: [appointment("c", { staff_id: "dana" })],
      events: [event("e")],
    });
    const choices = choicesFor(list, TWO);
    expect(choices).toEqual({
      people: { a: "dana", b: "" },
      back: { c: "" },
      events: { e: "everyone" },
    });
    expect(leftToChoose(list, choices)).toEqual({ people: 1, tooLong: 0 });
    expect(pressOf(list, choices)).toEqual({
      seen_at: list.seen_at,
      fingerprint: "f",
      appointments: [{ id: "a", staff_id: "dana" }],
      come_back: [],
      events: [{ key: "e", block: "everyone" }],
    });
  });

  it("sends one person, nobody, and the one that comes back", () => {
    const list = seen({ events: [event("e"), event("f")], cancelled_here: [appointment("c")] });
    const choices = { people: {}, back: { c: "noa" }, events: { e: "noa", f: "nobody" } };
    expect(pressOf(list, choices)).toMatchObject({
      come_back: [{ id: "c", staff_id: "noa" }],
      events: [
        { key: "e", block: "person", staff_id: "noa" },
        { key: "f", block: "nobody" },
      ],
    });
  });

  it("keeps the choices that still apply on a new list, and asks again for a person who left", () => {
    const list = seen({
      appointments: [appointment("a"), appointment("b"), appointment("new")],
      events: [event("e"), event("f"), event("g")],
      cancelled_here: [appointment("c", { too_long: true })],
    });
    const before = {
      people: { a: "noa", b: "dana", old: "noa" },
      back: { c: "noa" },
      events: { e: "dana", f: "nobody" },
    };
    expect(choicesFor(list, [TWO[1]!], before)).toEqual({
      people: { a: "noa", b: "", new: "" },
      back: { c: "" },
      events: { e: "everyone", f: "nobody", g: "everyone" },
    });
  });

  it("an appointment that is too long stops the press, and is not one without a person", () => {
    const list = seen({ appointments: [appointment("a", { too_long: true })] });
    expect(leftToChoose(list, choicesFor(list, TWO))).toEqual({ people: 0, tooLong: 1 });
  });

  it("says what a new list changed: new, otherwise, in another group, and gone", () => {
    const before = seen({
      appointments: [appointment("same"), appointment("moved"), appointment("cancelled")],
      events: [event("left"), event("renamed")],
    });
    const after = seen({
      appointments: [
        appointment("same"),
        appointment("moved", { starts_at: "2027-01-10T07:00:00Z" }),
      ],
      cancelled_here: [appointment("cancelled")],
      events: [event("renamed", { title: "אחר" }), event("new")],
    });
    expect(differenceOf(before, after)).toEqual({
      fresh: ["new"],
      changed: ["moved", "cancelled", "renamed"],
      left: 1,
    });
  });

  it("an appointment or an event that became a whole day is a change, at the same hours too", () => {
    const before = seen({ appointments: [appointment("a")], events: [event("e")] });
    const after = seen({
      appointments: [appointment("a", { too_long: true })],
      events: [event("e", { all_day: true })],
    });
    expect(differenceOf(before, after)).toEqual({ fresh: [], changed: ["a", "e"], left: 0 });
  });
});

describe("back to Google", () => {
  const row = (id: string, over: Partial<BackAppointment> = {}): BackAppointment => ({
    appointment_id: id,
    service_name: "פן",
    customer_name: "מיכל ברק",
    person: "נועה",
    starts_at: "2027-01-10T08:00:00Z",
    ends_at: "2027-01-10T08:30:00Z",
    booked: true,
    event_id: `event-${id}`,
    version: "1",
    google_starts_at: null,
    google_ends_at: null,
    google_all_day: false,
    google_series: false,
    ...over,
  });
  const view = (over: Partial<BackView> = {}): BackView => ({
    paused_at: null,
    google: "read",
    total: 2,
    copied: 0,
    to_add: 2,
    to_move: 0,
    removals: [],
    conflicts: [],
    time_off: 0,
    can_leave: false,
    ...over,
  });
  const step = (over: Partial<BackStep> = {}): BackStep => ({
    after: null,
    total: 2,
    copied: 2,
    failed: [],
    conflicts: [],
    ...over,
  });

  it("asks about each version once, and never about a cancelled one that is a series by now", () => {
    const series = row("s", { booked: false, google_series: true });
    const rows = [row("a"), row("b", { version: "2" }), series];
    const keeps: Keeps = { [keepKey(row("a"))]: "google", [keepKey(row("b"))]: "ours" };
    expect(undecided(rows, keeps).map((one) => one.appointment_id)).toEqual(["b"]);
    expect(decisions(rows, keeps)).toEqual([
      { event_id: "event-a", version: "1", keep: "google" },
      { event_id: "event-s", version: "1", keep: "google" },
    ]);
  });

  it("counts an appointment that stays as Google has it among those that are there", () => {
    const cancelled = row("c", { booked: false });
    const keeps: Keeps = { [keepKey(row("a"))]: "google", [keepKey(cancelled)]: "google" };
    const now = view({ copied: 1, conflicts: [row("a"), cancelled] });
    expect(inGoogle(now, {})).toEqual({ copied: 1, total: 2 });
    expect(inGoogle(now, keeps)).toEqual({ copied: 2, total: 2 });
  });

  const calls = (steps: BackStep[]) => {
    const rest = [...steps];
    return {
      start: vi.fn<CopyCalls["start"]>(async () => ({ status: "started", view: view() })),
      copy: vi.fn<CopyCalls["copy"]>(async () => ({ status: "copied", step: rest.shift()! })),
      finish: vi.fn<CopyCalls["finish"]>(async () => ({ status: "switched" })),
    };
  };
  const always = () => true;

  it("copies batch after batch, and changes only after the last one", async () => {
    const run = calls([step({ after: "x", copied: 1 }), step()]);
    const shown = vi.fn();
    expect(await copyToGoogle(run, view(), {}, always, shown)).toEqual({ status: "switched" });
    expect(run.copy.mock.calls).toEqual([[null], ["x"]]);
    expect(shown.mock.calls.map(([one]) => one.copied)).toEqual([1, 2]);
    expect(run.finish).toHaveBeenCalledTimes(1);
  });

  it("goes on after a failed one, names it, and does not change", async () => {
    const failed = row("a");
    const run = calls([step({ after: "x", copied: 0, failed: [failed] }), step({ copied: 1 })]);
    expect(await copyToGoogle(run, view(), {}, always, vi.fn())).toEqual({
      status: "stopped",
      failed: [failed],
      view: null,
    });
    expect(run.copy).toHaveBeenCalledTimes(2);
    expect(run.finish).not.toHaveBeenCalled();
  });

  it("does not change while something was changed in Google and the owner has not said", async () => {
    const changed = row("a");
    const open = calls([step({ copied: 1, conflicts: [changed] })]);
    expect(await copyToGoogle(open, view(), {}, always, vi.fn())).toMatchObject({
      status: "stopped",
    });
    expect(open.finish).not.toHaveBeenCalled();

    const shown = vi.fn();
    const said = calls([step({ copied: 1, conflicts: [changed] })]);
    const keeps: Keeps = { [keepKey(changed)]: "google" };
    const asked = view({ conflicts: [changed] });
    expect(await copyToGoogle(said, asked, keeps, always, shown)).toEqual({ status: "switched" });
    expect(shown).toHaveBeenLastCalledWith({ copied: 2, total: 2 });
  });

  it("stops when nobody looks at the page any more", async () => {
    const run = calls([step({ after: "x", copied: 1 }), step()]);
    const here = vi.fn().mockReturnValueOnce(true).mockReturnValue(false);
    expect(await copyToGoogle(run, view(), {}, here, vi.fn())).toEqual({ status: "left" });
    expect(run.copy).toHaveBeenCalledTimes(1);
    expect(run.finish).not.toHaveBeenCalled();
  });

  it.each(["start", "copy", "finish"] as const)("says what went wrong in %s", async (part) => {
    const problem = { status: "unavailable" } as const;
    const run = { ...calls([step()]), [part]: vi.fn(async () => problem) };
    expect(await copyToGoogle(run, view(), {}, always, vi.fn())).toEqual({
      status: "problem",
      problem,
    });
  });

  it("is not over when the API says that something is missing", async () => {
    const missing = view({ copied: 1, paused_at: "2027-01-05T08:00:00Z" });
    const run = {
      ...calls([step()]),
      finish: vi.fn(async () => ({ status: "incomplete", view: missing }) as const),
    };
    expect(await copyToGoogle(run, view(), {}, always, vi.fn())).toEqual({
      status: "stopped",
      failed: [],
      view: missing,
    });
  });

  it("says which removals and questions the owner was not shown", () => {
    const series = row("s", { booked: false, google_series: true });
    const before = view({ removals: [row("r")], conflicts: [row("a"), row("b")] });
    const now = {
      google: "read" as const,
      // A removal is known by its event; a question is about one version of it.
      removals: [row("r", { version: "9" }), row("new")],
      conflicts: [row("a"), row("b", { version: "2" }), series],
    };
    expect(unseenIn(before, before)).toEqual([]);
    expect(unseenIn(before, now)).toEqual(["event-new", "event-b|2", "event-s|1"]);
    // Google could not be read before: this is the first list, and not a change of one.
    expect(unseenIn(view({ google: "unreadable" }), now)).toEqual([]);
  });

  it.each([
    ["a removal", { removals: [row("new")] }],
    ["a change in Google", { conflicts: [row("new")] }],
  ])(
    "stops before anything is copied when the pause shows %s the owner has not seen",
    async (_, over) => {
      const now = view({ paused_at: "2027-01-05T08:00:00Z", ...over });
      const run = {
        ...calls([step()]),
        start: vi.fn<CopyCalls["start"]>(async () => ({ status: "started", view: now })),
      };
      expect(await copyToGoogle(run, view(), {}, always, vi.fn())).toEqual({
        status: "stopped",
        failed: [],
        view: now,
      });
      expect(run.copy).not.toHaveBeenCalled();
      expect(run.finish).not.toHaveBeenCalled();
    },
  );
});
