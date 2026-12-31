import { expect, test, type Page } from "@playwright/test";
import { addMember, connectWhatsapp, emailOf, runBusinessSql } from "./support/admin-sql";
import { callApi } from "./support/api";
import { signUp } from "./support/auth";
import { newBusiness } from "./support/details";
import { en, he } from "./support/messages";
import { ports, webUrl } from "./support/ports";
import { completeCriticalFacts, publishDraft, setHandoff } from "./support/publish";
import { shot } from "./support/shots";
import { customerWrites } from "./support/whatsapp";

// T360: who waits for a person, in a real browser and by the real path (a signed webhook, the API's queue, the e2e worker's
// scripted receptionist, as `conversations.spec.ts`). The badge and the tab's title on a page nobody touches; the open inbox
// drawing itself with what is typed, the focus and the reading place left alone; "עניתם" after a reply; waiting again when
// she writes again; and one line when it cannot be refreshed. The second test is the drafts (one per chat, kept when the box
// is taken away), a draw whose reads fail (the API breaks each once, `support/chat_api.py`), an entry that grows, and
// sign-out reaching another tab.
// Pictures: `E2E_SHOTS=tasks/evidence/T360 make e2e E2E_ARGS='conversations-waiting'`.

test.setTimeout(420_000);

const c = (key: string) => he(`Conversations.${key}`);
// The product's marks: the badge within 35 s, a new customer in an open inbox within 20 s (a second more to draw).
const BADGE_MS = 36_000;
const DRAW_MS = 21_000;

const noSidewaysScroll = async (page: Page, where: string) => {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, `sideways scroll of ${where}`).toBe(0);
};

// The badge on the sidebar's "שיחות": the number it shows.
const badge = (page: Page) => page.locator('nav a[href$="/conversations"] span[dir="ltr"]');

// Waits for what the worker stores, so the marks above are counted from the moment it happened.
async function stored(table: "handoffs" | "conversations", business: string, count: number) {
  await expect
    .poll(
      () =>
        runBusinessSql(`select count(*) from public.${table} where business_id = '${business}'`)[0],
      { timeout: 90_000, intervals: [1_000] },
    )
    .toBe(String(count));
}

// A published salon that hands a customer to a person when she asks, with its WhatsApp number connected.
async function salon(page: Page, label: string) {
  const id = await newBusiness(page, label);
  const api = `/v1/businesses/${id}`;
  await callApi(page, "POST", `${api}/brain/services`, {
    name: "תספורת אישה",
    price_kind: "fixed",
    price_amount: 120,
    duration_minutes: 45,
  });
  await completeCriticalFacts(page, id);
  await setHandoff(page, id, true);
  await publishDraft(page, id);
  const account = connectWhatsapp(id);
  return { id, api, account, url: `${webUrl}/businesses/${id}/conversations` };
}

