import { expect, test, type Locator, type Page } from "@playwright/test";
import { addMember, emailOf, runTag } from "./support/admin-sql";
import { callApi } from "./support/api";
import { expectHebrewRtl, randomPassword, signUp } from "./support/auth";
import { msg, type Locale } from "./support/messages";
import { webUrl } from "./support/ports";
import { shot } from "./support/shots";

// T207 step 4, the website reading in a real browser: the "קריאת אתר" form in the setup's מקורות step and on "מוח עסקי" →
// "מקורות", the website rows, the agent's bubbles in the chat, and a website suggestion with its host, path and quote. The
// worker is `support/e2e_worker.py`: the real job `sources.read_website` with the DEMO fetcher (the invented
// `https://dana-salon.example` and `js-only.example` of `packages/eval-datasets/websites/`, read from files, no network)
// and a scripted model that finds the two services of the price table. Two sign-ups in all (the brief's limit): the
// owner, and a viewer who is added to the owner's business.
test.describe.configure({ mode: "serial" });
test.setTimeout(240_000);
test.use({ actionTimeout: 20_000 });

const w = (key: string, values?: Record<string, string>, locale: Locale = "he") =>
  msg(locale, `Website.${key}`, values);
const d = (key: string, values?: Record<string, string>, locale: Locale = "he") =>
  msg(locale, `Documents.${key}`, values);
const s = (key: string, values?: Record<string, string>, locale: Locale = "he") =>
  msg(locale, `Setup.${key}`, values);

const HOST = "dana-salon.example";
const JS_ONLY = "js-only.example";
// What the plural messages say for these counts (the helper fills `{x}` only, not ICU plurals): four pages were read,
// two services were found.
const WORDS = {
  he: { pages: "4 עמודים", twoNew: "שתי הצעות חדשות", services: "2 שירותים" },
  en: { pages: "4 pages", twoNew: "2 new suggestions", services: "2 services" },
} as const;

let businessId = "";

// T221: the setup's sources step folds the list of sources (closed, under its title and count); the rows are in it.
async function unfold(page: Page, locale: Locale = "he") {
  const fold = page
    .locator("details")
    .filter({ has: page.locator("summary", { hasText: d("listTitle", undefined, locale) }) });
  await fold.locator("summary").click();
  await expect(fold).toHaveAttribute("open", "");
}

function ui(page: Page, locale: Locale = "he") {
  return {
    address: page.getByLabel(w("label", undefined, locale), { exact: true }),
    submit: page.getByRole("button", { name: w("submit", undefined, locale), exact: true }),
    list: page.getByRole("list", { name: d("listLabel", undefined, locale) }),
    // Every row of a host (a site read twice has two), and the newest of them: the list is newest first.
    rows: (host: string) =>
      page
        .getByRole("list", { name: d("listLabel", undefined, locale) })
        .locator("> li")
        .filter({ hasText: host }),
    row: (host: string) =>
      page
        .getByRole("list", { name: d("listLabel", undefined, locale) })
        .locator("> li")
        .filter({ hasText: host })
        .first(),
    alert: page.locator('form p[role="alert"]'),
    // The line under the field: what asking came to (the details page has another form with a status of its own).
    status: page.getByRole("form", { name: w("title", undefined, locale) }).getByRole("status"),
    chat: page.getByRole("region", { name: s("chatLabel", undefined, locale) }),
    // The agent's lines in the chat, not the sources card (T223: it is a step of the chat, with the same words in its
    // rows): each is a direct item of the chat's list that holds no card.
    bubbles: page
      .getByRole("region", { name: s("chatLabel", undefined, locale) })
      .locator("ol > li")
      .filter({ hasNot: page.locator('section[aria-labelledby="documents-title"]') }),
  };
}

// A group of the waiting list, opened if it is shut.
async function open(waiting: Locator, text: string) {
  const summary = waiting.locator("summary").filter({ hasText: text }).first();
  const shut = await summary.evaluate((one) => !(one.parentElement as HTMLDetailsElement).open);
  if (shut) await summary.click();
}

async function noSidewaysScroll(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, "the page does not scroll sideways").toBe(0);
}

