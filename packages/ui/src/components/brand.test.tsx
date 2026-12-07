import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { BrandLogo, BrandMark } from "./brand";

const facets = (html: string) => [...html.matchAll(/<path [^>]*class="([^"]*)"/g)].map((m) => m[1]);

describe("BrandMark", () => {
  it("is a decorative 24 px svg: the light cobalt step, then the navy and the cobalt facets, by token classes", () => {
    const html = renderToStaticMarkup(<BrandMark />);
    expect(html).toMatch(/^<svg /);
    expect(html).toContain('aria-hidden="true"');
    expect(html).toContain('focusable="false"');
    expect(html).toContain('width="24"');
    expect(html).toContain('height="24"');
    expect(html).toContain('viewBox="0 0 32 32"');
    expect(facets(html)).toEqual([
      "fill-brand-light stroke-brand-light",
      "fill-primary stroke-primary",
      "fill-brand stroke-brand",
    ]);
  });

  it("is one mark: the step spans the gap, the navy facet's lower edge and the cobalt facet's upper edge", () => {
    // The step's corners sit on the slanted inner edges of the two facets (0.85 across per unit down),
    // so the three shapes meet with no gap between them.
    const html = renderToStaticMarkup(<BrandMark />);
    const d = [...html.matchAll(/<path d="([^"]*)"/g)].map((m) => m[1]);
    expect(d).toEqual([
      "M13.41 14.25H21.41L18.44 17.75H10.44z",
      "M13.5 6.5H20L8.1 20.5H4.6q-3 0-1.06-2.29z",
      "M23.75 11.5H27.25q3 0 1.06 2.29L18.35 25.5H11.85z",
    ]);
    const navyEdge = (y: number) => 20 - 0.85 * (y - 6.5);
    const cobaltEdge = (y: number) => 23.75 - 0.85 * (y - 11.5);
    expect([navyEdge(14.25), cobaltEdge(14.25)]).toEqual(
      [13.41, 21.41].map((x) => expect.closeTo(x, 1)),
    );
    expect([navyEdge(17.75), cobaltEdge(17.75)]).toEqual(
      [10.44, 18.44].map((x) => expect.closeTo(x, 1)),
    );
  });

  it("on a dark surface draws the facets in white and the light cobalt, the step in cobalt", () => {
    const html = renderToStaticMarkup(<BrandMark tone="dark" />);
    expect(facets(html)).toEqual([
      "fill-brand stroke-brand",
      "fill-primary-foreground stroke-primary-foreground",
      "fill-brand-light stroke-brand-light",
    ]);
  });

  it("takes a size and a class", () => {
    const html = renderToStaticMarkup(<BrandMark size={40} className="ms-2" />);
    expect(html).toContain('width="40"');
    expect(html).toContain('height="40"');
    expect(html).toMatch(/<svg [^>]*class="[^"]*\bms-2\b/);
  });

  it("is never mirrored: no transform, no rtl: class, no hex colour", () => {
    const html = renderToStaticMarkup(<BrandMark />);
    expect(html).not.toMatch(/transform|scale-x|rtl:|-scale/);
    expect(html).not.toMatch(/#[0-9a-f]{3,8}\b/i);
  });
});

describe("BrandLogo", () => {
  it("is the mark and the name passed in, the name in English, weight 600, tight", () => {
    const html = renderToStaticMarkup(<BrandLogo name="AI Business OS" />);
    expect(html).toMatch(/^<span [^>]*class="[^"]*\binline-flex\b[^"]*\bitems-center\b/);
    // One left-to-right unit: the mark stays left of the name on a Hebrew page (the mockup).
    expect(html).toMatch(/^<span dir="ltr" /);
    expect(html.indexOf("<svg")).toBeLessThan(html.indexOf("AI Business OS"));
    expect(html).toContain(
      '<span lang="en" class="text-base font-semibold tracking-tight text-foreground">AI Business OS</span>',
    );
  });

  it("passes the dark tone to the mark and the name", () => {
    const html = renderToStaticMarkup(<BrandLogo name="AI Business OS" tone="dark" />);
    expect(facets(html)).toEqual([
      "fill-brand stroke-brand",
      "fill-primary-foreground stroke-primary-foreground",
      "fill-brand-light stroke-brand-light",
    ]);
    expect(html).toContain(
      'class="text-base font-semibold tracking-tight text-primary-foreground"',
    );
  });

  it("has no text of its own and passes a class to the wrapper", () => {
    const html = renderToStaticMarkup(<BrandLogo name="" className="gap-3" />);
    expect(html.replace(/<[^>]+>/g, "")).toBe("");
    expect(html).toMatch(/^<span [^>]*class="[^"]*\bgap-3\b/);
    expect(html).not.toMatch(/\bgap-2\.5\b/);
  });
});
