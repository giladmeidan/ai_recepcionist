import { describe, expect, it } from "vitest";
import { isStaticFilePath, malformedPathRewrite } from "./proxy-paths";

describe("malformedPathRewrite", () => {
  it.each([
    ["/%ZZ", "he", "/he/%25ZZ"],
    ["/en/%ZZ", "en", "/en/%25ZZ"],
    ["/he/%ZZ", "he", "/he/%25ZZ"],
    ["/en%ZZ", "he", "/he/en%25ZZ"],
    ["/%E0%A4%A", "he", "/he/%25E0%25A4%25A"],
    ["/%", "he", "/he/%25"],
    ["/%ZZ.txt", "he", "/he/%25ZZ.txt"],
    ["/en/a/%ZZ", "en", "/en/a/%25ZZ"],
    ["/en/%ZZ.png", "en", "/en/%25ZZ.png"],
    ["/api%ZZ", "he", "/he/api%25ZZ"],
  ])("rewrites %s to the %s locale at %s", (pathname, locale, rewritten) => {
    expect(malformedPathRewrite(pathname)).toEqual({ locale, pathname: rewritten });
  });

  it.each(["//evil.example/%ZZ", "/%5Cevil/%ZZ", "/\\evil.example/%ZZ", "///%ZZ"])(
    "keeps the rewrite of %s on the same origin",
    (pathname) => {
      const result = malformedPathRewrite(pathname);
      expect(result?.pathname.startsWith("/he/")).toBe(true);
      expect(new URL(result!.pathname, "http://127.0.0.1:3000").host).toBe("127.0.0.1:3000");
    },
  );

  it.each(["/", "/en", "/%D7%90", "/a%25b", "/users/jane.doe", "/en/orders"])(
    "returns null for the well-formed path %s",
    (pathname) => {
      expect(malformedPathRewrite(pathname)).toBeNull();
    },
  );
});

describe("isStaticFilePath", () => {
  it.each(["/robots.txt", "/favicon.ico", "/en/a/b.png", "/site.webmanifest", "/x.png"])(
    "is true for %s",
    (pathname) => {
      expect(isStaticFilePath(pathname)).toBe(true);
    },
  );

  it.each(["/users/jane.doe", "/", "/en", "/apiary", "/x.PNG", "/a.txt/b"])(
    "is false for %s",
    (pathname) => {
      expect(isStaticFilePath(pathname)).toBe(false);
    },
  );
});
