import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Checkbox } from "./checkbox";
import { Radio } from "./radio";
import { Switch } from "./switch";

const input = (html: string) => /<input [^>]*>/.exec(html)![0];

describe.each([
  ["Checkbox", Checkbox, "checkbox"],
  ["Radio", Radio, "radio"],
] as const)("%s", (_name, Control, type) => {
  it("is a native control in a 44 px label that names it, chosen in navy", () => {
    const html = renderToStaticMarkup(
      <Control className="ps-2" name="n" checked readOnly disabled>
        All
      </Control>,
    );
    expect(html).toMatch(
      /^<label [^>]*class="[^"]*min-h-11 min-w-11[^"]*ps-2"[^>]*><input .*>All<\/label>$/,
    );
    for (const part of [`type="${type}"`, 'checked=""', 'disabled=""', "accent-primary"]) {
      expect(input(html)).toContain(part);
    }
    expect(html).toContain("has-disabled:opacity-50");
  });
});

describe("Switch", () => {
  const html = renderToStaticMarkup(
    <Switch name="on" defaultChecked>
      Answers on
    </Switch>,
  );
  const thumb = /<span aria-hidden="true" class="([^"]*)"/.exec(html)![1]!.split(" ");

  it("is a native checkbox with the switch role, in a 44 px label that names it", () => {
    expect(html).toMatch(/^<label data-slot="switch" class="[^"]*min-h-11 min-w-11/);
    expect(input(html)).toContain('type="checkbox"');
    expect(input(html)).toContain('role="switch"');
    expect(input(html)).toContain('checked=""');
    expect(html).toMatch(/<\/span>Answers on<\/label>$/);
  });

  it("draws a track that is grey off and navy on, and keeps the global focus outline", () => {
    const track = input(html);
    for (const part of ["appearance-none", "bg-input", "checked:bg-primary", "rounded-full"]) {
      expect(track).toContain(part);
    }
    expect(track).not.toMatch(/outline-(none|hidden)|(^|[\s"])ring/);
  });

  it("moves its thumb by the logical start, so in Hebrew it goes left and in English right, with no rtl: variant", () => {
    expect(thumb).toEqual(
      expect.arrayContaining([
        "start-0.5",
        "peer-checked:start-4.5",
        "transition-[inset-inline-start]",
        "pointer-events-none",
      ]),
    );
    expect(html).not.toMatch(/translate-x|rtl:|ltr:|\b(?:left|right)-/);
  });
});
