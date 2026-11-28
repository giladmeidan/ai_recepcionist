import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Button, buttonVariants } from "./button";

describe("Button", () => {
  it("renders its children inside a button element", () => {
    const html = renderToStaticMarkup(<Button>Save</Button>);
    expect(html).toContain("<button");
    expect(html).toContain(">Save</button>");
  });

  it("applies the variant classes", () => {
    const html = renderToStaticMarkup(<Button variant="outline">Save</Button>);
    expect(html).toContain('data-variant="outline"');
    expect(html).toContain("border-border");
  });

  it("exposes the same styles for non-button elements such as links", () => {
    expect(buttonVariants({ variant: "default" })).toContain("bg-primary");
  });

  it("is 44 px tall on phones and compact from the sm breakpoint", () => {
    const classes = buttonVariants({ size: "default" });
    expect(classes).toContain("h-11");
    expect(classes).toContain("sm:h-8");
  });

  it("draws the focus ring in the full ring colour", () => {
    expect(buttonVariants()).toContain("focus-visible:ring-ring ");
  });
});
