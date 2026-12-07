import { readFileSync } from "node:fs";
import path from "node:path";
import { expect, test, type APIRequestContext } from "@playwright/test";
import { en, he } from "./support/messages";
import { webUrl } from "./support/ports";

// T215 E1. "Continue with Google" against the stack's own Auth, in the production build. CI has no
// Google client id or secret, so Auth says `google: false` and only the "off" group runs there. On
// a laptop whose `.env` holds the owner's values Auth says `google: true` and the "on" group runs
// instead (the page asks Auth the same question, `GET /auth/v1/settings`, so the suite follows it).
// CI and these tests never talk to Google. The real round trip (Google's account chooser, a new
// account, linking) is the owner's try (criterion 11) and the verifier's step on a running stack;
// what Auth answers to a made-up code (criterion 5, "a made-up code on the real stack") is the
// verifier's step too: the return tests below only prove that whatever Auth says ends at the notice.
// What is proved here:
// - off: neither page shows the button or the divider, in both languages (criteria 1 and 10), and a
//   forged post of the start action is answered with the "not available" notice, never Auth's raw
//   JSON;
// - on: the button is on both pages, and the same post is answered with a redirect to Auth's
//   /authorize with provider=google (never followed, so Google is not reached);
// - a return with a made-up code ends at the sign-in page with the Google notice, which goes away
//   with the first answer of any form on the page, and the other notice, `unavailable`, shows too.
// All text comes from the catalogues.

const FLOW = "0123456789abcdef0123456789abcdef";

// The stack's Auth address: `api.port` of supabase/config.jsonc, read the way `support/mailpit.ts`
// reads the mail catcher's port. No new variable.
function authUrl(): string {
  const config = readFileSync(path.resolve(__dirname, "../../supabase/config.jsonc"), "utf8");
  const found = /"api"\s*:\s*\{[^}]*?"port"\s*:\s*(\d+)/.exec(config);
  if (found === null) throw new Error("no api.port in supabase/config.jsonc");
  return `http://127.0.0.1:${found[1]}`;
}

// What Auth says about Google right now. The settings are public (no key needed).
async function authOffersGoogle(): Promise<boolean> {
  const response = await fetch(`${authUrl()}/auth/v1/settings`);
  expect(response.ok).toBe(true);
  const body = (await response.json()) as { external?: { google?: unknown } };
  return body.external?.google === true;
}

// The action's id is a hash made by the build; it is read from the build's own manifest, so the
// post is exactly what the button's form would send.
function startActionId(): string {
  const manifest = JSON.parse(
    readFileSync(
      path.resolve(__dirname, "../../apps/web/.next/server/server-reference-manifest.json"),
      "utf8",
    ),
  ) as { node: Record<string, { exportedName?: string }> };
  const found = Object.entries(manifest.node).find(
    ([, entry]) => entry.exportedName === "startGoogleAction",
  );
  if (!found) throw new Error("the build has no startGoogleAction");
  return found[0];
}

// The post the button's form makes, with the redirect not followed.
function forgedStart(request: APIRequestContext) {
  return request.post("/sign-in", {
    maxRedirects: 0,
    headers: {
      "Next-Action": startActionId(),
      Origin: webUrl,
      Accept: "text/x-component",
    },
    multipart: {
      "0": '[{"error":null},"$K1"]',
      "1_locale": "he",
      "1_next": "/businesses",
    },
  });
}

const pages = [
  ["he", "", he],
  ["en", "/en", en],
] as const;

test.describe("Google off", () => {
  test.beforeAll(async () => {
    test.skip(await authOffersGoogle(), "this stack has Google on: see the next group");
  });

  for (const [locale, prefix, msg] of pages) {
    for (const page of ["sign-in", "sign-up"]) {
      test(`${locale} ${page}: no button, no divider`, async ({ page: browser }) => {
        await browser.goto(`${prefix}/${page}`);
        await expect(browser.getByRole("heading", { level: 1 })).toBeVisible();
        await expect(browser.getByRole("button", { name: msg("Google.button") })).toHaveCount(0);
        await expect(browser.getByText(msg("Google.or"), { exact: true })).toHaveCount(0);
        await expect(browser.locator('img[src="/google-g.svg"]')).toHaveCount(0);
      });
    }
  }

  test("a forged post of the start action gets the notice, not Auth's JSON", async ({
    request,
  }) => {
    const response = await forgedStart(request);
    expect(response.status()).toBe(200);
    expect(response.headers()["location"]).toBeUndefined();
    const body = await response.text();
    expect(body).toContain('{"error":"googleUnavailable"}');
    for (const rawAuthWord of ["validation_failed", "provider is not enabled", "error_code"]) {
      expect(body).not.toContain(rawAuthWord);
    }
  });
});

