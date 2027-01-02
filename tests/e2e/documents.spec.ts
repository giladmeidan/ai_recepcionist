import { readFileSync } from "node:fs";
import path from "node:path";
import { expect, test, type Page, type Request, type Route } from "@playwright/test";
import { addMember, emailOf, stallSource } from "./support/admin-sql";
import { accessToken } from "./support/api";
import { expectHebrewRtl, randomPassword, signIn, signUp } from "./support/auth";
import { newBusiness } from "./support/details";
import { en, he, msg, type Locale } from "./support/messages";
import { ports, webUrl } from "./support/ports";
import { shot } from "./support/shots";
import { storagePort } from "./support/stack";

// The uploaded documents in a real browser (T206, T378): the "מקורות" tab of "מוח עסקי" and the setup's מקורות step.
// The file goes from the browser straight to `make up`'s own file server, which is real here, as are the queue, the job
// and its reading process; only the model is scripted (`support/e2e_worker.py`): it finds a service on page 1, a
// cancellation policy on page 2 and a rule that fits no policy topic on page 3 of the fixture, each with its words as
// the quote. A slow upload is the browser's own throttling; a lost connection and a failing "finished" are made by
// intercepting that one request.
test.describe.configure({ mode: "serial" });
test.setTimeout(240_000);
// A step that cannot be done fails in seconds, not at the end of the test. Screenshots are for reading: 2 pixels a point.
test.use({ actionTimeout: 20_000, deviceScaleFactor: 2 });

const FIXTURES = path.resolve(__dirname, "../../apps/api/tests/fixtures/documents");
const PDF = readFileSync(path.join(FIXTURES, "salon_chrome.pdf"));
const SCAN = readFileSync(path.join(__dirname, "support/files/scan.pdf"));
// The file server of `make up` (`scripts/storage.sh`).
const STORAGE_PORT = storagePort();

// The limits the sentences are made with (`web/src/sources/limits.ts`).
const LIMITS = { size: "10", pages: "30", characters: "60,000", count: "50" };
const d = (key: string, values?: Record<string, string>, locale: Locale = "he") =>
  msg(locale, `Documents.${key}`, { ...LIMITS, ...values });

const text = (name: string, content: string) => ({
  name,
  mimeType: "text/plain",
  buffer: Buffer.from(content),
});
const pdf = (name: string, buffer: Buffer = PDF) => ({
  name,
  mimeType: "application/pdf",
  buffer,
});

// The fixture with `size` bytes of comments after its end: a bigger file that reads the same.
function padded(size: number): Buffer {
  const end = /startxref\s+\d+\s+%%EOF\s*$/.exec(PDF.toString("latin1"));
  if (end === null) throw new Error("the fixture's end has changed");
  const filler = `%${"x".repeat(998)}\n`.repeat(Math.ceil(size / 1000));
  return Buffer.concat([PDF, Buffer.from(`\n${filler}${end[0]}`, "latin1")]);
}

const isStorage = (url: string | URL) => new URL(url).port === STORAGE_PORT;
const isPut = (request: Request) => request.method() === "PUT" && isStorage(request.url());
const isStart = (request: Request) =>
  request.method() === "POST" && request.url().endsWith("/sources/uploads");

function requestsOf(page: Page): Request[] {
  const seen: Request[] = [];
  page.on("request", (request) => seen.push(request));
  return seen;
}

// Holds the upload's `PUT` until the returned function is called.
async function holdUpload(page: Page): Promise<() => void> {
  let release = () => undefined as void;
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(isStorage, async (route) => {
    await held;
    await route.continue();
  });
  return release;
}

// A slow line upwards, by the browser itself, so the upload's progress is real. Returns what ends it.
async function slowUpload(page: Page, bytesPerSecond: number): Promise<() => Promise<void>> {
  const cdp = await page.context().newCDPSession(page);
  const line = (uploadThroughput: number) =>
    cdp.send("Network.emulateNetworkConditions", {
      offline: false,
      latency: 0,
      downloadThroughput: -1,
      uploadThroughput,
    });
  await line(bytesPerSecond);
  return async () => {
    await line(-1);
  };
}

