import { describe, expect, it } from "vitest";
import {
  allowedByPolicy,
  buildTimeZoneOptions,
  CATEGORY_CODES,
  DEFAULT_TIME_ZONE,
  checkName,
  isCategory,
  isKnownTimeZone,
  NAME_MAX,
  timeZoneOptions,
} from "./rules";

describe("CATEGORY_CODES", () => {
  it("lists the five codes in the order of the form", () => {
    expect(Object.keys(CATEGORY_CODES)).toEqual([
      "hair_salon",
      "barbershop",
      "nail_studio",
      "beauty_salon",
      "other",
    ]);
  });
});

describe("isCategory", () => {
  it.each(Object.keys(CATEGORY_CODES))("accepts %s", (code) => {
    expect(isCategory(code)).toBe(true);
  });

  it.each([
    "",
    "Hair_Salon",
    "clinic",
    "constructor",
    "__proto__",
    "toString",
    "hasOwnProperty",
    "valueOf",
    " hair_salon",
  ])("refuses %j (prototype keys are not codes)", (value) => {
    expect(isCategory(value)).toBe(false);
  });

  it.each([null, undefined, 5, {}, ["hair_salon"], new File([], "x")])(
    "refuses a value that is not a string (%#)",
    (value) => {
      expect(isCategory(value)).toBe(false);
    },
  );
});

describe("timeZoneOptions", () => {
  const zones = timeZoneOptions();

  it("contains the zones the form preselects and the ones the API is known to accept", () => {
    expect(zones).toContain("Asia/Jerusalem");
    expect(zones).toContain("Europe/London");
    // Node's ICU list has no UTC; the API accepts it, so it is added.
    expect(zones).toContain("UTC");
  });

  it("is sorted and has no duplicates", () => {
    expect([...zones]).toEqual([...zones].sort());
    expect(new Set(zones).size).toBe(zones.length);
  });

  it("follows the API's policy: UTC or an Area/Location name, no Etc offsets, no Factory", () => {
    expect(zones.filter((zone) => zone !== "UTC" && !zone.includes("/"))).toEqual([]);
    expect(zones.filter((zone) => zone.startsWith("Etc/") && zone !== "Etc/UTC")).toEqual([]);
    expect(zones).not.toContain("Etc/GMT+2");
    expect(zones).not.toContain("Factory");
    expect(zones).not.toContain("EST");
  });
});

describe("isKnownTimeZone", () => {
  it.each(["Asia/Jerusalem", "Europe/London", "UTC"])("accepts %s", (zone) => {
    expect(isKnownTimeZone(zone)).toBe(true);
  });

  it.each(["", "asia/jerusalem", "Etc/GMT+2", "Factory", "Mars/Base", "EST", "Asia/Jerusalem "])(
    "refuses %j (exact, case-sensitive)",
    (zone) => {
      expect(isKnownTimeZone(zone)).toBe(false);
    },
  );

  it.each([null, undefined, 5, {}, new File([], "x")])("refuses a non-string (%#)", (value) => {
    expect(isKnownTimeZone(value)).toBe(false);
  });
});

