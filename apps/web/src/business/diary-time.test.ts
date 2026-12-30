// The diary's days and instants (T348): a local day is from its midnight to the next one in the business's zone, so a
// day with a clock change is 23 or 25 hours long. Israel's clocks move forward on 26 March 2027 and back on
// 31 October 2027.
import { describe, expect, it } from "vitest";
import {
  addDays,
  clockOf,
  instantAt,
  localDay,
  startOfDay,
  wholeDays,
  windows,
} from "./diary-time";

const IL = "Asia/Jerusalem";
const hours = (from: string, to: string) => (Date.parse(to) - Date.parse(from)) / 3_600_000;

describe("whole local days", () => {
  it.each([
    // [first day, last day, starts_at, ends_at, hours]
    ["2027-01-10", "2027-01-10", "2027-01-09T22:00:00.000Z", "2027-01-10T22:00:00.000Z", 24],
    ["2027-01-10", "2027-01-14", "2027-01-09T22:00:00.000Z", "2027-01-14T22:00:00.000Z", 120],
    ["2027-03-26", "2027-03-26", "2027-03-25T22:00:00.000Z", "2027-03-26T21:00:00.000Z", 23],
    ["2027-10-31", "2027-10-31", "2027-10-30T21:00:00.000Z", "2027-10-31T22:00:00.000Z", 25],
    ["2027-03-25", "2027-03-28", "2027-03-24T22:00:00.000Z", "2027-03-28T21:00:00.000Z", 95],
  ])("%s to %s in Israel", (first, last, starts_at, ends_at, length) => {
    const range = wholeDays(first, last, IL);
    expect(range).toEqual({ starts_at, ends_at });
    expect(hours(range.starts_at, range.ends_at)).toBe(length);
  });

  it("begins at the first moment of a day whose midnight the clocks skip", () => {
    // Santiago moves from 00:00 to 01:00 on 6 September 2026.
    expect(startOfDay("2026-09-06", "America/Santiago").toISOString()).toBe(
      "2026-09-06T04:00:00.000Z",
    );
    expect(localDay("2026-09-06T04:00:00Z", "America/Santiago")).toBe("2026-09-06");
  });

  it("reads an instant's day in the business's zone, not the machine's", () => {
    expect(localDay("2027-01-09T22:00:00Z", IL)).toBe("2027-01-10");
    expect(localDay("2027-01-09T22:00:00Z", "UTC")).toBe("2027-01-09");
    expect(addDays("2027-12-31", 1)).toBe("2028-01-01");
    expect(addDays("2028-03-01", -1)).toBe("2028-02-29");
  });
});

describe("ranges of at most 62 days a call", () => {
  it("covers a year with no gap and no window longer than the API takes", () => {
    const from = new Date("2027-01-09T22:00:00Z");
    const to = new Date("2028-01-09T22:00:00Z");
    const parts = windows(from, to);
    expect(parts).toHaveLength(6);
    expect(parts[0]![0]).toEqual(from);
    expect(parts.at(-1)![1]).toEqual(to);
    parts.forEach(([start, end], i) => {
      expect(end.getTime() - start.getTime()).toBeLessThanOrEqual(62 * 86_400_000);
      if (i > 0) expect(start).toEqual(parts[i - 1]![1]);
    });
  });
});

describe("the wall clock of a day", () => {
  const zone = "Asia/Jerusalem";

  it("gives the instant of a time and reads it back, whatever the offset that day", () => {
    expect(instantAt("2027-01-05", "09:30", zone).toISOString()).toBe("2027-01-05T07:30:00.000Z");
    expect(instantAt("2027-07-06", "09:30", zone).toISOString()).toBe("2027-07-06T06:30:00.000Z");
    expect(clockOf("2027-01-05T07:30:00Z", zone)).toBe("09:30");
    expect(clockOf("2027-07-06T06:30:00+00:00", zone)).toBe("09:30");
  });

  // Israel 2027: forward on Friday 26.3 at 02:00, back on Sunday 31.10 at 02:00. The API's rule (Python `fold=0`): a
  // time that happens twice is the first one; one that is skipped is read with the offset before the change.
  it("takes the first of a repeated time, and lands after a skipped one", () => {
    expect(instantAt("2027-10-31", "01:30", zone).toISOString()).toBe("2027-10-30T22:30:00.000Z");
    expect(instantAt("2027-03-26", "02:30", zone).toISOString()).toBe("2027-03-26T00:30:00.000Z");
    expect(clockOf("2027-03-26T00:30:00Z", zone)).toBe("03:30");
  });
});
