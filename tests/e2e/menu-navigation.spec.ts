import { expect, test, type Page } from "@playwright/test";
import { addMember, emailOf, runBusinessSql } from "./support/admin-sql";
import { signUp } from "./support/auth";
import { publishSalon } from "./support/chat";
import { newBusiness } from "./support/details";
import { en, he } from "./support/messages";
import { webUrl } from "./support/ports";
import { shot } from "./support/shots";
import { suggestFacts } from "./support/suggestions";

// T371: the menu moves between the pages of a business in the browser. A value on `window` is gone after a full load and
// survives a move, so it tells the two apart. A held-back answer shows the loading state for as long as the test looks.

test.setTimeout(180_000);

const nav = (page: Page, say = he) =>
  page.getByRole("navigation", { name: say("Sidebar.navLabel") });
const link = (page: Page, key: string, say = he) =>
  nav(page, say).getByRole("link", { name: new RegExp(`^${say(`Sidebar.${key}`)}`) });
const current = (page: Page, say = he) => nav(page, say).locator("[aria-current]");
const loading = (page: Page) => page.locator('[data-slot="page-loading"]');
const mark = (page: Page) => page.evaluate(() => void Object.assign(window, { moved: true }));
const kept = (page: Page) => page.evaluate(() => "moved" in window);

// Holds back the answers of moves to `path` until the returned function is called.
async function holdBack(page: Page, path: string): Promise<() => void> {
  let release = () => undefined as void;
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(
    (url) => url.pathname === path,
    async (route) => {
      if (route.request().headers()["rsc"] !== undefined) await held;
      await route.continue();
    },
  );
  return release;
}

test("the menu: every page opens in the browser, the frame stays and the loading state shows", async ({
  page,
}) => {
  const id = await newBusiness(page, "menumoves");
  const root = `/businesses/${id}`;
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(root);
  await mark(page);

  const pages: [string, string, string][] = [
    ["conversations", "/conversations", "Conversations.pageTitle"],
    ["receptionist", "/receptionist", "Receptionist.pageTitle"],
    ["playground", "/playground", "Playground.pageTitle"],
    ["simulation", "/simulation", "Simulation.pageTitle"],
    ["publish", "/publish", "Publish.pageTitle"],
    ["setup", "/setup", "Setup.pageTitle"],
    ["details", "/details", "Details.pageTitle"],
    ["integrations", "/integrations", "Integrations.pageTitle"],
    ["billing", "/billing", "Billing.pageTitle"],
    ["overview", "", "Dashboard.pageTitle"],
  ];
  for (const [key, path, title] of pages) {
    await link(page, key).click();
    await expect(page).toHaveURL(`${webUrl}${root}${path}`);
    await expect(page).toHaveTitle(he(title));
    await expect(current(page)).toHaveCount(1);
    await expect(current(page)).toHaveText(he(`Sidebar.${key}`));
    await expect(loading(page)).toHaveCount(0);
    await expect(page.locator("main")).toBeVisible();
    expect(await kept(page), `${key} opens with no full load`).toBe(true);
  }

  // Back and forward ask the server again; the current row follows.
  await page.goBack();
  await expect(page).toHaveURL(`${webUrl}${root}/billing`);
  await expect(current(page)).toHaveText(he("Sidebar.billing"));
  await page.waitForFunction(() => !("moved" in window));
  await page.goForward();
  await expect(current(page)).toHaveText(he("Sidebar.overview"));
  await expect(page).toHaveTitle(he("Dashboard.pageTitle"));

  // The answer held back: the pressed row, the skeletons and their words at once, the old page out of sight.
  await page.goto(root);
  await mark(page);
  const release = await holdBack(page, `${root}/publish`);
  const old = page.getByRole("heading", { level: 1 });
  await expect(old).toBeVisible();
  await link(page, "publish").click();
  await expect(loading(page)).toBeVisible();
  await expect(loading(page).getByRole("status")).toHaveText(he("Loading.label"));
  await expect(old).toBeHidden();
  await expect(current(page)).toHaveText(he("Sidebar.publish"));
  await page.waitForTimeout(300);
  await shot(page, "loading-he-1440", false);
  release();
  await expect(loading(page)).toHaveCount(0);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(he("Publish.title"));

  // From the middle of a long page: the next one is read from its top, and Back returns to the reading place.
  await page.goto(`${root}/receptionist`);
  await page.evaluate(() => window.scrollTo(0, 600));
  await link(page, "publish").click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(he("Publish.title"));
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0);
  await page.goBack();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(he("Receptionist.title"));
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(600);
  await link(page, "publish").click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(he("Publish.title"));
  await mark(page);

  // Ctrl opens a tab, and nothing moves here.
  const [tab] = await Promise.all([
    page.context().waitForEvent("page"),
    link(page, "billing").click({ modifiers: ["ControlOrMeta"] }),
  ]);
  await expect(tab).toHaveURL(`${webUrl}${root}/billing`);
  await tab.close();
  await expect(page).toHaveURL(`${webUrl}${root}/publish`);
  await expect(loading(page)).toHaveCount(0);
  expect(await kept(page)).toBe(true);

  // The page one is on loads whole: what the address held goes back to the start.
  await page.goto(`${root}/details?view=sources`);
  await mark(page);
  await link(page, "details").click();
  await page.waitForFunction(() => !("moved" in window));
  await expect(page).toHaveURL(`${webUrl}${root}/details`);

  // A phone, in English: the press closes the menu, and the new page is read from its top.
  await page.setViewportSize({ width: 375, height: 800 });
  await page.goto(`/en${root}/billing`);
  await mark(page);
  const releasePhone = await holdBack(page, `/en${root}/details`);
  const menu = page.getByRole("button", { name: en("Sidebar.menu") });
  await menu.click();
  await link(page, "details", en).click();
  await expect(menu).toHaveAttribute("aria-expanded", "false");
  await expect(menu).toBeFocused();
  await expect(loading(page)).toBeVisible();
  await page.waitForTimeout(300);
  await shot(page, "loading-en-375", false);
  const overflow = () =>
    page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
  expect(await overflow()).toBe(0);
  releasePhone();
  await expect(page.getByRole("heading", { level: 1 })).toBeInViewport({ ratio: 1 });
  expect(await page.evaluate(() => window.scrollY)).toBe(0);
  expect(await overflow()).toBe(0);
  expect(await kept(page)).toBe(true);
});

