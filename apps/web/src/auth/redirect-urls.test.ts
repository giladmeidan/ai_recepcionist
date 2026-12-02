import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// The recovery link comes back to the web's own origin (`<origin>/auth/recovery?sb_flow_id=<id>`).
// Auth accepts a redirect when it is on a loopback host (its own rule, no entry needed), matches
// `site_url`, or matches `auth.additional_redirect_urls`. `localhost` is not loopback to that rule,
// so it needs an entry. gotrue compiles the entries as globs with only `.` and `/` as separators,
// so a `*` before the first `/` of the URL also matches userinfo (`http://localhost:1@evil/x`
// matches `http://localhost:*/**`) and lets an attacker pick the host that gets the code.
// `supabase/config.jsonc` is read only here, never changed.
describe("auth.additional_redirect_urls in supabase/config.jsonc", () => {
  const config = readFileSync(
    new URL("../../../../supabase/config.jsonc", import.meta.url),
    "utf8",
  );
  const list = /^\s*"additional_redirect_urls"\s*:\s*(\[[^\]]*\])/m.exec(config)?.[1];

  it("is exactly the web's localhost origin, with a wildcard only in the path", () => {
    expect(list, "additional_redirect_urls not found in supabase/config.jsonc").toBeDefined();
    expect(JSON.parse(list!)).toEqual(["http://localhost:3000/**"]);
  });

  it("has no https entry (the local web is served over http)", () => {
    expect(JSON.parse(list!).filter((url: string) => url.startsWith("https://"))).toEqual([]);
  });

  it("has no glob metacharacter before the first / after scheme:// (userinfo would match)", () => {
    const entries: string[] = JSON.parse(list!);
    expect(entries.length).toBeGreaterThan(0);
    for (const entry of entries) {
      const afterScheme = entry.slice(entry.indexOf("://") + 3);
      const authority = afterScheme.split("/")[0]!;
      expect(authority, entry).not.toMatch(/[*?[{]/);
    }
  });

  it("has no 127.0.0.1 entry (Auth's loopback rule already accepts it)", () => {
    expect(JSON.parse(list!).filter((url: string) => url.includes("127.0.0.1"))).toEqual([]);
  });

  it("leaves site_url alone", () => {
    expect(/^\s*"site_url"\s*:\s*"http:\/\/127\.0\.0\.1:3000"/m.test(config)).toBe(true);
  });

  it("explains why in a comment above the list (userinfo, separators, T029)", () => {
    const comment = config
      .slice(0, config.indexOf('"additional_redirect_urls"'))
      .split("\n")
      .slice(-12)
      .join("\n");
    for (const word of ["userinfo", "separators", "T029", "loopback"]) {
      expect(comment, word).toContain(word);
    }
  });
});
