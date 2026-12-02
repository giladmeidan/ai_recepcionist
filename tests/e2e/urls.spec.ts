import { expect, test } from "@playwright/test";
import { en, he } from "./support/messages";
import { webUrl } from "./support/ports";

// T024. Raw paths: the redirect checks use `request` on full URLs with `maxRedirects: 0`, and
// assert that the URL that was sent is the one that was asked for (nothing normalised it on the
// way). Never a bare `//evil.example`, which a browser or `new URL` reads as another host.

test("urls: /en//sign-in answers 308 to /en/sign-in", async ({ request }) => {
  const url = `${webUrl}/en//sign-in`;
  const response = await request.get(url, { maxRedirects: 0 });
  expect(response.url()).toBe(url);
  expect(response.status()).toBe(308);
  expect(response.headers()["location"]).toBe("/en/sign-in");
});

test("urls: /en//sign-in ends at the English sign-in page", async ({ page }) => {
  const response = await page.goto(`${webUrl}/en//sign-in`);
  expect(page.url()).toBe(`${webUrl}/en/sign-in`);
  expect(response?.status()).toBe(200);
  await expect(page.locator("html")).toHaveAttribute("lang", "en");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(en("SignIn.title"));
});

for (const [label, spelling] of [
  ["a trailing space", "%20"],
  ["a line separator", "%E2%80%A8"],
] as const) {
  test(`urls: /en/sign-in with ${label} is the English 404`, async ({ page }) => {
    const response = await page.goto(`${webUrl}/en/sign-in${spelling}`);
    expect(response?.status()).toBe(404);
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
    await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(en("NotFound.title"));
    await expect(page).toHaveTitle(en("NotFound.pageTitle"));
  });
}

test("urls: //evil.example answers 308 to a path on this site", async ({ request }) => {
  const url = `${webUrl}//evil.example`;
  const response = await request.get(url, { maxRedirects: 0 });
  expect(response.url()).toBe(url);
  expect(response.status()).toBe(308);
  // A path that starts with one slash and names no host.
  expect(response.headers()["location"]).toBe("/evil.example");
});

// The other spellings of the same attack. `/\evil.example` is read by a browser as `//evil.example`
// (and the client's URL parser may rewrite it before it is sent), so only the `location` is pinned:
// a path on this site, never `//` and never a host.
for (const spelling of ["///evil.example", "/\\evil.example"]) {
  test(`urls: ${spelling} never redirects off this site`, async ({ request }) => {
    const response = await request.get(`${webUrl}${spelling}`, { maxRedirects: 0 });
    expect(response.status()).toBe(308);
    expect(response.headers()["location"]).toBe("/evil.example");
  });
}

test("urls: //evil.example stays on this site and ends at the Hebrew 404", async ({ page }) => {
  const response = await page.goto(`${webUrl}//evil.example`);
  const landed = new URL(page.url());
  expect(landed.origin).toBe(webUrl);
  expect(landed.pathname).toBe("/evil.example");
  expect(response?.status()).toBe(404);
  await expect(page.locator("html")).toHaveAttribute("lang", "he");
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(he("NotFound.title"));
  await expect(page).toHaveTitle(he("NotFound.pageTitle"));
});

// T075 D3 (and T073 Q7). The home page stays static: its frame, `HeaderFrame`, reads no cookie and
// checks no session, so `/` and `/en` are prerendered and served from the build. A cookie read
// anywhere in their layouts (`await cookies()`) turns them dynamic, and then every visitor of the
// home page pays for a render and, worse, a signed-in owner's session would be read in a page that
// is meant to be the same for everyone. `next start` marks a prerendered response with
// `x-nextjs-prerender`, and a dynamic page never has it (`/sign-in` is the example: it is private
// and never cached).
for (const path of ["/", "/en"]) {
  test(`urls: ${path} is a prerendered page, not rendered per request`, async ({ request }) => {
    const response = await request.get(`${webUrl}${path}`, { maxRedirects: 0 });
    expect(response.status()).toBe(200);
    expect(response.headers()["x-nextjs-prerender"]).toMatch(/^1\b/);
    expect(response.headers()["cache-control"]).toMatch(/^s-maxage=/);
  });
}

test("urls: a page that checks the session is rendered per request, so the check above can fail", async ({
  request,
}) => {
  const response = await request.get(`${webUrl}/sign-in`, { maxRedirects: 0 });
  expect(response.status()).toBe(200);
  expect(response.headers()["x-nextjs-prerender"]).toBeUndefined();
  expect(response.headers()["cache-control"]).toMatch(/no-store/);
});