test("the menu: its badge and our diary's entry are current after a move, and lost access ends it", async ({
  page,
  browser,
}) => {
  const id = await newBusiness(page, "menubadge");
  const root = `/businesses/${id}`;
  await page.goto(root);
  await mark(page);
  const badge = nav(page).locator('a[href$="/details"] span[dir="ltr"]');
  await expect(badge).toHaveCount(0);
  await expect(link(page, "staff")).toHaveCount(0);

  // Behind the open page's back: a suggestion, and the switch to our diary.
  await suggestFacts(page, id, [
    {
      kind: "policy",
      fields: { topic: "pets", statement: "אפשר להגיע עם כלב קטן." },
      source: "website",
      source_name: "salon.example",
      source_place: "https://salon.example/",
      source_date: "2026-12-01",
      source_date_kind: "read",
      confidence: "high",
    },
  ]);
  runBusinessSql(
    `insert into public.diary_settings (business_id, mode) values ('${id}', 'own')
     on conflict (business_id) do update set mode = 'own'`,
  );
  await link(page, "billing").click();
  await expect(page).toHaveURL(`${webUrl}${root}/billing`);
  await expect(badge).toHaveText("1");
  await expect(link(page, "staff")).toBeVisible();
  expect(await kept(page)).toBe(true);

  // An answer still on its way loses to a newer draw of the layout: the open inbox draws when its tab is seen again.
  let answerLate = () => undefined as void;
  const late = new Promise<void>((resolve) => (answerLate = resolve));
  let given = false;
  await page.route(`**${root}/menu`, async (route) => {
    await late;
    await route
      .fulfill({ json: { suggestions: 9, chats: 9, diary: false } })
      .catch(() => undefined);
    given = true;
  });
  await link(page, "conversations").click();
  await expect(page).toHaveTitle(he("Conversations.pageTitle"));
  const drawn = page.waitForResponse(
    (answer) =>
      new URL(answer.url()).pathname === `${root}/conversations` &&
      answer.request().headers()["rsc"] !== undefined,
  );
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await (await drawn).finished();
  await page.waitForTimeout(500);
  answerLate();
  await expect.poll(() => given).toBe(true);
  await page.waitForTimeout(500);
  await expect(badge).toHaveText("1");
  await expect(link(page, "staff")).toBeVisible();

  // Someone else: 404 for the business, for an unknown id and a malformed one, on the first page and on a deeper one.
  const context = await browser.newContext();
  const other = await context.newPage();
  await other.goto(`${webUrl}/sign-up`);
  await signUp(other, emailOf("menuother"));
  await expect(other).toHaveURL(`${webUrl}/businesses`);
  const unknown = "00000000-0000-4000-8000-000000000000";
  for (const business of [id, unknown, "not-an-id"]) {
    for (const path of ["", "/publish", "/playground"]) {
      const answer = await other.goto(`${webUrl}/businesses/${business}${path}`);
      expect(answer?.status(), `${business}${path}`).toBe(404);
    }
    const numbers = await other.request.get(`${webUrl}/businesses/${business}/menu`);
    expect(numbers.status(), `${business}/menu`).toBe(404);
  }

  // A viewer has no badge, and one removed while a page is open ends on the 404 page, with no menu around it.
  addMember(id, emailOf("menuother"), "viewer");
  for (const [key, path] of [
    ["playground", "/playground"],
    ["simulation", "/simulation"],
    ["billing", "/billing"],
  ] as const) {
    await other.goto(`${webUrl}${root}`);
    await link(other, "publish").click();
    await expect(other).toHaveURL(`${webUrl}${root}/publish`);
    await expect(nav(other).locator('a span[dir="ltr"]')).toHaveCount(0);
    runBusinessSql(
      `delete from public.business_members where business_id = '${id}' and role = 'viewer'`,
    );
    await link(other, key).click();
    await expect(other).toHaveURL(`${webUrl}${root}${path}`);
    await expect(other.getByRole("heading", { level: 1 })).toHaveText(he("NotFound.title"));
    await expect(nav(other)).toHaveCount(0);
    // Back asks the server too: the pages seen before are not shown from the browser's memory.
    await other.waitForLoadState("networkidle");
    await other.goBack();
    await expect(other).toHaveURL(`${webUrl}${root}/publish`);
    await expect(other.getByRole("heading", { level: 1 })).toHaveText(he("NotFound.title"));
    addMember(id, emailOf("menuother"), "viewer");
  }

  // The session is over: the next move ends on sign-in; a full load answers 307.
  await other.goto(`${webUrl}${root}`);
  await link(other, "publish").click();
  await expect(other).toHaveTitle(he("Publish.pageTitle"));
  await context.clearCookies();
  await link(other, "billing").click();
  await expect(other).toHaveURL(new RegExp(`^${webUrl}/sign-in`));
  await other.waitForLoadState("networkidle");
  await other.goBack();
  await expect(other).toHaveURL(new RegExp(`^${webUrl}/sign-in`));
  await expect(nav(other)).toHaveCount(0);
  const signedOut = await other.request.get(`${webUrl}${root}/publish`, { maxRedirects: 0 });
  expect(signedOut.status()).toBe(307);
  const numbers = await other.request.get(`${webUrl}${root}/menu`, { maxRedirects: 0 });
  expect(numbers.status()).toBe(401);
  await context.close();
});

