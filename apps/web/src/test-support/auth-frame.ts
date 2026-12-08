import { expect } from "vitest";

// T217: a page drawn in the sign-in frame (`AuthFrame`): one header, with the switch to the other
// language, before the page's one `<main>`, which is the whole content of the raised panel; no sidebar.
export function expectAuthFrame(out: string, locale: "he" | "en") {
  const other = locale === "he" ? "en" : "he";
  const headers = [...out.matchAll(/<header\b.*?<\/header>/gs)].map((match) => match[0]);
  expect(headers).toHaveLength(1);
  expect(headers[0]).toContain(`hrefLang="${other}"`);
  expect(out.match(/<main\b/g)).toHaveLength(1);
  expect(out.indexOf("</header>")).toBeLessThan(out.indexOf("<main"));
  expect(out).toMatch(
    /<div data-slot="card" class="[^"]*\brounded-panel\b[^"]*"><main>.*<\/main><\/div>/s,
  );
  expect(out).not.toContain("<nav");
}
