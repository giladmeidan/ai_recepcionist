import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// The recovery link comes back to the web's own origin (`<origin>/auth/recovery?sb_flow_id=<id>`).
// Auth accepts a redirect when it matches `auth.additional_redirect_urls`, so the list must name the
// local origins the web is opened on: `127.0.0.1` and `localhost`, any port. `supabase/config.jsonc`
// is read only here, never changed.
describe("auth.additional_redirect_urls in supabase/config.jsonc", () => {
  const config = readFileSync(
    new URL("../../../../supabase/config.jsonc", import.meta.url),
    "utf8",
  );
  const list = /^\s*"additional_redirect_urls"\s*:\s*(\[[^\]]*\])/m.exec(config)?.[1];

  it("is the two local origins, any port, any path", () => {
    expect(list, "additional_redirect_urls not found in supabase/config.jsonc").toBeDefined();
    expect(JSON.parse(list!)).toEqual(["http://127.0.0.1:*/**", "http://localhost:*/**"]);
  });

  it("has no https entry (the local web is served over http)", () => {
    expect(JSON.parse(list!).filter((url: string) => url.startsWith("https://"))).toEqual([]);
  });

  it("leaves site_url alone", () => {
    expect(/^\s*"site_url"\s*:\s*"http:\/\/127\.0\.0\.1:3000"/m.test(config)).toBe(true);
  });
});
