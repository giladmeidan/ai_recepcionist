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
});
