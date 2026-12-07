import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import en from "../../messages/en.json";
import { AuthCard, AuthFooter } from "./auth-card";

// The sign-in and sign-up card is the shared `Card` with its own layout classes (the owner's sign-in
// design, 2026-12). This pins the classes that produce its look, so a change that drops one fails here
// without a browser.
describe("AuthCard", () => {
  const html = renderToStaticMarkup(
    <NextIntlClientProvider locale="en" messages={en} timeZone="Asia/Jerusalem">
      <AuthCard>inside</AuthCard>
    </NextIntlClientProvider>,
  );
  const classes = /class="([^"]*)"/.exec(html)![1]!.split(" ");

  it("is a Card with the product's mark and name, then the children", () => {
    expect(html).toMatch(/^<div data-slot="card" /);
    expect(html).toMatch(/<div dir="ltr"[^>]*aria-hidden="true"><svg[\s\S]*<\/svg><span lang="en"/);
    expect(html).toContain(`>${en.Header.productName}</span>`);
    expect(html).toMatch(/<\/div>inside<\/div>$/);
  });

  it("has the design's look: 16 px radius, border, see-through card fill, phone padding", () => {
    for (const name of ["rounded-2xl", "border", "border-border", "bg-card/85", "p-5"]) {
      expect(classes).toContain(name);
    }
  });

  it("keeps the layout: centred, full width up to 600 px, 48 px across from sm", () => {
    for (const name of ["mx-auto", "w-full", "max-w-150", "sm:px-12"]) {
      expect(classes).toContain(name);
    }
  });
});

describe("AuthFooter", () => {
  it("puts the sentence between two decorative lines", () => {
    const html = renderToStaticMarkup(<AuthFooter>text</AuthFooter>);
    expect(html).toMatch(
      /^<div class="mt-5[^"]*"><span aria-hidden="true"[^>]*><\/span><p[^>]*>text<\/p><span aria-hidden="true"[^>]*><\/span><\/div>$/,
    );
  });
});