// The keyboard: the field has the focus, the address is typed and Enter sends it.
async function ask(page: Page, address: string, locale: Locale = "he") {
  const view = ui(page, locale);
  await view.address.focus();
  await view.address.fill(address);
  await page.keyboard.press("Enter");
}

test("websites: the owner has a site read from the setup's sources step, the chat says what it found, a failed one says why; the suggestions come with host, path and quote; he, en, 375 and 1280", async ({
  page,
}) => {
  await page.goto("/sign-up");
  await signUp(page, emailOf("siteowner"), randomPassword());
  await expect(page).toHaveURL(`${webUrl}/businesses`);
  ({ id: businessId } = await callApi<{ id: string }>(page, "POST", "/v1/businesses", {
    name: `מספרת אתרים ${runTag()}`,
    time_zone: "Asia/Jerusalem",
    category: "hair_salon",
  }));
  const view = ui(page);

  // The setup agent starts, and the step is מקורות, in the chat (T223): the form is there, with its label, above an
  // empty list.
  await page.goto(`${webUrl}/businesses/${businessId}/setup`);
  await page.getByRole("button", { name: s("start.button") }).click();
  await expect(
    page.getByRole("list", { name: s("chapters.barLabel") }).locator('[aria-current="step"]'),
  ).toContainText(s("chapters.name.sources"));
  await expectHebrewRtl(page);
  await expect(view.address).toBeVisible();
  await expect(page.locator("main")).toContainText(d("empty"));
  await expect(view.address).toHaveAttribute("dir", "ltr");

  // A bad address, with the keyboard: its own message, with the focus on it, and nothing added.
  await ask(page, "127.0.0.1");
  await expect(view.alert).toHaveText(w("refusal.addressInvalid"));
  await expect(view.alert).toBeFocused();
  await expect(view.address).toHaveAttribute("aria-invalid", "true");
  await expect(page.locator("main")).toContainText(d("empty"));
  await expect(view.address).toHaveValue("127.0.0.1"); // what was typed stays
  await shot(page, "setup-sources-address-refused-he-1280");
  // An empty field is refused before anything is sent.
  await ask(page, "  ");
  await expect(view.alert).toHaveText(w("refusal.required"));
  await expect(view.alert).toBeFocused();

  // The invented site, typed with no scheme: queued or reading at once, then done with the host, the pages and what
  // was found. The agent's bubble comes into the chat.
  await ask(page, HOST);
  await unfold(page);
  const row = view.row(HOST);
  await expect(view.rows(HOST)).toHaveCount(1);
  await expect(row.locator("bdi").first()).toHaveText(HOST);
  await expect(row).toContainText(new RegExp(`${d("status.queued")}|${d("status.reading")}`));
  await expect(view.status).toContainText(HOST);
  await shot(page, "setup-sources-reading-he-1280");
  await expect(row).toContainText(d("status.done"), { timeout: 90_000 });
  await expect(row).toContainText(WORDS.he.pages);
  await expect(row).toContainText(w("readToday"));
  await expect(row).toContainText(WORDS.he.twoNew);
  await expect(row).not.toContainText(d("status.failed"));
  // The line "added, reading starts" is only for as long as that reading goes on: the row says the rest.
  await expect(view.status).toHaveText("");
  const bubble = view.bubbles.filter({ hasText: s("source.review") });
  await expect(bubble).toHaveCount(1);
  await expect(bubble).toContainText(HOST);
  await expect(bubble).toContainText(WORDS.he.pages);
  await expect(bubble).toContainText(WORDS.he.services);
  await expect(bubble.locator("bdi")).toHaveText(HOST);
  await shot(page, "setup-sources-done-he-1280");

  // A reload: the row and the bubble are still there (they come from the stored source, not from the browser).
  await page.reload();
  await unfold(page);
  await expect(view.row(HOST)).toContainText(d("status.done"));
  await expect(view.bubbles.filter({ hasText: s("source.review") })).toHaveCount(1);

  // A site whose text comes from JavaScript: it fails with its own message, and the agent says what to do.
  await ask(page, `https://${JS_ONLY}`);
  await expect(view.row(JS_ONLY)).toContainText(d("status.failed"), { timeout: 90_000 });
  await expect(view.row(JS_ONLY)).toContainText(w("failure.noText"));
  const failed = view.bubbles.filter({ hasText: w("failure.noText") });
  await expect(failed).toHaveCount(1);
  await expect(failed).toContainText(JS_ONLY);
  await expect(failed).not.toContainText(s("source.review"));
  await shot(page, "setup-sources-failed-he-1280");

  // "Read again" on the failed row starts the same row again from its stored address (no retyping): it is queued or
  // read, the button goes while it is, and it fails again with the same words. Still one row, still one bubble.
  const again = view.row(JS_ONLY).getByRole("button", { name: w("readAgain"), exact: true });
  await again.click();
  await expect(view.rows(JS_ONLY)).toHaveCount(1);
  await expect(view.row(JS_ONLY)).toContainText(d("status.failed"), { timeout: 90_000 });
  await expect(view.row(JS_ONLY)).toContainText(w("failure.noText"));
  await expect(failed).toHaveCount(1);
  await expect(again).toBeVisible();

  // The bubble's link goes to what waits: the suggestions with the host, the path and the quoted words, as text.
  await view.bubbles
    .filter({ hasText: s("source.review") })
    .getByRole("link", { name: s("source.review") })
    .click();
  await expect(page).toHaveURL(`${webUrl}/businesses/${businessId}/details?view=suggestions`);
  const waiting = page.getByRole("region", { name: msg("he", "Suggestions.title") });
  await open(waiting, msg("he", "Suggestions.groups.prices"));
  // The line of the first service opens to all of it: its source, its page and its quote.
  const line = waiting
    .locator('details[class*="group/row"]')
    .filter({ hasText: "תספורת נשים" })
    .first();
  await line.locator("summary").click();
  await expect(waiting).toContainText(`${HOST}/prices`);
  await expect(waiting).toContainText("תספורת נשים 120 ש״ח");
  await expect(waiting).toContainText(msg("he", "Sources.website"));
  await expect(waiting.locator('a[href*="dana-salon"]')).toHaveCount(0);
  await expect(line.locator("bdi[dir='ltr']").filter({ hasText: `${HOST}/prices` })).toBeVisible();
  await expect(line.locator("blockquote")).toContainText("תספורת נשים 120 ש״ח");
  await shot(page, "suggestion-from-a-website-he-1280");

  // The same form and list on "מוח עסקי", tab "מקורות", with the keyboard; a second reading of the same site is a new one
  // (the site may have changed).
  await page.goto(`${webUrl}/businesses/${businessId}/details?view=sources`);
  await expect(view.address).toBeVisible();
  await expect(view.row(HOST)).toContainText(d("status.done"));
  await expect(view.row(JS_ONLY)).toContainText(d("status.failed"));
  await view.address.focus();
  await page.keyboard.press("Tab");
  await expect(view.submit).toBeFocused();
  await shot(page, "sources-tab-he-1280");

  // 375 px: the form, the rows and the chat fit, and the field and the button are still 44 px.
  await page.setViewportSize({ width: 375, height: 812 });
  await noSidewaysScroll(page);
  expect((await view.address.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  expect((await view.submit.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  await shot(page, "sources-tab-he-375");
  await page.goto(`${webUrl}/businesses/${businessId}/setup`);
  await noSidewaysScroll(page);
  await expect(view.address).toBeVisible();
  await shot(page, "setup-sources-he-375");
  await ask(page, "127.0.0.1");
  await expect(view.alert).toBeFocused();
  await shot(page, "setup-sources-address-refused-he-375");
  await page.setViewportSize({ width: 1280, height: 720 });

  // English: the same screens in their words, the bubble in English too.
  await page.goto(`${webUrl}/en/businesses/${businessId}/setup`);
  await expect(page.locator("html")).toHaveAttribute("lang", "en");
  await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
  const english = ui(page, "en");
  await expect(english.address).toBeVisible();
  await unfold(page, "en");
  await expect(english.row(HOST)).toContainText(d("status.done", undefined, "en"));
  await expect(english.row(HOST)).toContainText(WORDS.en.pages);
  const bubbleEn = english.bubbles.filter({ hasText: s("source.review", undefined, "en") });
  await expect(bubbleEn).toContainText(`I read ${WORDS.en.pages} of the website ${HOST}.`);
  await expect(bubbleEn).toContainText(WORDS.en.services);
  await ask(page, "localhost", "en");
  await expect(english.alert).toHaveText(w("refusal.addressInvalid", undefined, "en"));
  await expect(english.alert).toBeFocused();
  await shot(page, "setup-sources-address-refused-en-1280");
  await noSidewaysScroll(page);

  // The same form on "מוח עסקי", tab "מקורות": the site read once more is a NEW reading (a new row, the site may have
  // changed), the line says it starts, and the line goes when its row is done.
  await page.goto(`${webUrl}/businesses/${businessId}/details?view=sources`);
  await expect(view.rows(HOST)).toHaveCount(1);
  await ask(page, HOST);
  await expect(view.rows(HOST)).toHaveCount(2);
  await expect(view.status).toContainText(HOST);
  await expect(view.row(HOST)).toContainText(d("status.done"), { timeout: 90_000 });
  await expect(view.status).toHaveText("");
  await expect(view.rows(HOST).nth(1)).toContainText(d("status.done"));

  // The owner adds the site and goes on with "ממשיכים" before it is read: the list is gone from the screen, the
  // interview is next, and the reading still ends in the chat, with no reload: the agent's bubble, and a line for the
  // screen reader. A source in the list is what the button says: has_sources is true.
  await page.goto(`${webUrl}/businesses/${businessId}/setup`);
  await expect(view.address).toBeVisible();
  await unfold(page);
  const bubbles = view.bubbles.filter({ hasText: HOST });
  const before = await bubbles.count();
  await ask(page, HOST);
  await expect(view.rows(HOST)).toHaveCount(3);
  await expect(view.row(HOST)).toContainText(
    new RegExp(`${d("status.queued")}|${d("status.reading")}`),
  );
  await page.getByRole("button", { name: s("sourcesStep.continue"), exact: true }).click();
  await expect(
    page.getByRole("list", { name: s("chapters.barLabel") }).locator('[aria-current="step"]'),
  ).toContainText(s("chapters.name.business"));
  const stored = await callApi<{ state: string; has_sources: boolean | null }>(
    page,
    "GET",
    `/v1/businesses/${businessId}/onboarding/session`,
  );
  expect(stored).toMatchObject({ state: "discovery", has_sources: true });
  await expect(view.address).toHaveCount(0);
  // The chat shows the chapter the session is in: the earlier lines about this site belong to the sources chapter and
  // are not in it any more; the reading that ends now is the one bubble of this chapter.
  expect(before).toBeGreaterThan(0);
  await expect(bubbles).toHaveCount(1, { timeout: 90_000 });
  await expect(
    page.getByRole("status").filter({ hasText: d("announce.done", { name: HOST }) }),
  ).toHaveCount(1);
  // Back to the sources step, as the viewer's test below expects to find it.
  await page.getByRole("button", { name: s("chapters.back"), exact: true }).click();
  await unfold(page);
  await expect(view.row(HOST)).toContainText(d("status.done"));
});

test("websites: a viewer sees the rows and the agent's bubbles, and no form, in the setup and on the tab", async ({
  page,
}) => {
  await page.goto("/sign-up");
  await signUp(page, emailOf("siteviewer"), randomPassword());
  await expect(page).toHaveURL(`${webUrl}/businesses`);
  addMember(businessId, emailOf("siteviewer"), "viewer");

  for (const where of [
    `/businesses/${businessId}/details?view=sources`,
    `/businesses/${businessId}/setup`,
  ]) {
    await page.goto(where);
    const view = ui(page);
    if (where.endsWith("/setup")) await unfold(page);
    await expect(view.row(HOST)).toContainText(d("status.done"));
    await expect(view.row(JS_ONLY)).toContainText(d("status.failed"));
    await expect(view.address).toHaveCount(0);
    await expect(view.submit).toHaveCount(0);
    await expect(page.getByText(d("hintReadOnly"))).toBeVisible();
  }
  // The bubbles are in the chat for a viewer too.
  await expect(ui(page).bubbles.filter({ hasText: s("source.review") })).toContainText(HOST);
});
