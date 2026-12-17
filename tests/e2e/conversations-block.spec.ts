import { expect, test, type Page } from "@playwright/test";
import { addMember, connectWhatsapp, emailOf, runBusinessSql } from "./support/admin-sql";
import { callApi } from "./support/api";
import { signUp } from "./support/auth";
import { newBusiness } from "./support/details";
import { he } from "./support/messages";
import { webUrl } from "./support/ports";
import { completeCriticalFacts, publishDraft, setHandoff } from "./support/publish";
import { shot } from "./support/shots";
import { customerWrites } from "./support/whatsapp";

// T321: blocking a contact on "שיחות" in a real browser, seeded the way T309's spec is (a signed webhook of a customer, the
// API's queue, the e2e worker's scripted receptionist and a fake messaging port). The owner asks the question and
// cancels it (in the details dialog of a phone, a dialog inside a dialog), blocks the customer with a reason, sees the
// badge, the notice in place of the box and her row under "חסומים" and not under "הכול"; the customer writes twice and
// both messages are held in the timeline, marked, and the fake port is sent nothing; a viewer reads all of it and has no
// control; the owner unblocks (the history says when, by whom and why) and the customer's next message is answered, once,
// with none of the held ones. The page is checked at 1440 and 375 px.
// Pictures go to `E2E_SHOTS` (`E2E_SHOTS=tasks/evidence/T321 make e2e E2E_ARGS='-g חסימה'`).

test.setTimeout(300_000);

const c = (key: string, values?: Record<string, string>) => he(`Conversations.${key}`, values);

const noSidewaysScroll = async (page: Page, where: string) => {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, `sideways scroll of ${where}`).toBe(0);
};

const rowsOf = (page: Page) => page.getByRole("list", { name: c("list.label") }).getByRole("link");

// What the fake port was given: one row per part the receptionist or the team sent.
const outbound = (businessId: string): number =>
  Number(
    runBusinessSql(
      `select count(*) from public.channel_messages where business_id = '${businessId}' and direction = 'outbound'`,
    )[0],
  );

const CUSTOMER = { id: "IL.2000000000001", phone: "972501234999" };
// A second customer of the business: she is answered while the first is blocked, which shows the worker is running and
// that one contact's block silences no one else (the other half of "nothing is sent to the blocked one").
const OTHER = { id: "IL.2000000000002", phone: "972501234888" };

