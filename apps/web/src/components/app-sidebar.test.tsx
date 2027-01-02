import { describe, expect, it, vi } from "vitest";
import { catalogues, esc, html, ID, view } from "../test-support/businesses";
import { AppSidebar } from "./app-sidebar";
import { NavigationContext, PageColumn } from "./business-navigation";

// The address in the browser, with the locale: what Next's own `usePathname` gives.
const at = vi.hoisted(() => ({ path: "/" }));
vi.mock("next/navigation", async (original) =>
  (await import("../test-support/navigation")).withNavigation(await original(), () => at.path),
);

const business = view({ name: "Dana & <b>Sons</b>", category: "barbershop" });

// The design's labels that have no screen yet (Overview.dc.html): none may appear, not even disabled. ("סוכן הקמה" has
// one since T203, "הגדרות המזכירה" since T211, "פרסום" since T307, "חיבורים" since T303, "סימולציה" since T306.)
const OUT_OF_SCOPE = ["המזכירה פעילה", "Calls"];

describe.each(["he", "en"] as const)("AppSidebar in %s", (locale) => {
  const m = catalogues[locale];
  const prefix = locale === "he" ? "" : "/en";
  const draw = (subpath = "", city: string | null = null) => {
    at.path = `${prefix}/businesses/${ID}${subpath}`;
    return html(locale, <AppSidebar business={business} city={city} />);
  };
  const out = draw();

  // T228: the settings screen has one name, in the sidebar, in its heading and in the browser tab.
  it("names the settings screen as its heading and its tab title do", () => {
    expect(m.Sidebar.receptionist).toBe(m.Receptionist.title);
    expect(m.Receptionist.pageTitle).toBe(`${m.Receptionist.title} – ${m.Header.productName}`);
  });

  it("is one navigation landmark with the catalogue's label, and no heading", () => {
    expect(out.match(/<nav\b/g)).toHaveLength(1);
    expect(out).toContain(`<nav aria-label="${m.Sidebar.navLabel}"`);
    expect(out).not.toMatch(/<h[1-6]\b/);
  });

  it("holds, in order: the mark and name, the menu button, the business with the way to the list, the daily pages, the two groups, the account, the language and sign-out", () => {
    const item = (path: string, label: string) => [
      `href="${prefix}/businesses/${ID}${path}"`,
      label,
    ];
    const order = [
      '<path d="M13.5 6.5H20L8.1 20.5H4.6q-3 0-1.06-2.29z" class="fill-primary stroke-primary">',
      `<span lang="en" class="text-base font-semibold tracking-tight text-foreground">${m.Header.productName}</span>`,
      m.Sidebar.menu,
      "<bdi>Dana &amp; &lt;b&gt;Sons&lt;/b&gt;</bdi>",
      m.Categories.barbershop,
      `href="${prefix}/businesses"`,
      m.Sidebar.allBusinesses,
      ...item("", m.Sidebar.overview),
      ...item("/conversations", m.Sidebar.conversations),
      ...item("/diary", m.Sidebar.diary),
      `>${m.Sidebar.groupReceptionist}</span>`,
      ...item("/receptionist", m.Sidebar.receptionist),
      ...item("/playground", m.Sidebar.playground),
      ...item("/simulation", m.Sidebar.simulation),
      ...item("/publish", m.Sidebar.publish),
      `>${m.Sidebar.groupBusiness}</span>`,
      ...item("/setup", m.Sidebar.setup),
      ...item("/details", m.Sidebar.details),
      ...item("/diary/staff", m.Sidebar.staff),
      ...item("/diary/settings", m.Sidebar.diarySettings),
      ...item("/diary/gift", m.Sidebar.diaryGift),
      ...item("/integrations", m.Sidebar.integrations),
      ...item("/billing", m.Sidebar.billing),
      `href="${prefix}/account"`,
      m.Account.title,
      `hrefLang="${locale === "he" ? "en" : "he"}"`,
      "<form",
      `name="locale" value="${locale}"`,
      m.Account.signOut,
    ];
    at.path = `${prefix}/businesses/${ID}`;
    const all = html(locale, <AppSidebar business={business} city={null} diary />);
    let from = 0;
    for (const part of order) {
      const found = all.indexOf(part, from);
      expect(found, part).toBeGreaterThanOrEqual(0);
      from = found + part.length;
    }
    // Without our diary, its three pages are not there.
    for (const path of ["/diary", "/diary/staff", "/diary/settings"]) {
      expect(out).not.toContain(`href="${prefix}/businesses/${ID}${path}"`);
    }
  });

  it("shows the name as text in a <bdi> inside a block that keeps the page's direction", () => {
    expect(out).toMatch(
      /<div class="[^"]*wrap-anywhere[^"]*"><bdi>Dana &amp; &lt;b&gt;Sons&lt;\/b&gt;<\/bdi><\/div>/,
    );
    expect(out).not.toContain("<b>");
    expect(out).not.toMatch(/<bdi[^>]* dir=/);
    expect(out).not.toMatch(/<div[^>]* dir=/);
  });

  it("shows the category by its label until there is a city, which then replaces it", () => {
    expect(out).toContain(`>${esc(m.Categories.barbershop)}<`);
    expect(out).not.toContain("barbershop");
    const withCity = draw("", "Tel <Aviv>");
    expect(withCity).toContain("<bdi>Tel &lt;Aviv&gt;</bdi>");
    expect(withCity).not.toContain(esc(m.Categories.barbershop));
  });

  // T102 criterion 18. Exactly one, on every page of a business, a page with no item of its own included.
  it.each([
    ["", ""],
    ["/details", "/details"],
    ["/details/services", "/details"],
    [`/details/services/${ID}`, "/details"],
    ["/playground", "/playground"],
    [`/playground/conversations/${ID}/messages`, "/playground"],
    ["/detailsx", ""],
    ["/playgroundx", ""],
    ["/conversations", "/conversations"],
    ["/conversationsx", ""],
    ["/simulation", "/simulation"],
    ["/simulationx", ""],
    ["/publish", "/publish"],
    ["/publishx", ""],
    ["/setup", "/setup"],
    [`/setup/messages`, "/setup"],
    ["/something-else", ""],
  ])("on /businesses/<id>%s the one current item is <id>%s", (subpath, item) => {
    const current = [...draw(subpath).matchAll(/<a\b[^>]*aria-current[^>]*>/g)].map(([tag]) => tag);
    expect(current).toHaveLength(1);
    expect(current[0]).toContain(`href="${prefix}/businesses/${ID}${item}"`);
    expect(current[0]).toContain('aria-current="page"');
  });

  // T348, T349: our diary's pages are there only when the business books in it, and each is marked on itself.
  it.each(["/diary", "/diary/staff", "/diary/settings"])(
    "shows %s only with our diary, and marks it as the current one there",
    (path) => {
      const link = `href="${prefix}/businesses/${ID}${path}"`;
      at.path = `${prefix}/businesses/${ID}${path}`;
      const own = html(locale, <AppSidebar business={business} city={null} diary />);
      const current = [...own.matchAll(/<a\b[^>]*aria-current[^>]*>/g)].map(([tag]) => tag);
      expect(current).toHaveLength(1);
      expect(current[0]).toContain(link);
      // With Google, the page still opens; nothing in the sidebar claims to be it.
      expect(html(locale, <AppSidebar business={business} city={null} />)).not.toContain(link);
    },
  );

  // T354: opened from "חיבורים", in both modes.
  it.each([false, true])(
    "marks the connections on the page that switches diaries (our diary %s)",
    (diary) => {
      at.path = `${prefix}/businesses/${ID}/diary/switch`;
      const drawn = html(locale, <AppSidebar business={business} city={null} diary={diary} />);
      const current = [...drawn.matchAll(/<a\b[^>]*aria-current[^>]*>/g)].map(([tag]) => tag);
      expect(current).toHaveLength(1);
      expect(current[0]).toContain(`/businesses/${ID}/integrations"`);
    },
  );

  // T075 A1/D6, T366: at the foot, under a hairline: the account, the language and sign-out, one row on a phone and a
  // line each with an icon from `md`.
  it("ends with the account, the language and one sign-out form, a row on a phone and lines with icons from md", () => {
    const foot =
      /<div class="([^"]*\bmt-auto\b[^"]*)">(<a [^>]*href="[^"]*\/account".*?<\/form>)/s.exec(out)!;
    const row = foot[1]!.split(" ");
    expect(row).toEqual(
      expect.arrayContaining(["flex", "justify-between", "border-t", "md:flex-col"]),
    );
    expect(out.match(/<form\b/g)).toHaveLength(1);
    expect(foot[2]).toMatch(
      new RegExp(
        `^<a [^>]*href="${prefix}/account"><svg[\\s\\S]*?</svg><span>${m.Account.title}</span></a>` +
          `<a [^>]*hrefLang="${locale === "he" ? "en" : "he"}"[\\s\\S]*?</a>` +
          `<form [^>]*><input type="hidden" name="locale" value="${locale}"/><button [^>]*data-variant="ghost"[^>]*type="submit"`,
      ),
    );
    // Each icon is for the eye, and not drawn on a phone.
    const icons = [...foot[2]!.matchAll(/<svg [^>]*>/g)].map(([tag]) => tag);
    for (const tag of icons) expect(tag).toContain('aria-hidden="true"');
    const classes = (tag: RegExp) => /class="([^"]*)"/.exec(tag.exec(foot[2]!)![0])![1]!.split(" ");
    expect(classes(/<a [^>]*\/account"[^>]*>/)).toEqual(
      expect.arrayContaining(["min-h-11", "md:min-h-9", "text-muted-foreground"]),
    );
    expect(classes(/<button [^>]*>/)).toEqual(
      expect.arrayContaining(["min-h-11", "md:min-h-9", "font-normal", "text-muted-foreground"]),
    );
    // The arrow out of the door follows the direction of the page.
    const door = /<svg [^>]*rtl:-scale-x-100[^>]*>/.exec(foot[2]!)![0];
    expect(door).toContain("max-md:hidden");
    expect(foot[2]).not.toMatch(/aria-current/);
  });

  // UX-1, T366: leaving the business is not one of its pages. The link is in the business's box, before the pages.
  it("has the link to the list with the business, outside the menu", () => {
    const menu = /aria-controls="([^"]+)"/.exec(out)![1]!;
    const link = out.indexOf(`href="${prefix}/businesses"`);
    expect(link).toBeGreaterThan(out.indexOf("<bdi>Dana"));
    expect(link).toBeLessThan(out.indexOf(`<div id="${menu}"`));
    expect(out.match(new RegExp(`href="${prefix}/businesses"`, "g"))).toHaveLength(1);
  });

  // T366: three daily pages with no heading, then two lists, each named by its heading, two columns on a phone.
  it("has the daily pages, then two labelled lists", () => {
    at.path = `${prefix}/businesses/${ID}`;
    const all = html(locale, <AppSidebar business={business} city={null} diary />);
    const lists = [...all.matchAll(/<ul([^>]*)>(.*?)<\/ul>/gs)];
    expect(lists.map((list) => list[2]!.match(/<a /g)!.length)).toEqual([3, 4, 7]);
    expect(lists[0]![1]).not.toContain("aria-labelledby");
    const names = lists.slice(1).map((list) => {
      const id = /aria-labelledby="([^"]+)"/.exec(list[1]!)![1]!;
      expect(/class="([^"]*)"/.exec(list[1]!)![1]!.split(" ")).toEqual(
        expect.arrayContaining(["grid", "grid-cols-2", "md:flex", "md:flex-col"]),
      );
      return new RegExp(`<span id="${id}" class="[^"]*">([^<]*)</span>`).exec(all)![1];
    });
    expect(names).toEqual([m.Sidebar.groupReceptionist, m.Sidebar.groupBusiness]);
  });

  // T216, T366: 44 px rows on a phone; from md, 38 px for the daily pages, which have icons, and 32 px for the two
  // groups, which have none. The current one navy on the soft cobalt fill, with a 3 px cobalt bar on its start edge
  // (logical: `start-0`, rounded on its end side).
  it("styles the rows, and fills the current one", () => {
    const row = (path: string) =>
      new RegExp(`<a [^>]*href="${prefix}/businesses/${ID}${path}"[^>]*>(.*?)</a>`).exec(out)!;
    const classes = (tag: string) => /class="([^"]*)"/.exec(tag)![1]!.split(" ");
    const current = row("");
    expect(classes(current[0])).toEqual(
      expect.arrayContaining([
        "min-h-11",
        "md:min-h-9.5",
        "rounded-lg",
        "bg-accent",
        "font-medium",
        "relative",
        "text-primary",
        "before:absolute",
        "before:start-0",
        "before:rounded-e-full",
        "before:bg-brand",
      ]),
    );
    expect(current[1]).toMatch(/^<svg aria-hidden="true"[^>]*\bstroke-primary\b/);
    expect(current[1]).toContain(`<span>${m.Sidebar.overview}</span>`);
    const daily = row("/conversations");
    expect(classes(daily[0])).toEqual(expect.arrayContaining(["text-foreground"]));
    expect(daily[1]).toMatch(/^<svg aria-hidden="true"[^>]*\bstroke-current\b/);
    const grouped = row("/details");
    expect(classes(grouped[0])).toEqual(
      expect.arrayContaining(["min-h-11", "md:min-h-8", "rounded-lg", "text-foreground"]),
    );
    expect(grouped[0]).not.toMatch(/[\s"]bg-accent[\s"]|before:/);
    expect(grouped[1]).not.toContain("<svg");
  });

  it("is 232 px wide from md up, with its border on the end side, and stacked with a bottom border below", () => {
    const nav = /<nav [^>]*class="([^"]*)"/.exec(out)![1]!.split(" ");
    expect(nav).toEqual(
      expect.arrayContaining(["md:w-58", "md:border-e", "border-b", "md:border-b-0"]),
    );
    expect(nav.some((name) => /^(?:md:)?border-(?:l|r)\b/.test(name))).toBe(false);
  });

  // T221 item 1. The white column and its end hairline run the page's whole height (the nav stretches in
  // the layout's row, no height of its own), and what is in it is a window-tall box that stays in view
  // while a long page (the setup, the Brain) scrolls, and scrolls on its own if it is taller.
  it("is a full-height column from md, with its content in a sticky, window-tall box inside", () => {
    const nav = /<nav [^>]*class="([^"]*)"/.exec(out)![1]!.split(" ");
    expect(nav).not.toEqual(expect.arrayContaining(["md:sticky"]));
    expect(nav.some((name) => /^md:(?:h|max-h)-/.test(name))).toBe(false);
    const inner = /<div data-slot="sidebar-content" class="([^"]*)">/.exec(out);
    expect(inner).not.toBeNull();
    expect(inner![1]!.split(" ")).toEqual(
      expect.arrayContaining(["md:sticky", "md:top-0", "md:h-dvh", "md:overflow-y-auto"]),
    );
    // The bar and the menu are inside it; the phone's scrim stays outside, before it.
    const at = out.indexOf('data-slot="sidebar-content"');
    expect(out.indexOf('data-slot="scrim"')).toBeLessThan(at);
    expect(out.indexOf("<bdi>Dana")).toBeGreaterThan(at);
    expect(out.indexOf(m.Sidebar.groupBusiness)).toBeGreaterThan(at);
  });

  // Decision 6. The open state is checked in a browser (tests/e2e/journey.spec.ts).
  it("starts closed on a phone: the button says so and names the rest, which only a phone hides", () => {
    const button = /<button [^>]*aria-expanded[^>]*>/.exec(out)![0];
    expect(button).toContain('aria-expanded="false"');
    expect(button).toMatch(/class="[^"]*\bmd:hidden\b/);
    const menu = /aria-controls="([^"]+)"/.exec(button)![1]!;
    const rest = out.indexOf(`<div id="${menu}" class="`);
    expect(out.slice(rest)).toMatch(/^<div [^>]*\bmax-md:hidden\b/);
    expect(out.indexOf("<bdi>Dana")).toBeLessThan(rest);
    expect(out.indexOf(m.Sidebar.groupReceptionist)).toBeGreaterThan(rest);
  });

  // U1 of the T216 review. The open menu dims the page under a scrim that a press closes; the nav is in
  // the overlay layer on a phone, and its bar (white, positioned after the scrim) and the panel paint
  // above the scrim. Closing on a press, on Escape from anywhere and when the focus leaves is checked in a
  // browser (tests/e2e/journey.spec.ts).
  it("has a phone-only scrim over the page, hidden while the menu is closed, under the bar and the panel", () => {
    const nav = /<nav [^>]*class="([^"]*)"/.exec(out)![1]!.split(" ");
    expect(nav).toEqual(expect.arrayContaining(["relative", "max-md:z-overlay"]));
    const scrim = /<div aria-hidden="true" data-slot="scrim" class="([^"]*)"><\/div>/.exec(out);
    expect(scrim).not.toBeNull();
    expect(scrim![1]!.split(" ")).toEqual(
      expect.arrayContaining(["fixed", "inset-0", "bg-overlay", "md:hidden", "hidden"]),
    );
    const bar = out.indexOf('<div class="relative flex flex-col gap-2 bg-card');
    const menu = /aria-controls="([^"]+)"/.exec(out)![1]!;
    expect(out.indexOf('data-slot="scrim"')).toBeGreaterThan(out.indexOf("<nav"));
    expect(out.indexOf('data-slot="scrim"')).toBeLessThan(bar);
    expect(bar).toBeLessThan(out.indexOf(`<div id="${menu}"`));
    expect(/<div id="[^"]+" class="([^"]*)"/.exec(out)![1]!.split(" ")).toEqual(
      expect.arrayContaining(["max-md:absolute", "max-md:z-dropdown"]),
    );
  });

  // T201 criterion 16. In the link of the Brain's page, so it is read with it.
  it.each([
    [0, null],
    [1, "1"],
    [12, "12"],
    [100, "99+"],
  ])("%i waiting: the badge is %j, and its words are in the link's name", (waiting, badge) => {
    const item = /<a [^>]*href="[^"]*\/details"[^>]*>(.*?)<\/a>/.exec(
      html(locale, <AppSidebar business={business} city={null} waiting={waiting} />),
    )![1]!;
    const shown =
      /<span aria-hidden="true" dir="ltr">([^<]*)<\/span><span class="sr-only">([^<]+)</.exec(item);
    expect(shown?.[1] ?? null).toBe(badge);
    // T216: the kit's badge, in the warning tone.
    if (badge !== null) expect(item).toMatch(/<span data-slot="badge" data-tone="warning"/);
    if (locale === "en" && waiting === 1) {
      expect(shown![2]).toBe("1 suggestion waiting for approval");
    }
  });

  it("has none of the design's other items", () => {
    for (const label of OUT_OF_SCOPE) expect(out).not.toContain(label);
  });
});

