import { describe, expect, it } from "vitest";
import { UUID_PATTERN } from "../business/id";
import { newKey } from "./uuid";

describe("newKey", () => {
  it("uses randomUUID where there is one", () => {
    expect(
      newKey({
        getRandomValues: crypto.getRandomValues.bind(crypto),
        randomUUID: () => "x-y" as never,
      }),
    ).toBe("x-y");
  });

  it("makes a valid version 4 UUID without it, and a different one each time", () => {
    const source = { getRandomValues: crypto.getRandomValues.bind(crypto) };
    const keys = new Set(Array.from({ length: 50 }, () => newKey(source)));
    expect(keys.size).toBe(50);
    for (const key of keys) {
      expect(key).toMatch(UUID_PATTERN);
      expect(key[14]).toBe("4");
      expect("89ab").toContain(key[19]);
    }
  });
});
