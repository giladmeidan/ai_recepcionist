import { expect, test, type Locator, type Page } from "@playwright/test";
import { addDays, instantAt, localDay } from "../../apps/web/src/business/diary-time";
import en from "../../apps/web/messages/en.json";
import words from "../../apps/web/messages/he.json";
import { emailOf, runBusinessSql, runTag } from "./support/admin-sql";
import { callApi } from "./support/api";
import { signUp } from "./support/auth";
import { he } from "./support/messages";
import { webUrl } from "./support/ports";
import { shot } from "./support/shots";

// T373, a gift for a regular customer in a real browser with the real API: the menu line, little data, turning on, the
// mark of a due appointment on the diary and "סקירה", "given" and its undo, a changed number with who is in the middle,
// turning off, and the terms from a history with the AI's suggestion (scripted: no model is paid). The day counting
// began, and the older history, are this spec's own edit of the business it made: no screen sets either.
// `E2E_SHOTS=tasks/evidence/T373 make e2e E2E_ARGS='diary-gift.spec.ts'`.

test.setTimeout(180_000);

// A zone where it is mid-afternoon now, so this morning's appointments have ended, at any hour the test runs.
const ZONES = [
  "America/Phoenix",
  "America/Guatemala",
  "America/Panama",
  "America/Puerto_Rico",
  "America/Argentina/Buenos_Aires",
  "Atlantic/South_Georgia",
  "Atlantic/Cape_Verde",
  "Africa/Abidjan",
  "Africa/Lagos",
  "Africa/Maputo",
  "Africa/Nairobi",
  "Asia/Dubai",
  "Asia/Karachi",
  "Asia/Dhaka",
  "Asia/Bangkok",
  "Asia/Singapore",
  "Asia/Tokyo",
  "Australia/Brisbane",
  "Pacific/Noumea",
  "Pacific/Tarawa",
  "Pacific/Tongatapu",
  "Pacific/Kiritimati",
];
const ZONE = ZONES[Math.min(16 - new Date().getUTCHours(), 14) + 7]!;
const today = localDay(new Date(), ZONE);
const at = (day: string, clock: string) => instantAt(day, clock, ZONE).toISOString();

const g = (key: string, values?: Record<string, string>) => he(`Diary.gift.${key}`, values);
const due = (visit: number, visits: number) =>
  g("window.due", { visit: String(visit), visits: String(visits) });

// One branch of a plural with a form for two, which `he()` does not fill.
const branch = (message: string, form: "one" | "two") =>
  new RegExp(` ${form} \\{([^{}]*)\\}`).exec(message)![1]!;

const button = (scope: Page | Locator, name: string) =>
  scope.getByRole("button", { name, exact: true });

async function noSidewaysScroll(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, "the page does not scroll sideways").toBe(0);
}

