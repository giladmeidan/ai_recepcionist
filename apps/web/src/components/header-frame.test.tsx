import { renderToStaticMarkup } from "react-dom/server";
import { NextIntlClientProvider } from "next-intl";
import { describe, expect, it, vi } from "vitest";
import en from "../../messages/en.json";
import he from "../../messages/he.json";
import ForgotPasswordLayout from "../app/[locale]/forgot-password/layout";
import SignInLayout from "../app/[locale]/sign-in/layout";
import SignUpLayout from "../app/[locale]/sign-up/layout";
import { expectHeaderFrame, html } from "../test-support/businesses";
import { HeaderFrame } from "./header-frame";

vi.mock("next/navigation", async (original) =>
  (await import("../test-support/navigation")).withNavigation(await original()),
);

const catalogues = { he, en } as const;
const render = (locale: "he" | "en", account?: "link" | "current") =>
  renderToStaticMarkup(
    <NextIntlClientProvider locale={locale} messages={catalogues[locale]} timeZone="Asia/Jerusalem">
      <HeaderFrame account={account}>
        <main>page body</main>
      </HeaderFrame>
    </NextIntlClientProvider>,
  );
const headerOf = (out: string) => /<header\b.*?<\/header>/s.exec(out)![0];

// T073 D3: the header that used to live in the root layout, now a component each page group puts
// around itself (a nested layout cannot remove a header the root layout renders).
describe.each(["he", "en"] as const)("HeaderFrame in %s", (locale) => {
  it("is the app shell's header: the mark, the product name, the language switch, then the page", () => {
    const out = render(locale);
    expect(out.match(/<header\b/g)).toHaveLength(1);
    expect(out).toContain(
      '<path d="M13.5 6.5H20L8.1 20.5H4.6q-3 0-1.06-2.29z" class="fill-primary stroke-primary">',
    );
    expect(out).toContain(
      `<span lang="en" class="text-base font-semibold tracking-tight text-foreground">${he.Header.productName}</span>`,
    );
    const other = locale === "he" ? "en" : "he";
    expect(out).toMatch(
      new RegExp(
        // T216: a decorative globe before the name, so the link is named by the language alone.
        `<a [^>]*hrefLang="${other}"[^>]*><svg aria-hidden="true"[^>]*>.*?</svg><span>${catalogues[locale].LocaleSwitch.names[other]}</span></a>`,
      ),
    );
    expect(out.indexOf("</header>")).toBeLessThan(out.indexOf("page body"));
    expect(out).toContain("<main>page body</main>");
  });
});

// The layouts that do nothing but add the header. `frames.test.ts` sees that they name it; this sees
// that they draw it, once, around the page. The home layout also reads the session (T228), so these
// two checks of it are in its own test, `(shell)/layout.test.tsx`.
describe.each([
  ["sign-in", SignInLayout],
  ["sign-up", SignUpLayout],
  ["forgot-password", ForgotPasswordLayout],
])("the %s layout", (_name, Layout) => {
  it.each(["he", "en"] as const)("is the header frame around the page (%s)", (locale) => {
    const out = html(
      locale,
      <Layout>
        <main>page body</main>
      </Layout>,
    );
    expectHeaderFrame(out, locale);
    expect(out.match(/<main>page body<\/main>/g)).toHaveLength(1);
  });
});