test.describe("Google on", () => {
  test.beforeAll(async () => {
    test.skip(!(await authOffersGoogle()), "this stack has Google off: see the group above");
  });

  for (const [locale, prefix, msg] of pages) {
    for (const page of ["sign-in", "sign-up"]) {
      test(`${locale} ${page}: the button, the mark and the divider`, async ({ page: browser }) => {
        await browser.goto(`${prefix}/${page}`);
        await expect(browser.getByRole("button", { name: msg("Google.button") })).toBeVisible();
        await expect(browser.locator('img[src="/google-g.svg"]')).toHaveCount(1);
        await expect(browser.getByText(msg("Google.or"), { exact: true })).toBeVisible();
      });
    }
  }

  test("a post of the start action is answered with a redirect to Auth's /authorize", async ({
    request,
  }) => {
    const response = await forgedStart(request);
    // Next answers a redirect from an action with a Location (a form post) or an `x-action-redirect`
    // header ("<address>;push", a fetch from the page): either way, it is never followed here.
    const header = response.headers()["location"] ?? response.headers()["x-action-redirect"];
    expect(header, "no redirect in the answer").toBeTruthy();
    const target = new URL(header!.split(";")[0]!);
    expect(`${target.origin}${target.pathname}`).toBe(`${authUrl()}/auth/v1/authorize`);
    expect(target.searchParams.get("provider")).toBe("google");
    expect(target.searchParams.get("code_challenge_method")).toBe("s256");
  });
});

test.describe("the return from Google", () => {
  test("a made-up code ends at sign-in with the Google notice, until the first answer", async ({
    page,
  }) => {
    const response = await page.goto(`/auth/google?code=made-up-code&sb_flow_id=${FLOW}`);
    expect(response?.status()).toBe(200);
    await expect(page).toHaveURL(/\/sign-in\?error=google$/);
    const notice = page.getByRole("alert").filter({ hasText: he("Google.noticeGoogle") });
    await expect(notice).toBeVisible();
    // The first answer of any form on the page takes the notice away. Retried as a whole: the page
    // may not have finished hydrating when the first press lands (the form then submits natively and
    // the page reloads with the notice).
    await expect(async () => {
      await page.getByLabel(he("SignIn.email")).fill("not-an-address");
      await page.getByRole("button", { name: he("SignIn.submit"), exact: true }).click();
      await expect(page.getByText(he("AuthErrors.emailInvalid"))).toBeVisible({ timeout: 2000 });
      await expect(notice).toHaveCount(0, { timeout: 2000 });
    }).toPass({ timeout: 15_000 });
  });

  test("Auth's own error redirect (a cancel at Google) ends at the same notice, in English", async ({
    page,
  }) => {
    await page.goto(
      `/en/auth/google?error=access_denied&error_description=SECRET-TEXT&next=%2Fbusinesses&sb_flow_id=${FLOW}`,
    );
    await expect(page).toHaveURL(/\/en\/sign-in\?error=google$/);
    await expect(
      page.getByRole("alert").filter({ hasText: en("Google.noticeGoogle") }),
    ).toBeVisible();
    await expect(page.locator("body")).not.toContainText("SECRET-TEXT");
  });

  test("?error=unavailable shows the other notice, and an unknown value shows none", async ({
    page,
  }) => {
    await page.goto("/sign-in?error=unavailable");
    await expect(
      page.getByRole("alert").filter({ hasText: he("Google.noticeUnavailable") }),
    ).toBeVisible();
    await page.goto("/sign-in?error=whatever");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.getByText(he("Google.noticeGoogle"))).toHaveCount(0);
    await expect(page.getByText(he("Google.noticeUnavailable"))).toHaveCount(0);
  });

  test("HEAD on the callback answers 405", async ({ request }) => {
    const response = await request.head(`/auth/google?code=x&sb_flow_id=${FLOW}`);
    expect(response.status()).toBe(405);
  });
});