describe("checkName", () => {
  const ok = (name: string) => ({ ok: true, name });
  const bad = (problem: "required" | "invalid") => ({ ok: false, problem });
  const hebrew = (n: number) => "א".repeat(n);

  it("returns the trimmed name", () => {
    expect(checkName("  סלון Dana  ")).toEqual(ok("סלון Dana"));
    expect(checkName("Dana")).toEqual(ok("Dana"));
  });

  it("accepts exactly 120 characters and refuses 121", () => {
    expect(NAME_MAX).toBe(120);
    expect(checkName(hebrew(120))).toEqual(ok(hebrew(120)));
    expect(checkName(hebrew(121))).toEqual(bad("invalid"));
  });

  it("counts code points, not UTF-16 units", () => {
    // 119 letters and one emoji: 120 code points, 121 UTF-16 units.
    const name = `${hebrew(119)}😀`;
    expect(name.length).toBe(121);
    expect([...name]).toHaveLength(120);
    expect(checkName(name)).toEqual(ok(name));
    expect(checkName(`${name}x`)).toEqual(bad("invalid"));
  });

  it("is required for a value that is not a string, a missing or an empty value", () => {
    expect(checkName(new File([], "x"))).toEqual(bad("required"));
    expect(checkName(null)).toEqual(bad("required"));
    expect(checkName(undefined)).toEqual(bad("required"));
    expect(checkName("")).toEqual(bad("required"));
    expect(checkName("   ")).toEqual(bad("required"));
    expect(checkName(" \t ")).toEqual(bad("required"));
  });

  it.each([
    ["a newline", "a\nb"],
    ["a tab", "a\tb"],
    ["a bidi override (Cf)", "\u202ebad"],
    ["a zero-width space (Cf)", "a\u200bb"],
    ["a right-to-left mark (Cf)", "\u200fסלון"],
    ["a joiner (Cf)", "a\u200db"],
    ["a line separator (Zl)", "a\u2028b"],
    ["a paragraph separator (Zp)", "a\u2029b"],
    ["a lone surrogate (Cs)", "a\ud800b"],
    ["a trailing newline", "Dana\n"],
  ])("refuses %s", (_label, value) => {
    expect(checkName(value)).toEqual(bad("invalid"));
  });

  // The API checks the characters before it trims, so a Cf mark with spaces around it is refused,
  // never trimmed to something shorter that passes.
  it("refuses a Cf character between spaces: the check comes before the trim", () => {
    expect(checkName(" \u200f ")).toEqual(bad("invalid"));
    expect(checkName("  \u200fDana  ")).toEqual(bad("invalid"));
  });

  it("needs at least one letter or digit", () => {
    expect(checkName("!!!")).toEqual(bad("invalid"));
    expect(checkName("---")).toEqual(bad("invalid"));
    expect(checkName("😀")).toEqual(bad("invalid"));
    expect(checkName("007")).toEqual(ok("007"));
    expect(checkName("!א!")).toEqual(ok("!א!"));
  });

  it("does not echo the value in a problem", () => {
    expect(JSON.stringify(checkName("a\nSECRET"))).not.toContain("SECRET");
  });
});

describe("DEFAULT_TIME_ZONE", () => {
  it("is Asia/Jerusalem (owner decision W-Q1) and is on the list the form offers", () => {
    expect(DEFAULT_TIME_ZONE).toBe("Asia/Jerusalem");
    expect(timeZoneOptions()).toContain(DEFAULT_TIME_ZONE);
  });
});

// Node's own list never has these names, so the tests above pass with or without the filter; this
// one gives the filter a hand-made list (QA-3).
describe("allowedByPolicy", () => {
  it("keeps UTC, Etc/UTC and Area/Location names, and drops the rest", () => {
    const raw = [
      "UTC",
      "Etc/UTC",
      "Etc/GMT+2",
      "Etc/GMT-14",
      "Factory",
      "EST",
      "GMT",
      "Israel",
      "Asia/Jerusalem",
    ];
    expect(raw.filter(allowedByPolicy)).toEqual(["UTC", "Etc/UTC", "Asia/Jerusalem"]);
  });
});

describe("buildTimeZoneOptions", () => {
  it("applies the policy, appends UTC once, removes duplicates and sorts", () => {
    const raw = [
      "Europe/London",
      "Etc/GMT+2",
      "Factory",
      "EST",
      "Asia/Jerusalem",
      "Etc/UTC",
      "UTC",
      "Europe/London",
    ];
    expect(buildTimeZoneOptions(raw)).toEqual([
      "Asia/Jerusalem",
      "Etc/UTC",
      "Europe/London",
      "UTC",
    ]);
    expect(buildTimeZoneOptions(["Asia/Jerusalem"])).toEqual(["Asia/Jerusalem", "UTC"]);
  });
});
