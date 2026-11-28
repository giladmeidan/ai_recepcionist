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
  ])("gives the form /account for %s", async (_name, next) => {
    expect(await render("he", next)).toContain('name="next" value="/account"');
  });

  it("is a 404 for a locale that does not exist", async () => {
    await expect(render("xx")).rejects.toMatchObject({ digest: expect.stringContaining("404") });
  });
});
