import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import en from "../../../messages/en.json";
import he from "../../../messages/he.json";
import { NotFoundView } from "../../components/not-found-view";
import GlobalError from "../global-error";
import ErrorPage from "./error";
import Loading from "./(shell)/loading";

const catalogues = { he, en } as const;
const homeHref = { he: "/", en: "/en" } as const;

function render(locale: "he" | "en", node: React.ReactNode) {
  return renderToStaticMarkup(
    <NextIntlClientProvider locale={locale} messages={catalogues[locale]}>
      {node}
    </NextIntlClientProvider>,
  );
}

describe.each(["he", "en"] as const)("error, not-found and loading states in %s", (locale) => {
  const messages = catalogues[locale];

  it("renders the error boundary with the catalogue text, an alert role and a way home", () => {
    const html = render(locale, <ErrorPage error={new Error("boom")} reset={() => {}} />);
    expect(html).toContain(messages.Error.title);
    expect(html).toContain(messages.Error.description);
    expect(html).toContain(messages.Error.retry);
    expect(html).toContain(messages.Error.home);
    expect(html).toContain('role="alert"');
    expect(html).toContain(`href="${homeHref[locale]}"`);
  });

  it("renders the loading state with the catalogue text", () => {
    const html = render(locale, <Loading />);
    expect(html).toContain(messages.Loading.label);
    expect(html).toContain('role="status"');
  });

  it("renders the not-found view with the text it is given and a link home", () => {
    const html = renderToStaticMarkup(
      <NotFoundView
        title={messages.NotFound.title}
        description={messages.NotFound.description}
        homeLabel={messages.NotFound.home}
        homeHref={homeHref[locale]}
      />,
    );
    expect(html).toContain(messages.NotFound.title);
    expect(html).toContain(messages.NotFound.description);
    expect(html).toContain(messages.NotFound.home);
    expect(html).toContain(`href="${homeHref[locale]}"`);
  });
});

describe("global error", () => {
  it("renders its own document in Hebrew when it cannot tell the locale", () => {
    const html = renderToStaticMarkup(<GlobalError error={new Error("boom")} reset={() => {}} />);
    expect(html).toContain('<html lang="he" dir="rtl">');
    expect(html).toContain(he.Error.title);
    expect(html).toContain(he.Header.productName);
    expect(html).toContain('role="alert"');
  });
});
