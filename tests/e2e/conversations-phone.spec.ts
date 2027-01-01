import { expect, test, type Locator, type Page } from "@playwright/test";
import { connectWhatsapp, runBusinessSql } from "./support/admin-sql";
import { callApi } from "./support/api";
import { newBusiness } from "./support/details";
import { msg, type Locale } from "./support/messages";
import { webUrl } from "./support/ports";
import { completeCriticalFacts, publishDraft, setHandoff } from "./support/publish";
import { shot } from "./support/shots";
import { customerWrites } from "./support/whatsapp";

// T362: "שיחות" on a phone, in a real browser at 375x667: the list or one chat at a time, the way back, the page (and no
// box in it) scrolls, the reply box in reach, and the list where it was on the way back. Two customers write by the real
// path (a signed webhook, the e2e worker's scripted receptionist) and wait for a person; fifteen more rows are inserted.
// Pictures: `E2E_SHOTS=tasks/evidence/T362 make e2e E2E_ARGS='conversations-phone'`.

test.setTimeout(420_000);

const PHONE = { width: 375, height: 667 };
// A new message in an open inbox is drawn within 20 s (T360); twice that before the test gives up.
const DRAW_MS = 40_000;

const words = (locale: Locale) => (key: string) => msg(locale, `Conversations.${key}`);

const noSidewaysScroll = async (page: Page, where: string) => {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, `sideways scroll of ${where}`).toBe(0);
};

const scrollY = (page: Page) => page.evaluate(() => Math.round(window.scrollY));
const fromEnd = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollHeight - window.scrollY - window.innerHeight);
// The scroll events of a move made by the test are delivered with the next frame.
const scrollTo = (page: Page, top: number) =>
  page.evaluate(
    (y) =>
      new Promise<void>((done) => {
        window.scrollTo({ top: y, behavior: "instant" });
        requestAnimationFrame(() => requestAnimationFrame(() => done()));
      }),
    top,
  );
const boxOf = async (part: Locator) => (await part.boundingBox())!;
const insideWindow = async (part: Locator, what: string) => {
  const box = await boxOf(part);
  expect(box.y, `${what} starts inside the window`).toBeGreaterThanOrEqual(-0.5);
  expect(box.y + box.height, `${what} ends inside the window`).toBeLessThanOrEqual(
    PHONE.height + 0.5,
  );
};

async function stored(table: "handoffs" | "conversations", business: string, count: number) {
  await expect
    .poll(
      () =>
        runBusinessSql(`select count(*) from public.${table} where business_id = '${business}'`)[0],
      { timeout: 90_000, intervals: [1_000] },
    )
    .toBe(String(count));
}

// A tap on the part of a row that is in the window: `click()` would scroll the whole row into view first.
const tapAsItIs = async (page: Page, part: Locator) => {
  const box = await boxOf(part);
  await page.mouse.click(box.x + box.width / 2, box.y + 5);
};

// Fifteen customers who wrote an hour and more ago and were not handed to anyone: rows enough to scroll the list.
function moreCustomers(business: string) {
  runBusinessSql(`
    with base as (
      select c.snapshot_id, m.connection_id from public.conversations c
      join public.channel_messages m on m.business_id = c.business_id and m.conversation_id = c.id
      where c.business_id = '${business}' limit 1
    ), made as (
      insert into public.contacts (business_id, phone)
      select '${business}', '+97250555' || lpad(n::text, 4, '0') from generate_series(1, 15) n
      returning id, phone
    ), chats as (
      insert into public.conversations (business_id, snapshot_id, channel, contact_id, started_by, created_at)
      select '${business}', base.snapshot_id, 'whatsapp', made.id, null,
        now() - interval '1 hour' - right(made.phone, 2)::int * interval '1 minute'
      from made, base
      returning id, contact_id, created_at
    )
    insert into public.channel_messages (business_id, connection_id, contact_id, conversation_id, direction,
      provider_message_id, kind, handled_as, body, provider_timestamp, received_at)
    select '${business}', base.connection_id, chats.contact_id, chats.id, 'inbound',
      'seed.' || chats.id, 'text', 'turn', 'שלום, מה שעות הפעילות?', chats.created_at, chats.created_at
    from chats, base`);
}

