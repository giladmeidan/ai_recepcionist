import { readFileSync } from "node:fs";
import { join } from "node:path";
import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import en from "../../messages/en.json";
import he from "../../messages/he.json";

// The language switch reads the pathname and the query.
vi.mock("next/navigation", async (original) =>
  (await import("../test-support/navigation")).withNavigation(await original()),
);

import { AuthFrame } from "./auth-frame";

const catalogues = { he, en } as const;
const draw = (locale: "he" | "en") =>
  renderToStaticMarkup(
    <NextIntlClientProvider locale={locale} messages={catalogues[locale]} timeZone="Asia/Jerusalem">
      <AuthFrame>
        <main>
          <h1>PANEL TITLE</h1>
        </main>
      </AuthFrame>
    </NextIntlClientProvider>,
  );
const classesOf = (tag: string) => /class="([^"]*)"/.exec(tag)![1]!.split(" ");

describe.each(["he", "en"] as const)("AuthFrame in %s", (locale) => {
  const m = catalogues[locale];
  const other = locale === "he" ? "en" : "he";
  const out = draw(locale);

  it("has the page's one main and one h1, both from the page inside it", () => {
    expect(out.match(/<main\b/g)).toEqual(["<main"]);
    expect(out.match(/<h[1-6]\b/g)).toEqual(["<h1"]);
  });

  it("puts the logo (never mirrored) at the start and the language switch at the end of its header", () => {
    const header = /<header\b.*?<\/header>/s.exec(out)![0];
    expect(header).toContain(`>${m.Header.productName}</span>`);
    expect(header).toMatch(new RegExp(`<a [^>]*hrefLang="${other}"`));
    expect(header.indexOf(m.Header.productName)).toBeLessThan(header.indexOf("hrefLang"));
    expect(header).not.toMatch(/<span lang="en"[^>]*class="[^"]*(?:scale-x|rtl:)/);
    expect(out.indexOf("</header>")).toBeLessThan(out.indexOf("<main"));
  });

  it("puts the panel before the editorial in the markup, and the editorial in the start column from lg", () => {
    const panel = /<div data-slot="card" class="([^"]*)"><main>/.exec(out)!;
    expect(panel[1]!.split(" ")).toEqual(
      expect.arrayContaining([
        "rounded-panel",
        "shadow-lg",
        "max-w-120",
        "w-full",
        "lg:col-start-2",
        "lg:row-start-1",
      ]),
    );
    const headline = out.indexOf(m.AuthEditorial.headline);
    expect(out.indexOf("PANEL TITLE")).toBeLessThan(headline);
    const editorial = new RegExp(
      `<div class="([^"]*)"><p class="[^"]*">${m.AuthEditorial.headline}`,
    ).exec(out)!;
    expect(editorial[1]!.split(" ")).toEqual(
      expect.arrayContaining(["lg:col-start-1", "lg:row-start-1", "text-center", "lg:text-start"]),
    );
  });

  it("draws the headline as a paragraph: display from lg, the h1 step below it, the second line in cobalt", () => {
    const headline = new RegExp(
      `<p class="([^"]*)">${m.AuthEditorial.headline}<span class="([^"]*)">${m.AuthEditorial.headlineAccent}</span></p>`,
    ).exec(out)!;
    expect(headline[1]!.split(" ")).toEqual(expect.arrayContaining(["text-h1", "lg:text-display"]));
    expect(headline[2]!.split(" ")).toEqual(expect.arrayContaining(["block", "text-brand"]));
    const description = m.AuthEditorial.description.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    expect(out).toMatch(
      new RegExp(`<p class="[^"]*\\btext-muted-foreground\\b[^"]*">${description}</p>`),
    );
    // The short cobalt rule under it, decorative, from lg only.
    expect(out).toMatch(
      /<div aria-hidden="true" class="[^"]*\bw-12\b[^"]*\bbg-brand\b[^"]*\bmax-lg:hidden\b[^"]*"><\/div>/,
    );
  });

  it("is one column below lg, two from lg and three (the drawing's) from xl, and never scrolls sideways", () => {
    const grid = /<div class="([^"]*\bgrid\b[^"]*)">/.exec(out)!;
    expect(classesOf(grid[0])).toEqual(
      expect.arrayContaining([
        "lg:grid-cols-[minmax(0,1fr)_minmax(0,30rem)]",
        "xl:grid-cols-[28rem_30rem_minmax(0,1fr)]",
        "xl:max-w-360",
      ]),
    );
    expect(classesOf(/<div class="[^"]*">/.exec(out)![0])).toEqual(
      expect.arrayContaining(["relative", "isolate", "overflow-x-clip", "bg-background"]),
    );
  });

  it("draws the ground, the glass building at the end edge and the arc at the bottom start: behind, decorative, mirrored in RTL, in theme colours", () => {
    const drawings = [
      ...out.matchAll(/<div aria-hidden="true" class="([^"]*)"><svg\b.*?<\/svg><\/div>/gs),
    ];
    expect(drawings).toHaveLength(2);
    const [tower, arc] = drawings.map((match) => ({ box: match[1]!.split(" "), svg: match[0] }));
    expect(tower!.box).toEqual(
      expect.arrayContaining([
        "pointer-events-none",
        "absolute",
        "end-0",
        "-z-10",
        "max-xl:hidden",
      ]),
    );
    expect(tower!.svg).toContain('preserveAspectRatio="xMinYMid slice"');
    expect(arc!.box).toEqual(
      expect.arrayContaining([
        "pointer-events-none",
        "absolute",
        "bottom-0",
        "start-0",
        "-z-10",
        "max-xl:hidden",
      ]),
    );
    // The mullions are cut by the glass's outline (a clip shape paints nothing).
    expect(tower!.svg).toMatch(/<clipPath id="auth-frame-glass">/);
    expect([...tower!.svg.matchAll(/<g clip-path="url\(#auth-frame-glass\)"/g)]).toHaveLength(1);
    for (const { svg: drawn } of [tower!, arc!]) {
      expect(drawn).toMatch(/<svg [^>]*class="[^"]*\brtl:-scale-x-100\b/);
      expect(drawn).not.toMatch(/#[0-9a-f]{3,8}\b|<image/i);
      // Every gradient stop is a theme colour (a token, or tokens mixed), never a literal.
      const stops = [...drawn.matchAll(/<stop [^>]*style="stop-color:([^;"]*)/g)];
      expect(stops.length).toBeGreaterThan(0);
      for (const stop of stops)
        expect(stop[1]).toMatch(/^(?:var\(--[\w-]+\)|color-mix\(.*var\(--)/);
      // Every painted shape takes its colour from a token class or one of those gradients.
      const svg = drawn.replace(/<defs>.*?<\/defs>/s, "");
      const groups = [...svg.matchAll(/<g [^>]*>.*?<\/g>/gs)].map((group) => group[0]);
      for (const group of groups) expect(group).toMatch(/^<g [^>]*class="[^"]*\bstroke-/);
      const loose = groups.reduce((rest, group) => rest.replace(group, ""), svg);
      const paths = [...loose.matchAll(/<path [^>]*>/g)];
      expect(paths.length).toBeGreaterThan(0);
      for (const shape of paths)
        expect(shape[0]).toMatch(/fill="url\(#auth-frame-[\w-]+\)"|class="[^"]*\bfill-/);
    }
    // The ground: a wash in theme colours behind everything, flipped in RTL.
    const ground =
      /<div aria-hidden="true" class="([^"]*)" style="background-image:([^"]*)"><\/div>/.exec(out)!;
    expect(ground[1]!.split(" ")).toEqual(
      expect.arrayContaining([
        "pointer-events-none",
        "absolute",
        "inset-0",
        "-z-20",
        "rtl:-scale-x-100",
      ]),
    );
    expect(ground[2]).toContain("var(--accent)");
    expect(ground[2]).not.toMatch(/#[0-9a-f]{3,8}\b|url\(/i);
    expect(out.indexOf("<svg")).toBeLessThan(out.indexOf("<header"));
  });
});

// T217: the signed-out pages are drawn in this frame, not the header: the four layouts, and the reset
// page itself in both its branches (no layout is allowed there). `frames.test.ts` holds that each page
// has exactly one frame; this holds which one.
describe("the signed-out pages", () => {
  const app = join(import.meta.dirname, "..", "app", "[locale]");
  const source = (file: string) =>
    readFileSync(join(app, file), "utf8").replace(/\/\*[\s\S]*?\*\/|\/\/.*$/gm, "");

  it.each(["sign-in", "sign-up", "forgot-password", "(shell)"])("%s/layout.tsx uses it", (dir) => {
    const layout = source(join(dir, "layout.tsx"));
    expect(layout).toMatch(/<AuthFrame>\{children\}<\/AuthFrame>/);
    expect(layout).not.toMatch(/<HeaderFrame\b/);
  });

  it("reset-password/page.tsx uses it in both branches", () => {
    const page = source(join("reset-password", "page.tsx"));
    expect(page.match(/<AuthFrame>/g)).toHaveLength(2);
    expect(page).not.toMatch(/<HeaderFrame\b/);
  });
});
