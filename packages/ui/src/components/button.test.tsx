import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Button, buttonVariants } from "./button";

const VARIANTS = [
  "default",
  "primary",
  "secondary",
  "outline",
  "ghost",
  "destructive",
  "link",
] as const;
const SIZES = ["default", "sm", "icon"] as const;

describe("Button", () => {
  it("renders its children inside a button element", () => {
    const html = renderToStaticMarkup(<Button>Save</Button>);
    expect(html).toContain("<button");
    expect(html).toContain(">Save</button>");
    expect(html).not.toContain('aria-busy="');
  });

  it("is the primary action by default: 44 px at every width, 10 px radius, weight 500, solid navy, white text", () => {
    const classes = buttonVariants().split(" ");
    expect(classes).toEqual(
      expect.arrayContaining([
        "h-11",
        "rounded-lg",
        "font-medium",
        "bg-primary",
        "text-primary-foreground",
        "border-primary",
        "shadow-xs",
        "hover:bg-primary-hover",
        "active:bg-primary-active",
        "disabled:opacity-50",
      ]),
    );
    expect(classes.join(" ")).not.toMatch(/\bsm:h-|font-bold/);
  });

  it("has `primary` as another name for the default", () => {
    expect(buttonVariants({ variant: "primary" })).toBe(buttonVariants({ variant: "default" }));
    expect(renderToStaticMarkup(<Button variant="primary">x</Button>)).toContain(
      'data-variant="primary"',
    );
  });

  it("applies the variant classes", () => {
    const html = renderToStaticMarkup(<Button variant="secondary">Save</Button>);
    expect(html).toContain('data-variant="secondary"');
    expect(html).toContain("bg-card");
    expect(html).toContain("border-border");
    expect(html).toContain("hover:bg-secondary");
  });

  it("maps the other variants to the design: destructive is red text, never white on solid red; link is cobalt", () => {
    expect(buttonVariants({ variant: "outline" })).toContain("bg-transparent");
    expect(buttonVariants({ variant: "outline" })).toContain("border-border");
    expect(buttonVariants({ variant: "ghost" })).toContain("text-muted-foreground");
    expect(buttonVariants({ variant: "ghost" })).toContain("border-transparent");
    const destructive = buttonVariants({ variant: "destructive" });
    expect(destructive).toContain("text-destructive");
    expect(destructive).toContain("hover:bg-destructive-soft");
    expect(destructive).not.toMatch(/(^|\s)bg-destructive(\s|$)|text-primary-foreground/);
    const link = buttonVariants({ variant: "link" });
    expect(link).toContain("text-brand");
    expect(link).toContain("hover:text-brand-hover");
    expect(link).toContain("hover:underline");
  });

  it("has a 32 px small size with a 44 px tap area, and a 44 px square icon size, at every width", () => {
    const sm = buttonVariants({ size: "sm" });
    expect(sm).toContain("h-8");
    expect(sm).toContain("after:-inset-y-1.5");
    expect(sm).toContain("after:inset-x-0");
    expect(buttonVariants({ size: "icon" })).toContain("size-11");
    expect(buttonVariants({ size: "icon" })).not.toMatch(/\bsm:size-/);
  });

  it("never removes or fakes the focus ring: the global :focus-visible rule draws it", () => {
    for (const variant of VARIANTS) {
      for (const size of SIZES) {
        const classes = buttonVariants({ variant, size });
        expect(classes, `${variant}/${size}`).not.toContain("outline-none");
        expect(classes, `${variant}/${size}`).not.toContain("outline-hidden");
        expect(classes, `${variant}/${size}`).not.toMatch(/(^|[\s:])ring-|focus-visible:ring/);
      }
    }
  });

  it("lists the properties it transitions, so the focus outline does not fade in from the text colour", () => {
    expect(buttonVariants()).toContain("transition-[color,background-color,border-color]");
    expect(buttonVariants()).not.toMatch(/transition-(colors|all)/);
  });

  it("while loading: disabled, aria-busy, a spinner that stops under reduced motion, the label kept but transparent", () => {
    const html = renderToStaticMarkup(<Button loading>Save</Button>);
    expect(html).toMatch(/^<button [^>]*aria-busy="true"/);
    expect(html).toMatch(/^<button [^>]*disabled=""/);
    expect(html).toContain(
      '<span class="inline-flex items-center gap-[inherit] opacity-0">Save</span>',
    );
    expect(html).toMatch(/<svg aria-hidden="true"[^>]*class="size-4 motion-safe:animate-spin"/);
    expect(html).not.toMatch(/(^|\s)animate-spin/);
    // A busy button keeps its full colour (the spinner says it is working), not the disabled fade.
    expect(buttonVariants()).toContain("aria-busy:opacity-100");
    expect(html).toMatch(/class="[^"]*\brelative\b/);
  });

  it("with asChild passes its look to the child and has no spinner", () => {
    const html = renderToStaticMarkup(
      <Button asChild variant="secondary" loading>
        <a href="/x">Go</a>
      </Button>,
    );
    expect(html).toMatch(/^<a /);
    expect(html).toContain('aria-busy="true"');
    expect(html).toContain('href="/x"');
    expect(html).toContain("bg-card");
    expect(html).not.toContain("<svg");
  });

  it("an icon-only button must be named", () => {
    const html = renderToStaticMarkup(
      <Button size="icon" aria-label="Close">
        <svg />
      </Button>,
    );
    expect(html).toContain('aria-label="Close"');
    // @ts-expect-error size="icon" needs aria-label or aria-labelledby
    renderToStaticMarkup(<Button size="icon" />);
    renderToStaticMarkup(<Button size="icon" aria-labelledby="t" />);
  });

  it("no longer has the sizes nothing uses", () => {
    // @ts-expect-error "lg" was removed from the sizes
    buttonVariants({ size: "lg" });
    // @ts-expect-error "xs" was removed from the sizes
    buttonVariants({ size: "xs" });
    // @ts-expect-error "icon-sm" was removed from the sizes
    buttonVariants({ size: "icon-sm" });
    expect(buttonVariants({ size: "default" })).not.toContain("rounded-[min(");
  });
});
