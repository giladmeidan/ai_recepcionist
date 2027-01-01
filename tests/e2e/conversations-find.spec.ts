import { expect, test, type Page } from "@playwright/test";
import { addMember, connectWhatsapp, emailOf, runBusinessSql } from "./support/admin-sql";
import { callApi } from "./support/api";
import { signUp } from "./support/auth";
import { newBusiness } from "./support/details";
import { msg, type Locale } from "./support/messages";
import { webUrl } from "./support/ports";
import { completeCriticalFacts, publishDraft, setHandoff } from "./support/publish";
import { shot } from "./support/shots";
import { customerWrites } from "./support/whatsapp";

// T367 in a real browser: find a customer who is not on the first page, by name and by number, keep the search through the
// screen's redraw and (on a phone) through opening a chat and coming back, show her full number and read its `tel:`
// address (nothing is dialled). One customer writes by the real path, for the published version and the WhatsApp number;
// the others are inserted, every name and number invented.
// Pictures: `E2E_SHOTS=tasks/evidence/T367 make e2e E2E_ARGS='conversations-find'`.

test.setTimeout(420_000);

// A new customer in an open inbox is drawn within 20 s (T360) and then asked for; twice that before the test gives up.
const DRAW_MS = 40_000;
const NAME = "נועה בדיקה";
const NUMBER = "+972500000123";
const LEFT = "+972500000456";

const words = (locale: Locale) => (key: string) => msg(locale, `Conversations.${key}`);

const noSidewaysScroll = async (page: Page, where: string) => {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, `sideways scroll of ${where}`).toBe(0);
};

// A customer with one message and, when named, a message she left (which is where a name comes from).
function customer(
  business: string,
  phone: string,
  minutesAgo: number,
  name: string | null = null,
  left = phone,
) {
  const named =
    name === null
      ? ""
      : `, taken as (
        insert into public.messages_taken (business_id, conversation_id, customer_name, phone, message)
        select '${business}', chat.id, '${name}', '${left}', 'אשמח שתחזרו אליי' from chat
      )`;
  runBusinessSql(`
    with base as (
      select c.snapshot_id, m.connection_id from public.conversations c
      join public.channel_messages m on m.business_id = c.business_id and m.conversation_id = c.id
      where c.business_id = '${business}' limit 1
    ), made as (
      insert into public.contacts (business_id, phone) values ('${business}', '${phone}') returning id
    ), chat as (
      insert into public.conversations (business_id, snapshot_id, channel, contact_id, started_by, created_at)
      select '${business}', base.snapshot_id, 'whatsapp', made.id, null,
        now() - interval '${minutesAgo} minutes'
      from made, base returning id, contact_id, created_at
    )${named}
    insert into public.channel_messages (business_id, connection_id, contact_id, conversation_id, direction,
      provider_message_id, kind, handled_as, body, provider_timestamp, received_at)
    select '${business}', base.connection_id, chat.contact_id, chat.id, 'inbound',
      'seed.' || chat.id, 'text', 'turn', 'שלום, מה שעות הפעילות?', chat.created_at, chat.created_at
    from chat, base`);
}

const viewed = (business: string) =>
  runBusinessSql(
    `select count(*) from public.audit_events where business_id = '${business}' and action = 'contact.phone_viewed'`,
  )[0];

