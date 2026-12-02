import { describe, expect, it, vi } from "vitest";
import { catalogues, esc, html, ID, view } from "../test-support/businesses";
import { AppSidebar } from "./app-sidebar";

vi.mock("next/navigation", async (original) =>
  (await import("../test-support/navigation")).withNavigation(await original()),
);

const business = view({ name: "Dana & <b>Sons</b>", category: "barbershop" });

// The design's labels this task does not build (Overview.dc.html): none may appear, not even disabled.
const OUT_OF_SCOPE = [
  "שיחות",
  "סוכן הקמה",
  "מוח עסקי",
  "הגדרות מזכירה",
  "חיבורים",
  "סימולציה",
  "פרסום",
  "הקמה והגדרות",
  "המזכירה פעילה",
  "Calls",
  "Setup agent",
  "Business Brain",
  "Receptionist settings",
  "Integrations",
  "Simulation",
  "Publish",
];

describe.each(["he", "en"] as const)("AppSidebar in %s", (locale) => {
  const m = catalogues[locale];
  const prefix = locale === "he" ? "" : "/en";
  const out = html(locale, <AppSidebar business={business} />);

  it("is one navigation landmark with the catalogue's label, and no heading", () => {
    expect(out.match(/<nav\b/g)).toHaveLength(1);
    expect(out).toContain(`<nav aria-label="${m.Sidebar.navLabel}"`);
    expect(out).not.toMatch(/<h[1-6]\b/);
  });

  it("holds, in order: the mark and name, the business, the group, the two links, the account link, sign-out, the switch", () => {
    const order = [
      '<span aria-hidden="true" class="size-6 shrink-0 rounded-md bg-primary">',
      `<span lang="en" class="text-base font-medium">${m.Header.productName}</span>`,
      "<bdi>Dana &amp; &lt;b&gt;Sons&lt;/b&gt;</bdi>",
      m.Categories.barbershop,
      m.Sidebar.groupDaily,
      `href="${prefix}/businesses/${ID}"`,
      m.Sidebar.overview,
      `href="${prefix}/businesses"`,
      m.Sidebar.allBusinesses,
      `href="${prefix}/account"`,
      m.Account.title,
      "<form",
      `name="locale" value="${locale}"`,
      m.Account.signOut,
      `hrefLang="${locale === "he" ? "en" : "he"}"`,
    ];
    const positions = order.map((part) => out.indexOf(part));
    expect(positions.every((at) => at >= 0)).toBe(true);
    expect(positions).toEqual([...positions].sort((a, b) => a - b));
  });

  it("shows the name as text in a <bdi> inside a block that keeps the page's direction", () => {
    expect(out).toMatch(
      /<div class="[^"]*wrap-anywhere[^"]*"><bdi>Dana &amp; &lt;b&gt;Sons&lt;\/b&gt;<\/bdi><\/div>/,
    );
    expect(out).not.toContain("<b>");
    expect(out).not.toMatch(/<bdi[^>]* dir=/);
    expect(out).not.toMatch(/<div[^>]* dir=/);
  });

  it("shows the category by its label, never the raw code", () => {
    expect(out).toContain(`>${esc(m.Categories.barbershop)}<`);
    expect(out).not.toContain("barbershop");
  });

  it("has exactly four links: this dashboard (current page), the list, the account, and the language switch", () => {
    const links = [...out.matchAll(/<a\b([^>]*)>/g)].map((match) => match[1]!);
    expect(links).toHaveLength(4);
    const dashboard = links.filter((attrs) => attrs.includes(`href="${prefix}/businesses/${ID}"`));
    expect(dashboard).toHaveLength(1);
    expect(dashboard[0]).toContain('aria-current="page"');
    const list = links.filter((attrs) => attrs.includes(`href="${prefix}/businesses"`));
    expect(list).toHaveLength(1);
    expect(list[0]).not.toContain("aria-current");
    expect(out.match(/aria-current/g)).toHaveLength(1);
  });

  // T075 A1/D6: after "all businesses", in this order: the account link, the sign-out form, the
  // switch. The link is an inactive item like "all businesses"; sign-out is the quiet button, one
  // POST form with the hidden locale; the three share one row that wraps on a phone and stacks from `md`.
  it("ends with the account link, one sign-out form and the language switch, in a row that stacks from md", () => {
    const tail = out.slice(out.indexOf(`href="${prefix}/businesses"`));
    expect(tail).toMatch(
      new RegExp(
        `<a [^>]*href="${prefix}/account"><span>${m.Account.title}</span></a>` +
          `<form [^>]*><input type="hidden" name="locale" value="${locale}"/><button [^>]*data-variant="ghost"[^>]*type="submit"[^>]*>.*?${m.Account.signOut}.*?</button></form>` +
          `.*?<a [^>]*hrefLang="${locale === "he" ? "en" : "he"}"`,
        "s",
      ),
    );
    expect(out.match(/<form\b/g)).toHaveLength(1);
    expect(out.match(/<button\b/g)).toHaveLength(1);
    const row = /<div class="([^"]*\bmt-auto\b[^"]*)"><a [^>]*href="[^"]*\/account"/.exec(out)!;
    expect(row[1]!.split(" ")).toEqual(
      expect.arrayContaining(["flex", "flex-wrap", "md:flex-col"]),
    );
    const account = /<a [^>]*class="([^"]*)"[^>]*href="[^"]*\/account"/.exec(out)![1]!;
    expect(account.split(" ")).toEqual(
      expect.arrayContaining(["h-10", "rounded-lg", "text-muted-foreground"]),
    );
    expect(account).not.toContain("bg-accent-faint");
    expect(tail).not.toMatch(/aria-current/);
    // UX-1: the button's label has the items' weight (400), not the button's own 500.
    const button = /<button [^>]*class="([^"]*)"/.exec(out)![1]!.split(" ");
    expect(button).toContain("font-normal");
    expect(button).toEqual(expect.arrayContaining(["h-10", "text-start", "justify-start"]));
  });

  // UX-1: leaving the business is not one of its daily operations. The link is the nav's own child,
  // after the group, so the sidebar's gap sets it apart.
  it("has one item in the daily group, and the link to the list after it, outside the group", () => {
    const group = new RegExp(
      `<div class="[^"]*"><span[^>]*>${m.Sidebar.groupDaily}</span>(.*?)</div>(.*?)<div `,
    ).exec(out)!;
    expect(group[1]!.match(/<a /g)).toHaveLength(1);
    expect(group[1]).toContain(m.Sidebar.overview);
    expect(group[2]).toMatch(new RegExp(`^<a [^>]*>(<span>)?${m.Sidebar.allBusinesses}`));
  });

  it("styles the two items as the design's: 40 px, 8 px radius; the current one filled, weight 500, with the icon", () => {
    const current = /<a [^>]*aria-current="page"[^>]*>(.*?)<\/a>/.exec(out)!;
    expect(current[0]).toMatch(
      /class="[^"]*\bh-10\b[^"]*\brounded-lg\b[^"]*\bbg-accent-faint\b[^"]*\bfont-medium\b/,
    );
    expect(current[1]).toMatch(/^<svg aria-hidden="true"[^>]*\bstroke-primary\b/);
    expect(current[1]).toContain(`<span>${m.Sidebar.overview}</span>`);
    const other = /<a [^>]*href="[^"]*\/businesses"[^>]*>(.*?)<\/a>/.exec(out)!;
    expect(other[0]).toMatch(
      /class="[^"]*\bh-10\b[^"]*\brounded-lg\b[^"]*\btext-muted-foreground\b/,
    );
    expect(other[0]).not.toContain("bg-accent-faint");
    expect(other[1]).not.toContain("<svg");
    expect(other[1]).toBe(`<span>${m.Sidebar.allBusinesses}</span>`);
  });

  it("is 232 px wide from md up, with its border on the end side, and stacked with a bottom border below", () => {
    const nav = /<nav [^>]*class="([^"]*)"/.exec(out)![1]!.split(" ");
    expect(nav).toEqual(
      expect.arrayContaining(["md:w-58", "md:border-e", "border-b", "md:border-b-0"]),
    );
    expect(nav.some((name) => /^(?:md:)?border-(?:l|r)\b/.test(name))).toBe(false);
  });

  it("has no toggle button (its one button is sign-out) and none of the design's other items", () => {
    expect(out.match(/<button\b/g)).toHaveLength(1);
    expect(out).toMatch(new RegExp(`<button[^>]*type="submit"`));
    for (const label of OUT_OF_SCOPE) expect(out).not.toContain(label);
  });
});