test("שיחות: the badge, the title and an open inbox follow who waits for a person", async ({
  page,
  browser,
}) => {
  const { id, account, url } = await salon(page, "waiting");
  const first = { id: "IL.3600000000001", phone: "972501234111" };
  const second = { id: "IL.3600000000002", phone: null };
  const third = { id: "IL.3600000000003", phone: "972501234999" };

  customerWrites(account, first, "שלום, מה שעות הפעילות?");
  await stored("conversations", id, 1);
  customerWrites(account, second, "שלום, מה שעות הפעילות?");
  await stored("conversations", id, 2);

  // The home page, open and untouched. She asks for a person (a long message, so her transcript scrolls).
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`/businesses/${id}`);
  await expect(badge(page)).toHaveCount(0);
  const title = await page.title();
  const long = `שלום, אני רוצה נציג${"\nוזה פרט נוסף".repeat(40)}`;
  customerWrites(account, first, long, "ask");
  await stored("handoffs", id, 1);
  await expect(badge(page)).toHaveText("1", { timeout: BADGE_MS });
  await expect(page).toHaveTitle(`(1) ${title}`);
  await shot(page, "badge-on-home-he-1440");

  // On a phone the closed menu button carries it, and the menu once opened.
  await page.setViewportSize({ width: 375, height: 800 });
  const menu = page.getByRole("button", { name: he("Sidebar.menu") });
  await expect(menu.locator('span[dir="ltr"]')).toHaveText("1");
  await noSidewaysScroll(page, "the closed menu at 375");
  await shot(page, "badge-on-menu-button-he-375", false);
  await menu.click();
  await expect(badge(page)).toBeVisible();
  await expect(menu.locator('span[dir="ltr"]')).toHaveCount(0);
  await noSidewaysScroll(page, "the menu at 375");
  await page.keyboard.press("Escape");
  await page.setViewportSize({ width: 1440, height: 900 });

  // Leaving the business takes the count off the title, with the sidebar.
  await page.getByRole("link", { name: he("Sidebar.allBusinesses") }).click();
  await expect(page).toHaveURL(`${webUrl}/businesses`);
  await expect(page).not.toHaveTitle(/^\(/);

  // The inbox with her chat open: a half-written reply, a search, the focus in the box, the transcript read from its top.
  await page.goto(url);
  const rows = page.getByRole("list", { name: c("list.label") }).getByRole("link");
  await expect(rows).toHaveCount(2);
  await rows.first().click();
  const box = page.getByLabel(c("reply.label"));
  const search = page.getByLabel(c("list.search"));
  const transcript = page.getByRole("group", { name: c("detail.transcript") });
  const fromEnd = () =>
    transcript.evaluate((el) => el.scrollHeight - el.scrollTop - el.clientHeight);
  await expect(box).toBeVisible();
  await search.fill("שלום");
  await box.fill("תשובה שעוד לא נשלחה");
  await expect.poll(fromEnd).toBeLessThanOrEqual(40);
  await transcript.evaluate((el) => (el.scrollTop = 0));
  await expect.poll(fromEnd).toBeGreaterThan(200);
  await box.focus();

  // A new customer appears by herself, and nothing the person holds moves.
  customerWrites(account, third, "שלום, יש חניה?");
  await stored("conversations", id, 3);
  await expect(rows).toHaveCount(3, { timeout: DRAW_MS });
  await expect(box).toHaveValue("תשובה שעוד לא נשלחה");
  await expect(box).toBeFocused();
  await expect(search).toHaveValue("שלום");
  expect(await transcript.evaluate((el) => el.scrollTop)).toBe(0);

  // The focus on a row that the list moves stays on it: another customer asks for a person and goes above it.
  await rows.nth(1).focus();
  await expect(rows.nth(1)).toContainText("4999");
  customerWrites(account, second, "שלום, אני רוצה נציג", "ask");
  await stored("handoffs", id, 2);
  await expect(rows.first()).toContainText(c("list.noNumber"), { timeout: DRAW_MS });
  await expect(rows.nth(2)).toContainText("4999");
  await expect(rows.nth(2)).toBeFocused();
  await expect(badge(page)).toHaveText("2", { timeout: BADGE_MS });
  await expect(page).toHaveTitle(/^\(2\) /);
  const waitingTab = (count: number) =>
    page.getByRole("link", { name: `${c("list.paused")} ${count}`, exact: true });
  await expect(waitingTab(2)).toBeVisible();

  // The owner replies to the first: the row, the header and the details say so, the counts drop, she is still paused.
  await box.fill("שלום, כאן הצוות. נחזור אליך היום.");
  await page.getByRole("button", { name: c("reply.send") }).click();
  const answered = rows.filter({ hasText: "4111" });
  await expect(answered).toContainText(c("outcome.staff_answered"));
  await expect(answered).not.toContainText(c("list.waitingBadge"));
  await expect(page.locator('[data-chat-status="staff_answered"]')).toHaveText(
    c("outcome.staff_answered"),
  );
  const details = page.getByRole("region", { name: c("details.title") });
  await expect(details.locator("[data-details-answered]")).toContainText(
    c("outcome.staff_answered"),
  );
  await expect(details).not.toContainText(c("details.interventionTitle"));
  await expect(badge(page)).toHaveText("1");
  await expect(page).toHaveTitle(/^\(1\) /);
  await expect(waitingTab(1)).toBeVisible();
  await expect(page.locator('[data-banner="paused"]')).toBeVisible();
  await expect(page.getByRole("button", { name: c("resume.button") })).toBeVisible();
  // Her own line is followed to the end.
  await expect.poll(fromEnd).toBeLessThanOrEqual(40);
  await expect(page.locator('[data-delivery="sent"]')).toBeVisible({ timeout: 60_000 });
  await shot(page, "inbox-after-reply-he-1440");

  // She writes again: she waits again, and a reader further up is not pulled down.
  await transcript.evaluate((el) => (el.scrollTop = 0));
  await expect.poll(fromEnd).toBeGreaterThan(200);
  customerWrites(account, first, "שלום, ועוד שאלה אחת", "again");
  await expect(answered).toContainText(c("list.waitingBadge"), { timeout: DRAW_MS });
  await expect(transcript).toContainText("ועוד שאלה אחת", { timeout: DRAW_MS * 2 });
  expect(await transcript.evaluate((el) => el.scrollTop)).toBe(0);
  await expect(badge(page)).toHaveText("2", { timeout: BADGE_MS });
  await expect(page).toHaveTitle(/^\(2\) /);

  // The count cannot be read: no draw, one line says so, the draft stays; the next good draw takes the line off.
  await box.fill("טיוטה שנשארת");
  await page.route("**/conversations/waiting", (route) => route.fulfill({ status: 503 }));
  const line = page.locator("[data-not-current]");
  await expect(line).toHaveText(c("notCurrent"), { timeout: DRAW_MS });
  await expect(rows).toHaveCount(3);
  await expect(box).toHaveValue("טיוטה שנשארת");
  await page.unroute("**/conversations/waiting");
  await expect(line).toBeEmpty({ timeout: DRAW_MS });
  await expect(box).toHaveValue("טיוטה שנשארת");

  await page.setViewportSize({ width: 375, height: 800 });
  await noSidewaysScroll(page, "the inbox at 375");
  await shot(page, "inbox-he-375", false);
  await page.goto(`${webUrl}/en/businesses/${id}/conversations`);
  await expect(page.locator('[data-panel="list"]')).toContainText(en("Conversations.list.paused"));
  await noSidewaysScroll(page, "English at 375");
  await page.setViewportSize({ width: 1440, height: 900 });
  await expect(badge(page)).toHaveText("2");
  await noSidewaysScroll(page, "English at 1440");
  await shot(page, "inbox-en-1440");

  // A viewer has no badge and no count in the title; the inbox is read all the same.
  const other = await browser.newContext({ baseURL: webUrl });
  const viewer = await other.newPage();
  await viewer.goto("/sign-up");
  await signUp(viewer, emailOf("waitingview"));
  await expect(viewer).toHaveURL(`${webUrl}/businesses`);
  addMember(id, emailOf("waitingview"), "viewer");
  await viewer.goto(url);
  await expect(viewer.getByRole("list", { name: c("list.label") }).getByRole("link")).toHaveCount(
    3,
  );
  await expect(badge(viewer)).toHaveCount(0);
  await expect(viewer).not.toHaveTitle(/^\(/);
  await other.close();
});

// The page is no taller than the window: the line takes its room from the workspace.
const pageOverflow = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollHeight - window.innerHeight);

