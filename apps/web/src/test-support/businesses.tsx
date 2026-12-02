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