test("שיחות on a phone: one thing at a time, the box in reach, and back where the person was", async ({
  page,
}) => {
  const c = words("he");
  const id = await newBusiness(page, "conversationsphone");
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
  const url = `${webUrl}/businesses/${id}/conversations`;

  // Two customers ask for a person: the first with a long message, so that her chat is longer than the window.
  const long = { id: "IL.3620000000001", phone: "972501234111" };
  const short = { id: "IL.3620000000002", phone: "972501234222" };
  customerWrites(account, short, "שלום, אני רוצה נציג");
  await stored("handoffs", id, 1);
  customerWrites(account, long, `שלום, אני רוצה נציג${"\nוזה פרט נוסף".repeat(40)}`);
  await stored("handoffs", id, 2);
  moreCustomers(id);

  await page.setViewportSize(PHONE);
  const list = page.locator('[data-panel="list"]');
  const chat = page.locator('[data-panel="chat"]');
  const bar = page.locator("[data-chat-bar]");
  const form = page.locator("[data-conversation-reply]");
  const box = page.getByLabel(c("reply.label"));
  const rows = page.getByRole("list", { name: c("list.label") }).getByRole("link");
  // The row's text runs on into its date: "-0001" and "2 בינו׳" hold "0012".
  const row = (last4: string) => rows.filter({ hasText: `-${last4}` });
  const back = bar.getByRole("link", { name: c("detail.back") });
  const lastLine = chat.locator("[data-entry]").last();

  // 1. No chat in the address: only the list. A press on a row: only the chat. Back: the list, under the same filter.
  await page.goto(`${url}?filter=paused`);
  await expect(rows).toHaveCount(2);
  await expect(list).toBeVisible();
  await expect(chat).toBeHidden();
  await row("4222").click();
  await expect(chat).toBeVisible();
  await expect(list).toBeHidden();
  await expect(chat).toBeFocused();
  await expect(box).not.toBeFocused();
  expect((await boxOf(back)).height).toBeGreaterThanOrEqual(44);
  await back.click();
  await expect(page).toHaveURL(`${url}?filter=paused`);
  await expect(list).toBeVisible();
  await expect(chat).toBeHidden();
  await expect(row("4222")).toBeFocused();

  // 2. A long chat opens at its end, the box in the window; scrolled to its top, the bar and the box are still there.
  await page.goto(url);
  await expect(rows).toHaveCount(17);
  await noSidewaysScroll(page, "the list at 375");
  await shot(page, "phone-list-he-375", false);

  // 3. A list nobody has scrolled: the row cut by the window's foot is opened, and back is the top, as it was.
  expect(await scrollY(page)).toBe(0);
  const cutAt = await rows.evaluateAll((all) =>
    all.findIndex((one) => {
      const { top, bottom } = one.getBoundingClientRect();
      return top < window.innerHeight - 10 && bottom > window.innerHeight;
    }),
  );
  expect(cutAt, "a row is cut by the window's foot").toBeGreaterThanOrEqual(0);
  const cut = rows.nth(cutAt);
  await tapAsItIs(page, cut);
  await expect(chat).toBeFocused();
  await back.click();
  await expect(cut).toBeFocused();
  await page.waitForTimeout(1_000);
  expect(await scrollY(page)).toBe(0);

  // A filter pressed while the list is scrolled a little: the window does not move, and that is the place to come back to.
  await page.setViewportSize({ width: PHONE.width, height: 450 });
  await scrollTo(page, 80);
  await list.getByRole("link", { name: `${c("list.paused")} 2`, exact: true }).click();
  await expect(rows).toHaveCount(2);
  expect(await scrollY(page)).toBe(80);
  await tapAsItIs(page, row("4111"));
  await expect(chat).toBeFocused();
  await back.click();
  await expect(row("4111")).toBeFocused();
  await page.waitForTimeout(1_000);
  expect(await scrollY(page)).toBe(80);
  await page.setViewportSize(PHONE);
  await page.goto(url);
  await expect(rows).toHaveCount(17);
  await row("4111").click();
  await expect(box).toBeVisible();
  await expect.poll(() => fromEnd(page)).toBeLessThanOrEqual(2);
  await insideWindow(form, "the box");
  await expect(lastLine).toBeInViewport();
  const newest = await boxOf(lastLine);
  expect(newest.y + newest.height).toBeLessThanOrEqual((await boxOf(form)).y + 1);
  // The box is short: the hint is read, not drawn, and no counter yet.
  expect((await boxOf(form)).height).toBeLessThanOrEqual(90);
  await noSidewaysScroll(page, "the chat at 375");
  await shot(page, "phone-chat-he-375", false);
  await scrollTo(page, 0);
  await insideWindow(bar, "the bar");
  await insideWindow(form, "the box");
  await scrollTo(page, 500);
  expect((await boxOf(bar)).y).toBeLessThanOrEqual(1);
  await insideWindow(form, "the box");
  await shot(page, "phone-chat-scrolled-up-he-375", false);

  // What the keyboard reaches is not left under the box or the bar; the box itself takes the focus where it is.
  const technical = chat.locator("[data-entry] summary").last();
  const headerButton = chat.locator("header").getByRole("button").first();
  for (const [part, at] of [
    [technical, PHONE.height - 40],
    [headerButton, 10],
  ] as const) {
    await scrollTo(page, (await scrollY(page)) + (await boxOf(part)).y - at);
    await part.focus();
    const focused = await boxOf(part);
    const under = await boxOf(bar);
    expect(focused.y, "below the bar").toBeGreaterThanOrEqual(under.y + under.height - 0.5);
    expect(focused.y + focused.height, "above the box").toBeLessThanOrEqual(
      (await boxOf(form)).y + 0.5,
    );
  }
  await scrollTo(page, 500);
  await box.focus();
  expect(await scrollY(page)).toBe(500);

  // The same when the chat is opened by its address.
  const chatUrl = page.url();
  await page.goto(chatUrl);
  await expect.poll(() => fromEnd(page)).toBeLessThanOrEqual(2);
  await insideWindow(form, "the box");

  // 4. Reading further up, a new message does not move the page; the half-written reply survives the list and another chat.
  await box.fill("תשובה שעוד לא נשלחה");
  await scrollTo(page, 300);
  customerWrites(account, long, "ועוד שאלה אחת", "up");
  await expect(chat).toContainText("ועוד שאלה אחת", { timeout: DRAW_MS });
  expect(await scrollY(page)).toBe(300);
  await back.click();
  await row("4222").click();
  await expect(box).toHaveValue("");
  await back.click();
  await row("4111").click();
  await expect(box).toHaveValue("תשובה שעוד לא נשלחה");
  // At the end, a new message is followed.
  await expect.poll(() => fromEnd(page)).toBeLessThanOrEqual(2);
  customerWrites(account, long, `עוד פרט${"\nושורה".repeat(10)}\nסוף ההודעה`, "end");
  await expect(chat).toContainText("סוף ההודעה", { timeout: DRAW_MS });
  await expect.poll(() => fromEnd(page)).toBeLessThanOrEqual(2);
  await expect(lastLine).toBeInViewport();

  // The person's own line is followed from further up, and the box says it was sent.
  await scrollTo(page, 200);
  await box.fill("שלום, כאן הצוות.");
  await page.getByRole("button", { name: c("reply.send") }).click();
  await expect(chat.locator('[data-entry="staff"]')).toHaveCount(1, { timeout: DRAW_MS });
  await expect.poll(() => fromEnd(page)).toBeLessThanOrEqual(40);
  await expect(chat.locator('[data-delivery="sent"]')).toBeVisible({ timeout: 60_000 });
  await expect(form).toContainText(c("reply.sent"));
  await insideWindow(form, "the box with its sent line");

  // 7. The line that says the screen is not current and the bar never cover each other.
  const line = page.locator("[data-not-current]");
  await page.route("**/conversations/waiting", (route) => route.fulfill({ status: 503 }));
  await expect(line).toHaveText(c("notCurrent"), { timeout: DRAW_MS });
  await scrollTo(page, 600);
  await expect
    .poll(async () => (await boxOf(bar)).y - ((await boxOf(line)).y + (await boxOf(line)).height))
    .toBeGreaterThanOrEqual(0);
  await insideWindow(line, "the line");
  await insideWindow(bar, "the bar");
  await page.unroute("**/conversations/waiting");
  await expect(line).toBeEmpty({ timeout: DRAW_MS });
  await expect.poll(async () => (await boxOf(bar)).y).toBeLessThanOrEqual(1);

  // 6. No model cost, on the rows or in the details.
  await page.getByRole("button", { name: c("details.title") }).click();
  const dialog = page.getByRole("dialog", { name: c("details.title") });
  await dialog.getByText(c("details.activity"), { exact: true }).click();
  await expect(dialog).toContainText(c("details.started"));
  await expect(dialog).not.toContainText(/דולר|USD/);
  await dialog.getByRole("button", { name: c("details.close") }).click();
  await back.click();
  await expect(list).toBeVisible();
  await expect(page.locator("main")).not.toContainText(/דולר|USD/);

  // 3. Far down a long list: open one, come back by the link, then again by the browser's Back.
  const target = row("0012");
  await target.evaluate((element) => element.scrollIntoView({ block: "center" }));
  await scrollTo(page, await scrollY(page));
  const place = await scrollY(page);
  expect(place).toBeGreaterThan(500);
  for (const way of ["link", "browser"] as const) {
    await target.click();
    await expect(chat).toBeVisible();
    await expect(chat.locator("header h2")).toContainText("0012");
    await expect(chat).toBeFocused();
    if (way === "link") await back.click();
    else await page.goBack();
    await expect(list, way).toBeVisible();
    await expect(target, way).toBeFocused();
    await expect
      .poll(async () => Math.abs((await scrollY(page)) - place), way)
      .toBeLessThanOrEqual(2);
    // And it stays there: nothing moves it a moment later.
    await page.waitForTimeout(1_000);
    expect(Math.abs((await scrollY(page)) - place), way).toBeLessThanOrEqual(2);
  }

  // 5. A chat that is gone shows its message and the way back.
  await page.goto(`${url}?chat=00000000-0000-4000-8000-000000000000`);
  await expect(chat.getByRole("alert")).toHaveText(c("detail.gone"));
  await expect(list).toBeHidden();
  await insideWindow(back, "the way back");
  await shot(page, "phone-gone-he-375", false);
  await back.click();
  await expect(list).toBeVisible();
  await expect(chat).toBeHidden();

  // English, left to right: the same one thing at a time.
  const en = words("en");
  await page.goto(`${webUrl}/en/businesses/${id}/conversations?filter=paused`);
  await expect(list).toBeVisible();
  await expect(chat).toBeHidden();
  await noSidewaysScroll(page, "the English list at 375");
  await page
    .getByRole("list", { name: en("list.label") })
    .getByRole("link")
    .first()
    .click();
  await expect(chat).toBeVisible();
  await expect(list).toBeHidden();
  await insideWindow(form, "the English box");
  await noSidewaysScroll(page, "the English chat at 375");
  await bar.getByRole("link", { name: en("detail.back") }).click();
  await expect(page).toHaveURL(`${webUrl}/en/businesses/${id}/conversations?filter=paused`);
  await expect(list).toBeVisible();
  await expect(chat).toBeHidden();
});