test("שיחות: a draft per chat, a broken draw keeps the screen, and sign-out reaches every tab", async ({
  page,
}) => {
  const { id, api, account, url } = await salon(page, "drafts");
  customerWrites(account, { id: "IL.3600000000011", phone: "972501234111" }, "אני רוצה נציג");
  await stored("handoffs", id, 1);
  customerWrites(account, { id: "IL.3600000000012", phone: "972501234222" }, "אני רוצה נציג");
  await stored("handoffs", id, 2);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(url);
  const rows = page.getByRole("list", { name: c("list.label") }).getByRole("link");
  const box = page.getByLabel(c("reply.label"));
  const open = async (last4: string) => {
    await rows.filter({ hasText: last4 }).click();
    await expect(page.locator('[data-panel="chat"] header h2')).toContainText(last4);
  };

  // Each chat has its own box: another customer's words are never in it, and they are there again on the way back.
  await open("4222");
  await expect(box).toHaveValue("");
  await box.fill("טיוטה לשנייה");
  await open("4111");
  await expect(box).toHaveValue("");
  await box.fill("טיוטה לראשונה");
  await open("4222");
  await expect(box).toHaveValue("טיוטה לשנייה");
  await open("4111");
  await expect(box).toHaveValue("טיוטה לראשונה");
  const chat = new URL(page.url()).searchParams.get("chat")!;

  // One draw cannot read the business, one the list, one the chat: each time the screen stays as it was, with one line.
  const line = page.locator("[data-not-current]");
  const reads: Record<string, string>[] = [
    { path: api },
    { path: `${api}/conversations`, filter: "all" },
    { path: `${api}/conversations/${chat}/inbox` },
  ];
  for (const read of reads) {
    await box.focus();
    const armed = await page.request.post(
      `http://127.0.0.1:${ports.api}/__e2e/fail-once?${new URLSearchParams(read)}`,
    );
    expect(armed.ok()).toBe(true);
    await expect(line).toHaveText(c("notCurrent"), { timeout: DRAW_MS });
    await expect(page.getByRole("navigation", { name: he("Sidebar.navLabel") })).toBeVisible();
    await expect(rows).toHaveCount(2);
    await expect(box).toHaveValue("טיוטה לראשונה");
    await expect(box).toBeFocused();
    expect(await pageOverflow(page)).toBeLessThanOrEqual(0);
    await expect(line).toBeEmpty({ timeout: DRAW_MS });
    await expect(box).toHaveValue("טיוטה לראשונה");
  }

  // A reader at the end stays there when an entry grows: a turn that was running gets its long reply.
  const transcript = page.getByRole("group", { name: c("detail.transcript") });
  const fromEnd = () =>
    transcript.evaluate((el) => el.scrollHeight - el.scrollTop - el.clientHeight);
  const event = (turn: string, kind: string, payload: string, key: string) =>
    runBusinessSql(
      "insert into public.conversation_events (business_id, conversation_id, seq, turn, kind, payload, message_key) " +
        `select '${id}', '${chat}', max(seq) + 1, ${turn}, '${kind}', ${payload}, ${key} ` +
        `from public.conversation_events where conversation_id = '${chat}'`,
    );
  event(
    "max(turn) + 1",
    "customer_message",
    `jsonb_build_object('text', 'שאלה ארוכה', 'sources', '[]'::jsonb)`,
    "gen_random_uuid()",
  );
  await expect(transcript).toContainText("שאלה ארוכה", { timeout: DRAW_MS });
  await transcript.evaluate((el) => (el.scrollTop = el.scrollHeight));
  event(
    "max(turn)",
    "reply",
    "jsonb_build_object('outcome', 'answered', 'facts', '[]'::jsonb, 'parts', jsonb_build_array(" +
      "jsonb_build_object('type', 'text', 'text', repeat('שורה' || chr(10), 40) || 'סוף התשובה')))",
    "null",
  );
  await expect(transcript).toContainText("סוף התשובה", { timeout: DRAW_MS });
  await expect.poll(fromEnd).toBeLessThanOrEqual(40);

  // Someone else gives the chat back while the words are unsent: they are still there to copy, and the line says so.
  await callApi(page, "POST", `${api}/conversations/${chat}/resume`);
  const unsent = page.locator("[data-unsent]");
  await expect(unsent).toContainText(c("reply.unsent"), { timeout: DRAW_MS });
  await expect(unsent).toContainText("טיוטה לראשונה");
  await expect(box).toHaveCount(0);
  await open("4222");
  await expect(box).toHaveValue("טיוטה לשנייה");
  await expect(unsent).toHaveCount(0);
  await open("4111");
  await expect(unsent).toContainText("טיוטה לראשונה");

  // A 401 ends the asking: the line says to sign in again, with a link that loads the page afresh.
  await page.route("**/conversations/waiting", (route) => route.fulfill({ status: 401 }));
  await expect(line).toContainText(c("signedOut"), { timeout: DRAW_MS });
  await page.unroute("**/conversations/waiting");
  expect(await pageOverflow(page)).toBeLessThanOrEqual(0);
  await line.getByRole("link", { name: c("signInAgain") }).click();
  await expect(line).toBeEmpty();
  await expect(rows).toHaveCount(2);

  // Sign-out in one tab stops the asking of the other.
  const tab = await page.context().newPage();
  await tab.goto(url);
  await expect(tab.getByRole("list", { name: c("list.label") }).getByRole("link")).toHaveCount(2);
  let asked = 0;
  tab.on("request", (request) => {
    if (request.url().endsWith("/conversations/waiting")) asked += 1;
  });
  await page.getByRole("button", { name: he("Account.signOut") }).click();
  await expect(page).toHaveURL(/\/sign-in/);
  const before = asked;
  // Longer than both of its intervals. A wait for nothing to happen has nothing else to wait on.
  await tab.waitForTimeout(32_000);
  expect(asked).toBe(before);
  await tab.close();
});