describe.each(["he", "en"] as const)("the badge of who waits, in %s (T360)", (locale) => {
  const m = catalogues[locale];
  const draw = (chats: number | null, decides = true) => {
    at.path = `/businesses/${ID}`;
    return html(
      locale,
      <AppSidebar business={business} city={null} decides={decides} chats={chats} />,
    );
  };
  const conversations = (out: string) =>
    new RegExp(`<a [^>]*href="[^"]*/conversations"[\\s\\S]*?</a>`).exec(out)![0];

  it("is on the conversations entry, with words for a screen reader and 99+ for many", () => {
    const one = conversations(draw(1));
    expect(one).toContain('<span aria-hidden="true" dir="ltr">1</span>');
    expect(one).toContain(
      `<span class="sr-only">${esc(m.Sidebar.waitingChats.match(/one \{([^}]*)\}/)![1]!.replace("#", "1"))}</span>`,
    );
    expect(conversations(draw(120))).toContain('<span aria-hidden="true" dir="ltr">99+</span>');
  });

  // A phone shows the menu closed and no tab title.
  it("is on the closed menu button too, with the same words", () => {
    const button = (out: string) =>
      /<button[^>]*aria-expanded="false"[\s\S]*?<\/button>/.exec(out)![0];
    const three = button(draw(3));
    expect(three).toContain('<span aria-hidden="true" dir="ltr">3</span>');
    expect(three).toContain(
      `<span class="sr-only">${esc(m.Sidebar.waitingChats.match(/other \{([^}]*)\}/)![1]!.replace("#", "3"))}</span>`,
    );
    expect(button(draw(0))).not.toContain("sr-only");
    expect(button(draw(3, false))).not.toContain("sr-only");
  });

  it("is not drawn for none, for a number that is not known, or for who gets no badge", () => {
    for (const out of [draw(0), draw(null), draw(3, false)]) {
      expect(conversations(out)).not.toContain("sr-only");
    }
  });
});

