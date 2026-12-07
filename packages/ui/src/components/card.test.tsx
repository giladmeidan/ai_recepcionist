import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Card } from "./card";

const classes = (html: string) => /class="([^"]*)"/.exec(html)![1]!.split(" ");

describe("Card", () => {
  it("is the design's card: white, 1 px border, 12 px radius, the faintest shadow, 20 px padding", () => {
    const html = renderToStaticMarkup(<Card>inside</Card>);
    expect(html).toMatch(/^<div /);
    expect(html).toContain('data-slot="card"');
    expect(classes(html)).toEqual(
      expect.arrayContaining(["rounded-xl", "border-border", "bg-card", "shadow-xs", "p-5"]),
    );
    expect(html).toContain(">inside</div>");
  });

  it("as a panel is the sign-in panel: 20 px radius, the large shadow, more padding", () => {
    const found = classes(renderToStaticMarkup(<Card variant="panel">x</Card>));
    expect(found).toEqual(
      expect.arrayContaining([
        "rounded-panel",
        "shadow-lg",
        "bg-card",
        "border-border",
        "p-6",
        "sm:p-10",
      ]),
    );
    expect(found).not.toContain("rounded-xl");
    expect(found).not.toContain("shadow-xs");
  });

  it("lets a padding passed in replace the default, not sit beside it", () => {
    const html = renderToStaticMarkup(<Card className="p-8">x</Card>);
    expect(html).toContain("p-8");
    expect(html).not.toMatch(/(^|[\s"])p-5(?=[\s"])/);
  });

  it("passes other attributes through", () => {
    const html = renderToStaticMarkup(
      <Card id="c" role="group">
        x
      </Card>,
    );
    expect(html).toContain('id="c"');
    expect(html).toContain('role="group"');
  });
});
