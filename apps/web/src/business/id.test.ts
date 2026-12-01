import { describe, expect, it } from "vitest";
import { UUID_PATTERN, parseBusinessId } from "./id";

const ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d";

describe("parseBusinessId", () => {
  it("accepts a hyphenated UUID and returns it in lower case", () => {
    expect(parseBusinessId(ID)).toBe(ID);
    expect(parseBusinessId(ID.toUpperCase())).toBe(ID);
  });

  it.each([
    ["a word", "not-a-uuid"],
    ["a number", "123"],
    ["no hyphens", ID.replaceAll("-", "")],
    ["one extra character", `${ID}0`],
    ["one character short", ID.slice(0, -1)],
    ["a leading space", ` ${ID}`],
    ["a trailing space", `${ID} `],
    ["an encoded space", "%20"],
    ["a space", " "],
    ["braces", `{${ID}}`],
    ["a urn", `urn:uuid:${ID}`],
    ["a non-hex digit", ID.replace("0a1b", "0g1b")],
    ["a newline at the end", `${ID}\n`],
    ["an empty string", ""],
    ["a path", `${ID}/x`],
    ["a Hebrew digit lookalike", ID.replace("0", "٠")],
  ])("refuses %s", (_name, value) => {
    expect(parseBusinessId(value)).toBeNull();
  });

  it.each([undefined, null, 5, [ID], {}])("refuses a non-string (%j)", (value) => {
    expect(parseBusinessId(value)).toBeNull();
  });

  it("exports the pattern the API client's shape guard uses", () => {
    expect(UUID_PATTERN.test(ID)).toBe(true);
    expect(UUID_PATTERN.test("x")).toBe(false);
  });
});
