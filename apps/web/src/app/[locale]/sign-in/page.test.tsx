import { createTranslator, NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import en from "../../../../messages/en.json";
import he from "../../../../messages/he.json";

const catalogues = { he, en } as const;
// `getTranslations` needs the request config the Next plugin sets up; a plain translator does the same job.
vi.mock("next-intl/server", () => ({
  getTranslations: async ({ locale, namespace }: { locale: "he" | "en"; namespace: "SignIn" }) =>
    createTranslator({ locale, messages: catalogues[locale], namespace }),
}));

import SignInPage from "./page";

async function render(locale: string, next?: string | string[]) {
  const element = await SignInPage({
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

describe("sign-in page", () => {
  it.each([
    ["he", he],
    ["en", en],
  ] as const)(
    "shows the title and the form in %s, and gives the form its own locale",
    async (locale, m) => {
      const html = await render(locale);
      expect(html).toContain(m.SignIn.title);
      expect(html).toContain(`name="locale" value="${locale}"`);
    },
  );

  it("puts the title, the form and the cross link in one card", async () => {
    const html = await render("en");
    const card = /<main><div data-slot="card" class="([^"]*)"><h1 class="([^"]*)"/.exec(html);
    expect(card, "the card opens right after <main>, with the title first").toBeTruthy();
    for (const expected of ["bg-card", "border", "rounded-xl"]) {
      expect(card![1]!.split(" ")).toContain(expected);
    }
    expect(card![2]).toBe("text-2xl font-medium");
    // The sentence with the link is the card's last child.
    expect(html).toMatch(/<\/form><p class="[^"]*">.*<a [^>]*>[^<]*<\/a>[^<]*<\/p><\/div><\/main>/);
  });

  it("passes a safe next path to the form", async () => {
    expect(await render("en", "/a/b")).toContain('name="next" value="/a/b"');
  });

  it.each([
    ["none", undefined],
    ["a hostile one", "//evil.example"],
    ["a dot segment hiding a double slash", "/.//evil.example"],
    ["a scheme", "https://evil.example"],
    ["a list of values", ["/a", "/b"]],
    ["an empty one", ""],
  ])("gives the form /businesses for %s", async (_name, next) => {
    expect(await render("he", next)).toContain('name="next" value="/businesses"');
  });

  describe.each([
    ["he", "/sign-up"],
    ["en", "/en/sign-up"],
  ] as const)("the link to sign-up in %s", (locale, path) => {
    const m = catalogues[locale];
    const text = m.SignIn.noAccount.replace(/<\/?link>/g, "");
    const link = m.SignIn.noAccount.match(/<link>(.*)<\/link>/)![1];

    it("is a sentence with the words linked to sign-up", async () => {
      const html = await render(locale);
      expect(html).toMatch(new RegExp(`<a[^>]*href="${path}"[^>]*>${link}</a>`));
      expect(html.replace(/<[^>]+>/g, "")).toContain(text);
      expect(html.indexOf("</form>")).toBeLessThan(
        html.search(new RegExp(`<a[^>]*href="${path}"`)),
      );
    });

    it("carries a non-default safe next", async () => {
      const html = await render(locale, "/a/b");
      expect(html).toMatch(new RegExp(`<a[^>]*href="${path}\\?next=%2Fa%2Fb"`));
    });

    it.each(["//evil.example", "/.//evil.example", "https://evil.example", ""])(
      "carries no next for %j",
      async (next) => {
        const html = await render(locale, next);
        expect(html).toMatch(new RegExp(`<a[^>]*href="${path}"`));
        expect(html).not.toContain("evil");
      },
    );

    it("carries /account, which is no longer the default", async () => {
      expect(await render(locale, "/account")).toMatch(
        new RegExp(`<a[^>]*href="${path}\\?next=%2Faccount"`),
      );
    });

    it("carries no next for /businesses", async () => {
      expect(await render(locale, "/businesses")).toMatch(new RegExp(`<a[^>]*href="${path}"`));
    });
  });

  it("is a 404 for a locale that does not exist", async () => {
    await expect(render("xx")).rejects.toMatchObject({ digest: expect.stringContaining("404") });
  });
});
