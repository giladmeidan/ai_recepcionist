// The banner of the "מוח עסקי" pages (T363): never published, changes waiting, nothing waiting, and a publish view
// that could not be read.
import { describe, expect, it } from "vitest";
import type { PublishView } from "../api/snapshots";
import { catalogues, esc, html, ID } from "../test-support/businesses";
import { DraftBanner } from "./draft-banner";

const LIVE = { version: 7, created_at: "2026-12-03T10:00:00Z" };
const view = (rows: object[], unchanged = false) =>
  ({ live: { version: 7 }, unchanged, changes: { rows } }) as unknown as PublishView;

describe.each(["he", "en"] as const)("the draft banner in %s", (locale) => {
  const m = catalogues[locale].Details;
  const at = `href="${locale === "he" ? "" : "/en"}/businesses/${ID}/publish"`;
  const draw = (live: typeof LIVE | null, read: PublishView | null) =>
    html(locale, <DraftBanner businessId={ID} live={live} view={read} />);

  it("never published: the warning, with the way to publishing", () => {
    for (const read of [null, { live: null, unchanged: false, changes: null } as PublishView]) {
      const out = draw(null, read);
      expect(out).toContain('data-tone="warning"');
      expect(out).toContain(esc(m.draftNever));
      expect(out).toContain(at);
      expect(out).toContain(`>${esc(m.draftLink)}</a>`);
    }
  });

  it("changes wait: a warning with the live version's number and the way to what waits", () => {
    const out = draw(LIVE, view([{}]));
    expect(out).toContain('data-tone="warning"');
    expect(out).toContain(esc(m.draftWaiting.replace("{version}", "7")));
    expect(out).toContain(at);
    expect(out).toContain(`>${esc(m.draftLink)}</a>`);
  });

  it("nothing waits: no banner", () => {
    expect(draw(LIVE, view([]))).toBe("");
    expect(draw(LIVE, view([{}], true))).toBe("");
  });

  it("the publish view could not be read: a neutral sentence that claims no waiting change", () => {
    const out = draw(LIVE, null);
    expect(out).toContain('data-tone="info"');
    expect(out).toContain(esc(m.draftLive.replace("{version}", "7")));
    expect(out).not.toContain(esc(m.draftWaiting.split(".")[0]!));
    expect(out).not.toContain("<a ");
  });
});
