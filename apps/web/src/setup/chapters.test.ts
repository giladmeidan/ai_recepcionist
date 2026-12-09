import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import {
  CHAPTER_GROUPS,
  chapterOf,
  DISCOVERY,
  groupOf,
  isAsking,
  numberOf,
  order,
  sequence,
  TOTAL,
} from "./chapters";

const catalog = JSON.parse(
  readFileSync(
    new URL("../../../../packages/domain-schemas/salon-template.json", import.meta.url),
    "utf8",
  ),
) as { groups: { id: string }[]; requirements: { id: string; group: string; state: string }[] };

describe("the chapters", () => {
  it("hold every catalog group but `preferences` once, in the API's keys and order", () => {
    // The same literal as `apps/api/tests/test_onboarding_chapters.py` (`EXPECTED`).
    expect(CHAPTER_GROUPS).toEqual({
      business: ["business"],
      hours: ["hours"],
      services: ["services", "staff"],
      policies: ["policies"],
    });
    const held = Object.values(CHAPTER_GROUPS).flat();
    expect([...held].sort()).toEqual(
      catalog.groups
        .map(({ id }) => id)
        .filter((id) => id !== "preferences")
        .sort(),
    );
    expect(new Set(held).size).toBe(held.length);
  });

  it("ask each requirement in the chapter of its catalog group; the settings are asked in none", () => {
    for (const requirement of catalog.requirements) {
      expect([requirement.id, groupOf(requirement.id)]).toEqual([
        requirement.id,
        requirement.group,
      ]);
      const chapter = chapterOf(requirement.id);
      expect([requirement.id, chapter === null ? "settings" : "discovery"]).toEqual([
        requirement.id,
        requirement.state,
      ]);
    }
    expect(chapterOf("faqs.any")).toBe("policies");
    expect(chapterOf("staff.any")).toBe("services");
    expect(chapterOf("location.city")).toBe("business");
    expect(chapterOf("preferences.tone")).toBeNull();
    expect(chapterOf("nothing.here")).toBeNull();
  });

  it("order the asking chapters, the ones a source answers last", () => {
    expect(order(false)).toEqual(["business", "hours", "services", "policies"]);
    expect(order(null)).toEqual(["business", "hours", "services", "policies"]);
    expect(order(true)).toEqual(["business", "policies", "hours", "services"]);
    expect(DISCOVERY).toEqual(["business", "hours", "services", "policies", "later"]);
    expect(isAsking("later")).toBe(true);
    expect(isAsking("review")).toBe(false);
    expect(sequence(false, false)).toEqual([
      "sources",
      "business",
      "hours",
      "services",
      "policies",
      "review",
      "ready",
    ]);
    expect(sequence(true, true)).toContain("later");
  });

  it("number seven chapters, `later` with the last question chapter", () => {
    expect(TOTAL).toBe(7);
    expect(numberOf("sources", false)).toBe(1);
    expect(numberOf("hours", false)).toBe(3);
    expect(numberOf("hours", true)).toBe(4);
    expect(numberOf("policies", false)).toBe(5);
    expect(numberOf("later", false)).toBe(5);
    expect(numberOf("later", true)).toBe(5);
    expect(numberOf("ready", false)).toBe(7);
  });
});
