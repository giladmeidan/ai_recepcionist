import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import en from "../../../../messages/en.json";
import he from "../../../../messages/he.json";
import HomePage from "./page";

const catalogues = { he, en } as const;

describe.each([
  ["he", "/sign-in", "/sign-up"],
  ["en", "/en/sign-in", "/en/sign-up"],
] as const)("home page in %s", (locale, signIn, signUp) => {
  const m = catalogues[locale];
  const html = renderToStaticMarkup(
    <NextIntlClientProvider locale={locale} messages={m} timeZone="Asia/Jerusalem">
      <HomePage />
    </NextIntlClientProvider>,
  );

  it("has the sign-in link, as before", () => {
    expect(html).toMatch(new RegExp(`<a[^>]*href="${signIn}"[^>]*>${m.Home.signIn}</a>`));
  });

  it("has a sign-up link next to it, as an outline button", () => {
    expect(html).toMatch(new RegExp(`<a[^>]*href="${signUp}"[^>]*>${m.Home.signUp}</a>`));
    const signUpTag = new RegExp(`<a[^>]*href="${signUp}"[^>]*>`).exec(html)![0];
    const signInTag = new RegExp(`<a[^>]*href="${signIn}"[^>]*>`).exec(html)![0];
    expect(signUpTag).toContain("border-border");
    expect(signInTag).not.toContain("border-border");
    expect(html.indexOf(signIn)).toBeLessThan(html.indexOf(signUp));
  });
});
