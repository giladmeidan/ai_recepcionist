import { describe, expect, it } from "vitest";
import { DEFAULT_NEXT_PATH, safeNextPath } from "./next-path";

describe("safeNextPath", () => {
  it.each(["/account", "/businesses", "/", "/a/b-c_d.e~f", "/Account/2"])(
    "keeps the local path %s",
    (value) => {
      expect(safeNextPath(value)).toBe(value);
    },
  );

  it.each([
    ["a protocol-relative URL", "//evil.example"],
    ["a scheme", "https://evil.example"],
    ["javascript:", "javascript:alert(1)"],
    ["an encoded slash", "/%2F%2Fevil.example"],
    ["a backslash", "/\\evil.example"],
    ["a backslash after a slash", "/\\/evil.example"],
    ["a query", "/account?x=1"],
    ["a fragment", "/account#x"],
    ["a dot-dot segment", "/a/../b"],
    ["a trailing dot-dot", "/a/.."],
    ["a dot segment hiding a double slash", "/.//evil.example"],
    ["a lone dot segment", "/./"],
    ["a dot segment in the middle", "/a/./b"],
    ["an empty segment", "/a//b"],
    ["a trailing dot", "/a/."],
    ["a trailing slash after an empty segment", "/a/"],
    ["a leading dot-dot", "/../a"],
    ["a control character", "/a\u0000b"],
    ["a newline", "/a\nb"],
    ["a space", "/a b"],
    ["a non-ASCII character", "/חשבון"],
    ["no leading slash", "account"],
    ["empty", ""],
  ])("falls back to /businesses for %s", (_name, value) => {
    expect(safeNextPath(value)).toBe(DEFAULT_NEXT_PATH);
    expect(DEFAULT_NEXT_PATH).toBe("/businesses");
  });

  it.each([undefined, null, 5, ["/account"], {}])("falls back for a non-string (%j)", (value) => {
    expect(safeNextPath(value)).toBe("/businesses");
  });
});
