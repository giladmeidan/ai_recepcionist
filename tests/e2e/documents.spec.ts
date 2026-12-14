import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { addMember, emailOf, runTag, stallSource } from "./support/admin-sql";
import { callApi } from "./support/api";
import { expectHebrewRtl, randomPassword, signUp } from "./support/auth";
import { en, he, msg, type Locale } from "./support/messages";
import { webUrl } from "./support/ports";
import { shot } from "./support/shots";

// T206 step 4, the uploaded documents in a real browser: the "מקורות" tab of "מוח עסקי" and the setup's מקורות step.
// The API behind it has Storage in memory and a scripted model (`support/chat_api.py`); the job worker is
// `support/e2e_worker.py`, the real job with a scripted reading: it finds a service on page 1, a cancellation policy on
// page 2 and a rule that fits no policy topic on page 3 of the fixture, each with its words as the quote. Two sign-ups
// in all (the brief's limit): the owner, and a viewer who is added to the owner's business.
test.describe.configure({ mode: "serial" });
test.setTimeout(240_000);
// A step that cannot be done fails in seconds, not at the end of the test.
test.use({ actionTimeout: 20_000 });

const FIXTURES = path.resolve(__dirname, "../../apps/api/tests/fixtures/documents");
const PDF = path.join(FIXTURES, "salon_chrome.pdf");
const TXT = path.join(FIXTURES, "salon_utf8.txt");
const SCAN = path.join(__dirname, "support/files/scan.pdf");
// The first bytes of a JPEG: the type is read from the bytes, never the name.
const PHOTO = Buffer.concat([
  Buffer.from([0xff, 0xd8, 0xff, 0xe0, 0, 16]),
  Buffer.from("JFIF"),
  Buffer.alloc(200),
]);
const BIG = Buffer.alloc(11 * 1024 * 1024, 97);

// The limits the sentences are made with (`web/src/sources/limits.ts`).
const LIMITS = { size: "10", pages: "30", characters: "60,000", count: "50" };
const d = (key: string, values?: Record<string, string>, locale: Locale = "he") =>
  msg(locale, `Documents.${key}`, { ...LIMITS, ...values });

let businessId = "";

function ui(page: Page, locale: Locale = "he") {
  return {
    upload: page.getByRole("button", { name: d("upload", undefined, locale), exact: true }),
    input: page.locator('input[type="file"]'),
    list: page.getByRole("list", { name: d("listLabel", undefined, locale) }),
    row: (name: string) =>
      page
        .getByRole("list", { name: d("listLabel", undefined, locale) })
        .locator("> li")
        .filter({ hasText: name }),
    alert: page.locator('p[role="alert"]'),
    // The first one: the upload's. The website form (T207) has a status of its own below it.
    status: page.locator('section[aria-labelledby="documents-title"] p[role="status"]').first(),
  };
}

// T221: the setup's sources step folds the list of sources (closed, under its title and count); the rows are in it.
async function unfold(page: Page, locale: Locale = "he") {
  const fold = page
    .locator("details")
    .filter({ has: page.locator("summary", { hasText: d("listTitle", undefined, locale) }) });
  await fold.locator("summary").click();
  await expect(fold).toHaveAttribute("open", "");
}

// Opens the file chooser the way a keyboard does (focus the button, press Enter) and gives it the file.
async function pick(
  page: Page,
  file: string | { name: string; mimeType: string; buffer: Buffer },
  locale: Locale = "he",
) {
  const button = ui(page, locale).upload;
  await button.focus();
  const [chooser] = await Promise.all([
    page.waitForEvent("filechooser"),
    page.keyboard.press("Enter"),
  ]);
  await chooser.setFiles(file);
}

async function noSidewaysScroll(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, "the page does not scroll sideways").toBe(0);
}

// A refused file: its own message, in the alert, which has the focus; nothing is added to the list.
async function refused(
  page: Page,
  file: Parameters<typeof pick>[1],
  key: string,
  locale: Locale = "he",
) {
  const view = ui(page, locale);
  const before = await view.list.locator("> li").count();
  await pick(page, file, locale);
  await expect(view.alert).toHaveText(d(`refusal.${key}`, undefined, locale));
  await expect(view.alert).toBeFocused();
  await expect(view.list.locator("> li")).toHaveCount(before);
}