// T371: the page on its way is the current one before the address changes. The move itself is checked in a browser
// (tests/e2e/menu-navigation.spec.ts).
describe("while another page is on its way", () => {
  const during = (pending: string | null) => {
    at.path = `/businesses/${ID}/details`;
    return html(
      "he",
      <NavigationContext.Provider value={{ pending, go: () => undefined }}>
        <AppSidebar business={business} city={null} />
        <PageColumn>
          <main>old page</main>
        </PageColumn>
      </NavigationContext.Provider>,
    );
  };
  const current = (out: string) =>
    [...out.matchAll(/<a\b[^>]*aria-current[^>]*>/g)].map(
      ([tag]) => /href="([^"]*)"/.exec(tag)![1],
    );

  it("marks its row, hides the old page and says it is loading", () => {
    const out = during(`/businesses/${ID}/publish`);
    expect(current(out)).toEqual([`/businesses/${ID}/publish`]);
    expect(out).toContain(`<p role="status" class="sr-only">${catalogues.he.Loading.label}</p>`);
    expect(out).toMatch(/<div class="[^"]*\binvisible\b[^"]*"><div data-slot="page-loading"/);
    expect(out).toContain("<main>old page</main>");
  });

  it("shows the page and no loading state when none is", () => {
    const out = during(null);
    expect(current(out)).toEqual([`/businesses/${ID}/details`]);
    expect(out).not.toContain('role="status"');
    expect(out).toMatch(/<div class="(?:(?!invisible)[^"])*"><main>old page/);
  });
});