// `fullPage` false for a dialog: its scrim covers the window, not the whole page.
async function look(page: Page, name: string, fullPage = true) {
  for (const width of [390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await noSidewaysScroll(page);
    await shot(page, `gift-${name}-he-${width}`, fullPage);
  }
}

test("מתנה ללקוח קבוע: set, due, given, undo, off, and the suggested terms", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/sign-up");
  await signUp(page, emailOf("gift"));
  await expect(page).toHaveURL(`${webUrl}/businesses`);
  const { id } = await callApi<{ id: string }>(page, "POST", "/v1/businesses", {
    name: `מספרת ניסיון ${runTag()}`,
    time_zone: ZONE,
    category: "barbershop",
  });
  const api = `/v1/businesses/${id}`;
  const root = `/businesses/${id}`;
  await callApi(page, "PUT", `${api}/diary/mode`, { mode: "own" });
  const service = (
    await callApi<{ id: string }>(page, "POST", `${api}/brain/services`, {
      name: "תספורת",
      duration_minutes: 45,
    })
  ).id;
  const staff = (
    await callApi<{ id: string }>(page, "POST", `${api}/diary/staff`, {
      name: "עומר",
      service_ids: [service],
      hours: [0, 1, 2, 3, 4, 5, 6].map((weekday) => ({
        weekday,
        starts_at: "08:00",
        ends_at: "19:00",
      })),
    })
  ).id;
  const book = (day: string, clock: string, customer: string, phone: string) =>
    callApi(page, "POST", `${api}/diary/appointments`, {
      request_key: crypto.randomUUID(),
      staff_id: staff,
      service_id: service,
      starts_at: at(day, clock),
      customer_name: customer,
      phone,
    });
  // גל: two visits before today and one this morning. ניר: one before today and one this morning.
  await book(addDays(today, -2), "09:00", "גל אביטן", "050-555-0142");
  await book(addDays(today, -1), "09:00", "גל אביטן", "050-555-0142");
  await book(today, "09:00", "גל אביטן", "050-555-0142");
  await book(addDays(today, -1), "10:00", "ניר אלמוג", "050-555-0177");
  await book(today, "10:00", "ניר אלמוג", "050-555-0177");

  // ---- the menu line, and the page with little data ---------------------------------------------------------------
  await page.goto(root);
  await page.evaluate(() => void Object.assign(window, { moved: true }));
  const menu = page.getByRole("navigation", { name: he("Sidebar.navLabel") });
  const entry = menu.getByRole("link", { name: he("Sidebar.diaryGift"), exact: true });
  await entry.click();
  await expect(page).toHaveURL(`${webUrl}${root}/diary/gift`);
  await expect(page).toHaveTitle(g("pageTitle"));
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(g("title"));
  await expect(entry).toHaveAttribute("aria-current", "page");
  expect(await page.evaluate(() => "moved" in window), "no full load").toBe(true);

  const terms = page.locator("[data-terms]");
  const number = (n: number) => page.getByRole("radio", { name: String(n), exact: true });
  const gift = page.getByLabel(g("giftLabel"), { exact: true });
  const state = page.locator("[data-state]");
  await expect(terms).toHaveAttribute("data-terms", "little");
  await expect(terms).toContainText(g("suggestion.littleText", { count: "5" }));
  await expect(button(page, g("ai.ask"))).toHaveCount(0);
  await expect(number(5)).toBeChecked();
  await look(page, "page-little");

  // By keyboard: an arrow moves the choice, and a save with no words says so at the field.
  await number(5).focus();
  await page.keyboard.press("ArrowRight"); // right to left: one down
  await page.keyboard.press("ArrowRight");
  await expect(number(3)).toBeChecked();
  await button(page, g("enable")).press("Enter");
  await expect(page.getByText(g("problems.gift"))).toBeVisible();
  await gift.fill("חפיפה קטנה");
  await button(page, g("enable")).press("Enter");
  await expect(state).toHaveAttribute("data-state", "on");
  await expect(page.getByText(he("Diary.results.saved"))).toBeVisible();
  await expect(button(page, g("save"))).toBeVisible();

  // Counting began five days ago, as if the owner had turned it on then.
  runBusinessSql(
    `update public.diary_settings set gift_from = gift_from - 5 where business_id = '${id}'`,
  );

  // ---- "סקירה", and the day ---------------------------------------------------------------------------------------
  const line = page.locator("[data-gifts-due]");
  const marks = page.locator('[data-mark="gift"]');
  await page.goto(root);
  await expect(line).toHaveText(branch(words.Dashboard.today.giftsDue, "one"));
  await expect(marks).toHaveCount(1);
  await look(page, "overview");

  await page.goto(`${root}/diary`);
  const grid = page.locator("[data-grid]");
  const gal = grid.getByRole("button", { name: /^גל אביטן.*מתנה/ });
  await expect(gal).toBeVisible();
  await expect(grid.getByRole("button", { name: /^ניר אלמוג/ })).not.toContainText(
    he("Diary.day.gift"),
  );
  await look(page, "day");

  const dialog = page.getByRole("dialog");
  const box = dialog.locator("[data-gift]");
  await grid.getByRole("button", { name: /^ניר אלמוג/ }).press("Enter");
  await expect(box).toHaveText(g("window.count", { visit: "2", visits: "3" }));
  await page.keyboard.press("Escape");

  await gal.press("Enter");
  await expect(box).toContainText(due(3, 3));
  await expect(box).toContainText("חפיפה קטנה");
  await look(page, "window-due", false);

  // Given, by keyboard: the window stays, says so and takes the focus; the mark leaves the day.
  await button(dialog, g("window.give")).press("Enter");
  await expect(box).toHaveAttribute("data-gift", "given");
  await expect(box.getByRole("heading")).toBeFocused();
  await expect(grid.locator('[data-mark="gift"]')).toHaveCount(0);
  await look(page, "window-given", false);
  await button(dialog, he("Diary.appointment.close")).click();
  await page.goto(root);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(marks).toHaveCount(0);
  await expect(line).toHaveCount(0);

  // Undo: due again.
  await page.goto(`${root}/diary`);
  await grid.getByRole("button", { name: /^גל אביטן/ }).press("Enter");
  await button(dialog, g("window.undo")).press("Enter");
  await expect(box).toHaveAttribute("data-gift", "due");
  await expect(box.getByRole("heading")).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(gal).toBeVisible();

  // On a phone, the list says it too.
  await page.setViewportSize({ width: 390, height: 900 });
  await expect(page.locator('[data-list] [data-mark="gift"]')).toHaveCount(1);

  // The day and the window in English, once.
  await page.goto(`${webUrl}/en${root}/diary`);
  await expect(page.locator('[data-list] [data-mark="gift"]')).toHaveText(en.Diary.day.gift);
  await noSidewaysScroll(page);
  await shot(page, "gift-day-en-390");
  await page
    .locator("[data-list]")
    .getByRole("button", { name: /גל אביטן/ })
    .press("Enter");
  await expect(button(dialog, en.Diary.gift.window.give)).toBeVisible();
  await shot(page, "gift-window-due-en-390", false);

  // ---- a changed number, and off ----------------------------------------------------------------------------------
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto(`${root}/diary/gift`);
  const middle = page.locator("[data-middle]");
  await expect(middle).toHaveCount(0);
  await number(4).check();
  await expect(middle).toContainText(branch(words.Diary.gift.middle, "two"));
  await expect(middle).toContainText(g("changed"));
  await look(page, "page-changed");

  await button(page, g("disable")).click();
  await expect(dialog).toContainText(branch(words.Diary.gift.middle, "two"));
  await expect(dialog).toContainText(g("leave.text"));
  await look(page, "page-off-question", false);
  await button(dialog, g("leave.confirm")).click();
  await expect(state).toHaveAttribute("data-state", "off");
  await expect(state).toContainText(g("offNote"));
  // The number that was only chosen is not saved with it.
  await expect(number(3)).toBeChecked();
  await expect(gift).toHaveValue("חפיפה קטנה");

  await page.goto(root);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(marks).toHaveCount(0);
  await expect(line).toHaveCount(0);
  await page.goto(`${root}/diary`);
  await grid.getByRole("button", { name: /^גל אביטן/ }).click();
  await expect(dialog).toBeVisible();
  await expect(box).toHaveCount(0);

  // ---- a history: twelve invented customers who come every five weeks ---------------------------------------------
  runBusinessSql(
    `insert into public.diary_appointments
       (business_id, staff_id, service_id, service_name, starts_at, ends_at, customer_name, phone, request_key)
     select '${id}', '${staff}', '${service}', 'תספורת', t.at, t.at + interval '45 minutes',
            'לקוח ' || t.i, '+97250000' || lpad(t.i::text, 4, '0'), gen_random_uuid()
     from (select i, date_trunc('day', now()) - make_interval(days => 7 + i + 35 * k) + interval '12 hours' as at
           from generate_series(1, 12) i, generate_series(0, 5) k) t`,
  );
  await page.goto(`${root}/diary/gift`);
  await expect(terms).toHaveAttribute("data-terms", "data");
  await expect(terms).toContainText(g("suggestion.title", { count: "5" }));
  await expect(terms).toContainText(g("suggestion.underAYear"));
  const replay = terms.locator("[data-replay]");
  const at3 = await replay.innerText();
  await number(5).check();
  await expect(replay).not.toHaveText(at3);
  await expect(replay).toContainText("5");
  await look(page, "page-terms");

  // The AI: the first press does not suggest, the second does; "use it" fills the form and saves nothing.
  const ask = button(page, g("ai.ask"));
  await ask.click();
  await expect(page.getByText(g("ai.none"))).toBeVisible();
  await expect(terms).toBeVisible();
  await ask.click();
  const card = page.locator('[data-ai="suggestion"]');
  await expect(card).toContainText(g("ai.title", { count: "4" }));
  await expect(card.getByRole("heading")).toBeFocused();
  await expect(card).toContainText("טיפוח קצר לזקן");
  await look(page, "page-ai");
  await button(card, g("ai.use")).press("Enter");
  await expect(card).toHaveCount(0);
  await expect(number(4)).toBeChecked();
  await expect(gift).toHaveValue("טיפוח קצר לזקן");
  await expect(gift).toBeFocused();
  await expect(page.getByText(g("ai.used"))).toBeVisible();
  const stored = await callApi<{ visits: number; gift: string; on: boolean }>(
    page,
    "GET",
    `${api}/diary/gift`,
  );
  expect([stored.visits, stored.gift, stored.on]).toEqual([3, "חפיפה קטנה", false]);

  // ---- the menu on a phone, and English once ----------------------------------------------------------------------
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`${root}/diary/gift`);
  await button(page.locator("nav"), he("Sidebar.menu")).click();
  await expect(entry).toBeVisible();
  await expect(entry).toHaveAttribute("aria-current", "page");
  await shot(page, "gift-menu-he-390", false);
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto(`${webUrl}/en${root}/diary/gift`);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(en.Diary.gift.title);
  await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
  await noSidewaysScroll(page);
  await shot(page, "gift-page-terms-en-1280");
});
