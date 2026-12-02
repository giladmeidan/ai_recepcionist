import { renderToStaticMarkup } from "react-dom/server";
import { NextIntlClientProvider } from "next-intl";
import { describe, expect, it, vi } from "vitest";
import en from "../../messages/en.json";
import he from "../../messages/he.json";
import { HeaderFrame } from "./header-frame";

vi.mock("next/navigation", async (original) =>
  (await import("../test-support/navigation")).withNavigation(await original()),
);

const catalogues = { he, en } as const;
const render = (locale: "he" | "en") =>
  renderToStaticMarkup(
    <NextIntlClientProvider locale={locale} messages={catalogues[locale]} timeZone="Asia/Jerusalem">
      <HeaderFrame>
        <main>page body</main>
      </HeaderFrame>
    </NextIntlClientProvider>,
  );

// T073 D3: the header that used to live in the root layout, now a component each page group puts
// around itself (a nested layout cannot remove a header the root layout renders).
describe.each(["he", "en"] as const)("HeaderFrame in %s", (locale) => {
  it("is the app shell's header: the mark, the product name, the language switch, then the page", () => {
    const out = render(locale);
    expect(out.match(/<header\b/g)).toHaveLength(1);
    expect(out).toContain(
      '<span aria-hidden="true" class="size-6 shrink-0 rounded-md bg-primary">',
    );
    expect(out).toContain(
      `<span lang="en" class="text-base font-medium">${he.Header.productName}</span>`,
    );
    const other = locale === "he" ? "en" : "he";
    expect(out).toMatch(
      new RegExp(
        `<a [^>]*hrefLang="${other}"[^>]*>${catalogues[locale].LocaleSwitch.names[other]}</a>`,
      ),
    );
    expect(out.indexOf("</header>")).toBeLessThan(out.indexOf("page body"));
    expect(out).toContain("<main>page body</main>");
  });
});