test("the menu: Back shows a chat and an interview as they are now, and a late answer moves nobody", async ({
  page,
}) => {
  const id = await newBusiness(page, "menuback");
  const root = `/businesses/${id}`;

  // The setup, started after the page was read.
  await page.goto(root);
  await link(page, "setup").click();
  const start = page.getByRole("button", { name: he("Setup.start.button") });
  await start.click();
  const none = page.getByRole("button", { name: he("Setup.sourcesStep.none") });
  await expect(none).toBeVisible();
  await link(page, "billing").click();
  await expect(page).toHaveTitle(he("Billing.pageTitle"));
  await page.goBack();
  await expect(none).toBeVisible();
  await expect(start).toHaveCount(0);

  // A trial chat, started after the page was read.
  await publishSalon(page, id, 120);
  await link(page, "playground").click();
  const begin = page.getByRole("button", {
    name: he("Playground.newChatOn", { version: "1" }),
    exact: true,
  });
  await begin.click();
  await expect(page).toHaveURL(/\?chat=/);
  const address = page.url();
  const composer = page.locator("main textarea");
  await expect(composer).toBeVisible();
  await link(page, "billing").click();
  await expect(page).toHaveTitle(he("Billing.pageTitle"));
  await page.goBack();
  await expect(page).toHaveURL(address);
  await expect(composer).toBeVisible();

  // Another one, whose answer comes after the person moved on: the address stays theirs.
  let answer = () => undefined as void;
  const held = new Promise<void>((resolve) => (answer = resolve));
  await page.route(
    (url) => url.pathname === `${root}/playground`,
    async (route) => {
      if (route.request().method() === "POST") await held;
      await route.continue();
    },
  );
  const answered = page.waitForResponse((response) => response.request().method() === "POST");
  await begin.click();
  await link(page, "billing").click();
  await expect(page).toHaveTitle(he("Billing.pageTitle"));
  answer();
  await answered;
  await page.waitForTimeout(500);
  await expect(page).toHaveURL(`${webUrl}${root}/billing`);
  await expect(current(page)).toHaveText(he("Sidebar.billing"));
});
