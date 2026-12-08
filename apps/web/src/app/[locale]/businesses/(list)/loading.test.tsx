import { describe, expect, it } from "vitest";
import { catalogues, html } from "../../../../test-support/businesses";
import Loading from "./loading";

describe.each(["he", "en"] as const)("businesses loading state in %s", (locale) => {
  const out = html(locale, <Loading />);

  it("says Loading.label in a status line, for screen readers", () => {
    expect(out).toContain(
      `<p role="status" class="sr-only">${catalogues[locale].Loading.label}</p>`,
    );
    expect(out).toMatch(/^<main aria-busy="true">/);
  });

  // T218: the shape of the page, hidden from assistive technology: the header and three rows.
  it("draws skeletons of the header and of three rows, all hidden", () => {
    const skeletons = [...out.matchAll(/<div data-slot="skeleton" aria-hidden="true"/g)];
    expect(skeletons).toHaveLength(3 + 3 * 4);
    expect(out.match(/\bmin-h-16\b/g)).toHaveLength(3);
    expect(out).not.toMatch(/<(a|button)\b/);
  });
});
