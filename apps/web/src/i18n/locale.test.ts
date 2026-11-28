import { describe, expect, it } from "vitest";
import { localeFromHeader, localeFromPathname } from "./locale";

describe("localeFromHeader", () => {
  it("accepts the supported locales", () => {
    expect(localeFromHeader("en")).toBe("en");
    expect(localeFromHeader("he")).toBe("he");
  });

  it("falls back to Hebrew for anything else", () => {
    expect(localeFromHeader(null)).toBe("he");
    expect(localeFromHeader(undefined)).toBe("he");
    expect(localeFromHeader("fr")).toBe("he");
  });
});

describe("localeFromPathname", () => {
  it("reads the locale prefix", () => {
    expect(localeFromPathname("/en")).toBe("en");
    expect(localeFromPathname("/en/orders/1")).toBe("en");
  });

  it("is Hebrew without a prefix, with a lookalike prefix, or with no path", () => {
    expect(localeFromPathname("/")).toBe("he");
    expect(localeFromPathname("/enigma")).toBe("he");
    expect(localeFromPathname("/orders/en")).toBe("he");
    expect(localeFromPathname(null)).toBe("he");
  });
});
