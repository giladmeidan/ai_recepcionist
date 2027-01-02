import { expect, test, type Page } from "@playwright/test";
import { addMember, connectWhatsapp, emailOf, runBusinessSql } from "./support/admin-sql";
import { callApi } from "./support/api";
import { expectHebrewRtl, signUp } from "./support/auth";
import { newBusiness } from "./support/details";
import { he } from "./support/messages";
import { webUrl } from "./support/ports";
import { completeCriticalFacts, publishDraft, setHandoff } from "./support/publish";
import { shot } from "./support/shots";
import { customerWrites } from "./support/whatsapp";

// T309: the screen "שיחות" in a real browser, seeded by the real path: a signed webhook of a customer (the way the
// simulator's window posts one), the API's queue, the e2e worker's scripted receptionist and a fake messaging port
// (`support/e2e_worker.py`). A customer who asks for a "נציג" is handed to a person, which pauses the receptionist on
// that chat; the other customer is answered and not paused. The owner sees the paused chat first and marked, opens it,
// writes the customer and sees the status of the reply, gives the chat back and sees the banner go. A viewer sees the
// same chats and no control. The page is checked at 375 and at 1440 px.
// Pictures go to `E2E_SHOTS` (`E2E_SHOTS=tasks/evidence/T309 make e2e E2E_ARGS='-g שיחות'`).

test.setTimeout(240_000);

const c = (key: string) => he(`Conversations.${key}`);

const noSidewaysScroll = async (page: Page, where: string) => {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, `sideways scroll of ${where}`).toBe(0);
};

const rowsOf = (page: Page) => page.getByRole("list", { name: c("list.label") }).getByRole("link");

// The worker answers a moment after the webhook: read the page again until the list has `count` rows.
async function untilRows(page: Page, url: string, count: number) {
  await expect(async () => {
    await page.goto(url);
    await expect(rowsOf(page)).toHaveCount(count, { timeout: 2_000 });
  }).toPass({ timeout: 90_000, intervals: [1_000, 2_000, 3_000] });
}

