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

  // T038: `next` is the sign-in and sign-up pages' return address. The link keeps it only when it is one
  // plain local path (`safeNextPath` leaves it unchanged); an unsafe one is dropped, so the page uses its
  // default. Every other parameter is kept, in order.
  it.each([
    ["/sign-in", "next=%2Faccount", "en", "/en/sign-in?next=%2Faccount"],
    ["/sign-in", "next=%2Fbusinesses%2Fx", "en", "/en/sign-in?next=%2Fbusinesses%2Fx"],
    ["/sign-up", "next=%2Fbusinesses", "he", "/sign-up?next=%2Fbusinesses"],
    [
      "/sign-in",
      "error=link&next=%2Faccount&keepDraft=1",
      "en",
      "/en/sign-in?error=link&next=%2Faccount&keepDraft=1",
    ],
    ["/sign-in", "next=%2F%2Fevil.example", "en", "/en/sign-in"],
    ["/sign-in", "next=https%3A%2F%2Fevil.example", "en", "/en/sign-in"],
    ["/sign-in", "next=%2F.%2F%2Fevil.example", "en", "/en/sign-in"],
    ["/sign-in", "next=%2F%5Cevil", "en", "/en/sign-in"],
    ["/sign-up", "next=%2F%2Fevil.example", "he", "/sign-up"],
    ["/sign-in", "next=", "en", "/en/sign-in"],
    ["/sign-in", "next=%2Faccount&next=%2Fbusinesses", "en", "/en/sign-in"],
    ["/sign-in", "error=link&next=%2F%2Fevil.example", "en", "/en/sign-in?error=link"],
    [
      "/sign-in",
      "next=%2F%2Fevil.example&error=link&keepDraft=1",
      "he",
      "/sign-in?error=link&keepDraft=1",
    ],
  ] as const)("(%s, %s, %s) is %s", (pathname, search, target, href) => {
    expect(switchHref(pathname, search, target)).toBe(href);
  });
});