test("חסימת איש קשר: the question, the block with a reason, held messages and nothing sent, a viewer without controls, the unblock and its history", async ({
  page,
  browser,
}) => {
  const id = await newBusiness(page, "conversationsblock");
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

  // A customer asks a question and is answered: her answer goes out through the fake port.
  customerWrites(account, CUSTOMER, "מה שעות הפעילות?");
  await expect
    .poll(() => outbound(id), { timeout: 90_000, intervals: [1_000, 2_000] })
    .toBeGreaterThan(0);
  await page.waitForTimeout(3_000);
  // However many parts her answer has, the next answer has as many.
  const perAnswer = outbound(id);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(url);
  await expect(rowsOf(page)).toHaveCount(1);
  await expect(rowsOf(page).first()).not.toHaveAttribute("data-blocked", "true");
  // No chat opens by itself (T327); the owner opens hers, and the later pages name it in the address.
  await rowsOf(page).first().click();
  await expect(page).toHaveURL(/[?&]chat=/);
  const chatId = new URL(page.url()).searchParams.get("chat")!;
  const chatAt = (filter?: string) =>
    `${url}?${filter === undefined ? "" : `filter=${filter}&`}chat=${chatId}`;
  const chat = page.getByRole("region", { name: c("detail.label") });
  const transcript = page.getByRole("region", { name: c("detail.transcript") });
  await expect(transcript).toContainText("מה שעות הפעילות?");

  // On a phone the details are in a dialog; the question opens inside it (a dialog in a dialog), shows the reasons with
  // "בלי סיבה" chosen, and "ביטול" closes it and blocks no one.
  await page.setViewportSize({ width: 375, height: 800 });
  await page.getByRole("button", { name: c("details.title") }).click();
  const detailsDialog = page.getByRole("dialog", { name: c("details.title") });
  await detailsDialog.getByText(c("details.customer"), { exact: true }).click();
  await detailsDialog.getByRole("button", { name: c("block.button") }).click();
  const question = page.getByRole("dialog", { name: c("block.dialogTitle") });
  await expect(question).toBeVisible();
  await expect(question).toContainText(c("block.dialogText"));
  await expect(question.getByRole("radio")).toHaveCount(5);
  await expect(question.getByRole("radio", { name: c("block.reasons.none") })).toBeChecked();
  await noSidewaysScroll(page, "the block question at 375");
  await shot(page, "conversations-block-question-he-375");
  await question.getByRole("button", { name: c("block.cancel") }).click();
  await expect(question).toBeHidden();
  await expect(detailsDialog.getByRole("button", { name: c("block.button") })).toBeFocused();
  await detailsDialog.getByRole("button", { name: c("details.close") }).click();
  await expect(detailsDialog).toBeHidden();
  await expect(page.locator("[data-chat-blocked]")).toHaveCount(0);

  // 1440: the button is in the customer fold of the details panel. Block with a reason.
  await page.setViewportSize({ width: 1440, height: 900 });
  const panel = page.getByRole("region", { name: c("details.title") });
  await panel.getByText(c("details.customer"), { exact: true }).click();
  await panel.getByRole("button", { name: c("block.button") }).click();
  const ask = page.getByRole("dialog", { name: c("block.dialogTitle") });
  await expect(ask).toBeVisible();
  await ask.getByRole("radio", { name: c("block.reasons.spam") }).check();
  await shot(page, "conversations-block-question-he-1440");
  await ask.getByRole("button", { name: c("block.confirm") }).click();

  // Done: the question is gone, the chat says so in a status line that has the focus (the button pressed is gone), the
  // header has the badge, the box and "השתלטות" are gone for a notice, the fold is open with "ביטול חסימה".
  await expect(ask).toBeHidden();
  await expect(chat.locator("[data-chat-blocked]")).toHaveText(c("block.badge"));
  // One thing is said about the chat: she is blocked, and no status of the receptionist's beside it.
  await expect(chat.locator("[data-chat-status]")).toHaveCount(0);
  const done = panel.getByRole("status").filter({ hasText: c("block.blockedDone") });
  await expect(done).toBeVisible();
  await expect(done).toBeFocused();
  const notice = page.locator("[data-conversation-blocked-notice]");
  await expect(notice).toContainText(c("refusal.contactBlocked"));
  await expect(notice.getByRole("button", { name: c("block.unblock") })).toBeVisible();
  await expect(page.getByLabel(c("reply.label"))).toHaveCount(0);
  await expect(page.getByRole("button", { name: c("takeOver.button") })).toHaveCount(0);
  await expect(panel.locator("[data-details-blocked]")).toContainText(c("block.badge"));
  await expect(panel.getByRole("button", { name: c("block.unblock") })).toBeVisible();
  await expect(panel.getByRole("button", { name: c("block.button") })).toHaveCount(0);
  await noSidewaysScroll(page, "the blocked chat at 1440");
  await shot(page, "conversations-blocked-he-1440");

  // She is not under "הכול" any more, and the tab says how many are blocked; under "חסומים" she is, badged.
  await expect(rowsOf(page)).toHaveCount(0);
  const tabs = page.getByRole("navigation", { name: c("list.filtersLabel") });
  await expect(tabs.getByRole("link", { name: c("list.blocked") })).toContainText("1");
  await expect(tabs.getByRole("link", { name: c("list.all") })).toContainText("0");
  await tabs.getByRole("link", { name: c("list.blocked") }).click();
  await expect(rowsOf(page)).toHaveCount(1);
  await expect(rowsOf(page).first()).toHaveAttribute("data-blocked", "true");
  await expect(rowsOf(page).first()).toContainText(c("block.badge"));
  await expect(rowsOf(page).first()).toContainText("4999");
  await expect(rowsOf(page).first()).not.toContainText("972501234999");
  await shot(page, "conversations-blocked-filter-he-1440");

  // She writes twice. Both are stored and shown in the timeline, marked: that is the positive signal that the webhook
  // took them (reload until it shows them). Then a second customer writes and is answered, so the worker is known to be
  // running inside the window, and the count of what the fake port was given grew by her answer and nothing more.
  const sent = outbound(id);
  customerWrites(account, CUSTOMER, "שעות הפתיחה ביום שישי?", "held1");
  customerWrites(account, CUSTOMER, "אפשר לדעת את שעות הסגירה?", "held2");
  const held = transcript.locator('[data-entry="held"]');
  await expect(async () => {
    await page.goto(chatAt("blocked"));
    await expect(held).toHaveCount(2, { timeout: 2_000 });
  }).toPass({ timeout: 60_000, intervals: [1_000, 2_000] });
  await expect(held.nth(0)).toContainText("שעות הפתיחה ביום שישי?");
  await expect(held.nth(1)).toContainText("שעות הסגירה");
  await expect(held.nth(0)).toContainText(c("block.heldMark"));
  await expect(held.nth(1)).toContainText(c("block.heldMark"));
  await expect(panel.locator('[data-details-section="held"]')).toContainText(c("block.heldTitle"));
  customerWrites(account, OTHER, "מה שעות הפעילות?");
  await expect
    .poll(() => outbound(id), { timeout: 90_000, intervals: [1_000, 2_000] })
    .toBe(sent + perAnswer);
  await expect(transcript.locator('[data-entry="turn"]')).toHaveCount(1);
  await noSidewaysScroll(page, "the held messages at 1440");
  await shot(page, "conversations-held-he-1440");

  // 375: the blocked chat, its held messages, the details dialog with the badge and the way to unblock.
  await page.setViewportSize({ width: 375, height: 800 });
  await noSidewaysScroll(page, "the blocked chat at 375");
  await shot(page, "conversations-blocked-he-375");

  // A viewer reads the same (under "חסומים"), and has no control of any kind.
  const other = await browser.newContext({ baseURL: webUrl });
  const viewer = await other.newPage();
  await viewer.goto("/sign-up");
  await signUp(viewer, emailOf("conversationsblockview"));
  await expect(viewer).toHaveURL(`${webUrl}/businesses`);
  addMember(id, emailOf("conversationsblockview"), "viewer");
  await viewer.setViewportSize({ width: 1440, height: 900 });
  await viewer.goto(`${url}?filter=blocked`);
  await expect(rowsOf(viewer)).toHaveCount(1);
  await rowsOf(viewer).first().click();
  const viewerChat = viewer.getByRole("region", { name: c("detail.label") });
  await expect(viewerChat.locator("[data-chat-blocked]")).toBeVisible();
  await expect(viewerChat.locator('[data-entry="held"]')).toHaveCount(2);
  await expect(viewer.locator("[data-block-control]")).toHaveCount(0);
  await expect(viewer.locator("main form")).toHaveCount(0);
  for (const label of [c("block.button"), c("block.unblock"), c("resume.button")]) {
    await expect(viewer.getByRole("button", { name: label })).toHaveCount(0);
  }
  await other.close();

  // The owner looks at the details of the blocked chat on a phone, then unblocks from the notice under the chat: no
  // question, a status line with the focus, and the badge and the notice go.
  await page.goto(chatAt("blocked"));
  await page.getByRole("button", { name: c("details.title") }).click();
  await expect(detailsDialog).toBeVisible();
  await expect(detailsDialog.locator("[data-details-blocked]")).toBeVisible();
  await noSidewaysScroll(page, "the details dialog of a blocked chat at 375");
  await shot(page, "conversations-details-blocked-he-375");
  await detailsDialog.getByRole("button", { name: c("details.close") }).click();
  await expect(detailsDialog).toBeHidden();
  await shot(page, "conversations-blocked-notice-he-375");
  await page
    .locator("[data-conversation-blocked-notice]")
    .getByRole("button", { name: c("block.unblock") })
    .click();
  const lifted = chat.getByRole("status").filter({ hasText: c("block.unblockedDone") });
  await expect(lifted).toBeVisible();
  await expect(lifted).toBeFocused();
  await expect(page.locator("[data-chat-blocked]")).toHaveCount(0);
  await expect(page.locator("[data-conversation-blocked-notice]")).toHaveCount(0);

  // The two customers are under "הכול" and the blocked tab is empty. The held messages are still there, still marked.
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(chatAt());
  await expect(rowsOf(page)).toHaveCount(2);
  await expect(page.locator('[data-blocked="true"]')).toHaveCount(0);
  await page.goto(chatAt("blocked"));
  await expect(rowsOf(page)).toHaveCount(0);
  await expect(page.locator("main")).toContainText(c("list.emptyBlockedTitle"));
  await shot(page, "conversations-blocked-empty-he-1440");
  await page.goto(chatAt());
  await expect(transcript.locator('[data-entry="held"]')).toHaveCount(2);

  // The history: one period, when, by whom (you), why, and when it was lifted.
  await panel.getByText(c("block.historyTitle"), { exact: true }).click();
  const periods = panel.locator("[data-block-period]");
  await expect(periods).toHaveCount(1);
  await expect(periods.first()).toContainText(c("block.you"));
  await expect(periods.first()).toContainText(c("block.reasons.spam"));
  await expect(periods.first()).toContainText(
    c("block.historyUnblocked", { date: "\u0000", who: "\u0000" }).split("\u0000")[0]!.trim(),
  );
  // Unblocked, the customer fold is closed again after the reload (it opens on its own only while blocked): open it to
  // find "חסימת איש קשר" back in its place.
  const control = page.locator('[data-block-control="open"]');
  if (!(await control.isVisible())) {
    await panel.getByText(c("details.customer"), { exact: true }).click();
  }
  await expect(control).toBeVisible();
  await expect(control.getByRole("button", { name: c("block.button") })).toBeVisible();
  await shot(page, "conversations-history-he-1440");

  // Her next message is answered, once, and none of the two she wrote while blocked is answered late.
  const beforeNext = outbound(id);
  expect(beforeNext).toBe(sent + perAnswer);
  customerWrites(account, CUSTOMER, "מה שעות הפעילות ביום ראשון?", "after");
  await expect
    .poll(() => outbound(id), { timeout: 90_000, intervals: [1_000, 2_000] })
    .toBe(beforeNext + perAnswer);
  await expect(async () => {
    await page.reload();
    await expect(transcript.locator('[data-entry="turn"]')).toHaveCount(2, { timeout: 2_000 });
  }).toPass({ timeout: 60_000, intervals: [1_000, 2_000] });
  // Her answer was the only one: not one more for the two she wrote while blocked (the poll above reached exactly one
  // answer, and the turn of the new message holds none of them).
  expect(outbound(id)).toBe(beforeNext + perAnswer);
  await expect(transcript.locator('[data-entry="held"]')).toHaveCount(2);

  // English, left to right, at 375: the same chat with no sideways scroll.
  await page.goto(`${webUrl}/en/businesses/${id}/conversations?chat=${chatId}`);
  await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
  await page.setViewportSize({ width: 375, height: 800 });
  await noSidewaysScroll(page, "English at 375");
  await shot(page, "conversations-held-en-375");
});
