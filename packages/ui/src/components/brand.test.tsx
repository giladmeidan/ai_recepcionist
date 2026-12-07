import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { BrandLogo, BrandMark } from "./brand";

const facets = (html: string) => [...html.matchAll(/<path [^>]*class="([^"]*)"/g)].map((m) => m[1]);

describe("BrandMark", () => {
  it("is a decorative 24 px svg of two facets, navy then cobalt, by token classes", () => {
    const html = renderToStaticMarkup(<BrandMark />);
    expect(html).toMatch(/^<svg /);
    expect(html).toContain('aria-hidden="true"');
    expect(html).toContain('focusable="false"');
    expect(html).toContain('width="24"');
    expect(html).toContain('height="24"');
    expect(html).toContain('viewBox="0 0 32 32"');
    expect(facets(html)).toEqual(["fill-primary stroke-primary", "fill-brand stroke-brand"]);
  });

  it("on a dark surface draws the facets in white and the light cobalt", () => {
    const html = renderToStaticMarkup(<BrandMark tone="dark" />);
    expect(facets(html)).toEqual([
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
    expect(html.indexOf("<svg")).toBeLessThan(html.indexOf("AI Business OS"));
    expect(html).toContain(
      '<span lang="en" class="text-base font-semibold tracking-tight text-foreground">AI Business OS</span>',
    );
  });

  it("passes the dark tone to the mark and the name", () => {
    const html = renderToStaticMarkup(<BrandLogo name="AI Business OS" tone="dark" />);
    expect(facets(html)).toEqual([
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
