// What the gift's page works out by itself (T373): the fields it checks before a save, and how the median gap and the
// wait until a gift are said.
import { describe, expect, it } from "vitest";
import { gapOf, giftProblems, monthsUntil, VISITS } from "./diary-gift";

describe("the gift's fields", () => {
  it("offers 3 to 10 visits", () => {
    expect(VISITS).toEqual([3, 4, 5, 6, 7, 8, 9, 10]);
  });

  it("counts characters as the API does, not bytes or halves", () => {
    expect(giftProblems("5", "💇".repeat(60))).toEqual([]);
    expect(giftProblems("5", "💇".repeat(61))).toEqual(["gift"]);
    expect(giftProblems("11", "a\nb")).toEqual(["visits", "gift"]);
  });
});

describe("the gap between visits", () => {
  it.each([
    [35, { unit: "weeks", count: 5 }],
    // A day off a whole number of weeks is still that many.
    [34, { unit: "weeks", count: 5 }],
    [15, { unit: "weeks", count: 2 }],
    [10, { unit: "days", count: 10 }],
    [3, { unit: "days", count: 3 }],
  ])("says %i days", (days, expected) => {
    expect(gapOf(days)).toEqual(expected);
  });

  it("says how many months until the gift, from the gap and the number", () => {
    // 5 visits every 5 weeks: about half a year.
    expect(monthsUntil(5, 35)).toBe(6);
    expect(monthsUntil(10, 7)).toBe(2);
    expect(monthsUntil(3, 120)).toBe(12);
    expect(monthsUntil(3, 3)).toBeNull();
  });
});
