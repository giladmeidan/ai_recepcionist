import { describe, expect, it } from "vitest";
import { callbackNext, googleRedirectUrl, isAuthorizeUrl } from "./google";

const SUPABASE = "http://127.0.0.1:54321";

describe("googleRedirectUrl", () => {
  it.each([
    ["he", "http://127.0.0.1:3000/auth/google?next=%2Faccount"],
    ["en", "http://127.0.0.1:3000/en/auth/google?next=%2Faccount"],
  ] as const)("%s: the origin, the callback in the locale, the next", (locale, expected) => {
    expect(googleRedirectUrl("http://127.0.0.1:3000", locale, "/account")).toBe(expected);
  });
});

describe("isAuthorizeUrl: only Auth's /authorize on the configured origin", () => {
  it("accepts it, with any query", () => {
    expect(isAuthorizeUrl(`${SUPABASE}/auth/v1/authorize?provider=google&x=y`, SUPABASE)).toBe(
      true,
    );
  });

  it.each([
    undefined,
    null,
    "",
    "not a url",
    "https://accounts.google.com/o/oauth2/v2/auth?client_id=x",
    "http://127.0.0.1:54322/auth/v1/authorize",
    "https://127.0.0.1:54321/auth/v1/authorize",
    "http://evil.example/auth/v1/authorize",
    "http://127.0.0.1:54321@evil.example/auth/v1/authorize",
    "http://user:pass@127.0.0.1:54321/auth/v1/authorize",
    "http://127.0.0.1:54321/auth/v1/token",
    "http://127.0.0.1:54321/auth/v1/authorize/x",
    "http://127.0.0.1:54321/auth/v1/authorize?provider=google#access_token=x",
    "javascript:alert(1)",
  ])("refuses %j", (value) => {
    expect(isAuthorizeUrl(value, SUPABASE)).toBe(false);
  });
});

describe("callbackNext: one next, a plain local path, else /businesses", () => {
  const next = (query: string) => callbackNext(new URLSearchParams(query));

  it("takes a plain path", () => {
    expect(next("next=%2Faccount")).toBe("/account");
  });

  it.each([
    "",
    "next=",
    "next=%2F%2Fevil.example",
    "next=%2F%5Cevil.example",
    "next=https%3A%2F%2Fevil.example",
    "next=%2F.%2F%2Fevil.example",
    "next=%2Fa%3Fb%3Dc",
    "next=%2Faccount&next=%2Fother",
    "next=%2F..%2Fx",
  ])("%j gives /businesses", (query) => {
    expect(next(query)).toBe("/businesses");
  });
});
