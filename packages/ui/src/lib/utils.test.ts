import { describe, expect, it } from "vitest";
import { cn } from "./utils";

describe("cn", () => {
  it("lets the later of two conflicting Tailwind classes win", () => {
    expect(cn("px-2", "px-4")).toBe("px-4");
  });

  it("drops falsy values and keeps the rest in order", () => {
    const hidden = false as boolean;
    expect(cn("a", hidden && "b", undefined, "c")).toBe("a c");
  });

  it("knows the design's own steps: text-small is a size, not a colour", () => {
    expect(cn("text-small", "text-muted-foreground")).toBe("text-small text-muted-foreground");
    expect(cn("text-sm", "text-small")).toBe("text-small");
    expect(cn("rounded-lg", "rounded-tile")).toBe("rounded-tile");
  });

  it("knows the type scale, the panel radius, the motion tokens and the layers", () => {
    for (const step of ["display", "h1", "h2", "h3", "body", "caption", "overline"]) {
      expect(cn(`text-${step}`, "text-brand")).toBe(`text-${step} text-brand`);
      expect(cn("text-sm", `text-${step}`)).toBe(`text-${step}`);
    }
    expect(cn("rounded-xl", "rounded-panel")).toBe("rounded-panel");
    expect(cn("duration-150", "duration-fast")).toBe("duration-fast");
    expect(cn("ease-in", "ease-standard")).toBe("ease-standard");
    expect(cn("z-10", "z-modal")).toBe("z-modal");
  });
});
