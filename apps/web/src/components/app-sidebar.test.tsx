import { describe, expect, it, vi } from "vitest";
import { catalogues, esc, html, ID, view } from "../test-support/businesses";
import { AppSidebar } from "./app-sidebar";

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

  it("holds, in order: the mark and name, the menu button, the business, the groups, the list, the account link, sign-out, the switch", () => {
    const order = [
      '<path d="M13.5 6.5H20L8.1 20.5H4.6q-3 0-1.06-2.29z" class="fill-primary stroke-primary">',
      `<span lang="en" class="text-base font-semibold tracking-tight text-foreground">${m.Header.productName}</span>`,
      m.Sidebar.menu,
      "<bdi>Dana &amp; &lt;b&gt;Sons&lt;/b&gt;</bdi>",
      m.Categories.barbershop,
      m.Sidebar.groupDaily,
      `href="${prefix}/businesses/${ID}"`,
      m.Sidebar.overview,
      `href="${prefix}/businesses/${ID}/conversations"`,
      m.Sidebar.conversations,
      m.Sidebar.groupSetup,
      `href="${prefix}/businesses/${ID}/setup"`,
      m.Sidebar.setup,
      `href="${prefix}/businesses/${ID}/details"`,
      m.Sidebar.details,
      `href="${prefix}/businesses/${ID}/receptionist"`,
      m.Sidebar.receptionist,
      `href="${prefix}/businesses/${ID}/integrations"`,
      m.Sidebar.integrations,
      `href="${prefix}/businesses/${ID}/playground"`,
      m.Sidebar.playground,
      `href="${prefix}/businesses/${ID}/simulation"`,
      m.Sidebar.simulation,
      `href="${prefix}/businesses/${ID}/publish"`,
      m.Sidebar.publish,
      `href="${prefix}/businesses/${ID}/billing"`,
      m.Sidebar.billing,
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

  // T348: our diary's page is in the setup group, after the Brain, only when the business books in our own diary.
  it("shows the team's page only with our diary, and marks it as the current one there", () => {
    const link = `href="${prefix}/businesses/${ID}/diary/staff"`;
    expect(out).not.toContain(link);
    expect(out).not.toContain(`<span>${m.Sidebar.staff}</span>`);
    at.path = `${prefix}/businesses/${ID}/diary/staff`;
    const own = html(locale, <AppSidebar business={business} city={null} diary />);
    const current = [...own.matchAll(/<a\b[^>]*aria-current[^>]*>/g)].map(([tag]) => tag);
    expect(current).toHaveLength(1);
    expect(current[0]).toContain(link);
    expect(own.indexOf(`href="${prefix}/businesses/${ID}/details"`)).toBeLessThan(
      own.indexOf(link),
    );
    expect(own.indexOf(link)).toBeLessThan(
      own.indexOf(`href="${prefix}/businesses/${ID}/receptionist"`),
    );
    // With Google, the page still opens; nothing in the sidebar claims to be it.
    expect(html(locale, <AppSidebar business={business} city={null} />)).not.toContain(link);
  });

  // T349: the day's diary is in the daily group, after the overview, with the same condition.
  it("shows the diary only with our diary, and marks it as the current one there", () => {
    const link = `href="${prefix}/businesses/${ID}/diary"`;
    at.path = `${prefix}/businesses/${ID}/diary`;
    const own = html(locale, <AppSidebar business={business} city={null} diary />);
    const current = [...own.matchAll(/<a\b[^>]*aria-current[^>]*>/g)].map(([tag]) => tag);
    expect(current).toHaveLength(1);
    expect(current[0]).toContain(link);
    expect(own.indexOf(link)).toBeLessThan(
      own.indexOf(`href="${prefix}/businesses/${ID}/conversations"`),
    );
    expect(html(locale, <AppSidebar business={business} city={null} />)).not.toContain(link);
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
    const row = /<div class="([^"]*\bmt-auto\b[^"]*)"><a [^>]*href="[^"]*\/account"/.exec(out)!;
    expect(row[1]!.split(" ")).toEqual(
      expect.arrayContaining(["flex", "flex-wrap", "md:flex-col"]),
    );
    const account = /<a [^>]*class="([^"]*)"[^>]*href="[^"]*\/account"/.exec(out)![1]!;
    expect(account.split(" ")).toEqual(
      expect.arrayContaining(["h-11", "md:h-10", "rounded-lg", "text-muted-foreground"]),
    );
    expect(account.split(" ")).not.toContain("bg-accent");
    expect(tail).not.toMatch(/aria-current/);
    // UX-1: the button's label has the items' weight (400), not the button's own 500.
    const button = /<button [^>]*class="([^"]*)"/.exec(tail)![1]!.split(" ");
    expect(button).toContain("font-normal");
    expect(button).toEqual(
      expect.arrayContaining(["h-11", "md:h-10", "text-start", "justify-start"]),
    );
    // A hairline above the three, which separates them from the pages.
    expect(row[1]!.split(" ")).toContain("border-t");
  });

  // UX-1: leaving the business is not one of its pages. The link comes after the groups, outside them.
  it("has the link to the list after the groups, outside them", () => {
    const groups = [
      ...out.matchAll(/<div class="[^"]*"><span[^>]*>([^<]*)<\/span>(<a .*?)<\/div>/g),
    ];
    expect(groups.map((group) => group[1])).toEqual([m.Sidebar.groupDaily, m.Sidebar.groupSetup]);
    // The daily group has the overview and the conversations; the setup group has the setup agent, the details, the receptionist's settings,
    // the connections, the playground, the simulation and publishing and billing.
    expect(groups.map((group) => group[2]!.match(/<a /g)!.length)).toEqual([2, 8]);
    const last = groups.at(-1)!;
    expect(out.slice(last.index + last[0].length)).toMatch(
      new RegExp(`^<a [^>]*href="${prefix}/businesses"><span>${m.Sidebar.allBusinesses}`),
    );
  });

  // T216: 40 px from md, 44 px on a phone; the current one navy on the soft cobalt fill, with a 3 px
  // cobalt bar on its start edge (logical: `start-0`, rounded on its end side).
  it("styles the items: 40 px (44 on a phone), 10 px radius; the current one filled, navy, weight 500, a cobalt bar at its start, its icon navy", () => {
    const current = /<a [^>]*aria-current="page"[^>]*>(.*?)<\/a>/.exec(out)!;
    const classes = /class="([^"]*)"/.exec(current[0])![1]!.split(" ");
    expect(classes).toEqual(
      expect.arrayContaining(["h-11", "md:h-10", "rounded-lg", "bg-accent", "font-medium"]),
    );
    expect(classes).toEqual(
      expect.arrayContaining([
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
    const other = /<a [^>]*href="[^"]*\/details"[^>]*>(.*?)<\/a>/.exec(out)!;
    expect(/class="([^"]*)"/.exec(other[0])![1]!.split(" ")).toEqual(
      expect.arrayContaining(["h-11", "md:h-10", "rounded-lg", "text-muted-foreground"]),
    );
    expect(other[0]).not.toMatch(/[\s"]bg-accent[\s"]|before:/);
    expect(other[1]).toMatch(/^<svg aria-hidden="true"[^>]*\bstroke-current\b/);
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
    expect(out.indexOf(m.Sidebar.groupDaily)).toBeGreaterThan(at);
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
    expect(out.indexOf(m.Sidebar.groupDaily)).toBeGreaterThan(rest);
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
  const draw = (chats?: { waiting: number | null }) => {
    at.path = `/businesses/${ID}`;
    return html(locale, <AppSidebar business={business} city={null} chats={chats} />);
  };
  const conversations = (out: string) =>
    new RegExp(`<a [^>]*href="[^"]*/conversations"[\\s\\S]*?</a>`).exec(out)![0];

  it("is on the conversations entry, with words for a screen reader and 99+ for many", () => {
    const one = conversations(draw({ waiting: 1 }));
    expect(one).toContain('<span aria-hidden="true" dir="ltr">1</span>');
    expect(one).toContain(
      `<span class="sr-only">${esc(m.Sidebar.waitingChats.match(/one \{([^}]*)\}/)![1]!.replace("#", "1"))}</span>`,
    );
    expect(conversations(draw({ waiting: 120 }))).toContain(
      '<span aria-hidden="true" dir="ltr">99+</span>',
    );
  });

  // A phone shows the menu closed and no tab title.
  it("is on the closed menu button too, with the same words", () => {
    const button = (out: string) =>
      /<button[^>]*aria-expanded="false"[\s\S]*?<\/button>/.exec(out)![0];
    const three = button(draw({ waiting: 3 }));
    expect(three).toContain('<span aria-hidden="true" dir="ltr">3</span>');
    expect(three).toContain(
      `<span class="sr-only">${esc(m.Sidebar.waitingChats.match(/other \{([^}]*)\}/)![1]!.replace("#", "3"))}</span>`,
    );
    expect(button(draw({ waiting: 0 }))).not.toContain("sr-only");
    expect(button(draw())).not.toContain("sr-only");
  });

  it("is not drawn for none, for a number that is not known, or for who gets no badge", () => {
    for (const chats of [{ waiting: 0 }, { waiting: null }, undefined]) {
      expect(conversations(draw(chats))).not.toContain("sr-only");
    }
  });
});
