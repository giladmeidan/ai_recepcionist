import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Button, buttonVariants } from "./button";

describe("Button", () => {
  it("renders its children inside a button element", () => {
    const html = renderToStaticMarkup(<Button>Save</Button>);
    expect(html).toContain("<button");
    expect(html).toContain(">Save</button>");
  });

  it("is the design's primary button by default: 44 px at every width, navy, hover in the hover navy", () => {
    const classes = buttonVariants();
    for (const expected of [
      "h-11",
      "bg-primary",
      "text-primary-foreground",
      "border-primary",
      "hover:bg-primary-hover",
    ]) {
      expect(classes).toContain(expected);
    }
    expect(classes).not.toMatch(/\bsm:h-/);
  });

  it("applies the variant classes", () => {
    const html = renderToStaticMarkup(<Button variant="secondary">Save</Button>);
    expect(html).toContain('data-variant="secondary"');
    expect(html).toContain("bg-card");
    expect(html).toContain("border-border");
  });

  it("maps the other variants to the design", () => {
    expect(buttonVariants({ variant: "outline" })).toContain("bg-transparent");
    expect(buttonVariants({ variant: "outline" })).toContain("border-border");
    expect(buttonVariants({ variant: "ghost" })).toContain("text-muted-foreground");
    expect(buttonVariants({ variant: "destructive" })).toContain("text-destructive");
    expect(buttonVariants({ variant: "link" })).toContain("text-primary");
    expect(buttonVariants({ variant: "link" })).toContain("hover:text-primary-hover");
  });

  it("exposes the same styles for non-button elements such as links", () => {
    expect(buttonVariants({ variant: "default" })).toContain("bg-primary");
  });

  it("has a 32 px small size and a 44 px square icon size, at every width", () => {
    expect(buttonVariants({ size: "sm" })).toContain("h-8");
    expect(buttonVariants({ size: "icon" })).toContain("size-11");
    expect(buttonVariants({ size: "icon" })).not.toMatch(/\bsm:size-/);
  });

  it("never removes or fakes the focus ring: the global :focus-visible rule draws it", () => {
    for (const variant of [
      "default",
      "secondary",
      "outline",
      "ghost",
      "destructive",
      "link",
    ] as const) {
      for (const size of ["default", "sm", "icon"] as const) {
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
