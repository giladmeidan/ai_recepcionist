/* global process, console, URL, document, innerWidth, getComputedStyle */
// T219 evidence: screenshots of the setup and playground screens at 390, 768 and 1440 px, he and en, and the
// horizontal-overflow check. No model call: it starts the setup and moves steps only.
// Run from the repo root with the web app on 127.0.0.1:3219: REPO=$PWD DEMO_ID=<demo salon id> DEMO_EMAIL=... DEMO_PASSWORD=...
// (the demo account of `make demo-salon`) node tasks/evidence/T219/shots.mjs
import { createRequire } from "node:module";
const require = createRequire(process.env.REPO + "/package.json");
const { chromium } = require("@playwright/test");

const BASE = "http://127.0.0.1:3219";
const OUT = process.env.REPO + "/tasks/evidence/T219";
const DEMO = process.env.DEMO_ID;
const he = require(process.env.REPO + "/apps/web/messages/he.json");

const browser = await chromium.launch();
const ctx = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
const page = await ctx.newPage();
const report = [];
async function shot(name, widths = [390, 768, 1440], locales = ["he"]) {
  for (const locale of locales) {
    for (const width of widths) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
      const url = new URL(page.url());
      const path = url.pathname.replace(/^\/en/, "");
      await page.goto(BASE + (locale === "en" ? "/en" : "") + path + url.search);
      await page.waitForLoadState("networkidle");
      const over = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
      // Tap targets under 44 px on a phone: visible buttons, links, inputs, summaries (each listed).
      const small =
        width === 390
          ? await page.evaluate(() =>
              [...document.querySelectorAll("main button, main a, main summary, main input:not([type=hidden]):not(.sr-only), main textarea, main select")]
                .filter((e) => e.offsetParent !== null)
                .map((e) => {
                  const r = e.getBoundingClientRect();
                  const after = getComputedStyle(e, "::after");
                  const tall = Math.max(r.height, parseFloat(after.height) || 0);
                  return { tag: e.tagName, text: (e.textContent || "").trim().slice(0, 30), h: Math.round(tall) };
                })
                .filter((e) => e.h < 44),
            )
          : [];
      report.push({ name, locale, width, overflow: over, small });
      await page.screenshot({ path: `${OUT}/${name}-${locale}-${width}.png`, fullPage: true });
    }
  }
  await page.setViewportSize({ width: 1440, height: 1000 });
}

await page.goto(BASE + "/sign-in");
await page.locator('input[type="email"]').fill(process.env.DEMO_EMAIL);
await page.locator('input[type="password"]').fill(process.env.DEMO_PASSWORD);
await page.keyboard.press("Enter");
await page.waitForURL(/\/businesses$/);

// The demo salon: its setup (whatever step it is on) and the playground, empty.
await page.goto(`${BASE}/businesses/${DEMO}/setup`);
await shot("demo-setup", [390, 768, 1440], ["he", "en"]);
await page.goto(`${BASE}/businesses/${DEMO}/playground`);
await shot("playground-empty", [390, 768, 1440], ["he", "en"]);

// A new business of this run: not started, every step, and the playground never published.
await page.goto(BASE + "/businesses/new");
await page.getByLabel("שם העסק").fill("T219 מספרה לבדיקה");
await page.locator(`label:has(input[value="hair_salon"])`).click();
await page.locator('main button[type="submit"]').click();
await page.waitForURL(/\/setup$/);
const setupUrl = page.url();
await shot("setup-0-not-started", [390, 1440]);
await page.getByRole("button", { name: he.Setup.start.button }).click();
await page.getByRole("textbox", { name: he.Setup.composerLabel }).waitFor();
await shot("setup-1-discovery", [390, 768, 1440], ["he", "en"]);
for (const step of ["2-sources", "3-review", "4-preferences", "5-ready"]) {
  await page.goto(setupUrl);
  const next = page.getByRole("button", { name: he.Setup.next });
  await next.click();
  await page.locator("header p[tabindex='-1']").filter({ hasText: new RegExp(`שלב ${step[0]} `) }).waitFor();
  await page.waitForTimeout(500);
  await shot(`setup-${step}`, step === "2-sources" ? [390, 768, 1440] : [390, 1440], step === "2-sources" ? ["he", "en"] : ["he"]);
}
await page.goto(setupUrl.replace(/setup$/, "playground"));
await shot("playground-never-published", [390, 1440], ["he", "en"]);

console.log(JSON.stringify(report, null, 1));
await browser.close();
