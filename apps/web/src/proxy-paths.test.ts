import { describe, expect, it } from "vitest";
import {
  isGoogleCallbackPath,
  isRecoveryCallbackPath,
  isStaticFilePath,
  localeFromRawPath,
  malformedPathRewrite,
} from "./proxy-paths";

describe("malformedPathRewrite", () => {
  const undecodableCases: [string, string, string][] = [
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
  ];

  it.each(undecodableCases)("rewrites %s to the %s locale at %s", (pathname, locale, rewritten) => {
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

  // T024: a decoded path that ends in a space (optionally followed by slashes). The WHATWG URL
  // parser in next-intl's `new URL(...)` strips a trailing space, so `/en/sign-in%20` would be
  // served as `/en/sign-in`: two URLs, one page.
  const trailingSpaceCases: [string, string, string][] = [
    ["/%20", "he", "/he/%2520"],
    ["/he/%20", "he", "/he/%2520"],
    ["/en/%20", "en", "/en/%2520"],
    ["/en/a%20", "en", "/en/a%2520"],
    ["/sign-in%20", "he", "/he/sign-in%2520"],
    ["/he/sign-in%20", "he", "/he/sign-in%2520"],
    ["/en/sign-in%20", "en", "/en/sign-in%2520"],
    ["/en/sign-in%20%20", "en", "/en/sign-in%2520%2520"],
    ["/en/sign-in%20/", "en", "/en/sign-in%2520/"],
    ["/%20/", "he", "/he/%2520/"],
    ["/en%20", "he", "/he/en%2520"],
    ["/robots.txt%20", "he", "/he/robots.txt%2520"],
    ["/en/x.png%20", "en", "/en/x.png%2520"],
  ];

  it.each(trailingSpaceCases)(
    "rewrites the trailing-space path %s to the %s locale at %s",
    (pathname, locale, rewritten) => {
      expect(malformedPathRewrite(pathname)).toEqual({ locale, pathname: rewritten });
    },
  );

  // T024 amendment 1: U+2028 and U+2029 anywhere. next-intl's `getNormalizedPathname` matches
  // `^(prefixes)/(.*)` and `.` stops at a line terminator, so the rest of the path is dropped
  // (`/en/sign-in%E2%80%A8` was served as `/en/sign-in`, `/en/%E2%80%A8sign-in` as `/en`).
  const lineTerminatorCases: [string, string, string][] = [
    ["/en/sign-in%E2%80%A8", "en", "/en/sign-in%25E2%2580%25A8"],
    ["/en/sign-in%E2%80%A9", "en", "/en/sign-in%25E2%2580%25A9"],
    ["/en/sign-in%E2%80%A8%E2%80%A8", "en", "/en/sign-in%25E2%2580%25A8%25E2%2580%25A8"],
    ["/en/%E2%80%A8sign-in", "en", "/en/%25E2%2580%25A8sign-in"],
    ["/en/%E2%80%A8", "en", "/en/%25E2%2580%25A8"],
    ["/en/sign%E2%80%A8-in", "en", "/en/sign%25E2%2580%25A8-in"],
    ["/en/sign%E2%80%A9-in", "en", "/en/sign%25E2%2580%25A9-in"],
    ["/he/sign-in%E2%80%A8", "he", "/he/sign-in%25E2%2580%25A8"],
    ["/sign-in%E2%80%A8", "he", "/he/sign-in%25E2%2580%25A8"],
    ["/%E2%80%A8", "he", "/he/%25E2%2580%25A8"],
    ["/%E2%80%A9", "he", "/he/%25E2%2580%25A9"],
    ["/a%E2%80%A8/b", "he", "/he/a%25E2%2580%25A8/b"],
  ];

  it.each(lineTerminatorCases)(
    "rewrites the line-terminator path %s to the %s locale at %s",
    (pathname, locale, rewritten) => {
      expect(malformedPathRewrite(pathname)).toEqual({ locale, pathname: rewritten });
    },
  );

  const ownTables = [...trailingSpaceCases, ...lineTerminatorCases];

  it.each(ownTables)("keeps the rewrite of %s intact through the URL parser", (pathname) => {
    const result = malformedPathRewrite(pathname);
    const target = new URL(result!.pathname, "http://127.0.0.1:3000");
    expect(target.host).toBe("127.0.0.1:3000");
    expect(target.pathname).toBe(result!.pathname);
  });

  // T038: the language of the 404 follows next-intl: the first segment decoded with `decodeURI`, compared
  // without regard to case. The target still starts with the canonical `/<locale>/` and escapes every `%`.
  const localeSpellingCases: [string, string, string][] = [
    ["/%65n/sign-in%20", "en", "/en/%2565n/sign-in%2520"],
    ["/EN/sign-in%20", "en", "/en/EN/sign-in%2520"],
    ["/En/%ZZ", "en", "/en/En/%25ZZ"],
    ["/%65N/%00", "en", "/en/%2565N/%2500"],
    ["/EN/%E2%80%A8", "en", "/en/EN/%25E2%2580%25A8"],
    ["/HE/sign-in%20", "he", "/he/HE/sign-in%2520"],
    ["/%ZZ/sign-in%20", "he", "/he/%25ZZ/sign-in%2520"],
    ["/en%2Fsign-in%20", "he", "/he/en%252Fsign-in%2520"],
    ["/eng/sign-in%20", "he", "/he/eng/sign-in%2520"],
    ["/%2565n/sign-in%20", "he", "/he/%252565n/sign-in%2520"],
    ["/sign-in%20", "he", "/he/sign-in%2520"],
  ];

  it.each(localeSpellingCases)(
    "picks the language of %s the way next-intl does: %s, at %s",
    (pathname, locale, rewritten) => {
      expect(malformedPathRewrite(pathname)).toEqual({ locale, pathname: rewritten });
    },
  );

  it.each(localeSpellingCases)("does not rewrite the rewrite target of %s again", (pathname) => {
    const result = malformedPathRewrite(pathname);
    expect(result!.pathname.startsWith(`/${result!.locale}/`)).toBe(true);
    expect(malformedPathRewrite(result!.pathname)).toBeNull();
  });

  it.each(["/en%2Fsign-in", "/%2565n/sign-in", "/eng/sign-in"])(
    "returns null for %s: not malformed, only not English",
    (pathname) => {
      expect(malformedPathRewrite(pathname)).toBeNull();
    },
  );

  // The proxy may run twice on one request: the rewrite target is not malformed itself.
  it.each([...ownTables, ...controlCases, ...undecodableCases])(
    "does not rewrite the rewrite target of %s again",
    (pathname) => {
      const result = malformedPathRewrite(pathname);
      expect(result).not.toBeNull();
      expect(malformedPathRewrite(result!.pathname)).toBeNull();
    },
  );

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
    "/%E2%80%8F",
    "/en/",
    // A space that is not at the end of the path, and whitespace nothing strips (T024).
    "/a%20b",
    "/%20en",
    "/en/%20sign-in",
    "/en/sign-in%20/x",
    "/en/sign-in%C2%A0",
    "/en/sign-in%E3%80%80",
    "/en/sign-in%EF%BB%BF",
    "/en/sign-in%2520",
    "/en/%2Fsign-in",
    "/en%2Fsign-in",
    "/en/sign-in%2F",
    "/en/sign-in%5C",
    "/%D7%90%20%D7%91",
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

// T092 D4: the proxy does not refresh the session on the recovery callback. The check is on the raw
// path: a spelling it misses only brings the refresh back, which is the safe direction.
describe("isRecoveryCallbackPath", () => {
  it.each(["/auth/recovery", "/en/auth/recovery", "/he/auth/recovery"])(
    "is true for %s",
    (path) => {
      expect(isRecoveryCallbackPath(path)).toBe(true);
    },
  );

  it.each([
    "/",
    "/auth",
    "/auth/recovery-x",
    "/auth/recovery/",
    "/auth/recovery/x",
    "/en/auth/recoveryx",
    "/xx/auth/recovery",
    "/en/en/auth/recovery",
    "/reset-password",
    "/forgot-password",
    "/en/forgot-password",
    "/%61uth/recovery",
    "/Auth/recovery",
    "/en/auth/Recovery",
    "/account/auth/recovery",
  ])("is false for %s", (path) => {
    expect(isRecoveryCallbackPath(path)).toBe(false);
  });
});

// T215: the same rule for the Google callback, exact and on the raw path.
describe("isGoogleCallbackPath", () => {
  it.each([
    "/auth/google",
    "/en/auth/google",
    "/he/auth/google",
    // T303: the calendar's callback, the same branch.
    "/auth/google-calendar",
    "/en/auth/google-calendar",
    "/he/auth/google-calendar",
  ])("is true for %s", (path) => {
    expect(isGoogleCallbackPath(path)).toBe(true);
  });

  it.each([
    "/",
    "/auth",
    "/auth/googlex",
    "/auth/google/",
    "/auth/google/x",
    "/auth/google-calendarx",
    "/auth/google-calendar/",
    "/auth/google-",
    "/xx/auth/google",
    "/en/en/auth/google",
    "/auth/recovery",
    "/%61uth/google",
    "/Auth/google",
    "/en/auth/Google",
    "/account/auth/google",
  ])("is false for %s", (path) => {
    expect(isGoogleCallbackPath(path)).toBe(false);
  });
});

// T038: the language of the proxy's own 404s, from the raw path, the way next-intl reads it.
describe("localeFromRawPath", () => {
  it.each([
    ["/en", "en"],
    ["/en/x.json", "en"],
    ["/EN/x.json", "en"],
    ["/%65n/x.json", "en"],
    ["/%65N/x.json", "en"],
    ["/he/x.json", "he"],
    ["/HE/x.json", "he"],
    ["/x.json", "he"],
    ["/", "he"],
    ["/en%2Fx.json", "he"],
    ["/%2565n/x.json", "he"],
    ["/eng/x.json", "he"],
    ["/%ZZ/x.json", "he"],
  ] as const)("%s is %s", (pathname, locale) => {
    expect(localeFromRawPath(pathname)).toBe(locale);
  });
});
