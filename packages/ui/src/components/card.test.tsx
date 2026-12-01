import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Card } from "./card";

describe("Card", () => {
  it("is the design's card: 12 px radius, 1 px border, card fill, 20 px padding", () => {
    const html = renderToStaticMarkup(<Card>inside</Card>);
    expect(html).toMatch(/^<div /);
    expect(html).toContain('data-slot="card"');
    expect(html).toContain("rounded-xl");
    expect(html).toContain("border-border");
    expect(html).toContain("bg-card");
    expect(html).toContain("p-5");
    expect(html).toContain(">inside</div>");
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
