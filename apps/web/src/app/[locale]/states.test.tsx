import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import en from "../../../messages/en.json";
import he from "../../../messages/he.json";
import ErrorPage from "./error";
import Loading from "./(shell)/loading";

const catalogues = { he, en } as const;

function render(locale: "he" | "en", node: React.ReactNode) {
  return renderToStaticMarkup(
    <NextIntlClientProvider locale={locale} messages={catalogues[locale]}>
      {node}
    </NextIntlClientProvider>,
  );
}

describe.each(["he", "en"] as const)("error and loading states in %s", (locale) => {
  const messages = catalogues[locale];

  it("renders the error boundary with the catalogue text", () => {
    const html = render(locale, <ErrorPage error={new Error("boom")} reset={() => {}} />);
    expect(html).toContain(messages.Error.title);
    expect(html).toContain(messages.Error.description);
    expect(html).toContain(messages.Error.retry);
  });

  it("renders the loading state with the catalogue text", () => {
    const html = render(locale, <Loading />);
    expect(html).toContain(messages.Loading.label);
    expect(html).toContain('role="status"');
  });
});
