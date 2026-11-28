import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Input } from "./input";
import { Label } from "./label";

describe("Input", () => {
  it("renders an input and passes attributes through", () => {
    const html = renderToStaticMarkup(
      <Input id="email" type="email" name="email" autoComplete="email" dir="ltr" required />,
    );
    expect(html).toContain("<input");
    expect(html).toContain('type="email"');
    expect(html).toContain('autoComplete="email"');
    expect(html).toContain('dir="ltr"');
    expect(html).toContain("required");
  });

  it("is 44 px tall on phones and compact from the sm breakpoint", () => {
    const html = renderToStaticMarkup(<Input />);
    expect(html).toContain("h-11");
    expect(html).toContain("sm:h-8");
  });

  it("draws the focus ring in the full ring colour and marks invalid fields", () => {
    const html = renderToStaticMarkup(<Input />);
    expect(html).toContain("focus-visible:ring-ring ");
    expect(html).toContain("aria-invalid:border-destructive");
  });

  it("lets a class passed in win over the base classes", () => {
    expect(renderToStaticMarkup(<Input className="h-20" />)).toContain("h-20");
    expect(renderToStaticMarkup(<Input className="h-20" />)).not.toContain("h-11");
  });
});

describe("Label", () => {
  it("is a plain label tied to its field with htmlFor", () => {
    const html = renderToStaticMarkup(<Label htmlFor="email">Email</Label>);
    expect(html).toContain("<label");
    expect(html).toContain('for="email"');
    expect(html).toContain(">Email</label>");
  });
});
