// Shared by the businesses and dashboard tests. Not imported by app code.
import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { expect } from "vitest";
import en from "../../messages/en.json";
import he from "../../messages/he.json";

export const catalogues = { he, en } as const;

export const ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d";
export const OTHER_ID = "11111111-1111-4111-8111-111111111111";

export function view(over: Record<string, unknown> = {}) {
  return {
    id: ID,
    name: "סלון דנה",
    time_zone: "Asia/Jerusalem",
    category: "hair_salon",
    role: "owner",
    created_at: "2026-12-01T10:00:00Z",
    ...over,
  } as never;
}

export function html(locale: "he" | "en", element: React.ReactNode) {
  return renderToStaticMarkup(
    <NextIntlClientProvider locale={locale} messages={catalogues[locale]} timeZone="Asia/Jerusalem">
      {element}
    </NextIntlClientProvider>,
  );
}

// The text as React writes it into markup (the apostrophe of "couldn't" becomes `&#x27;`).
export function esc(text: string) {
  return text
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#x27;");
}

// The header frame around a page (T073 D3): one header, with the language switch to the other
// locale in it, and no sidebar.
export function expectHeaderFrame(out: string, locale: "he" | "en") {
  const other = locale === "he" ? "en" : "he";
  const headers = [...out.matchAll(/<header\b.*?<\/header>/gs)].map((match) => match[0]);
  expect(headers).toHaveLength(1);
  expect(headers[0]).toContain(`hrefLang="${other}"`);
  expect(out.indexOf("</header>")).toBeLessThan(out.indexOf("<main"));
  expect(out).not.toContain("<nav");
}

// The links to the account and the sign-out forms in some markup. T075 A3/A4: a page that passed
// `requireUser` has exactly one of each, in every state. A link to the account is the one named
// `Account.title`: `/account`'s own error state also has a reload link to the same address, named
// `Account.retry`, and that is not an entry.
function accountEntries(out: string, locale: "he" | "en") {
  const m = catalogues[locale];
  const prefix = locale === "he" ? "" : "/en";
  // The sidebar's has an icon before the name (T366).
  const links = [...out.matchAll(/<a\b[^>]*>(?:<svg\b.*?<\/svg>)?(?:<span>)?([^<]*)/g)].filter(
    (tag) => tag[0].includes(`href="${prefix}/account"`) && tag[1] === m.Account.title,
  );
  const forms = [...out.matchAll(/<form\b.*?<\/form>/gs)].filter(
    (form) => form[0].includes(m.Account.signOut) && form[0].includes('name="locale"'),
  );
  return { links, forms };
}

// T075 D2: the page has the account link and the sign-out form once each, in the header, before the
// language switch. `current` is `/account` itself (`aria-current="page"`).
export function expectHeaderAccountEntries(
  out: string,
  locale: "he" | "en",
  options: { current?: boolean } = {},
) {
  const header = /<header\b.*?<\/header>/s.exec(out)![0];
  const { links, forms } = accountEntries(out, locale);
  expect(links, "links to the account in the page").toHaveLength(1);
  expect(forms, "sign-out forms in the page").toHaveLength(1);
  expect(accountEntries(header, locale).links).toHaveLength(1);
  expect(accountEntries(header, locale).forms).toHaveLength(1);
  expect(links[0]![0].includes('aria-current="page"')).toBe(options.current === true);
  const other = locale === "he" ? "en" : "he";
  expect(header.indexOf(links[0]![0])).toBeLessThan(header.indexOf(forms[0]![0]));
  expect(header.indexOf(forms[0]![0])).toBeLessThan(header.indexOf(`hrefLang="${other}"`));
}

// The sidebar's entries: the same once-each rule, in the `<nav>`, with no header.
export function expectSidebarAccountEntries(out: string, locale: "he" | "en") {
  const nav = /<nav\b.*<\/nav>/s.exec(out)![0];
  const { links, forms } = accountEntries(out, locale);
  expect(links, "links to the account in the page").toHaveLength(1);
  expect(forms, "sign-out forms in the page").toHaveLength(1);
  expect(accountEntries(nav, locale).links).toHaveLength(1);
  expect(accountEntries(nav, locale).forms).toHaveLength(1);
}

// Neither entry: a page with no session check, or the body of a page whose frame carries them.
export function expectNoAccountEntries(out: string, locale: "he" | "en") {
  const { links, forms } = accountEntries(out, locale);
  expect(links, "links to the account").toHaveLength(0);
  expect(forms, "sign-out forms").toHaveLength(0);
  expect(out).not.toContain(catalogues[locale].Account.signOut);
}