test("שיחות: a paused chat first and marked, a reply and its status, giving it back, and a viewer without controls", async ({
  page,
  browser,
}) => {
  const id = await newBusiness(page, "conversations");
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

  // Before anyone wrote: the empty state, in the sidebar's daily group.
  await page.goto(`/businesses/${id}`);
  const sidebar = page.getByRole("navigation", { name: he("Sidebar.navLabel") });
  await sidebar.getByRole("link", { name: he("Sidebar.conversations") }).click();
  await expect(page).toHaveURL(url);
  await expectHebrewRtl(page);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(c("title"));
  await expect(page.locator("main")).toContainText(c("list.emptyTitle"));
  await expect(sidebar.locator("[aria-current]")).toHaveText(he("Sidebar.conversations"));

  // A customer who asks for a person: she is handed over, and the receptionist is paused on that chat.
  customerWrites(account, { id: "IL.1000000000001", phone: "972501234567" }, "אני רוצה נציג");
  // Her row can be there a moment before the turn that hands her over is saved: read the page again until both are.
  await expect(async () => {
    await page.goto(url);
    await expect(rowsOf(page)).toHaveCount(1, { timeout: 2_000 });
    await expect(rowsOf(page).first()).toHaveAttribute("data-paused", "true", { timeout: 2_000 });
  }).toPass({ timeout: 90_000, intervals: [1_000, 2_000, 3_000] });
  // Then another customer, with no number shared, who is simply answered; her chat is the newer one.
  customerWrites(account, { id: "IL.1000000000002", phone: null }, "מה שעות הפעילות?");
  await untilRows(page, url, 2);

  // The paused chat is first, and marked in words (not only a colour); the other is not paused and says no number.
  const rows = rowsOf(page);
  await expect(rows.first()).toHaveAttribute("data-paused", "true");
  await expect(rows.first()).toContainText(c("list.waitingBadge"));
  await expect(rows.first()).toContainText("4567");
  await expect(rows.first()).not.toContainText("972501234567");
  await expect(rows.nth(1)).not.toHaveAttribute("data-paused", "true");
  await expect(rows.nth(1)).toContainText(c("list.noNumber"));

  // No chat opens by itself (T327): the chat panel asks to choose one. The owner opens the paused chat: her turn, the
  // reason, and the controls of an owner.
  await expect(page.locator('[data-panel="chat"]')).toContainText(c("detail.choose"));
  await expect(page.locator('[data-panel="chat"] [data-conversation-reply]')).toHaveCount(0);
  await rows.first().click();
  await expect(page).toHaveURL(/[?&]chat=[0-9a-f-]{36}$/);
  const detail = page.getByRole("region", { name: c("detail.label") });
  const transcript = page.getByRole("region", { name: c("detail.transcript") });
  await expect(transcript).toContainText("אני רוצה נציג");
  await expect(transcript).toContainText("העברתי את השיחה לנציג.");
  const banner = page.locator('[data-banner="paused"]');
  await expect(banner).toContainText(c("banner.pausedTitle"));
  const box = page.getByLabel(c("reply.label"));
  await expect(box).toBeVisible();
  await expect(detail.getByRole("button", { name: c("resume.button") })).toBeVisible();
  await shot(page, "conversations-paused-he-1440");

  // T325: one control, in the chat's header; the composer is the box and its send button, and nothing to attach.
  await expect(page.getByRole("button", { name: c("resume.button") })).toHaveCount(1);
  await expect(
    detail.locator("header").getByRole("button", { name: c("resume.button") }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: c("takeOver.button") })).toHaveCount(0);
  await expect(page.locator('input[type="file"]')).toHaveCount(0);

  // 1440: three panels in one row; in Hebrew the list on the right, the details in the middle, the chat on the left and the
  // widest; the box spans the chat. 375: one column, nothing scrolls sideways, the details open in a dialog.
  await page.setViewportSize({ width: 1440, height: 900 });
  const listPanel = page.locator('[data-panel="list"]');
  const detailsPanel = page.getByRole("region", { name: c("details.title") });
  await expect(detailsPanel).toBeVisible();
  const [listBox, detailsBox, chatBox] = await Promise.all([
    listPanel.boundingBox(),
    detailsPanel.boundingBox(),
    detail.boundingBox(),
  ]);
  expect(listBox && detailsBox && chatBox).toBeTruthy();
  expect(Math.abs(listBox!.y - chatBox!.y)).toBeLessThan(2);
  expect(Math.abs(detailsBox!.y - chatBox!.y)).toBeLessThan(2);
  expect(listBox!.x).toBeGreaterThan(detailsBox!.x);
  expect(detailsBox!.x).toBeGreaterThan(chatBox!.x);
  expect(chatBox!.width).toBeGreaterThan(listBox!.width);
  expect(chatBox!.width).toBeGreaterThan(detailsBox!.width);
  const composer = await page.locator("[data-conversation-reply]").boundingBox();
  expect(Math.abs(composer!.width - chatBox!.width)).toBeLessThan(4);
  await expect(detailsPanel).toContainText(c("details.interventionTitle"));
  await expect(detailsPanel).toContainText(c("outcomeCard.reason.customer_requested"));
  await expect(page.getByRole("button", { name: c("details.title") })).toBeHidden();
  await noSidewaysScroll(page, "the paused chat at 1440");
  await shot(page, "conversations-workspace-he-1440");

  // A tablet: the list and the chat; the details come from the chat's header.
  await page.setViewportSize({ width: 1024, height: 800 });
  await expect(detailsPanel).toBeHidden();
  await expect(page.getByRole("button", { name: c("details.title") })).toBeVisible();
  await noSidewaysScroll(page, "the paused chat at 1024");
  await shot(page, "conversations-workspace-he-1024");

  await page.setViewportSize({ width: 375, height: 800 });
  await noSidewaysScroll(page, "the paused chat at 375");
  await shot(page, "conversations-paused-he-375");
  await page.getByRole("button", { name: c("details.title") }).click();
  const dialog = page.getByRole("dialog", { name: c("details.title") });
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText(c("details.interventionTitle"));
  await dialog.getByText(c("details.bookings"), { exact: true }).click();
  await expect(dialog.locator('[data-details-section="bookings"]')).toHaveAttribute("open", "");
  await noSidewaysScroll(page, "the details dialog at 375");
  await shot(page, "conversations-details-dialog-he-375");
  await dialog.getByRole("button", { name: c("details.close") }).click();
  await expect(dialog).toBeHidden();
  await page.setViewportSize({ width: 1440, height: 900 });

  // The owner writes the customer: the reply is kept, goes out through the worker, and its status is in words.
  await box.fill("שלום, כאן הצוות. נחזור אליך היום.");
  await page.getByRole("button", { name: c("reply.send") }).click();
  const staff = transcript.locator('[data-entry="staff"]');
  await expect(staff).toHaveCount(1);
  await expect(staff).toContainText("שלום, כאן הצוות. נחזור אליך היום.");
  await expect(staff.locator('[data-delivery="sent"]')).toBeVisible({ timeout: 60_000 });
  await expect(staff).toContainText(c("delivery.sent"));
  await expect(box).toHaveValue("");
  await shot(page, "conversations-reply-sent-he-1440");

  // A SECOND, different reply is another reply (review M5): the box made a new client key after the first was stored, so the
  // API stores it too and the worker sends it, and the customer has two messages, each once. Had the first key been kept, the
  // API would have answered with the first reply and the second text would never reach her.
  await box.fill("ועוד דבר: אפשר להגיע גם אחרי חמש.");
  await page.getByRole("button", { name: c("reply.send") }).click();
  await expect(staff).toHaveCount(2);
  await expect(staff.nth(0)).toContainText("שלום, כאן הצוות. נחזור אליך היום.");
  await expect(staff.nth(1)).toContainText("ועוד דבר: אפשר להגיע גם אחרי חמש.");
  await expect(staff.locator('[data-delivery="sent"]')).toHaveCount(2, { timeout: 60_000 });
  await expect(box).toHaveValue("");
  const sends = runBusinessSql(
    "select count(*) || '|' || count(distinct m.provider_message_id) || '|' || min(m.delivery_status) || '|' || " +
      "string_agg(r.body, ' / ' order by r.created_at) from public.staff_replies r join public.channel_messages m " +
      `on m.business_id = r.business_id and m.staff_reply_id = r.id where r.business_id = '${id}'`,
  );
  expect(sends).toEqual([
    "2|2|sent|שלום, כאן הצוות. נחזור אליך היום. / ועוד דבר: אפשר להגיע גם אחרי חמש.",
  ]);

  // Giving the chat back: the banner goes, the box goes, and the next message will start a new chat.
  await detail.getByRole("button", { name: c("resume.button") }).click();
  await expect(page.locator('[data-banner="resumed"]')).toContainText(c("banner.resumed"));
  // The button the person pressed is gone with the paused state: the focus goes to the banner, an announced status
  // (review M7), and not to the top of the page.
  const status = page.locator('[data-slot="chat-banner"]');
  await expect(status).toHaveAttribute("role", "status");
  await expect(status).toBeFocused();
  await expect(page.locator('[data-banner="paused"]')).toHaveCount(0);
  await expect(page.getByLabel(c("reply.label"))).toHaveCount(0);
  await expect(rowsOf(page).first()).not.toHaveAttribute("data-paused", "true");
  await shot(page, "conversations-resumed-he-1440");

  // English, left to right: the same three panels mirrored (the list on the left, the chat on the right).
  await page.goto(`${webUrl}/en/businesses/${id}/conversations`);
  const enList = await page.locator('[data-panel="list"]').boundingBox();
  const enChat = await page.locator('[data-panel="chat"]').boundingBox();
  expect(enList!.x).toBeLessThan(enChat!.x);
  await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
  await noSidewaysScroll(page, "English at 1440");
  await shot(page, "conversations-workspace-en-1440");
  await page.setViewportSize({ width: 375, height: 800 });
  await noSidewaysScroll(page, "English at 375");
  await shot(page, "conversations-workspace-en-375");
  await page.setViewportSize({ width: 1440, height: 900 });

  // A viewer: the same chats, no box and no button.
  const other = await browser.newContext({ baseURL: webUrl });
  const viewer = await other.newPage();
  await viewer.goto("/sign-up");
  await signUp(viewer, emailOf("conversationsview"));
  await expect(viewer).toHaveURL(`${webUrl}/businesses`);
  addMember(id, emailOf("conversationsview"), "viewer");
  await viewer.goto(url);
  await expect(rowsOf(viewer)).toHaveCount(2);
  // No chat opens by itself (T327): the viewer opens one.
  await rowsOf(viewer).first().click();
  await expect(viewer).toHaveURL(/[?&]chat=[0-9a-f-]{36}$/);
  await expect(viewer.locator("main")).toContainText(c("viewerOnly"));
  await expect(viewer.getByLabel(c("reply.label"))).toHaveCount(0);
  await expect(viewer.locator("main form")).toHaveCount(0);
  // No button that acts on the chat: the only one is the read-only "פרטי שיחה" opener (T325), shown below 1360 px.
  const viewerChat = viewer.getByRole("region", { name: c("detail.label") });
  await expect(viewerChat.getByRole("button")).toHaveCount(1);
  await expect(viewerChat.getByRole("button", { name: c("details.title") })).toHaveCount(1);
  for (const label of [c("resume.button"), c("takeOver.button"), c("reply.send")]) {
    await expect(viewer.getByRole("button", { name: label })).toHaveCount(0);
  }
  await other.close();
});

