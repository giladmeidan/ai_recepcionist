import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { PageHeader } from "./page-header";

const classes = (html: string) => /class="([^"]*)"/.exec(html)![1]!.split(" ");
const textOf = (html: string) => html.replace(/<[^>]+>/g, "");

describe("PageHeader", () => {
  it("has the h1 at the h1 step, the line under it, the actions at the end, and wraps on phones", () => {
    const html = renderToStaticMarkup(
      <PageHeader
        title="Business brain"
        description="What the receptionist knows."
        actions={<button type="button">Publish</button>}
        titleProps={{ id: "t", tabIndex: -1 }}
      />,
    );
    expect(classes(html)).toEqual(expect.arrayContaining(["flex", "flex-wrap", "justify-between"]));
    expect(html).toContain(
      '<h1 id="t" tabindex="-1" class="text-h1 text-foreground">Business brain</h1>',
    );
    expect(html).toContain(
      '<p class="mt-1.5 max-w-prose text-muted-foreground">What the receptionist knows.</p>',
    );
    expect(html.indexOf("Publish")).toBeGreaterThan(html.indexOf("What the receptionist"));
    expect(html).not.toMatch(/\b(?:left|right)-|\b[mp][lr]-|text-(?:left|right)/);
  });

  it("draws only what it is given and has no text of its own", () => {
    const html = renderToStaticMarkup(<PageHeader title="" />);
    expect(html).not.toMatch(/<p |<button/);
    expect(textOf(html)).toBe("");
  });
});
