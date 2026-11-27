import { describe, expect, it } from "vitest";
import { getDirection } from "./direction";
import { routing } from "./routing";

describe("getDirection", () => {
  it("is right-to-left for Hebrew", () => {
    expect(getDirection("he")).toBe("rtl");
  });

  it("is left-to-right for English", () => {
    expect(getDirection("en")).toBe("ltr");
  });
});

describe("routing", () => {
  it("serves exactly Hebrew and English, Hebrew by default", () => {
    expect(routing.locales).toEqual(["he", "en"]);
    expect(routing.defaultLocale).toBe("he");
  });

  it("puts only non-default locales in the URL and ignores the browser language", () => {
    expect(routing.localePrefix).toBe("as-needed");
    expect(routing.localeDetection).toBe(false);
  });
});