test("documents: the owner uploads a PDF on מוח עסקי, sees it read and finds its suggestions with the page; refusals; the setup step; en", async ({
  page,
}) => {
  await page.goto("/sign-up");
  await signUp(page, emailOf("docowner"), randomPassword());
  await expect(page).toHaveURL(`${webUrl}/businesses`);
  ({ id: businessId } = await callApi<{ id: string }>(page, "POST", "/v1/businesses", {
    name: `מספרת מסמכים ${runTag()}`,
    time_zone: "Asia/Jerusalem",
    category: "hair_salon",
  }));
  const details = `${webUrl}/businesses/${businessId}/details`;
  const main = page.locator("main");

  // The tab: a link of its own, the current page, with the upload and an empty list.
  await page.goto(details);
  const tabs = main.getByRole("navigation", { name: he("Details.tabsLabel") });
  await tabs.getByRole("link", { name: he("Details.tabs.sources") }).click();
  await expect(page).toHaveURL(`${details}?view=sources`);
  await expectHebrewRtl(page);
  await expect(tabs.getByRole("link", { name: he("Details.tabs.sources") })).toHaveAttribute(
    "aria-current",
    "page",
  );
  const view = ui(page);
  await expect(view.upload).toBeVisible();
  // The keyboard for real (review T5): Tab from the tab's link gets to the upload button; the file input is not in the way.
  await tabs.getByRole("link", { name: he("Details.tabs.sources") }).focus();
  let reached = false;
  for (let presses = 0; presses < 12 && !reached; presses += 1) {
    await page.keyboard.press("Tab");
    reached = await view.upload.evaluate((element) => element === document.activeElement);
  }
  expect(reached, "Tab reaches the upload button").toBe(true);
  await expect(main).toContainText(d("empty"));
  await expect(main).toContainText(d("hint"));

  // The refusals, each with its message, the focus on it, and nothing added.
  await refused(page, { name: "photo.jpg", mimeType: "image/jpeg", buffer: PHOTO }, "fileIsImage");
  await refused(page, SCAN, "fileNoText");
  await refused(
    page,
    { name: "big.pdf", mimeType: "application/pdf", buffer: BIG },
    "fileTooLarge",
  );
  await refused(
    page,
    {
      name: "renamed.pdf",
      mimeType: "application/pdf",
      buffer: Buffer.from("MZ\x90\x00 not a document"),
    },
    "fileTypeUnsupported",
  );
  await expect(main).toContainText(d("empty"));

  // A PDF: it is in the list at once, queued or being read, then read, with what it found.
  await pick(page, PDF);
  const row = view.row("salon_chrome.pdf");
  await expect(row).toHaveCount(1);
  await expect(row.locator("bdi").first()).toHaveText("salon_chrome.pdf");
  await expect(row).toContainText(new RegExp(`${d("status.queued")}|${d("status.reading")}`));
  await expect(view.status).toContainText("salon_chrome.pdf");
  await shot(page, "sources-tab-reading-1280");
  await expect(row).toContainText(d("status.done"), { timeout: 60_000 });
  await expect(row).toContainText("3");
  await expect(row).not.toContainText(d("status.failed"));
  await shot(page, "sources-tab-1280");

  // The same bytes again add nothing, and say so.
  await pick(page, PDF);
  await expect(view.status).toContainText(d("duplicate", { name: "salon_chrome.pdf" }));
  await expect(view.list.locator("> li")).toHaveCount(1);

  // A reading that fails ends "not read", with what to do; one that nothing moves is "stuck" (the API says so after 15
  // minutes: the row is aged by SQL). Both words are in the browser, and so is a refusal that only the API can make.
  await pick(page, {
    name: "refused.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("מחירון\nתקלה-קבועה\nתספורת נשים 120 ש״ח"),
  });
  await expect(view.row("refused.txt")).toContainText(d("status.failed"), { timeout: 60_000 });
  await expect(view.row("refused.txt")).toContainText(d("failure.modelRefused"));
  await pick(page, {
    name: "stuck.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("מחירון\nפן 90 ש״ח\nצבע בהתאם לייעוץ"),
  });
  await expect(view.row("stuck.txt")).toContainText(d("status.done"), { timeout: 60_000 });
  stallSource(businessId, "stuck.txt");
  await page.reload();
  await expect(view.row("stuck.txt")).toContainText(d("status.stalled"));
  await expect(view.row("stuck.txt")).toContainText(d("stalled"));
  // Too long: the API's own refusal, through the relay, with the limits in its words.
  await refused(
    page,
    { name: "long.txt", mimeType: "text/plain", buffer: Buffer.from("מילה ".repeat(12_001)) },
    "fileTooLong",
  );

  // The link goes to what waits: the file's suggestions, each with its file, its page and the quoted words.
  const review = row.getByRole("link", { name: d("found.review") });
  await review.focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(details);
  const waiting = main.getByRole("region", { name: he("Suggestions.title") });
  const open = async (text: string) => {
    const summary = waiting.locator("summary").filter({ hasText: text }).first();
    const shut = await summary.evaluate((one) => !(one.parentElement as HTMLDetailsElement).open);
    if (shut) await summary.click();
  };
  await open(he("Suggestions.groups.policies"));
  await open("ביטול");
  await expect(waiting).toContainText("salon_chrome.pdf");
  await expect(waiting).toContainText(he("Sources.page", { page: "2" }));
  await expect(waiting).toContainText("ביטול תור עד 24 שעות מראש ללא חיוב");
  await open(he("Suggestions.groups.rest"));
  await open("כמה עולה תספורת ילדים?");
  await expect(waiting).toContainText(he("Sources.page", { page: "3" }));
  await expect(waiting).toContainText(he("Suggestions.notes.policy_without_topic"));
  await shot(page, "suggestion-from-a-file-1280");

  // The setup's first step is the same upload and list, inside the chat (T223). The agent has not started: start,
  // and the step is מקורות, with the intro, no composer and no header "to the next step".
  await page.goto(`${webUrl}/businesses/${businessId}/setup`);
  await page.getByRole("button", { name: he("Setup.start.button") }).click();
  await expect(
    page
      .getByRole("list", { name: he("Setup.chapters.barLabel") })
      .locator('[aria-current="step"]'),
  ).toContainText(he("Setup.chapters.name.sources"));
  // The screen reader's live region may hold the same words for a moment: look in the chat only.
  await expect(
    page
      .getByRole("region", { name: he("Setup.chatLabel") })
      .getByText(he("Setup.sourcesStep.intro")),
  ).toBeVisible();
  await expect(
    page
      .getByRole("region", { name: he("Setup.chatLabel") })
      .getByRole("button", { name: he("Setup.sourcesStep.none") }),
  ).toBeVisible();
  await expect(page.getByLabel(he("Setup.composerLabel"))).toHaveCount(0);
  await expect(page.getByRole("button", { name: he("Setup.next") })).toHaveCount(0);
  await unfold(page);
  await expect(view.row("salon_chrome.pdf")).toContainText(d("status.done"));
  await refused(
    page,
    {
      name: "photo.png",
      mimeType: "image/png",
      buffer: Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0, 0, 0, 0]),
    },
    "fileIsImage",
  );
  await pick(page, TXT);
  await expect(view.row("salon_utf8.txt")).toContainText(
    new RegExp(`${d("status.queued")}|${d("status.reading")}|${d("status.done")}`),
  );
  await expect(view.row("salon_utf8.txt")).toContainText(d("status.done"), { timeout: 60_000 });
  await shot(page, "setup-sources-1280");

  // 375 px: both screens fit, and the upload is still a button of 44 px.
  await page.setViewportSize({ width: 375, height: 812 });
  await noSidewaysScroll(page);
  expect((await view.upload.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  await shot(page, "setup-sources-375");
  // The four tabs all fit in 375 px, whichever is current (review U1): none is cut off or out of view.
  for (const where of [details, `${details}?view=sources`]) {
    await page.goto(where);
    await noSidewaysScroll(page);
    for (const tab of ["suggestions", "facts", "changes", "sources"]) {
      const box = await tabs.getByRole("link", { name: he(`Details.tabs.${tab}`) }).boundingBox();
      expect(box, tab).not.toBeNull();
      expect(box!.x, `${tab} starts inside`).toBeGreaterThanOrEqual(0);
      expect(box!.x + box!.width, `${tab} ends inside`).toBeLessThanOrEqual(375);
    }
    await shot(page, where === details ? "tabs-375" : "sources-tab-375");
  }
  await expect(view.row("salon_chrome.pdf")).toBeVisible();
  await page.setViewportSize({ width: 1280, height: 720 });

  // English: the same screen in its words, and a refusal there is in English too, with the focus on it.
  await page.goto(`${webUrl}/en/businesses/${businessId}/details?view=sources`);
  await expect(page.locator("html")).toHaveAttribute("lang", "en");
  await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
  await expect(ui(page, "en").upload).toBeVisible();
  await expect(ui(page, "en").row("salon_chrome.pdf")).toContainText(
    d("status.done", undefined, "en"),
  );
  await refused(
    page,
    { name: "photo.jpg", mimeType: "image/jpeg", buffer: PHOTO },
    "fileIsImage",
    "en",
  );
  await refused(page, SCAN, "fileNoText", "en");
  expect(en("Details.tabs.sources")).toBe("Sources");
  await noSidewaysScroll(page);
  await page.setViewportSize({ width: 375, height: 812 });
  await noSidewaysScroll(page);
});

