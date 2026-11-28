import { describe, expect, it } from "vitest";
import { switchHref } from "./switch-href";

describe("switchHref", () => {
  it.each([
    ["/", "", "en", "/en"],
    ["/", "", "he", "/"],
    ["/orders", "a=1&b=2", "en", "/en/orders?a=1&b=2"],
    ["/", "q=%D7%90", "en", "/en?q=%D7%90"],
    ["/", "q=%D7%90", "he", "/?q=%D7%90"],
    ["/", "a=1&a=2", "en", "/en?a=1&a=2"],
    ["/orders", "", "en", "/en/orders"],
  ] as const)("(%s, %s, %s) is %s", (pathname, search, target, href) => {
    expect(switchHref(pathname, search, target)).toBe(href);
  });
});