test("שיחות: a customer beyond page one is found by name and number, and called from her chat", async ({
  page,
  browser,
}) => {
  const c = words("he");
  const id = await newBusiness(page, "conversationsfind");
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

  customerWrites(account, { id: "IL.3670000000001", phone: "972500000999" }, "שלום, יש חניה?");
  await expect
    .poll(
      () =>
        runBusinessSql(
          `select count(*) from public.channel_messages where business_id = '${id}' and direction = 'outbound'`,
        )[0],
      { timeout: 90_000, intervals: [1_000] },
    )
    .toBe("1");
  // The one looked for wrote two days ago; thirty others wrote after her, so she is not on the first page (25).
  customer(id, NUMBER, 2 * 24 * 60, NAME, LEFT);
  const names = [
    "אביגיל לדוגמה",
    "תמר לדוגמה עם שם משפחה ארוך מאוד שלא נכנס בשורה אחת",
    "רוני ניסיון",
  ];
  for (let n = 1; n <= 30; n++) {
    customer(id, `+9725000010${String(n).padStart(2, "0")}`, n + 5, names[n - 1] ?? null);
  }

  // Every address the browser asks for: what is typed and the number are in none (criterion 7).
  const addresses: string[] = [];
  page.on("request", (request) => addresses.push(decodeURIComponent(request.url())));

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(url);
  const list = page.locator('[data-panel="list"]');
  const rows = page.getByRole("list", { name: c("list.label") }).getByRole("link");
  const search = page.getByLabel(c("list.search"));
  const status = list.getByRole("status");
  const chat = page.locator('[data-panel="chat"]');
  const show = chat.getByRole("button", { name: c("phone.show") });
  const link = chat.locator("header a[href^='tel:']");
  await expect(rows).toHaveCount(25);
  await expect(rows.filter({ hasText: NAME })).toHaveCount(0);
  await expect(
    rows.filter({ hasText: "תמר לדוגמה" }).locator("[data-customer-name]"),
  ).toBeVisible();
  await noSidewaysScroll(page, "the list with names at 1440");
  await shot(page, "list-names-he-1440", false);

  // By part of her name, then by her number in both forms, then by its last four digits.
  for (const typed of ["נועה", "050-000-0123", "+972 50 000 0123", "0123"]) {
    await search.fill(typed);
    await expect(status, typed).toHaveText("נמצא לקוח אחד");
    await expect(rows, typed).toHaveCount(1);
    await expect(rows.first()).toContainText(NAME);
    await expect(rows.first()).toContainText("0123");
  }
  await expect(page).toHaveURL(url);
  await search.fill("נועה");
  await expect(rows).toHaveCount(1);
  await shot(page, "search-results-he-1440", false);

  // Nothing found, and under a tab it names the tab; the tab keeps what was typed.
  await search.fill("אין כזה לקוח");
  await expect(status).toContainText(c("list.searchEmpty"));
  await expect(rows).toHaveCount(0);
  await shot(page, "search-nothing-he-1440", false);
  await list.getByRole("link", { name: c("list.paused") }).click();
  await expect(page).toHaveURL(/[?&]filter=paused/);
  await expect(search).toHaveValue("אין כזה לקוח");
  await expect(status).toContainText(c("list.paused"));
  await list.getByRole("link", { name: c("list.all") }).click();
  await expect(page).toHaveURL(url);

  // "More" in a search, and the redraw: a new match appears while the box keeps its words and the focus.
  await search.fill("שלום, מה שעות");
  await expect(rows).toHaveCount(25);
  await list.getByRole("button", { name: c("list.next") }).click();
  await expect(rows).toHaveCount(31);
  await expect(rows.nth(25)).toBeFocused(); // the button went with the last page
  await search.focus();
  customer(id, "+972500000777", 1, "נועם חדש");
  await expect(rows).toHaveCount(32, { timeout: DRAW_MS });
  await expect(search).toHaveValue("שלום, מה שעות");
  await expect(search).toBeFocused();

  // Her chat: the masked number only, until it is asked for. Two taps reach a `tel:` link.
  await search.fill("נועה");
  await expect(rows).toHaveCount(1);
  await rows.first().click();
  await expect(chat.locator("header h2")).toContainText(NAME);
  await expect(chat.locator("header h2")).toContainText("0123");
  await expect(page.locator("a[href^='tel:']")).toHaveCount(1); // the number she left, in the details
  await expect(page.locator(`a[href="tel:${NUMBER}"]`)).toHaveCount(0);
  await expect(page.locator(`a[href="tel:${LEFT}"]`)).toHaveCount(1);
  expect(viewed(id)).toBe("0");
  await show.click();
  await expect(link).toHaveAttribute("href", `tel:${NUMBER}`);
  await expect(link).toBeFocused();
  await expect(search).toHaveValue("נועה");
  expect(viewed(id)).toBe("1");
  expect((await link.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  await noSidewaysScroll(page, "her chat at 1440");
  await shot(page, "chat-number-he-1440", false);

  // Another chat opened, and back: the number is gone.
  await search.fill("");
  await expect(rows).toHaveCount(25);
  await rows.first().click();
  await expect(chat.locator("header h2")).not.toContainText(NAME);
  await expect(page.locator(`a[href="tel:${NUMBER}"]`)).toHaveCount(0);
  await search.fill("נועה");
  await rows.filter({ hasText: NAME }).click();
  await expect(chat.locator("header h2")).toContainText(NAME);
  await expect(show).toBeVisible();
  await expect(page.locator(`a[href="tel:${NUMBER}"]`)).toHaveCount(0);

  // A phone: the search is still there after her chat and back, and the number is a tap away.
  await page.setViewportSize({ width: 375, height: 800 });
  await show.click();
  await expect(link).toHaveAttribute("href", `tel:${NUMBER}`);
  await noSidewaysScroll(page, "her chat at 375");
  await shot(page, "chat-number-he-375", false);
  await page
    .locator("[data-chat-bar]")
    .getByRole("link", { name: c("detail.back") })
    .click();
  await expect(search).toHaveValue("נועה");
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toBeFocused();
  await noSidewaysScroll(page, "the search at 375");
  await shot(page, "search-results-he-375", false);
  await search.fill("אין כזה לקוח");
  await expect(status).toContainText(c("list.searchEmpty"));
  await shot(page, "search-nothing-he-375", false);
  await search.fill("");
  await expect(rows).toHaveCount(25);
  await noSidewaysScroll(page, "the list with names at 375");
  await shot(page, "list-names-he-375", false);

  expect(addresses.filter((one) => /נועה|500000123|500 000 0123|אין כזה/.test(one))).toEqual([]);

  // English at 1440.
  const en = words("en");
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`${webUrl}/en/businesses/${id}/conversations`);
  const enRows = page.getByRole("list", { name: en("list.label") }).getByRole("link");
  await expect(enRows.first()).toBeVisible();
  const enSearch = page.getByLabel(en("list.search"));
  await noSidewaysScroll(page, "English list");
  await shot(page, "list-names-en-1440", false);
  await enSearch.fill("נועה");
  await expect(enRows).toHaveCount(1);
  await shot(page, "search-results-en-1440", false);
  await enSearch.fill("no such customer");
  await expect(status).toContainText(en("list.searchEmpty"));
  await shot(page, "search-nothing-en-1440", false);
  await enSearch.fill("נועה");
  await enRows.first().click();
  await chat.getByRole("button", { name: en("phone.show") }).click();
  await expect(link).toHaveAttribute("href", `tel:${NUMBER}`);
  await shot(page, "chat-number-en-1440", false);
  await page.setViewportSize({ width: 375, height: 800 });
  await noSidewaysScroll(page, "English, her chat at 375");
  await page
    .locator("[data-chat-bar]")
    .getByRole("link", { name: en("detail.back") })
    .click();
  await expect(enRows).toHaveCount(1);
  await noSidewaysScroll(page, "English search at 375");

  // A waiting row with a short name keeps its time on the first line, down to 320 px (criterion 10).
  customer(id, "+972500000888", 0, "דנה");
  runBusinessSql(`
    insert into public.handoffs (business_id, conversation_id, reason, summary)
    select c.business_id, c.id, 'customer_requested', 'ביקשה לדבר עם אדם' from public.conversations c
    join public.contacts k on k.business_id = c.business_id and k.id = c.contact_id
    where c.business_id = '${id}' and k.phone = '+972500000888'`);
  for (const [path, width] of [
    ["", 320],
    ["/en", 320],
    ["", 375],
    ["", 1440],
  ] as const) {
    const where = `a waiting row, ${path === "" ? "he" : "en"} at ${width}`;
    await page.setViewportSize({ width, height: 900 });
    await page.goto(`${webUrl}${path}/businesses/${id}/conversations`);
    const row = page.locator('a[data-paused="true"]');
    const name = (await row.locator("[data-customer-name]").boundingBox())!;
    const time = (await row.locator("[data-row-time]").boundingBox())!;
    expect(
      Math.abs(time.y + time.height / 2 - (name.y + name.height / 2)),
      `${where}: the time is on the name's line`,
    ).toBeLessThan(name.height / 2);
    await noSidewaysScroll(page, where);
    if (path === "") await shot(page, `waiting-row-he-${width}`, false);
  }

  // A very long name with no space wraps in "פרטי שיחה" on a phone: the dialog does not scroll sideways (criterion 10).
  customer(id, "+972500000777", 0, "ארוך".repeat(25), LEFT);
  await page.setViewportSize({ width: 375, height: 800 });
  await page.goto(url);
  await rows.filter({ hasText: "ארוךארוך" }).click();
  await chat.getByRole("button", { name: c("details.title") }).click();
  const dialog = page.getByRole("dialog");
  for (const fold of ["customer", "activity"]) {
    const section = dialog.locator(`[data-details-section="${fold}"]`);
    if ((await section.getAttribute("open")) === null) await section.locator("summary").click();
  }
  await expect(dialog.getByText("ארוך".repeat(25)).last()).toBeVisible();
  const wider = await dialog.evaluate((box) =>
    [box, ...Array.from(box.querySelectorAll("*"))]
      .filter((one) => /auto|scroll/.test(getComputedStyle(one).overflowX))
      .map((one) => one.scrollWidth - one.clientWidth),
  );
  expect(Math.max(0, ...wider), "the details dialog scrolls sideways").toBe(0);

  await page.setViewportSize({ width: 1440, height: 900 });

  // A viewer finds her by name and by the last four digits only, and is offered no number.
  const other = await browser.newContext({ baseURL: webUrl });
  const viewer = await other.newPage();
  await viewer.goto("/sign-up");
  await signUp(viewer, emailOf("findview"));
  await expect(viewer).toHaveURL(`${webUrl}/businesses`);
  addMember(id, emailOf("findview"), "viewer");
  await viewer.goto(url);
  const theirs = viewer.getByRole("list", { name: c("list.label") }).getByRole("link");
  const theirSearch = viewer.getByLabel(c("list.search"));
  await theirSearch.fill("0500000123");
  const told = viewer.locator('[data-panel="list"]').getByRole("status");
  await expect(told).toContainText(c("list.searchEmpty"));
  await expect(told).toContainText(c("list.searchLastFour"));
  await theirSearch.fill("0123");
  await expect(theirs).toHaveCount(1);
  await theirs.first().click();
  await expect(viewer.locator('[data-panel="chat"] header h2')).toContainText(NAME);
  await expect(viewer.getByRole("button", { name: c("phone.show") })).toHaveCount(0);
  await expect(viewer.locator("a[href^='tel:']")).toHaveCount(0);
  await other.close();
});
