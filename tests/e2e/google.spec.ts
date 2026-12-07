import { readFileSync } from "node:fs";
import path from "node:path";
import { expect, test } from "@playwright/test";
import { en, he } from "./support/messages";
import { webUrl } from "./support/ports";

// T215 E1. "Continue with Google" with Google OFF, which is how CI runs (no client id or secret, so
// the stack's Auth says `google: false`): CI never talks to Google. The owner tries the real flow on
// the laptop (criterion 11). What is proved here, in the production build against the real Auth:
// - neither page shows the button or the divider, in both languages (criteria 1 and 10);
// - a forged post of the start action (the button is not there to press) is answered with the "not
//   available" notice, never Auth's raw JSON;
// - a return with a made-up code ends at the sign-in page with the Google notice, which goes away
//   with the first answer of any form on the page, and the other notice, `unavailable`, shows too.
// All text comes from the catalogues.

const FLOW = "0123456789abcdef0123456789abcdef";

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

test.describe("Google off", () => {
  for (const [locale, prefix, msg] of [
    ["he", "", he],
    ["en", "/en", en],
  ] as const) {
    for (const page of ["sign-in", "sign-up"]) {
      test(`${locale} ${page}: no button, no divider`, async ({ page: browser }) => {
        await browser.goto(`${prefix}/${page}`);
        await expect(browser.getByRole("heading", { level: 1 })).toBeVisible();
        await expect(browser.getByRole("button", { name: msg("Google.button") })).toHaveCount(0);
        await expect(browser.getByRole("separator")).toHaveCount(0);
        await expect(browser.locator('img[src="/google-g.svg"]')).toHaveCount(0);
      });
    }
  }

  test("a forged post of the start action gets the notice, not Auth's JSON", async ({
    request,
  }) => {
    const response = await request.post("/sign-in", {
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
    expect(response.status()).toBe(200);
    expect(response.headers()["location"]).toBeUndefined();
    const body = await response.text();
    expect(body).toContain('{"error":"googleUnavailable"}');
    for (const rawAuthWord of ["validation_failed", "provider is not enabled", "error_code"]) {
      expect(body).not.toContain(rawAuthWord);
    }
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

  test("a hostile next in the return changes nothing", async ({ page }) => {
    await page.goto(
      `/auth/google?code=made-up&sb_flow_id=${FLOW}&next=${encodeURIComponent("//evil.example")}`,
    );
    await expect(page).toHaveURL(/\/sign-in\?error=google$/);
    expect(new URL(page.url()).origin).toBe(webUrl);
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
