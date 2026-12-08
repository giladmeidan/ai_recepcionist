import { createTranslator, NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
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
    namespace: "ForgotPassword";
  }) => createTranslator({ locale, messages: catalogues[locale], namespace }),
}));
vi.mock("../../../auth/recovery-actions", () => ({ requestPasswordResetAction: vi.fn() }));

import ForgotPasswordPage, { generateMetadata } from "./page";

async function render(locale: string, error?: string | string[]) {
  const element = await ForgotPasswordPage({
    params: Promise.resolve({ locale }),
    searchParams: Promise.resolve(error === undefined ? {} : { error }),
  });
  const l = locale === "en" ? "en" : "he";
  return renderToStaticMarkup(
    <NextIntlClientProvider locale={l} messages={catalogues[l]} timeZone="Asia/Jerusalem">
      {element}
    </NextIntlClientProvider>,
  );
}

describe.each([
  ["he", he, "/sign-in"],
  ["en", en, "/en/sign-in"],
] as const)("the forgot-password page in %s", (locale, m, signInPath) => {
  // T217: the panel is the frame's (the layout's `AuthFrame`); the page opens with its heading.
  it("opens <main> with the mark, the title and the intro", async () => {
    const html = await render(locale);
    expect(html).toMatch(/^<main><div class="[^"]*\btext-center\b[^"]*"><svg aria-hidden="true"/);
    expect(html).toMatch(new RegExp(`<h1[^>]*>${m.ForgotPassword.title}</h1>`));
    expect(html.replaceAll("&#x27;", "'")).toContain(m.ForgotPassword.intro);
  });

  it("has an email field with a visible label, typed and autofilled as an email, left to right", async () => {
    const html = await render(locale);
    expect(html).toMatch(new RegExp(`<label[^>]*for="email"[^>]*>${m.SignIn.email}</label>`));
    const input = /<input[^>]*id="email"[^>]*>/.exec(html)?.[0] ?? "";
    expect(input).toContain('type="email"');
    expect(input).toContain('autoComplete="email"');
    expect(input).toContain('dir="ltr"');
    expect(input).toContain('name="email"');
  });

  it("has the submit button and gives the form its own locale", async () => {
    const html = await render(locale);
    expect(html).toContain(`name="locale" value="${locale}"`);
    expect(html).toMatch(new RegExp(`<button[^>]*type="submit"[^>]*>.*${m.ForgotPassword.submit}`));
  });

  it("links back to sign-in, after the form, with no next", async () => {
    const html = await render(locale);
    const link = m.ForgotPassword.backToSignIn.replace(/<\/?link>/g, "");
    expect(html).toMatch(new RegExp(`<a[^>]*href="${signInPath}"[^>]*>${link}</a>`));
    expect(html.indexOf("</form>")).toBeLessThan(
      html.search(new RegExp(`<a[^>]*href="${signInPath}"`)),
    );
  });

  it("has the title in the document title", async () => {
    expect(await generateMetadata({ params: Promise.resolve({ locale }) })).toEqual({
      title: m.ForgotPassword.pageTitle,
    });
  });

  it("has no next in any link or field, and no mention of one", async () => {
    const html = await render(locale);
    expect(html).not.toMatch(/name="next"/);
    expect(html).not.toMatch(/[?&]next=/);
  });

  it("keeps the order email, submit, sign-in link in the page, so the tab order follows", async () => {
    const html = await render(locale);
    const email = html.indexOf('id="email"');
    const submit = html.indexOf('type="submit"');
    const link = html.search(new RegExp(`<a[^>]*href="${signInPath}"`));
    expect(email).toBeGreaterThan(-1);
    expect(submit).toBeGreaterThan(email);
    expect(link).toBeGreaterThan(submit);
  });
});

// T092 B3, D9: the page reads one thing from the query, `error`, and only two values of it.
describe.each([
  ["he", he],
  ["en", en],
] as const)("the notice on the page in %s", (locale, m) => {
  const textOf = (html: string) => html.replaceAll("&#x27;", "'");

  it("?error=link shows linkInvalid above the form", async () => {
    const html = textOf(await render(locale, "link"));
    expect(html).toContain(m.ForgotPassword.linkInvalid);
    expect(html.indexOf(m.ForgotPassword.linkInvalid)).toBeLessThan(html.indexOf("<form"));
    expect(html).not.toContain(m.AuthErrors.resetUnavailable);
  });

  it("?error=unavailable shows AuthErrors.resetUnavailable above the form", async () => {
    const html = textOf(await render(locale, "unavailable"));
    expect(html).toContain(m.AuthErrors.resetUnavailable);
    expect(html.indexOf(m.AuthErrors.resetUnavailable)).toBeLessThan(html.indexOf("<form"));
    expect(html).not.toContain(m.ForgotPassword.linkInvalid);
  });

  it.each([
    ["no error", undefined],
    ["another value", "something"],
    ["a different case", "Link"],
    ["a value with a space", "link "],
    ["a repeated parameter", ["link", "link"]],
    ["a repeated parameter with another value", ["link", "unavailable"]],
    ["an empty value", ""],
    ["markup", "<script>x</script>"],
  ])("shows nothing for %s", async (_name, error) => {
    const html = textOf(await render(locale, error));
    expect(html).not.toContain(m.ForgotPassword.linkInvalid);
    expect(html).not.toContain(m.AuthErrors.resetUnavailable);
    expect(html).not.toContain("<script>x");
  });
});

describe("the page reads nothing but error", () => {
  it("has no next in any link or field, whatever the query holds", async () => {
    const element = await ForgotPasswordPage({
      params: Promise.resolve({ locale: "en" }),
      searchParams: Promise.resolve({ error: "link", next: "//evil.example" } as never),
    });
    const html = renderToStaticMarkup(
      <NextIntlClientProvider locale="en" messages={en} timeZone="Asia/Jerusalem">
        {element}
      </NextIntlClientProvider>,
    );
    expect(html).not.toContain("evil");
    expect(html).not.toMatch(/name="next"/);
  });
});

it("is a 404 for a locale that does not exist", async () => {
  await expect(render("xx")).rejects.toMatchObject({ digest: expect.stringContaining("404") });
  expect(await generateMetadata({ params: Promise.resolve({ locale: "xx" }) })).toEqual({});
});