// T075 D1-D3, D6: the two entries are drawn only when the caller says so. The frame reads no cookie.
describe.each(["he", "en"] as const)("HeaderFrame with the account entries in %s", (locale) => {
  const m = catalogues[locale];
  const prefix = locale === "he" ? "" : "/en";
  const other = locale === "he" ? "en" : "he";

  // A2: no prop, no change. The header is what T073 drew, character for character: its row, the
  // logo (the mark and the name, T216's BrandLogo), the switch; nothing wrapped, no group. T216 made it
  // white with a 64 px row.
  it("without the prop, the header's markup is exactly T073's: the row, the mark and name, the switch", () => {
    const header = headerOf(render(locale));
    const mark =
      /<span dir="ltr" class="inline-flex items-center gap-2\.5">.*?<\/span><\/span>/s.exec(
        header,
      )![0];
    const switchLink = /<a hrefLang=.*?<\/a>/s.exec(header)![0];
    expect(header).toBe(
      '<header class="border-b bg-card"><div class="mx-auto flex min-h-16 w-full max-w-3xl items-center justify-between gap-x-4 gap-y-2 px-4 py-2.5 sm:px-6">' +
        mark +
        switchLink +
        "</div></header>",
    );
    expect(header).not.toContain("flex-wrap");
    expect(header).not.toContain("<form");
    expect(header).not.toContain("/account");
  });

  it('with account="link": the link to the account, the sign-out form, then the switch, in that order, in the header', () => {
    const out = render(locale, "link");
    const header = headerOf(out);
    const order = [
      `href="${prefix}/account"`,
      `>${m.Account.title}</a>`,
      "<form",
      `<input type="hidden" name="locale" value="${locale}"/>`,
      `${m.Account.signOut}`,
      `hrefLang="${other}"`,
    ];
    const positions = order.map((part) => header.indexOf(part));
    expect(positions.every((at) => at >= 0)).toBe(true);
    expect(positions).toEqual([...positions].sort((a, b) => a - b));
    expect(out.indexOf("</header>")).toBeLessThan(out.indexOf("page body"));
    expect(header).not.toContain("aria-current");
    expect(header.match(/<form\b/g)).toHaveLength(1);
    expect(header.match(/<button\b/g)).toHaveLength(1);
  });

  it('with account="current": the same, and the link is the current page', () => {
    const header = headerOf(render(locale, "current"));
    expect(header).toMatch(
      new RegExp(
        `<a [^>]*aria-current="page"[^>]*href="${prefix}/account"[^>]*>${m.Account.title}</a>`,
      ),
    );
    expect(header.match(/aria-current/g)).toHaveLength(1);
    expect(header.match(/<form\b/g)).toHaveLength(1);
  });

  // T075 UX-2: a sighted owner on `/account` sees which item is the current page, as the sidebar's
  // current item does (T216: navy text on the soft cobalt fill). Same box: only colours change.
  it('with account="current": the link looks like the current page, with the same box as the other pages', () => {
    const classesOf = (account: "link" | "current") =>
      /<a [^>]*class="([^"]*)"[^>]*href="[^"]*\/account"/
        .exec(headerOf(render(locale, account)))![1]!
        .split(" ");
    const current = classesOf("current");
    const plain = classesOf("link");
    expect(current).toEqual(expect.arrayContaining(["bg-accent", "text-primary"]));
    expect(current).not.toContain("bg-transparent");
    expect(current).not.toContain("text-muted-foreground");
    expect(plain).not.toContain("bg-accent");
    expect(plain).toEqual(expect.arrayContaining(["bg-transparent", "text-muted-foreground"]));
    const box = (list: string[]) =>
      list
        .filter((name) =>
          /^(?:h|w|p[xy]?|m[a-z]?|gap|border|text-(?:sm|base|xs))(?:-|$)/.test(name),
        )
        .sort();
    expect(box(current)).toEqual(box(plain));
  });

  // D6: both are the kit's quiet button, 44 px; T216 made the switch quiet too (ghost, with a globe).
  // The three controls are one group, which wraps as a whole to a second row (the row may wrap only
  // when it has the group).
  it("draws both entries and the switch as quiet (ghost) controls, and wraps the group as one", () => {
    const header = headerOf(render(locale, "link"));
    const link = /<a [^>]*class="([^"]*)"[^>]*href="[^"]*\/account"/.exec(header)![1]!.split(" ");
    expect(link).toEqual(expect.arrayContaining(["h-11", "text-muted-foreground"]));
    expect(header).toMatch(/<button[^>]*data-variant="ghost"/);
    const switchLink = /<a hrefLang=[^>]*class="([^"]*)"[^>]*>(<svg[^>]*>)/.exec(header)!;
    expect(switchLink[1]!.split(" ")).toEqual(expect.arrayContaining(["h-11", "bg-transparent"]));
    expect(switchLink[2]).toContain('aria-hidden="true"');
    const row = /<header[^>]*><div class="([^"]*)"/.exec(header)![1]!.split(" ");
    expect(row).toEqual(expect.arrayContaining(["flex", "flex-wrap", "justify-between"]));
    const group = /<\/span><div class="([^"]*)"><a [^>]*href="[^"]*\/account"/.exec(header);
    expect(group, "one group around the three controls").not.toBeNull();
    expect(group![1]!.split(" ")).toContain("flex");
    expect(header).not.toMatch(/\border-\d|\border-first|\border-last/);
    expect(header).not.toMatch(/\b(?:ml|mr|pl|pr|left|right)-/);
  });
});

// D2: the pages that have not passed `requireUser`, and the frame's own default: no entries, whatever
// the browser holds. `HeaderFrame` reads no cookie, so it cannot know.
describe.each(["he", "en"] as const)("the pages with no session check, in %s", (locale) => {
  it.each([
    ["sign-in", SignInLayout],
    ["sign-up", SignUpLayout],
    ["forgot-password", ForgotPasswordLayout],
  ])("the %s layout has neither entry", (_name, Layout) => {
    const out = html(
      locale,
      <Layout>
        <main>page body</main>
      </Layout>,
    );
    expect(out).not.toContain("/account");
    expect(out).not.toContain("<form");
    expect(out).not.toContain("<button");
    expect(out).not.toContain(catalogues[locale].Account.signOut);
  });
});
