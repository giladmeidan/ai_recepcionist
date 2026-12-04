import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Checkbox } from "./checkbox";

describe("Checkbox", () => {
  it("is a native box in a 44 px label that names it, in the accent colour", () => {
    const html = renderToStaticMarkup(
      <Checkbox className="ps-2" checked readOnly disabled>
        All
      </Checkbox>,
    );
    expect(html).toMatch(
      /^<label [^>]*class="[^"]*min-h-11 min-w-11[^"]*ps-2"[^>]*><input .*>All<\/label>$/,
    );
    const input = /<input [^>]*>/.exec(html)![0];
    for (const part of ['type="checkbox"', 'checked=""', 'disabled=""', "accent-primary"]) {
      expect(input).toContain(part);
    }
  });
});
