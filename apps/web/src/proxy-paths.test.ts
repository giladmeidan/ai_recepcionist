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

  // A control character in the decoded path is treated like an undecodable path (T018): the URL
  // parser would strip it from next-intl's rewrite target, so two spellings reach one page.
  const controlCases: [string, string, string][] = [
    ["/%00", "he", "/he/%2500"],
    ["/he/%00", "he", "/he/%2500"],
    ["/en/%00", "en", "/en/%2500"],
    ["/a%00b", "he", "/he/a%2500b"],
    ["/%0A", "he", "/he/%250A"],
    ["/%0D", "he", "/he/%250D"],
    ["/%09", "he", "/he/%2509"],
    ["/%1F", "he", "/he/%251F"],
    ["/a%09b", "he", "/he/a%2509b"],
    ["/en/a%0Ab", "en", "/en/a%250Ab"],
    ["/%7F", "he", "/he/%257F"],
    ["/%C2%80", "he", "/he/%25C2%2580"],
    ["/%C2%9F", "he", "/he/%25C2%259F"],
  ];

  it.each(controlCases)(
    "rewrites the control-character path %s to the %s locale at %s",
    (pathname, locale, rewritten) => {
      expect(malformedPathRewrite(pathname)).toEqual({ locale, pathname: rewritten });
    },
  );

  it.each(controlCases)("keeps the rewrite of %s intact through the URL parser", (pathname) => {
    const result = malformedPathRewrite(pathname);
    const target = new URL(result!.pathname, "http://127.0.0.1:3000");
    expect(target.host).toBe("127.0.0.1:3000");
    expect(target.pathname).toBe(result!.pathname);
  });

  it.each(["//evil.example/%ZZ", "/%5Cevil/%ZZ", "/\\evil.example/%ZZ", "///%ZZ"])(
    "keeps the rewrite of %s on the same origin",
    (pathname) => {
      const result = malformedPathRewrite(pathname);
      expect(result?.pathname.startsWith("/he/")).toBe(true);
      expect(new URL(result!.pathname, "http://127.0.0.1:3000").host).toBe("127.0.0.1:3000");
    },
  );

  it.each([
    "/",
    "/en",
    "/%D7%90",
    "/a%25b",
    "/users/jane.doe",
    "/en/orders",
    "/%2500",
    "/%20",
    "/%E2%80%8F",
  ])("returns null for the well-formed path %s", (pathname) => {
    expect(malformedPathRewrite(pathname)).toBeNull();
  });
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
