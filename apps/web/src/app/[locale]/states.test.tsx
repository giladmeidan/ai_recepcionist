import { createTranslator, NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import en from "../../../messages/en.json";
import he from "../../../messages/he.json";
import { NotFoundView } from "../../components/not-found-view";
import { expectHeaderFrame } from "../../test-support/businesses";

// The two pages inside the root layout have the language switch in their header. `null` is what the
// hook returns outside Next: the global error page must cope with it, the switch never meets it.
const path = vi.hoisted(() => ({ current: "/" as string | null }));
vi.mock("next/navigation", async (original) =>
  (await import("../../test-support/navigation")).withNavigation(
    await original(),
    () => path.current,
  ),
);
const request = vi.hoisted(() => ({ locale: "he" as "he" | "en" }));
vi.mock("next-intl/server", () => ({
  getLocale: async () => request.locale,
  getTranslations: async (namespace: "NotFound") =>
    createTranslator({
      locale: request.locale,
      messages: { he, en }[request.locale],
      namespace,
    }),
}));

import GlobalError from "../global-error";
import ErrorPage from "./error";
import NotFoundPage from "./not-found";
import Loading from "./(shell)/loading";

const catalogues = { he, en } as const;
const homeHref = { he: "/", en: "/en" } as const;

// next-intl reports a missing time zone (ENVIRONMENT_FALLBACK) when it renders without one. The app
// supplies the server's zone; the fixture sets a fixed one. Any error it reports is collected, and
// each test asserts there was none, so a new next-intl warning fails here instead of in the log.
const intlErrors: unknown[] = [];

function render(locale: "he" | "en", node: React.ReactNode) {
  return renderToStaticMarkup(
    <NextIntlClientProvider
      locale={locale}
      messages={catalogues[locale]}
      timeZone="Asia/Jerusalem"
      onError={(error) => intlErrors.push(error)}
    >
      {node}
    </NextIntlClientProvider>,
  );
}

describe.each(["he", "en"] as const)("error, not-found and loading states in %s", (locale) => {
  const messages = catalogues[locale];

  beforeEach(() => {
    intlErrors.length = 0;
  });
  afterEach(() => {
    expect(intlErrors).toEqual([]);
  });

  it("renders the error boundary with the catalogue text, an alert role and a way home", () => {
    const html = render(locale, <ErrorPage error={new Error("boom")} reset={() => {}} />);
    expect(html).toContain(messages.Error.title);
    expect(html).toContain(messages.Error.description);
    expect(html).toContain(messages.Error.retry);
    expect(html).toContain(messages.Error.home);
    expect(html).toContain('role="alert"');
    expect(html).toContain(`href="${homeHref[locale]}"`);
  });

  // T073 C6: both render directly inside the root layout, which has no header of its own.
  it("puts the error boundary in the header frame", () => {
    expectHeaderFrame(
      render(locale, <ErrorPage error={new Error("boom")} reset={() => {}} />),
      locale,
    );
  });

  it("puts the not-found page in the header frame, with the catalogue text", async () => {
    request.locale = locale;
    const html = render(locale, await NotFoundPage());
    expectHeaderFrame(html, locale);
    expect(html).toContain(messages.NotFound.title);
    expect(html).toContain(messages.NotFound.home);
  });

  it("renders the loading state with the catalogue text", () => {
    const html = render(locale, <Loading />);
    expect(html).toContain(messages.Loading.label);
    expect(html).toContain('role="status"');
    // T221 (ux minor i): the panel's shape in skeletons, like the other loading pages; the words for screen readers.
    expect(html).toContain(`<p role="status" class="sr-only">${messages.Loading.label}</p>`);
    expect(html.match(/data-slot="skeleton"/g)?.length).toBeGreaterThanOrEqual(3);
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
    // The page title's step (also the title of `[locale]/not-found`); T217: centred under a
    // decorative tile, the way home the one primary action.
    expect(html).toMatch(/<span aria-hidden="true" class="[^"]*\bbg-accent\b[^"]*"><svg /);
    expect(html).toMatch(/<h1 class="[^"]*\btext-h1\b[^"]*">/);
    expect(new RegExp(`<a [^>]*href="${homeHref[locale]}"[^>]*>`).exec(html)![0]).toContain(
      "bg-primary",
    );
  });
});

describe("global error", () => {
  beforeEach(() => {
    path.current = null;
  });
  afterEach(() => {
    path.current = "/";
  });

  it("renders its own document in Hebrew when it cannot tell the locale", () => {
    const html = renderToStaticMarkup(<GlobalError error={new Error("boom")} reset={() => {}} />);
    expect(html).toMatch(/<html lang="he" dir="rtl" class="[^"]*variable---font-plex-mono[^"]*">/);
    expect(html).toContain(he.Error.title);
    expect(html).toContain(he.Header.productName);
    expect(html).toContain('role="alert"');
  });

  // The favicon (`app/icon.svg`) is added by Next's metadata, which a client `global-error` does not
  // get, so the document links it itself.
  it("links the favicon", () => {
    const html = renderToStaticMarkup(<GlobalError error={new Error("boom")} reset={() => {}} />);
    expect(html).toContain('<link rel="icon" href="/icon.svg" type="image/svg+xml" sizes="any"/>');
  });

  it("has the app shell's mark and the design's title, and keeps the focus outline off the title only", () => {
    const html = renderToStaticMarkup(<GlobalError error={new Error("boom")} reset={() => {}} />);
    expect(html).toContain(
      '<path d="M13.5 6.5H20L8.1 20.5H4.6q-3 0-1.06-2.29z" class="fill-primary stroke-primary">',
    );
    expect(html).toContain(
      '<span lang="en" class="text-base font-semibold tracking-tight text-foreground">',
    );
    expect(html).toMatch(/<h1 [^>]*class="text-h1 outline-none"/);
    expect(html).toContain("bg-card");
  });
});
