import { describe, expect, it, vi } from "vitest";
import { catalogues, esc, html, OTHER_ID, view } from "../test-support/businesses";
import { BusinessesList, BusinessesLoadError } from "./businesses-view";

vi.mock("next/navigation", async (original) =>
  (await import("../test-support/navigation")).withNavigation(await original()),
);

// T218: the list in the new look. The page tests (`(list)/page.test.tsx`) cover the data, the order, the labels and
// where the call to action is; these cover the parts of each state the design adds.
describe.each(["he", "en"] as const)("the businesses list in %s", (locale) => {
  const m = catalogues[locale];
  const two = [view(), view({ id: OTHER_ID, name: "  ápex Nails", role: "viewer" })];

  it("rows: one card holding the list, hairlines between rows and not above the first", () => {
    const out = html(locale, <BusinessesList businesses={two} />);
    expect(out.match(/data-slot="card"/g)).toHaveLength(1);
    const items = [...out.matchAll(/<li class="([^"]*)">/g)].map((li) => li[1]!.split(" "));
    expect(items).toHaveLength(2);
    for (const classes of items)
      expect(classes).toEqual(expect.arrayContaining(["border-t", "first:border-t-0"]));
  });

  it("rows: a navy tile with the first letter, hidden; the role as a neutral badge; a chevron that mirrors", () => {
    const out = html(locale, <BusinessesList businesses={two} />);
    const tiles = [...out.matchAll(/<span aria-hidden="true" class="([^"]*)">([^<]*)<\/span>/g)];
    expect(tiles.map((tile) => tile[2])).toEqual(["ס", "Á"]);
    for (const tile of tiles) expect(tile[1]).toContain("bg-primary");
    const badges = [
      ...out.matchAll(/<span data-slot="badge" data-tone="([^"]*)"[^>]*>([^<]*)<\/span>/g),
    ];
    expect(badges.map((badge) => [badge[1], badge[2]])).toEqual([
      ["neutral", m.Businesses.roleOwner],
      ["neutral", m.Businesses.roleViewer],
    ]);
    const chevrons = [...out.matchAll(/<svg aria-hidden="true"[^>]*class="([^"]*)"/g)];
    expect(chevrons).toHaveLength(2);
    for (const chevron of chevrons) expect(chevron[1]).toContain("rtl:-scale-x-100");
  });

  it("rows: each row is one link of 64 px at least, with the name, the category and the role in it", () => {
    const out = html(locale, <BusinessesList businesses={two} />);
    const rows = [
      ...out.matchAll(/<a class="([^"]*)" href="[^"]*\/businesses\/[0-9a-f-]{36}">(.*?)<\/a>/g),
    ];
    expect(rows).toHaveLength(2);
    expect(rows[0]![1]).toContain("min-h-16");
    expect(rows[0]![2]).toContain(m.Categories.hair_salon);
    expect(rows[0]![2]).toContain(m.Businesses.roleOwner);
  });

  it("empty: the page header with its lead, then the empty state with its title, text and the create action", () => {
    const out = html(locale, <BusinessesList businesses={[]} />);
    expect(out).toContain(esc(m.Businesses.lead));
    const empty = /<div data-slot="empty-state".*?<\/div><\/div>/s.exec(out)![0];
    expect(empty).toContain(
      `<h2 class="text-h3 text-foreground">${esc(m.Businesses.emptyTitle)}</h2>`,
    );
    expect(empty).toContain(esc(m.Businesses.empty));
    expect(empty).toMatch(
      new RegExp(`<a [^>]*href="[^"]*/businesses/new">${esc(m.Businesses.createCta)}</a>`),
    );
  });

  it("error: the title, then a danger alert whose message is the live region and whose action is the retry", () => {
    const out = html(locale, <BusinessesLoadError locale={locale} />);
    expect(out).toMatch(new RegExp(`<h1 [^>]*>${esc(m.Businesses.title)}</h1>`));
    const alert = /<div data-slot="alert" data-tone="danger".*$/s.exec(out)![0];
    expect(alert).toContain(`<p role="alert">${esc(m.Businesses.loadError)}</p>`);
    expect(alert).toMatch(
      new RegExp(`<a href="[^"]*/businesses" [^>]*>${esc(m.Businesses.retry)}</a>`),
    );
    expect(out.indexOf("</h1>")).toBeLessThan(out.indexOf('data-slot="alert"'));
  });
});
