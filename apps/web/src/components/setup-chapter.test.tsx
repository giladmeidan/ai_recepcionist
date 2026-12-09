import { describe, expect, it } from "vitest";
import { catalogues, esc, html } from "../test-support/businesses";
import { RecapLine } from "./setup-chapter";

// The recap line of a chapter the owner is out of (T224): folded it is a line and a button; unfolded it holds the
// chapter's turns, which the screen draws read-only. What is inside is the screen's (`setup-screen.test.tsx`).
describe.each(["he", "en"] as const)("a recap line in %s", (locale) => {
  const r = catalogues[locale].Setup.chapters;
  const draw = (over: { open?: boolean; canOpen?: boolean } = {}) =>
    html(
      locale,
      <RecapLine
        chapter="hours"
        summary="✓ 5"
        canOpen={over.canOpen ?? true}
        open={over.open ?? false}
        onToggle={() => undefined}
      >
        <li>תשובה</li>
      </RecapLine>,
    );

  it("folded: the name and its summary, and a button that names the chapter and says it is closed", () => {
    const out = draw();
    expect(out).toContain(esc(r.name.hours));
    expect(out).toContain("✓ 5");
    expect(out).toMatch(/<button[^>]*aria-expanded="false"/);
    expect(out).toContain(esc(r.recap.open));
    expect(out).toContain(`<span class="sr-only"> ${esc(r.name.hours)}</span>`);
    expect(out).not.toContain("תשובה");
  });

  it("unfolded: its turns in a list the button controls, and the button says to close it", () => {
    const out = draw({ open: true });
    const controls = /aria-controls="([^"]+)"/.exec(out)![1];
    expect(out).toContain(`<ol id="${controls}"`);
    expect(out).toContain("<li>תשובה</li>");
    expect(out).toMatch(/aria-expanded="true"/);
    expect(out).toContain(esc(r.recap.close));
  });

  it("with nothing said in the chapter there is nothing to open", () => {
    expect(draw({ canOpen: false })).not.toContain("<button");
  });
});
