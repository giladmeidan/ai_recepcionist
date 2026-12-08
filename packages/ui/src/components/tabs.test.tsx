import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { TabLink, TabsList } from "./tabs";

const classes = (tag: string) => /class="([^"]*)"/.exec(tag)![1]!.split(" ");

describe("Tabs", () => {
  const html = renderToStaticMarkup(
    <TabsList aria-label="Views">
      <TabLink href="?view=a" current>
        A
      </TabLink>
      <TabLink href="?view=b">B</TabLink>
    </TabsList>,
  );
  const links = [...html.matchAll(/<a [^>]*>/g)].map((m) => m[0]);

  it("is a named nav of a list of links, the shown one marked as the current page", () => {
    expect(html).toMatch(/^<nav data-slot="tabs" class="[^"]*" aria-label="Views"><ul /);
    expect(html.match(/<li class="shrink-0">/g)).toHaveLength(2);
    expect(links[0]).toContain('aria-current="page"');
    expect(links[1]).not.toContain("aria-current");
    expect(links[0]).toContain('href="?view=a"');
  });

  it("draws the current tab navy with a cobalt line under it, the others secondary, 44 px tall", () => {
    expect(classes(links[1]!)).toEqual(
      expect.arrayContaining([
        "min-h-11",
        "border-b-2",
        "border-transparent",
        "text-muted-foreground",
        "hover:text-foreground",
        "aria-[current=page]:border-brand",
        "aria-[current=page]:text-primary",
      ]),
    );
    expect(links[1]).not.toMatch(/outline-(none|hidden)|(^|[\s"])ring|transition-(colors|all)/);
  });

  it("scrolls sideways inside its own row, not the page", () => {
    const list = /<ul [^>]*>/.exec(html)![0];
    expect(classes(list)).toEqual(
      expect.arrayContaining(["flex", "overflow-x-auto", "overscroll-x-contain"]),
    );
    expect(classes(/<nav [^>]*>/.exec(html)![0])).toContain("min-w-0");
  });

  it("with `wrap`, the tabs that do not fit go to a second line, whole, and nothing scrolls", () => {
    const wrapped = renderToStaticMarkup(
      <TabsList aria-label="Views" wrap>
        <TabLink href="?view=a">A</TabLink>
      </TabsList>,
    );
    const list = classes(/<ul [^>]*>/.exec(wrapped)![0]);
    expect(list).toEqual(expect.arrayContaining(["flex", "flex-wrap"]));
    expect(list).not.toContain("overflow-x-auto");
    expect(classes(/<a [^>]*>/.exec(wrapped)![0])).toContain("whitespace-nowrap");
  });

  it("can render the caller's link component", () => {
    const one = renderToStaticMarkup(
      <TabLink asChild current>
        <a href="/x" data-own="">
          X
        </a>
      </TabLink>,
    );
    expect(one).toMatch(/^<li class="shrink-0"><a /);
    expect(one).toContain('data-own=""');
    expect(one).toContain('aria-current="page"');
  });

  it("needs a name for its nav", () => {
    // @ts-expect-error a nav of tabs is named
    renderToStaticMarkup(<TabsList />);
  });
});