test("documents: a viewer sees the list and no upload, on the tab and in the setup step", async ({
  page,
}) => {
  await page.goto("/sign-up");
  await signUp(page, emailOf("docviewer"), randomPassword());
  await expect(page).toHaveURL(`${webUrl}/businesses`);
  addMember(businessId, emailOf("docviewer"), "viewer");

  for (const where of [
    `/businesses/${businessId}/details?view=sources`,
    `/businesses/${businessId}/setup`,
  ]) {
    await page.goto(where);
    const view = ui(page);
    if (where.endsWith("/setup")) await unfold(page);
    await expect(view.row("salon_chrome.pdf")).toContainText(d("status.done"));
    await expect(view.upload).toHaveCount(0);
    await expect(view.input).toHaveCount(0);
    await expect(page.getByText(d("hintReadOnly"))).toBeVisible();
    if (where.endsWith("/setup")) {
      // T223: a viewer sees the intro and the list, no website form, upload or button of the step.
      await expect(
        page
          .getByRole("region", { name: he("Setup.chatLabel") })
          .getByText(he("Setup.sourcesStep.intro")),
      ).toBeVisible();
      await expect(
        page.getByRole("button", { name: he("Setup.sourcesStep.continue") }),
      ).toHaveCount(0);
      await expect(page.getByRole("button", { name: he("Setup.sourcesStep.none") })).toHaveCount(0);
      await expect(page.getByLabel(he("Website.label"))).toHaveCount(0);
      await shot(page, "setup-sources-viewer-1280");
    }
  }
});
