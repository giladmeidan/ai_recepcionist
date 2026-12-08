import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { AuthFrame } from "./auth-frame";

const draw = (props: Partial<React.ComponentProps<typeof AuthFrame>> = {}) =>
  renderToStaticMarkup(
    <AuthFrame
      productName="PRODUCT"
      headline="HEADLINE"
      headlineAccent="ACCENT"
      description="DESCRIPTION"
      headerEnd={<a href="/en">SWITCH</a>}
      {...props}
    >
      <main>
        <h1>PANEL TITLE</h1>
      </main>
    </AuthFrame>,
  );
const classesOf = (tag: string) => /class="([^"]*)"/.exec(tag)![1]!.split(" ");

describe("AuthFrame", () => {
  const out = draw();

  it("has no text of its own: every word on it came in as a prop", () => {
    const text = out
      .replace(/<[^>]*>/g, " ")
      .split(/\s+/)
      .filter(Boolean);
    expect(text).toEqual([
      "PRODUCT",
      "SWITCH",
      "HEADLINE",
      "ACCENT",
      "DESCRIPTION",
      "PANEL",
      "TITLE",
    ]);
  });

  it("puts the logo (never mirrored) and the header's end at the top, before the columns", () => {
    const header = /<header\b.*?<\/header>/s.exec(out)![0];
    expect(header).toContain('<span lang="en" class="text-base font-semibold');
    expect(header).toContain(">PRODUCT</span>");
    expect(header.indexOf("PRODUCT")).toBeLessThan(header.indexOf("SWITCH"));
    expect(header).not.toMatch(/scale-x|rtl:/);
    expect(out.indexOf("</header>")).toBeLessThan(out.indexOf("HEADLINE"));
  });

  it("draws the headline as the display text, not a heading: the page in the panel has the h1", () => {
    expect(out.match(/<h[1-6]\b/g)).toEqual(["<h1"]);
    const headline = /<p class="([^"]*)">HEADLINE<span class="([^"]*)">ACCENT<\/span><\/p>/.exec(
      out,
    )!;
    expect(headline[1]!.split(" ")).toContain("text-display");
    expect(headline[2]!.split(" ")).toEqual(expect.arrayContaining(["block", "text-brand"]));
    expect(out).toMatch(/<p class="[^"]*\btext-muted-foreground\b[^"]*">DESCRIPTION<\/p>/);
    // The short cobalt rule under it, decorative.
    expect(out).toMatch(
      /<div aria-hidden="true" class="[^"]*\bw-12\b[^"]*\bbg-brand\b[^"]*"><\/div>/,
    );
  });

  it("leaves out the second line and the description when they are not given", () => {
    const bare = draw({ headlineAccent: undefined, description: undefined });
    expect(bare).toMatch(/<p class="[^"]*">HEADLINE<\/p>/);
    expect(bare).not.toContain("text-brand");
    expect(bare).not.toContain("DESCRIPTION");
  });

  it("holds the page in the kit's raised panel, at most 480 px, after the editorial column", () => {
    const panel =
      /<div data-slot="card" class="([^"]*)"><main><h1>PANEL TITLE<\/h1><\/main><\/div>/.exec(out)!;
    expect(panel[1]!.split(" ")).toEqual(
      expect.arrayContaining(["rounded-panel", "shadow-lg", "max-w-120", "w-full"]),
    );
    expect(out.indexOf("DESCRIPTION")).toBeLessThan(out.indexOf('data-slot="card"'));
  });

  it("is two columns from lg and one below it, where the editorial text is not shown", () => {
    const grid = /<div class="([^"]*\bgrid\b[^"]*)">/.exec(out)!;
    expect(classesOf(grid[0])).toContain("lg:grid-cols-[minmax(0,1fr)_minmax(0,30rem)]");
    const editorial = /<div class="([^"]*)"><p class="[^"]*">HEADLINE/.exec(out)!;
    expect(editorial[1]!.split(" ")).toContain("max-lg:hidden");
    // The frame clips sideways, so the drawing can never make a phone scroll.
    expect(classesOf(/<div class="[^"]*">/.exec(out)![0])).toEqual(
      expect.arrayContaining(["relative", "isolate", "overflow-x-clip", "bg-background"]),
    );
  });

  it("draws the building at the end edge, behind the content, decorative, mirrored in RTL, in token colours", () => {
    const visual = /<div aria-hidden="true" class="([^"]*)"><svg\b.*?<\/svg><\/div>/s.exec(out)!;
    expect(visual[1]!.split(" ")).toEqual(
      expect.arrayContaining([
        "pointer-events-none",
        "absolute",
        "end-0",
        "-z-10",
        "max-xl:hidden",
      ]),
    );
    // Beside the panel, not behind it: from the end edge to 9rem past the content column's edge.
    expect(visual[1]!.split(" ")).toContain("w-[max(13rem,calc((100%_-_72rem)/2_+_9rem))]");
    // Every shape starts at the top edge (no box corner under the header), anchored at the panel side.
    expect(visual[0]).toContain('preserveAspectRatio="xMinYMid slice"');
    const fills = [...visual[0].matchAll(/<path d="([^"]*)" class="fill-(?!none)/g)].map(
      (m) => m[1]!,
    );
    expect(fills.length).toBe(3);
    for (const d of fills) expect(d).toMatch(/^M300 (?:0|40)[HC]/);
    expect(visual[0]).toMatch(/<svg [^>]*class="[^"]*\brtl:-scale-x-100\b/);
    expect(visual[0]).not.toMatch(/fill="#|stroke="#|Gradient|<image/i);
    // Every shape takes its colour from a token class, its own or its group's.
    const groups = [...visual[0].matchAll(/<g [^>]*>.*?<\/g>/gs)].map((group) => group[0]);
    for (const group of groups) expect(group).toMatch(/^<g [^>]*class="[^"]*\bstroke-/);
    const loose = groups.reduce((rest, group) => rest.replace(group, ""), visual[0]);
    const paths = [...loose.matchAll(/<path [^>]*>/g)];
    expect(paths.length).toBeGreaterThan(0);
    for (const shape of paths) expect(shape[0]).toMatch(/class="[^"]*\b(?:fill|stroke)-/);
    expect(out.indexOf("<svg")).toBeLessThan(out.indexOf("<header"));
  });
});
