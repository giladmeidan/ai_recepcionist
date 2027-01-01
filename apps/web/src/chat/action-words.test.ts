import { describe, expect, it } from "vitest";
import { actionWords } from "./action-words";

describe("actionWords", () => {
  it("names the six actions it knows, and says other for anything else, even a prototype key", () => {
    expect(actionWords("message_taken")).toBe("message_taken");
    expect(actionWords("handed_off")).toBe("handed_off");
    expect(actionWords("booked")).toBe("booked");
    expect(actionWords("lead_captured")).toBe("lead_captured");
    expect(actionWords("moved")).toBe("moved");
    expect(actionWords("cancelled")).toBe("cancelled");
    expect(actionWords("something_new")).toBe("other");
    expect(actionWords("toString")).toBe("other");
  });
});