function ui(page: Page, locale: Locale = "he") {
  const section = page.locator('section[aria-labelledby="documents-title"]');
  const list = page.getByRole("list", { name: d("listLabel", undefined, locale) });
  return {
    upload: page.getByRole("button", { name: d("upload", undefined, locale), exact: true }),
    input: page.locator('input[type="file"]'),
    rows: list.locator("> li"),
    row: (name: string) => list.locator("> li").filter({ hasText: name }),
    alert: section.locator('p[role="alert"]'),
    // The first one: the upload's. The website form (T207) has a status of its own below it.
    status: section.locator('p[role="status"]').first(),
    tryAgain: page.getByRole("button", { name: d("tryUpload", undefined, locale), exact: true }),
    // "Try again", when the file is there and only "finished" is left to send.
    sendAgain: section.getByRole("button", { name: d("retry", undefined, locale), exact: true }),
    percent: async (name: string) =>
      Number(
        await page
          .getByRole("progressbar", { name: d("progressLabel", { name }, locale) })
          .getAttribute("aria-valuenow"),
      ),
  };
}

// T221: the setup's sources step folds the list of sources (closed, under its title and count); the rows are in it.
async function unfold(page: Page) {
  const fold = page
    .locator("details")
    .filter({ has: page.locator("summary", { hasText: d("listTitle") }) });
  await fold.locator("summary").click();
  await expect(fold).toHaveAttribute("open", "");
}

async function noSidewaysScroll(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, "the page does not scroll sideways").toBe(0);
}

// One state of the screen at a phone's and a desk's width: nothing sticks out, and Hebrew at 375 and English at 1280
// are kept as evidence. The viewport ends at 1280.
async function atBothWidths(page: Page, locale: Locale, state: string) {
  for (const width of [375, 1280]) {
    await page.setViewportSize({ width, height: width === 375 ? 812 : 720 });
    await noSidewaysScroll(page);
    if (width === (locale === "he" ? 375 : 1280)) await shot(page, `${state}-${locale}-${width}`);
  }
}

let businessId = "";

