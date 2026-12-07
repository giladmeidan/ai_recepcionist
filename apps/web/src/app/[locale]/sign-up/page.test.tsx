import { createTranslator, NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import en from "../../../../messages/en.json";
import he from "../../../../messages/he.json";

const catalogues = { he, en } as const;
// `getTranslations` needs the request config the Next plugin sets up; a plain translator does the same job.
vi.mock("next-intl/server", () => ({
  getTranslations: async ({
    locale,
    namespace,
  }: {
    locale: "he" | "en";
    namespace: "SignIn" | "SignUp";
  }) => createTranslator({ locale, messages: catalogues[locale], namespace }),
}));

// Whether Auth offers Google (T215): off unless a test turns it on.
const google = vi.hoisted(() => ({ enabled: false }));
vi.mock("../../../auth/auth-settings", () => ({ isGoogleEnabled: async () => google.enabled }));
beforeEach(() => {
  google.enabled = false;
});

import SignUpPage, { generateMetadata } from "./page";

async function render(locale: string, next?: string | string[]) {
  const element = await SignUpPage({
    params: Promise.resolve({ locale }),
    searchParams: Promise.resolve(next === undefined ? {} : { next }),
  });
  const messages = catalogues[locale === "en" ? "en" : "he"];
  return renderToStaticMarkup(
    <NextIntlClientProvider
      locale={locale === "en" ? "en" : "he"}
      messages={messages}
      timeZone="Asia/Jerusalem"
    >
      {element}
    </NextIntlClientProvider>,
  );
}

describe("sign-up page", () => {
  // T214: a title with one line saying what the page does, and the other-page link set apart under a rule.
  it.each([
    ["he", he],
    ["en", en],
  ] as const)(
    "has a description under the title and a ruled link line, in %s",
    async (locale, m) => {
      const html = await render(locale);
      expect(html).toContain(
        `</h1><p class="mt-1.5 text-sm text-muted-foreground">${m.AuthLook.signUpIntro}</p>`,
      );
      expect(html).toMatch(
        /<\/form><div class="mt-5 flex items-center[^"]*"><span[^>]*><\/span><p /,
      );
    },
  );

  it.each([
    ["he", he],
    ["en", en],
  ] as const)(
    "shows the title and the sign-up form in %s, and gives the form its own locale",
    async (locale, m) => {
      const html = await render(locale);
      expect(html).toMatch(new RegExp(`<h1[^>]*>${m.SignUp.title}</h1>`));
      expect(html).toContain(`name="locale" value="${locale}"`);
      expect(html).toContain('autoComplete="new-password"');
      expect(html).toMatch(/<main>/);
    },
  );

  it.each([
    ["he", he],
    ["en", en],
  ] as const)("has the page title from SignUp.pageTitle in %s", async (locale, m) => {
    expect(await generateMetadata({ params: Promise.resolve({ locale }) })).toEqual({
      title: m.SignUp.pageTitle,
    });
    expect(await generateMetadata({ params: Promise.resolve({ locale: "xx" }) })).toEqual({});
  });

  it("passes a safe next path to the form", async () => {
    expect(await render("en", "/a/b")).toContain('name="next" value="/a/b"');
  });

  it.each([
    ["none", undefined],
    ["a hostile one", "//evil.example"],
    ["a dot segment hiding a double slash", "/.//evil.example"],
    ["a scheme", "https://evil.example"],
    ["a backslash", "/\\evil.example"],
    ["an encoded double slash", "/%2F%2Fevil.example"],
    ["a list of values", ["/a", "/b"]],
    ["an empty one", ""],
  ])("gives the form /businesses for %s", async (_name, next) => {
    for (const locale of ["he", "en"]) {
      const html = await render(locale, next);
      expect(html).toContain('name="next" value="/businesses"');
      expect(html).not.toContain("evil");
    }
  });

  describe.each([
    ["he", "/sign-in"],
    ["en", "/en/sign-in"],
  ] as const)("the link to sign-in in %s", (locale, path) => {
    const m = catalogues[locale];
    const link = m.SignUp.haveAccount.match(/<link>(.*)<\/link>/)![1];

    it("is a sentence with the words linked to sign-in, under the form", async () => {
      const html = await render(locale);
      expect(html).toMatch(new RegExp(`<a[^>]*href="${path}"[^>]*>${link}</a>`));
      expect(html.replace(/<[^>]+>/g, "")).toContain(
        m.SignUp.haveAccount.replace(/<\/?link>/g, ""),
      );
      expect(html.indexOf("</form>")).toBeLessThan(
        html.search(new RegExp(`<a[^>]*href="${path}"`)),
      );
    });

    it("carries a non-default safe next", async () => {
      expect(await render(locale, "/a/b")).toMatch(
        new RegExp(`<a[^>]*href="${path}\\?next=%2Fa%2Fb"`),
      );
    });

    it("carries /account, which is no longer the default", async () => {
      expect(await render(locale, "/account")).toMatch(
        new RegExp(`<a[^>]*href="${path}\\?next=%2Faccount"`),
      );
    });

    it.each(["//evil.example", "/.//evil.example", "https://evil.example", "", "/businesses"])(
      "carries no next for %j",
      async (next) => {
        const html = await render(locale, next);
        expect(html).toMatch(new RegExp(`<a[^>]*href="${path}"`));
        expect(html).not.toContain("evil");
      },
    );
  });

  it("puts the title, the form and the cross link in one card", async () => {
    const html = await render("en");
    const card =
      /<main><div data-slot="card" class="([^"]*)"><div dir="ltr"[^>]*><svg[\s\S]*?<\/svg><span lang="en"[^>]*>AI Business OS<\/span><\/div><div class="text-center"><h1 class="([^"]*)"/.exec(
        html,
      );
    expect(card, "the card opens right after <main>, with the mark, then the title").toBeTruthy();
    for (const expected of ["bg-card/85", "border", "rounded-2xl"]) {
      expect(card![1]!.split(" ")).toContain(expected);
    }
    expect(card![2]).toBe("text-2xl leading-tight font-medium sm:text-3xl");
    // The sentence with the link, between its two lines, is the card's last child.
    expect(html).toMatch(
      /<\/form>[\s\S]*<p class="[^"]*">[^<]*<a [^>]*>[^<]*<\/a>[^<]*<\/p><span[^>]*><\/span><\/div><\/div><\/main>/,
    );
  });

  it("keeps the cross link's 44 px tap target off its focus ring: inline, with a ::after target", async () => {
    const html = await render("en");
    const classes = /<a class="([^"]*)" href="\/en\/sign-in"/.exec(html)?.[1] ?? "";
    // Inline, so the global outline hugs the word, with room beside it for the neighbouring text.
    expect(classes).not.toMatch(/(^|\s)(inline-flex|flex|block|inline-block|min-h-|h-)/);
    expect(classes).toContain("mx-1");
    // The 44 px target is an invisible pseudo-element, 14 px above and below the word.
    for (const expected of [
      "relative",
      "after:absolute",
      "after:-inset-y-3.5",
      "after:-inset-x-1",
    ]) {
      expect(classes.split(" ")).toContain(expected);
    }
    // The 2 px emerald outline comes from `:focus-visible` in globals.css (it shows in forced-colours
    // mode, and on a card). A class that hid it, or drew a ring with an offset colour, would be wrong.
    expect(classes).not.toMatch(/outline-|ring/);
    expect(classes).toContain("text-primary");
    expect(classes).toContain("hover:text-primary-hover");
  });

  it("is a 404 for a locale that does not exist", async () => {
    await expect(render("xx")).rejects.toMatchObject({ digest: expect.stringContaining("404") });
  });
});

// T215: "Continue with Google" above the form when Auth says Google is on.
describe("Continue with Google on the sign-up page", () => {
  it.each([
    ["he", he],
    ["en", en],
  ] as const)("is not on the page when Auth says Google is off (%s)", async (locale, m) => {
    const html = await render(locale);
    expect(html).not.toContain(m.Google.button);
    expect(html).not.toContain("google-g.svg");
  });

  it.each([
    ["he", he],
    ["en", en],
  ] as const)("is above the form with the divider between, in %s", async (locale, m) => {
    google.enabled = true;
    const html = await render(locale, "/a/b");
    expect(html).toContain(m.Google.button);
    expect(html).toContain(`name="locale" value="${locale}"`);
    expect(html.indexOf(m.AuthLook.signUpIntro)).toBeLessThan(html.indexOf(m.Google.button));
    const or = html.indexOf(`>${m.Google.or}<`);
    expect(html.indexOf(m.Google.button)).toBeLessThan(or);
    expect(or).toBeLessThan(html.indexOf(`>${m.SignIn.email}<`));
    expect(html.match(/name="next" value="\/a\/b"/g)).toHaveLength(2); // the button's and the form's
  });
});
