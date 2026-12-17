import { describe, expect, it } from "vitest";
import { formatPhone } from "./phone-format";

describe("formatPhone", () => {
  it.each([
    ["972501234567", "+972 50-123-4567"],
    ["15550001111", "+1 555-000-1111"],
    ["4915112345678", "+4915112345678"],
    ["+1 555 000 1111", "+1 555 000 1111"],
    [" 972501234567 ", "+972 50-123-4567"],
  ])("%s is written %s", (digits, written) => {
    expect(formatPhone(digits)).toBe(written);
  });
});
