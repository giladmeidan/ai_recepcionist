import { createServer } from "node:http";
import type { AddressInfo } from "node:net";
import { expect, test, type APIResponse } from "@playwright/test";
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

// T228. `/` and `/en` read the session (a signed-in owner is sent on: `statuses.spec.ts`), so they are
// rendered per request and no shared cache may keep them. Before T228 they were prerendered, which
// `x-nextjs-prerender` marks.
for (const [path, message] of [
  ["/", he],
  ["/en", en],
] as const) {
  test(`urls: ${path} signed out is the welcome page, rendered per request and never stored`, async ({
    page,
    request,
  }) => {
    const answer = await request.get(`${webUrl}${path}`, { maxRedirects: 0 });
    expect(answer.status()).toBe(200);
    expect(answer.headers()["cache-control"]).toMatch(/no-store/);
    expect(answer.headers()["x-nextjs-prerender"]).toBeUndefined();

    await page.goto(`${webUrl}${path}`);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(message("Home.title"));
    await expect(page.getByRole("link", { name: message("Home.signIn") })).toBeVisible();
    await expect(page.getByRole("link", { name: message("Home.signUp") })).toBeVisible();
  });
}

// A one-segment file path matches the `[locale]` segment of the home page. `dynamicParams = false` kept it the
// 404 while that page was prerendered; since T228 the `afterFiles` rewrite in `next.config.ts` does.
test("urls: a missing file at the root is the Hebrew 404, not the home page", async ({ page }) => {
  const response = await page.goto(`${webUrl}/missing.txt`);
  expect(response?.status()).toBe(404);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(he("NotFound.title"));
});

// T038. No page can be framed by another site: every response carries both headers, once. They come
// from `next.config.ts`, so they are on the proxy's rewrite, `next` and redirect and on its 404s.
const NO_FRAMING = ["frame-ancestors 'none'", "DENY"] as const;

// Next's own 308s (`/en//sign-in`, `/en/sign-in/`, `/api/x/`) return before the header routes and carry
// neither header; their targets do, and a framed navigation follows them, so they are not listed here.
// The paths cover each way out of the proxy and of Next: rewrite (`/sign-in`), `next`, redirect (`/he/...`),
// the malformed rewrite, the static-file early return, the callback branch, an unknown page and an API path.
const FRAMING_PATHS = [
  "/sign-in",
  "/en/sign-in",
  "/he/sign-in",
  "/en/sign-in%20",
  "/en/x.json",
  "/nothing",
  "/auth/recovery",
  "/api/x",
];

async function expectNoFraming(response: APIResponse) {
  const headers = response.headersArray();
  const values = (name: string) =>
    headers.filter((h) => h.name.toLowerCase() === name).map((h) => h.value);
  expect(values("content-security-policy")).toEqual([NO_FRAMING[0]]);
  expect(values("x-frame-options")).toEqual([NO_FRAMING[1]]);
}

for (const path of FRAMING_PATHS) {
  test(`urls: ${path} cannot be framed by another site`, async ({ request }) => {
    await expectNoFraming(await request.get(`${webUrl}${path}`, { maxRedirects: 0 }));
  });
}

// A real build asset, outside the proxy: the script `src` is read from the sign-in page.
test("urls: a /_next/static file cannot be framed by another site", async ({ request }) => {
  const html = await (await request.get(`${webUrl}/sign-in`, { maxRedirects: 0 })).text();
  const src = /<script[^>]+src="(\/_next\/static\/[^"]+\.js)"/.exec(html)?.[1];
  expect(src).toBeDefined();
  const response = await request.get(`${webUrl}${src}`, { maxRedirects: 0 });
  expect(response.status()).toBe(200);
  await expectNoFraming(response);
});

