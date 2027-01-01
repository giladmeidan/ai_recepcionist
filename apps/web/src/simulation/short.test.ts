import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { dayOfKey } from "./detail-link";

describe("what the screens decide about the short test", () => {
  it("is callable on the server, where the publish screen asks it", () => {
    const source = readFileSync(path.resolve(__dirname, "short.ts"), "utf8");
    expect(source).not.toContain("use client");
  });
  it("reads the day of a scenario from its key, and nothing else", () => {
    expect(dayOfKey("booking_free.sunday")!.on.getUTCDay()).toBe(0);
    expect(dayOfKey("out_of_policy.saturday")!.on.getUTCDay()).toBe(6);
    expect(dayOfKey("out_of_policy.2027-02-14")).toEqual({
      on: new Date("2027-02-14T12:00:00Z"),
      dated: true,
    });
    for (const key of ["booking_free", "booking_free.2027-99-99", "service.x"]) {
      expect(dayOfKey(key)).toBeNull();
    }
  });
});
