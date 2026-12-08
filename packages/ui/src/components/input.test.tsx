import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Input } from "./input";
import { Label } from "./label";
import { Select } from "./select";
import { Textarea } from "./textarea";

const tag = (html: string, name: string) => new RegExp(`<${name} [^>]*>`).exec(html)![0];
const classesOf = (element: string) => /class="([^"]*)"/.exec(element)![1]!.split(" ");

describe("Input", () => {
  it("renders a bare input and passes attributes through", () => {
    const html = renderToStaticMarkup(
      <Input id="email" type="email" name="email" autoComplete="email" dir="ltr" required />,
    );
    expect(html).toMatch(/^<input /);
    expect(html).toContain('type="email"');
    expect(html).toContain('autoComplete="email"');
    expect(html).toContain('dir="ltr"');
    expect(html).toContain("required");
  });

  it("is 44 px tall at every width, white, with the control edge that darkens on hover and the 10 px radius", () => {
    const classes = classesOf(renderToStaticMarkup(<Input />));
    expect(classes).toEqual(
      expect.arrayContaining([
        "h-11",
        "rounded-lg",
        "bg-card",
        "border-input",
        "hover:border-muted-foreground",
        "disabled:opacity-50",
      ]),
    );
    expect(classes.join(" ")).not.toMatch(/\bsm:h-|bg-background/);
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

  it("draws a start icon in a wrapper that takes the field's direction: decorative, the pointer passes through, logical padding", () => {
    const html = renderToStaticMarkup(
      <Input dir="ltr" startIcon={<svg />} containerClassName="mt-2" />,
    );
    expect(html).toMatch(/^<div data-slot="input-group" dir="ltr" class="relative mt-2">/);
    expect(classesOf(tag(html, "input"))).toContain("ps-10");
    const icon = tag(html, "span");
    expect(icon).toContain('aria-hidden="true"');
    expect(classesOf(icon)).toEqual(expect.arrayContaining(["pointer-events-none", "start-3"]));
  });

  it("draws an end icon the same way, at the end", () => {
    const html = renderToStaticMarkup(<Input endIcon={<svg />} />);
    expect(classesOf(tag(html, "input"))).toContain("pe-10");
    expect(classesOf(tag(html, "span"))).toEqual(
      expect.arrayContaining(["pointer-events-none", "end-3"]),
    );
  });

  it("holds a real control at the end (the password eye): not hidden, not click-through", () => {
    const html = renderToStaticMarkup(
      <Input
        endIcon={<svg />}
        endAction={
          <button type="button" aria-label="Show">
            x
          </button>
        }
      />,
    );
    expect(classesOf(tag(html, "input"))).toContain("px-11");
    const slot = tag(html, "span");
    expect(slot).not.toContain("aria-hidden");
    expect(classesOf(slot)).toContain("end-0");
    expect(classesOf(slot)).not.toContain("pointer-events-none");
    expect(html).toContain('aria-label="Show"');
    expect(html.match(/<span/g)).toHaveLength(1);
  });

  // T221 item 2. An action is read with the page, so with one the slots take the page's direction, not
  // the field's: the password field's eye is at the left of a Hebrew page and the right of an English
  // one (the owner's mockup), its lock at the other side, while the text typed stays `dir="ltr"`. The
  // input's own padding resolves in its own direction, so it is the same on both sides.
  it("with an end action, puts the slots in the page's direction and pads the field on both sides", () => {
    const html = renderToStaticMarkup(
      <Input
        dir="ltr"
        startIcon={<svg />}
        endAction={<button type="button">x</button>}
        containerClassName="mt-2"
      />,
    );
    expect(html).toMatch(/^<div data-slot="input-group" class="relative mt-2">/);
    const input = tag(html, "input");
    expect(input).toContain('dir="ltr"');
    expect(classesOf(input)).toContain("px-11");
    expect(classesOf(input).join(" ")).not.toMatch(/\b(?:ps|pe)-/);
    expect(html.indexOf("start-3")).toBeGreaterThan(-1);
    expect(classesOf(/<span class="([^"]*)">/.exec(html)![0])).toContain("end-0");
  });

  it("uses logical sides only", () => {
    const html = renderToStaticMarkup(
      <Input startIcon={<svg />} endAction={<button type="button">x</button>} />,
    );
    expect(html).not.toMatch(/\b(?:left|right)-|\b[mp][lr]-/);
  });
});

describe("Label", () => {
  it("is a plain label tied to its field with htmlFor", () => {
    const html = renderToStaticMarkup(<Label htmlFor="email">Email</Label>);
    expect(html).toContain("<label");
    expect(html).toContain('for="email"');
    expect(html).toContain(">Email</label>");
  });

  it("is the mockup's label: 13 px, the foreground colour, weight 500", () => {
    const classes = classesOf(renderToStaticMarkup(<Label>Email</Label>));
    expect(classes).toEqual(
      expect.arrayContaining(["text-small", "text-foreground", "font-medium"]),
    );
    expect(classes).not.toContain("text-muted-foreground");
  });
});

describe("Select", () => {
  const html = renderToStaticMarkup(
    <Select name="x" className="mt-1" containerClassName="w-40" disabled>
      <option>a</option>
    </Select>,
  );

  it("has the input's box, no platform arrow, and room for its chevron at the end", () => {
    const shared = classesOf(renderToStaticMarkup(<Input />)).filter(
      (name) => !/^(h-11|px-3|file:|placeholder:)/.test(name),
    );
    expect(classesOf(tag(html, "select"))).toEqual(
      expect.arrayContaining([
        ...shared,
        "h-11",
        "appearance-none",
        "ps-3",
        "pe-10",
        "mt-1",
        "peer",
      ]),
    );
  });

  it("draws a decorative chevron at the logical end, never mirrored, faded with a disabled select", () => {
    expect(html).toMatch(/^<div data-slot="select-group" class="relative min-w-0 w-40">/);
    const chevron = tag(html, "svg");
    expect(chevron).toContain('aria-hidden="true"');
    expect(classesOf(chevron)).toEqual(
      expect.arrayContaining(["pointer-events-none", "end-3", "peer-disabled:opacity-50"]),
    );
    expect(chevron).not.toMatch(/rtl:|scale-x|\b(?:left|right)-/);
  });

  it("puts the wrapper in the select's direction, so a dir=ltr select on a Hebrew page has its chevron on its padded end", () => {
    const ltr = renderToStaticMarkup(
      <Select name="tz" dir="ltr">
        <option>Asia/Jerusalem</option>
      </Select>,
    );
    expect(ltr).toMatch(/^<div data-slot="select-group" dir="ltr" class="relative min-w-0">/);
    expect(tag(ltr, "select")).toContain('dir="ltr"');
  });
});

describe("Textarea", () => {
  it("has the input's box and grows from about three lines", () => {
    const shared = classesOf(renderToStaticMarkup(<Input />)).filter(
      (name) => !/^(h-11|file:)/.test(name),
    );
    expect(classesOf(renderToStaticMarkup(<Textarea name="x" className="mt-1" />))).toEqual(
      expect.arrayContaining([...shared, "min-h-22", "field-sizing-content", "mt-1"]),
    );
  });
});