// T381: the receptionist fails on a chat (`support/e2e_worker.py` refuses the marked message, twice in a row) and nobody is
// left without an answer: the chat is handed to a person and the screen says why, in Hebrew.
test('שיחות: a chat the receptionist failed on says why, waits in "ממתינות" and is counted in the badge', async ({
  page,
}) => {
  const id = await newBusiness(page, "failedchat");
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
  const customer = { id: "IL.1000000000003", phone: "972501237777" };
  const failedTurns = () =>
    runBusinessSql(
      `select count(*) from public.conversation_events where business_id = '${id}' and kind = 'turn_failed'`,
    )[0];

  // One failure alone asks nobody; the second is written only after it ended, so the two are two turns.
  customerWrites(account, customer, "תקלה-קבועה");
  await expect.poll(failedTurns, { timeout: 90_000, intervals: [1_000] }).toBe("1");
  customerWrites(account, customer, "תקלה-קבועה", "again");
  await expect.poll(failedTurns, { timeout: 90_000, intervals: [1_000] }).toBe("2");

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`${webUrl}/businesses/${id}/conversations`);
  await expect(page.locator('nav a[href$="/conversations"] span[dir="ltr"]')).toHaveText("1");
  await page.getByRole("link", { name: `${c("list.paused")} 1`, exact: true }).click();
  await expect(rowsOf(page)).toHaveCount(1);
  await expect(rowsOf(page).first()).toContainText(c("list.waitingBadge"));
  await rowsOf(page).first().click();
  const details = page.getByRole("region", { name: c("details.title") });
  await expect(details).toContainText(c("details.interventionTitle"));
  await expect(details).toContainText(c("outcomeCard.reason.receptionist_failed"));
  await shot(page, "conversations-receptionist-failed-he-1440");
});
