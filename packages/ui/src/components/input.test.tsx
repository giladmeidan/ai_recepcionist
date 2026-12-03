import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Input } from "./input";
import { Label } from "./label";
import { Select } from "./select";
import { Textarea } from "./textarea";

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

  it("is 44 px tall at every width, with the design's radius and fill", () => {
    const html = renderToStaticMarkup(<Input />);
    expect(html).toContain("h-11");
    expect(html).not.toMatch(/\bsm:h-/);
    expect(html).toContain("rounded-lg");
    expect(html).toContain("bg-background");
    expect(html).toContain("border-input");
  });

  it("marks invalid fields with the border, never a ring", () => {
    const html = renderToStaticMarkup(<Input />);
    expect(html).toContain("aria-invalid:border-destructive");
    expect(html).not.toContain("outline-none");
    expect(html).not.toContain("outline-hidden");
    expect(html).not.toMatch(/(^|[\s":])ring-|focus-visible:ring/);
  });

  it("lists the properties it transitions, so the focus outline does not fade in from the text colour", () => {
    const html = renderToStaticMarkup(<Input />);
    expect(html).toContain("transition-[color,background-color,border-color]");
    expect(html).not.toMatch(/transition-(colors|all)/);
  });

  it("is 16 px on phones (iOS does not zoom) and 14 px from sm", () => {
    const html = renderToStaticMarkup(<Input />);
    expect(html).toContain("text-base");
    expect(html).toContain("sm:text-sm");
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

  it("is the design's 13 px secondary-text label, weight 400", () => {
    const html = renderToStaticMarkup(<Label>Email</Label>);
    expect(html).toContain("text-small");
    expect(html).toContain("text-muted-foreground");
    expect(html).not.toContain("font-medium");
  });
});

// The other two fields are the input's box: the same classes, but for the height of a text area.
describe.each([
  ["Select", <Select key="s" name="x" className="mt-1" />, ["h-11"]],
  [
    "Textarea",
    <Textarea key="t" name="x" className="mt-1" />,
    ["min-h-22", "field-sizing-content"],
  ],
] as const)("%s", (_name, element, own) => {
  const classes = (html: string) => /class="([^"]*)"/.exec(html)![1]!.split(" ");
  const found = classes(renderToStaticMarkup(element));

  it("has the input's radius, fill, border, text size, transition and invalid border", () => {
    const shared = classes(renderToStaticMarkup(<Input />)).filter(
      (name) => !/^(h-11|file:|placeholder:)/.test(name),
    );
    expect(found).toEqual(expect.arrayContaining([...shared, ...own, "mt-1"]));
  });
});
