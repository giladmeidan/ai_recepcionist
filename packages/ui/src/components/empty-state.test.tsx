import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { EmptyState } from "./empty-state";

const classes = (html: string) => /class="([^"]*)"/.exec(html)![1]!.split(" ");
const textOf = (html: string) => html.replace(/<[^>]+>/g, "");

describe("EmptyState", () => {
  const html = renderToStaticMarkup(
    <EmptyState
      icon={<svg />}
      title="Nothing yet"
      description="Add the first one."
      action={<a href="/new">Add</a>}
    />,
  );

  it("is centred: a decorative icon tile, an h2 title, the line, then the action", () => {
    expect(classes(html)).toEqual(
      expect.arrayContaining(["flex-col", "items-center", "text-center"]),
    );
    expect(html).toMatch(
      /<span aria-hidden="true" class="[^"]*\bsize-12\b[^"]*\bbg-accent\b[^"]*\btext-brand\b/,
    );
    expect(html).toContain('<h2 class="text-h3 text-foreground">Nothing yet</h2>');
    expect(html).toContain(
      '<p class="max-w-prose text-sm text-muted-foreground">Add the first one.</p>',
    );
    expect(html).toMatch(
      /<div class="[^"]*\bjustify-center\b[^"]*"><a href="\/new">Add<\/a><\/div><\/div>$/,
    );
  });

  it("takes another heading level, and draws only what it is given", () => {
    const bare = renderToStaticMarkup(<EmptyState title="T" titleAs="h3" />);
    expect(bare).toContain('<h3 class="text-h3 text-foreground">T</h3>');
    expect(bare).not.toMatch(/<svg|<span|<p /);
    expect(textOf(renderToStaticMarkup(<EmptyState title="" />))).toBe("");
  });
});
