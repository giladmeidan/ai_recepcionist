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
});
