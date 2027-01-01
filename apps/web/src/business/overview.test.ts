import { describe, expect, it } from "vitest";
import type { AppointmentView } from "../api/diary";
import type { Overview } from "../api/overview";
import {
  calendarState,
  changeTone,
  MIN_PREVIOUS_FOR_PERCENT,
  percentChange,
  secretaryStatus,
  timeAgo,
  todayList,
  whatsappState,
} from "./overview";

const card = (status: string) => ({ status }) as never;

describe("whatsappState", () => {
  it.each([
    [card("connected"), false, "connected"],
    [card("connected"), true, "connected"],
    [card("needs_reconnect"), false, "needs_reconnect"],
    // The local simulator answers customers whatever the real number's state is.
    [card("needs_reconnect"), true, "simulator"],
    [null, true, "simulator"],
    [null, false, "not_connected"],
  ])("number %j, simulator %s: %s", (whatsapp, simulator, state) => {
    expect(whatsappState({ whatsapp, simulator })).toBe(state);
  });
});

describe("secretaryStatus: live, or the first thing missing, or not checked", () => {
  it.each([
    [{ version: 1 }, "connected", "live"],
    [{ version: 1 }, "simulator", "live"],
    [{ version: 1 }, "needs_reconnect", "whatsappReconnect"],
    [{ version: 1 }, "not_connected", "whatsappNone"],
    [{ version: 1 }, null, "unknown"],
    [null, "connected", "unknown"],
    [null, "not_connected", "unknown"],
  ] as const)("published %j, WhatsApp %s: %s", (published, whatsapp, status) => {
    expect(secretaryStatus(published, whatsapp)).toBe(status);
  });
});

describe("calendarState: the Brain's word for what is behind booking (review C1)", () => {
  it.each([
    ["own", "none", "own"],
    ["own", null, "own"],
    ["own", "diary", "own"],
    ["google", "diary", "own"],
    ["google", "google", "google"],
    ["google", "needs_reconnect", "google_reconnect"],
    ["google", "demo", "demo"],
    ["google", "none", "google_none"],
    ["google", null, null],
    [null, "google", null],
  ] as const)("mode %s, calendar %s: %s", (mode, calendar, state) => {
    expect(calendarState(mode, calendar)).toBe(state);
  });
});

describe("timeAgo: whole minutes, hours, then days (review U6)", () => {
  const now = new Date("2026-12-31T10:00:00Z");
  const before = (ms: number) => new Date(now.getTime() - ms);
  const [minute, hour, day] = [60_000, 3_600_000, 86_400_000];

  it.each([
    [-minute, "now", 0],
    [0, "now", 0],
    [minute - 1, "now", 0],
    [minute, "minutes", 1],
    [hour - 1, "minutes", 59],
    [hour, "hours", 1],
    [day - 1, "hours", 23],
    [day, "days", 1],
    [40 * day + hour, "days", 40],
  ] as const)("%i ms ago: %s %i", (ms, unit, count) => {
    expect(timeAgo(before(ms), now)).toEqual({ unit, count });
  });
});

describe("percentChange: whole and signed, only when the week before had enough", () => {
  it("needs 5", () => expect(MIN_PREVIOUS_FOR_PERCENT).toBe(5));

  it.each([
    [3, 0, null],
    [8, 4, null],
    [6, 5, 20],
    [5, 5, 0],
    [4, 5, -20],
    [0, 5, -100],
    [34, 27, 26],
    [11, 8, 38],
    // Under half a per cent is no change, never "-0".
    [999, 1000, 0],
  ])("%i after %i: %s", (current, previous, percent) => {
    expect(percentChange(current, previous)).toBe(percent);
  });
});

describe("changeTone: by what is good for the owner", () => {
  it.each([
    ["customers", 26, "good"],
    ["customers", -26, "neutral"],
    ["bookings", 38, "good"],
    ["bookings", -38, "neutral"],
    ["unanswered", 56, "warning"],
    ["unanswered", -56, "good"],
    ["handoffs", 17, "neutral"],
    ["handoffs", -17, "neutral"],
    ["customers", 0, "neutral"],
    ["unanswered", 0, "neutral"],
  ] as const)("%s %i%%: %s", (metric, percent, tone) => {
    expect(changeTone(metric, percent)).toBe(tone);
  });
});

const ZONE = "Asia/Jerusalem";
const appointment = (id: string, starts_at: string, status = "booked") =>
  ({
    id,
    starts_at,
    ends_at: starts_at,
    status,
    customer_name: id,
    service_name: "s",
  }) as AppointmentView;

describe("todayList", () => {
  const overview = {
    today: {
      total: 60,
      items: [
        { id: "g", starts_at: "2026-12-31T08:00:00Z", customer_name: "n", service_name: "s" },
      ],
    },
    tomorrow: 4,
  } as unknown as Overview;

  it("Google: what she booked, from the overview, with no end time", () => {
    expect(todayList("google", overview, null, "2026-12-31", ZONE)).toEqual({
      total: 60,
      tomorrow: 4,
      items: [{ ...overview.today.items[0], ends_at: null }],
    });
  });

  it("our diary: today's booked ones by the business's clock, and tomorrow's count", () => {
    const list = todayList(
      "own",
      overview,
      [
        // 23:30 UTC on the 30th is 01:30 on the 31st there.
        appointment("early", "2026-12-30T23:30:00Z"),
        appointment("noon", "2026-12-31T10:00:00Z"),
        appointment("cancelled", "2026-12-31T11:00:00Z", "cancelled"),
        appointment("missed", "2026-12-31T12:00:00Z", "no_show"),
        appointment("yesterday", "2026-12-30T20:00:00Z"),
        appointment("tomorrow", "2026-12-31T22:30:00Z"),
        appointment("tomorrow-cancelled", "2027-01-01T10:00:00Z", "cancelled"),
      ],
      "2026-12-31",
      ZONE,
    )!;
    expect(list.items.map((item) => item.id)).toEqual(["early", "noon"]);
    expect([list.total, list.tomorrow]).toEqual([2, 1]);
  });

  it("our diary: marks the appointments a gift is due on, with the API's number of customers", () => {
    const appointments = [
      appointment("due", "2026-12-31T08:00:00Z"),
      appointment("given", "2026-12-31T09:00:00Z"),
      appointment("plain", "2026-12-31T10:00:00Z"),
    ];
    const mark = (due: boolean, given = false) => ({ visit: 5, due, given, refusal: null });
    const gift = {
      visits: 5,
      gift: "x",
      marks: { due: mark(true), given: mark(false, true) },
      due_today: 1,
    };
    const list = todayList("own", overview, appointments, "2026-12-31", ZONE, gift)!;
    expect(list.items.map((item) => item.gift)).toEqual([true, false, false]);
    expect(list.giftsDue).toBe(1);
    const off = todayList("own", overview, appointments, "2026-12-31", ZONE)!;
    expect([off.giftsDue, off.items.some((item) => item.gift)]).toEqual([0, false]);
  });

  it.each([
    ["google", null, []],
    ["own", overview, null],
    [null, overview, []],
  ] as const)("mode %s without its read: not known", (mode, given, appointments) => {
    expect(
      todayList(mode, given, appointments as AppointmentView[] | null, "2026-12-31", ZONE),
    ).toBeNull();
  });
});