// A page on another origin that frames ours. It is served by a small server of its own on a free loopback
// port (another origin, though not another host): `page.route` would do too, but Chromium's local network
// check then refuses to load any loopback frame from the interception, headers or not, and the test could
// not fail. With the headers Chromium shows an error page inside the frame, never the sign-in heading;
// without them the heading is there, so this fails if the headers are removed. The frame's `load` counts
// for the parent's, so the check runs after the browser has decided.
for (const path of ["/sign-in", "/en/sign-in"]) {
  test(`urls: ${path} shows nothing inside a frame on another site`, async ({ page }) => {
    const other = createServer((_request, response) => {
      response.setHeader("content-type", "text/html");
      response.end(
        `<!doctype html><iframe src="${webUrl}${path}" width="800" height="600"></iframe>`,
      );
    });
    await new Promise<void>((resolve) => other.listen(0, "127.0.0.1", resolve));
    try {
      const origin = `http://127.0.0.1:${(other.address() as AddressInfo).port}`;
      expect(origin).not.toBe(webUrl);
      await page.goto(`${origin}/`);
      await page.waitForLoadState("load");
      const frame = page.frames().find((f) => f !== page.mainFrame());
      expect(frame).toBeDefined();
      await expect(frame!.getByRole("heading", { level: 1 })).toHaveCount(0);
      expect(frame!.url()).not.toBe(`${webUrl}${path}`);
    } finally {
      await new Promise((resolve) => other.close(resolve));
    }
  });
}

// T038 (T031 N1). The language switch never carries an unsafe `next` to the other language, and keeps a
// safe one. Both pages, both directions, Hebrew first. The `href` is read, not clicked: a click would
// be followed.
for (const page of ["sign-in", "sign-up"] as const) {
  test(`urls: the language switch on /${page} drops an unsafe next and keeps a safe one`, async ({
    page: tab,
  }) => {
    await tab.goto(`${webUrl}/${page}?next=//evil.example`);
    await expect(tab.getByRole("link", { name: he("LocaleSwitch.names.en") })).toHaveAttribute(
      "href",
      `/en/${page}`,
    );
    await tab.goto(`${webUrl}/en/${page}?next=//evil.example`);
    await expect(tab.getByRole("link", { name: en("LocaleSwitch.names.he") })).toHaveAttribute(
      "href",
      `/${page}`,
    );
    await tab.goto(`${webUrl}/${page}?next=/businesses`);
    await expect(tab.getByRole("link", { name: he("LocaleSwitch.names.en") })).toHaveAttribute(
      "href",
      `/en/${page}?next=%2Fbusinesses`,
    );
    await tab.goto(`${webUrl}/en/${page}?next=/businesses`);
    await expect(tab.getByRole("link", { name: en("LocaleSwitch.names.he") })).toHaveAttribute(
      "href",
      `/${page}?next=%2Fbusinesses`,
    );
  });
}

// T038 (T024's dot segments, pinned). A browser resolves dot segments before it sends the request, so the
// server never sees them: `/en/%2e%2e/sign-in` is `/sign-in`, in Hebrew. No redirect or 404 for them
// (owner decision, Q1 A).
test("urls: /en/%2e%2e/sign-in is the Hebrew sign-in page, as the browser resolves it", async ({
  page,
}) => {
  const response = await page.goto(`${webUrl}/en/%2e%2e/sign-in`);
  expect(response?.status()).toBe(200);
  expect(new URL(page.url()).pathname).toBe("/sign-in");
  await expect(page.locator("html")).toHaveAttribute("lang", "he");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(he("SignIn.title"));
});

// T038: the 404 for an odd spelling of the English prefix is in English, as next-intl reads it.
for (const path of ["/%65n/sign-in%20", "/EN/sign-in%20", "/En/%ZZ"]) {
  test(`urls: ${path} is the English 404`, async ({ page }) => {
    const response = await page.goto(`${webUrl}${path}`);
    expect(response?.status()).toBe(404);
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
    await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(en("NotFound.title"));
  });
}