test("documents: the file goes from the browser to storage alone; refusals on the screen and by the reading; the suggestions", async ({
  page,
}) => {
  businessId = await newBusiness(page, "docowner");
  const details = `${webUrl}/businesses/${businessId}/details`;
  const main = page.locator("main");

  // The old way in is gone, in the web app and in the API.
  const relay = await page.request.post(`${webUrl}/businesses/${businessId}/sources/files`, {
    headers: { origin: webUrl },
    data: "x",
  });
  expect(relay.status()).toBe(404);
  const route = await fetch(
    `http://127.0.0.1:${ports.api}/v1/businesses/${businessId}/sources/files?name=a.txt`,
    {
      method: "POST",
      headers: { authorization: `Bearer ${await accessToken(page)}` },
      body: "x",
    },
  );
  expect(route.status).toBe(404);

  // The tab: a link of its own, the current page, with the upload and an empty list.
  await page.goto(details);
  const tabs = main.getByRole("navigation", { name: he("Details.tabsLabel") });
  await tabs.getByRole("link", { name: he("Details.tabs.sources") }).click();
  await expect(page).toHaveURL(`${details}?view=sources`);
  await expectHebrewRtl(page);
  const view = ui(page);
  await expect(view.upload).toBeVisible();
  // The keyboard for real (T206 review T5): Tab from the tab's link gets to the upload button.
  await tabs.getByRole("link", { name: he("Details.tabs.sources") }).focus();
  let reached = false;
  for (let presses = 0; presses < 12 && !reached; presses += 1) {
    await page.keyboard.press("Tab");
    reached = await view.upload.evaluate((element) => element === document.activeElement);
  }
  expect(reached, "Tab reaches the upload button").toBe(true);
  await expect(main).toContainText(d("empty"));
  await expect(main).toContainText(d("hint"));

  // Too large, empty and a wrong type are said by the screen: their words, and not one request.
  const seen = requestsOf(page);
  for (const [file, key] of [
    [pdf("big.pdf", Buffer.alloc(11 * 1024 * 1024, 97)), "fileTooLarge"],
    [text("empty.txt", ""), "fileEmpty"],
    [
      { name: "photo.jpg", mimeType: "image/jpeg", buffer: Buffer.from("JFIF") },
      "fileTypeUnsupported",
    ],
  ] as const) {
    await view.input.setInputFiles(file);
    await expect(view.alert).toHaveText(d(`refusal.${key}`));
    await expect(view.alert).toBeFocused();
  }
  expect(seen.filter((request) => request.method() !== "GET")).toEqual([]);
  expect(seen.filter((request) => isStorage(request.url()))).toEqual([]);
  await expect(main).toContainText(d("empty"));

  // A PDF: one PUT to the storage address, with no cookie, and no request to a server of ours holds it.
  const file = padded(200_000);
  seen.length = 0;
  const sent = page.waitForRequest(isPut);
  await view.input.setInputFiles(pdf("salon_chrome.pdf", file));
  const put = await sent;
  const headers = await put.allHeaders();
  expect(headers["cookie"]).toBeUndefined();
  expect(headers["content-length"]).toBe(String(file.length));
  expect((await put.response())?.status()).toBe(200);

  const row = view.row("salon_chrome.pdf");
  await expect(row).toContainText(d("status.done"), { timeout: 60_000 });
  await expect(row).toContainText("3");
  await expect(view.rows).toHaveCount(1);
  // Every request since the file was chosen: only the storage one is bigger than a few words.
  for (const request of seen.filter((one) => !isStorage(one.url()))) {
    expect(request.url().startsWith(webUrl), request.url()).toBe(true);
    const length = Number((await request.allHeaders())["content-length"] ?? "0");
    expect(length, request.url()).toBeLessThan(5_000);
  }

  // What the reading refuses is on the file's row, and the file stays in the list: a scan has no text, a model that
  // refuses, and a reading that nothing moves is "stuck" (after 15 minutes: the row is aged by SQL).
  await view.input.setInputFiles(pdf("scan.pdf", SCAN));
  await expect(view.row("scan.pdf")).toContainText(d("refusal.fileNoText"), { timeout: 60_000 });
  await expect(view.row("scan.pdf")).toContainText(d("status.failed"));
  // A row with no pages counts none, and the card of the upload keeps the file, why, and what to do.
  await expect(view.row("scan.pdf")).not.toContainText("0 עמודים");
  await expect(view.alert).toContainText("scan.pdf");
  await expect(view.alert).toContainText(d("refusal.fileNoText"));
  await page.setViewportSize({ width: 375, height: 812 });
  await noSidewaysScroll(page);
  await shot(page, "refused-he-375");
  await page.setViewportSize({ width: 1280, height: 720 });
  await view.input.setInputFiles(text("refused.txt", "מחירון\nתקלה-קבועה\nתספורת נשים 120 ש״ח"));
  await expect(view.row("refused.txt")).toContainText(d("failure.modelRefused"), {
    timeout: 60_000,
  });
  await view.input.setInputFiles(text("stuck.txt", "מחירון\nפן 90 ש״ח\nצבע בהתאם לייעוץ"));
  await expect(view.row("stuck.txt")).toContainText(d("status.done"), { timeout: 60_000 });
  stallSource(businessId, "stuck.txt");
  await page.reload();
  await expect(view.row("stuck.txt")).toContainText(d("status.stalled"));
  await expect(view.row("stuck.txt")).toContainText(d("stalled"));

  // The four tabs all fit in 375 px (T206 review U1), and the upload is still a button of 44 px.
  await page.setViewportSize({ width: 375, height: 812 });
  await noSidewaysScroll(page);
  expect((await view.upload.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  for (const tab of ["suggestions", "facts", "changes", "sources"]) {
    const box = await tabs.getByRole("link", { name: he(`Details.tabs.${tab}`) }).boundingBox();
    expect(box!.x, `${tab} starts inside`).toBeGreaterThanOrEqual(0);
    expect(box!.x + box!.width, `${tab} ends inside`).toBeLessThanOrEqual(375);
  }
  await page.setViewportSize({ width: 1280, height: 720 });

  // The link goes to what waits: the file's suggestions, each with its file, its page and the quoted words.
  await row.getByRole("link", { name: d("found.review") }).click();
  await expect(page).toHaveURL(details);
  const waiting = main.getByRole("region", { name: he("Suggestions.title") });
  const open = async (label: string) => {
    const summary = waiting.locator("summary").filter({ hasText: label }).first();
    const shut = await summary.evaluate((one) => !(one.parentElement as HTMLDetailsElement).open);
    if (shut) await summary.click();
  };
  await open(he("Suggestions.groups.policies"));
  await open("ביטול");
  await expect(waiting).toContainText("salon_chrome.pdf");
  await expect(waiting).toContainText(he("Sources.page", { page: "2" }));
  await expect(waiting).toContainText("ביטול תור עד 24 שעות מראש ללא חיוב");

  // The setup's first step is the same upload and list, inside the chat (T223): no composer, no header "to the next".
  await page.goto(`${webUrl}/businesses/${businessId}/setup`);
  await page.getByRole("button", { name: he("Setup.start.button") }).click();
  await expect(
    page
      .getByRole("list", { name: he("Setup.chapters.barLabel") })
      .locator('[aria-current="step"]'),
  ).toContainText(he("Setup.chapters.name.sources"));
  const chat = page.getByRole("region", { name: he("Setup.chatLabel") });
  await expect(chat.getByText(he("Setup.sourcesStep.intro"))).toBeVisible();
  await expect(chat.getByRole("button", { name: he("Setup.sourcesStep.none") })).toBeVisible();
  await expect(page.getByLabel(he("Setup.composerLabel"))).toHaveCount(0);
  await expect(page.getByRole("button", { name: he("Setup.next") })).toHaveCount(0);
  await unfold(page);
  await expect(view.row("salon_chrome.pdf")).toContainText(d("status.done"));
  await page.setViewportSize({ width: 375, height: 812 });
  await noSidewaysScroll(page);
});

for (const locale of ["he", "en"] as const) {
  test(`documents (${locale}): a lost connection, a slow upload and a failing "finished" are tried again, then read; the same file again`, async ({
    page,
  }) => {
    const id = await newBusiness(page, `docstates${locale}`);
    const prefix = locale === "he" ? "" : "/en";
    await page.goto(`${webUrl}${prefix}/businesses/${id}/details?view=sources`);
    await expect(page.locator("html")).toHaveAttribute("dir", locale === "he" ? "rtl" : "ltr");
    const view = ui(page, locale);
    const name = "prices.pdf";
    const file = padded(1_500_000);
    const row = view.row(name);
    const seen = requestsOf(page);
    const count = (what: (request: Request) => boolean) => seen.filter(what).length;

    // The connection drops on the way up: words, and a button to try again.
    await page.route(isStorage, (route) => route.abort("connectionfailed"));
    await view.input.setInputFiles(pdf(name, file));
    await expect(view.alert).toHaveText(d("interrupted.lost", { name }, locale));
    await expect(view.alert).toBeFocused();
    await expect(row).toContainText(d("status.uploading", undefined, locale));
    await atBothWidths(page, locale, "connection-lost");
    await page.unroute(isStorage);

    // Tried again on a slow line: the percentage moves. "Finished" then does not get through.
    const failFinished = (route: Route) =>
      route.fulfill({
        status: 503,
        contentType: "application/json",
        body: JSON.stringify({ error: { code: "unavailable" } }),
      });
    const finished = (url: URL) => url.pathname.endsWith("/finished");
    await page.route(finished, failFinished);
    const fullSpeed = await slowUpload(page, 150_000);
    await view.tryAgain.click();
    await expect(view.status).toContainText(d("uploading", { name }, locale));
    await expect.poll(() => view.percent(name), { intervals: [100] }).toBeGreaterThan(0);
    expect(await view.percent(name)).toBeLessThan(100);
    await atBothWidths(page, locale, "uploading");
    await expect(view.alert).toHaveText(d("interrupted.unstarted", { name }, locale), {
      timeout: 60_000,
    });
    await fullSpeed();
    await page.unroute(finished, failFinished);

    // Tried again: the file is there, so only "finished" is sent, and the file is read.
    const puts = count(isPut);
    await expect(view.tryAgain).toHaveCount(0);
    await view.sendAgain.click();
    await expect(row).toContainText(
      new RegExp(
        `${d("status.queued", undefined, locale)}|${d("status.reading", undefined, locale)}`,
      ),
    );
    await expect(row).toContainText(d("status.reading", undefined, locale), { timeout: 30_000 });
    await atBothWidths(page, locale, "being-read");
    await expect(row).toContainText(d("status.done", undefined, locale), { timeout: 60_000 });
    await expect(row).toContainText("3");
    await expect(
      row.getByRole("link", { name: d("found.review", undefined, locale) }),
    ).toBeVisible();
    await atBothWidths(page, locale, "ready");
    expect(count(isPut)).toBe(puts);
    expect(count(isStart)).toBe(1);
    await expect(view.rows).toHaveCount(1);

    // The row's way to the suggestions is a move in the browser (no full load), and the menu's badge is asked again
    // although only the tab changed.
    const say = locale === "he" ? he : en;
    const brain = page
      .getByRole("navigation", { name: say("Sidebar.navLabel") })
      .getByRole("link", { name: new RegExp(`^${say("Sidebar.details")}`) });
    await expect(brain).not.toContainText(/\d/);
    await page.evaluate(() => void Object.assign(window, { moved: true }));
    await row.getByRole("link", { name: d("found.review", undefined, locale) }).click();
    await expect(page).toHaveURL(`${webUrl}${prefix}/businesses/${id}/details`);
    await expect(brain).toContainText(/\d/);
    await page
      .getByRole("navigation", { name: say("Details.tabsLabel") })
      .getByRole("link", { name: say("Details.tabs.sources") })
      .click();
    await expect(page).toHaveURL(`${webUrl}${prefix}/businesses/${id}/details?view=sources`);
    await expect(row).toContainText(d("status.done", undefined, locale));
    expect(await page.evaluate(() => "moved" in window), "no full load").toBe(true);

    // The same file again is not read again, and its row says why.
    await view.input.setInputFiles(pdf(name, file));
    await expect(view.rows).toHaveCount(2);
    await expect(view.rows.first()).toContainText(d("failure.duplicate", undefined, locale), {
      timeout: 60_000,
    });
    await expect(view.rows.first()).toContainText(d("status.failed", undefined, locale));
    await expect(view.alert).toContainText(name);
    await expect(view.alert).toContainText(d("failure.duplicate", undefined, locale));
    await atBothWidths(page, locale, "failed");
  });
}

test("documents: an upload goes on through a move in the menu and through ממשיכים, and a full load asks first", async ({
  page,
}) => {
  const id = await newBusiness(page, "docmoves");
  await page.goto(`${webUrl}/businesses/${id}/setup`);
  await page.getByRole("button", { name: he("Setup.start.button") }).click();
  const chat = page.getByRole("region", { name: he("Setup.chatLabel") });
  await expect(chat.getByText(he("Setup.sourcesStep.intro"))).toBeVisible();

  // A move in the menu and back while the file is on its way: no full load, and the same upload is there.
  let release = await holdUpload(page);
  const view = ui(page);
  const uploading = (name: string) => expect(view.status).toContainText(d("uploading", { name }));
  await page.evaluate(() => void Object.assign(window, { moved: true }));
  await view.input.setInputFiles(pdf("first.pdf"));
  await uploading("first.pdf");
  const menu = page.getByRole("navigation", { name: he("Sidebar.navLabel") });
  await menu.getByRole("link", { name: new RegExp(`^${he("Sidebar.overview")}`) }).click();
  await expect(page).toHaveURL(`${webUrl}/businesses/${id}`);
  await expect(view.upload).toHaveCount(0);
  await menu.getByRole("link", { name: new RegExp(`^${he("Sidebar.setup")}`) }).click();
  await expect(page).toHaveURL(`${webUrl}/businesses/${id}/setup`);
  await uploading("first.pdf");
  expect(await page.evaluate(() => "moved" in window), "no full load").toBe(true);

  // "ממשיכים" while it is still on its way: it counts as a source, the setup moves on, and the upload ends.
  await chat.getByRole("button", { name: he("Setup.sourcesStep.continue") }).click();
  await expect(chat.getByText(he("Setup.sourcesStep.intro"))).toHaveCount(0);
  // It is not said to have been read, and the next step shows it on its way.
  await expect(chat.locator('[data-recap="sources"]')).toHaveCount(0);
  await expect(chat.locator("[data-upload]")).toContainText(d("uploading", { name: "first.pdf" }));
  const finished = page.waitForResponse((response) => response.url().endsWith("/finished"));
  release();
  expect((await finished).status()).toBe(200);
  await page.unroute(isStorage);

  // A move between the tabs of "מוח עסקי" keeps it too (T378). A full load would end it: the browser asks first, and
  // staying keeps it going.
  await page.goto(`${webUrl}/businesses/${id}/details?view=sources`);
  await expect(view.row("first.pdf")).toContainText(d("status.done"), { timeout: 60_000 });
  release = await holdUpload(page);
  await view.input.setInputFiles(pdf("second.pdf", padded(50_000)));
  await uploading("second.pdf");
  await page.evaluate(() => void Object.assign(window, { moved: true }));
  const tabs = page.locator("main").getByRole("navigation", { name: he("Details.tabsLabel") });
  await tabs.getByRole("link", { name: he("Details.tabs.facts") }).click();
  await expect(page).toHaveURL(`${webUrl}/businesses/${id}/details?view=facts`);
  await expect(view.upload).toHaveCount(0);
  // So do the sections of the facts and a section's own form, with the way back by the menu.
  const main = page.locator("main");
  const section = he("Details.sections.services.title");
  await main
    .getByRole("navigation", { name: he("Details.sectionsLabel") })
    .getByRole("link", { name: section })
    .click();
  await expect(page).toHaveURL(`${webUrl}/businesses/${id}/details?view=facts&section=services`);
  await main.getByRole("link", { name: new RegExp(`: ${section}$`) }).click();
  await expect(page).toHaveURL(`${webUrl}/businesses/${id}/details/services`);
  await menu.getByRole("link", { name: new RegExp(`^${he("Sidebar.details")}`) }).click();
  await expect(page).toHaveURL(`${webUrl}/businesses/${id}/details`);
  await tabs.getByRole("link", { name: he("Details.tabs.sources") }).click();
  await expect(page).toHaveURL(`${webUrl}/businesses/${id}/details?view=sources`);
  await uploading("second.pdf");
  expect(await page.evaluate(() => "moved" in window), "no full load").toBe(true);
  const asked = page.waitForEvent("dialog");
  // The reload waits for a navigation that is not to happen: it is not awaited before the question is answered.
  const reloaded = page.evaluate(() => location.reload()).catch(() => undefined);
  const dialog = await asked;
  expect(dialog.type()).toBe("beforeunload");
  await dialog.dismiss();
  await reloaded;
  await uploading("second.pdf");
  release();
  await expect(view.row("second.pdf")).toContainText(d("status.done"), { timeout: 60_000 });
  await expect(view.rows).toHaveCount(2);
});

test("documents: a lost or refused upload is not counted as read after ממשיכים, and is said on the next step", async ({
  page,
}) => {
  const id = await newBusiness(page, "docnext");
  const chat = page.getByRole("region", { name: he("Setup.chatLabel") });
  const card = chat.locator("[data-upload]");
  const recap = chat.locator('[data-recap="sources"]');
  const next = chat.getByRole("button", { name: he("Setup.sourcesStep.continue") });
  const view = ui(page);
  const name = "prices.pdf";
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto(`${webUrl}/businesses/${id}/setup`);
  await page.getByRole("button", { name: he("Setup.start.button") }).click();

  await page.route(isStorage, (route) => route.abort("connectionfailed"));
  await view.input.setInputFiles(pdf(name));
  await expect(view.alert).toHaveText(d("interrupted.lost", { name }));
  await next.click();
  await expect(chat.getByText(he("Setup.sourcesStep.intro"))).toHaveCount(0);
  await expect(recap).toHaveCount(0);
  await expect(card.getByRole("alert")).toHaveText(d("interrupted.lost", { name }));
  await noSidewaysScroll(page);
  await shot(page, "lost-next-step-he-375");
  await page.unroute(isStorage);

  await card.getByRole("button", { name: d("tryUpload") }).click();
  await expect(chat.getByText(msg("he", "Setup.source.readFile", { name }))).toBeVisible({
    timeout: 60_000,
  });
  await expect(card).toHaveCount(0);

  // A file the screen refused is said on the next step too.
  const other = await newBusiness(page, "docnextrefused");
  await page.goto(`${webUrl}/businesses/${other}/setup`);
  await page.getByRole("button", { name: he("Setup.start.button") }).click();
  await view.input.setInputFiles({
    name: "photo.jpg",
    mimeType: "image/jpeg",
    buffer: Buffer.from("JFIF"),
  });
  await expect(view.alert).toHaveText(d("refusal.fileTypeUnsupported"));
  await next.click();
  await expect(chat.getByText(he("Setup.sourcesStep.intro"))).toHaveCount(0);
  await expect(card.getByRole("alert")).toHaveText(d("refusal.fileTypeUnsupported"));
});

test('documents: signed out before "finished", the file waits; after signing in again in a new tab it is read', async ({
  page,
}) => {
  const password = randomPassword();
  const id = await newBusiness(page, "docsignedout", password);
  await page.goto(`${webUrl}/businesses/${id}/details?view=sources`);
  const view = ui(page);
  const name = "prices.pdf";
  const release = await holdUpload(page);
  await view.input.setInputFiles(pdf(name));
  await expect(view.status).toContainText(d("uploading", { name }));
  await page.context().clearCookies();
  // Longer than a poll while the file is still on its way: the list is asked, is answered that nobody is signed in, and
  // says only that it may be out of date. The page stays.
  const main = page.locator("main");
  await expect(main).toContainText(d("pollFailed"), { timeout: 10_000 });
  await expect(page).toHaveURL(`${webUrl}/businesses/${id}/details?view=sources`);
  await expect(view.status).toContainText(d("uploading", { name }));
  release();

  await expect(view.alert).toHaveText(d("interrupted.signedOut", { name }));
  // Two polls' time: the row is still "uploading", and nothing leaves for the sign-in page.
  await page.waitForTimeout(5_000);
  const popup = page.waitForEvent("popup");
  await view.alert.getByRole("link").click();
  const other = await popup;
  await signIn(other, emailOf("docsignedout"), password);
  await expect(other).not.toHaveURL(/sign-in/);
  await other.close();

  // Still on the sources tab, with its words.
  await expect(page).toHaveURL(`${webUrl}/businesses/${id}/details?view=sources`);
  await view.sendAgain.click();
  await expect(view.row(name)).toContainText(d("status.done"), { timeout: 60_000 });
  await expect(main).not.toContainText(d("pollFailed"));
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
    const setup = where.endsWith("/setup");
    if (setup) await unfold(page);
    await expect(view.row("salon_chrome.pdf")).toContainText(d("status.done"));
    await expect(view.upload).toHaveCount(0);
    await expect(view.input).toHaveCount(0);
    await expect(page.getByText(d("hintReadOnly"))).toBeVisible();
    if (setup) {
      // T223: a viewer sees the intro and the list, no website form, upload or button of the step.
      const chat = page.getByRole("region", { name: he("Setup.chatLabel") });
      await expect(chat.getByText(he("Setup.sourcesStep.intro"))).toBeVisible();
      for (const button of ["continue", "none"]) {
        await expect(
          page.getByRole("button", { name: he(`Setup.sourcesStep.${button}`) }),
        ).toHaveCount(0);
      }
      await expect(page.getByLabel(he("Website.label"))).toHaveCount(0);
    }
  }
});
