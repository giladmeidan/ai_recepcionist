import { expect, test, type Locator, type Page } from "@playwright/test";
import { addDays, instantAt, localDay } from "../../apps/web/src/business/diary-time";
import en from "../../apps/web/messages/en.json";
import {
  connectWhatsapp,
  emailOf,
  runBusinessSql,
  runTag,
  setDiaryMode,
} from "./support/admin-sql";
import { callApi } from "./support/api";
import { signUp } from "./support/auth";
import { newBusiness } from "./support/details";
import { he } from "./support/messages";
import { webUrl } from "./support/ports";
import { completeCriticalFacts, publishDraft } from "./support/publish";
import { shot } from "./support/shots";
import { customerWrites } from "./support/whatsapp";

// T349, "יומן" in a real browser with the real API: blocking a part of a day with its review, marking a no-show,
// adding by hand (also on a phone, on a time taken meanwhile, and after a lost answer), moving and cancelling with
// their questions, and taking the block away. And (T353) the mark of a customer's own move or cancel, which a move at
// the desk takes away and which never hides the name in a narrow column; and "שיחות" saying what the customer changed.
// Screenshots go to `E2E_SHOTS`
// (`E2E_SHOTS=tasks/evidence/T349 make e2e E2E_ARGS='diary.spec.ts'`).

test.setTimeout(180_000);

// A zone where it is mid-afternoon now, so today has appointments that started and time still ahead, at any hour the
// test runs. It is not the browser's zone either. One zone with no clock change per offset from UTC-7 to UTC+14.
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
const later = addDays(today, 3);
const at = (day: string, clock: string) => instantAt(day, clock, ZONE).toISOString();

const d = (key: string, values?: Record<string, string>) => he(`Diary.${key}`, values);

type Appointment = {
  id: string;
  staff_id: string;
  starts_at: string;
  customer_name: string;
  status: string;
};

const button = (scope: Page | Locator, name: string) =>
  scope.getByRole("button", { name, exact: true });
const field = (scope: Locator, key: string) => scope.getByLabel(d(key), { exact: true });

async function noSidewaysScroll(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, "the page does not scroll sideways").toBe(0);
}

// `fullPage` false for a dialog: its scrim covers the window, not the whole page.
async function look(page: Page, name: string, fullPage = true) {
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await noSidewaysScroll(page);
    await shot(page, `diary-${name}-he-${width}`, fullPage);
  }
  await page.setViewportSize({ width: 1280, height: 900 });
}

test("יומן: block, no-show, add, move and cancel by the business's clock", async ({ page }) => {
  await page.goto("/sign-up");
  await signUp(page, emailOf("diary"));
  await expect(page).toHaveURL(`${webUrl}/businesses`);
  const { id } = await callApi<{ id: string }>(page, "POST", "/v1/businesses", {
    name: `סטודיו יומן ${runTag()}`,
    time_zone: ZONE,
    category: "hair_salon",
  });
  const api = `/v1/businesses/${id}`;
  const path = `/businesses/${id}/diary`;
  setDiaryMode(id, "own");

  // Nobody on the team yet: the diary leads there.
  await page.goto(path);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(d("day.title"));
  await expect(page.getByRole("link", { name: d("day.toStaff"), exact: true })).toBeVisible();
  const entry = page
    .getByRole("navigation", { name: he("Sidebar.navLabel") })
    .getByRole("link", { name: he("Sidebar.diary"), exact: true });
  await expect(entry).toHaveAttribute("aria-current", "page");

  const service = async (name: string, minutes: number | null) =>
    (
      await callApi<{ id: string }>(page, "POST", `${api}/brain/services`, {
        name,
        duration_minutes: minutes,
      })
    ).id;
  const cut = await service("תספורת", 30);
  await service("צבע", null);
  const person = async (name: string, from: string, to: string, pause?: [string, string]) =>
    (
      await callApi<{ id: string }>(page, "POST", `${api}/diary/staff`, {
        name,
        service_ids: [cut],
        hours: [0, 1, 2, 3, 4, 5, 6].flatMap((weekday) =>
          pause
            ? [
                { weekday, starts_at: from, ends_at: pause[0] },
                { weekday, starts_at: pause[1], ends_at: to },
              ]
            : [{ weekday, starts_at: from, ends_at: to }],
        ),
      })
    ).id;
  const noa = await person("נועה", "09:00", "19:00", ["13:00", "13:30"]);
  const shiran = await person("שירן", "09:00", "17:00", ["12:30", "13:00"]);
  const maya = await person("מאיה", "12:00", "19:00");

  const book = (staff: string, day: string, clock: string, customer: string) =>
    callApi<Appointment>(page, "POST", `${api}/diary/appointments`, {
      request_key: crypto.randomUUID(),
      staff_id: staff,
      service_id: cut,
      starts_at: at(day, clock),
      customer_name: customer,
      phone: "050-555-0142",
      duration_minutes: 60,
    });
  await book(noa, today, "09:00", "דנה לוי");
  await book(noa, today, "10:30", "יעל ברק");
  await book(shiran, today, "09:30", "עומר דיין");
  await book(shiran, today, "11:00", "מורן אלון");
  await book(maya, today, "12:00", "שני עמר");
  await book(maya, today, "17:00", "ליאור טל");
  await book(noa, later, "09:00", "רונית שגב");
  await book(shiran, later, "10:00", "הילה כהן");

  const appointments = async (day: string) => {
    const query = `from=${at(day, "00:00")}&to=${at(addDays(day, 1), "00:00")}`;
    return (
      await callApi<{ appointments: Appointment[] }>(
        page,
        "GET",
        `${api}/diary/appointments?${query}`,
      )
    ).appointments;
  };
  const freeFor = async (staff: string, day: string) => {
    const query = `service_id=${cut}&first_day=${day}&last_day=${day}&for_customer=false&staff_id=${staff}`;
    const found = await callApi<{ staff: { starts: string[] }[] }>(
      page,
      "GET",
      `${api}/diary/free-times?${query}`,
    );
    return found.staff[0]!.starts.map((start) => Date.parse(start));
  };

  await page.goto(path);
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  const grid = page.locator("[data-grid]");
  const block = (name: string | RegExp) => grid.getByRole("button", { name });
  const dialog = page.getByRole("dialog");
  const notice = page.locator("[data-notice]");
  await expect(grid.locator("[data-column]")).toHaveCount(3);
  await expect(page.locator("[data-count]")).toContainText("6");
  await expect(block(/^דנה לוי, 09:00 עד 10:00, תספורת/)).toBeVisible();

  // Escape closes a dialog and gives the focus back.
  await block(/^דנה לוי/).press("Enter");
  await expect(dialog).toContainText("050-555-0142".slice(4));
  await expect(dialog.getByRole("link", { name: /050|972/ })).toHaveAttribute(
    "href",
    "tel:+972505550142",
  );
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(block(/^דנה לוי/)).toBeFocused();

  // Block two hours for Maya: the appointment inside is listed before anything is saved.
  await button(page, d("day.block")).click();
  await field(dialog, "block.who").selectOption({ label: "מאיה" });
  await field(dialog, "block.from").fill("17:00");
  await field(dialog, "block.to").fill("18:30");
  await button(dialog, d("timeOff.next")).click();
  await expect(dialog.locator("[data-affected] li")).toHaveCount(1);
  await expect(dialog).toContainText("ליאור טל");
  await button(dialog, d("timeOff.save")).click();
  await expect(dialog).toBeHidden();
  await expect(notice).toContainText(d("block.added"));
  await expect(grid.locator('[data-busy="blocked"]')).toContainText("17:00–18:30");

  // No-show, taken back, and marked again. It asks for no confirmation, and no customer is told.
  await block(/^עומר דיין/).click();
  await button(dialog, d("appointment.noShow")).click();
  await expect(dialog).toBeHidden();
  await expect(block(new RegExp(`^עומר דיין.*${d("day.noShow")}`))).toBeVisible();
  await block(/^עומר דיין/).click();
  await button(dialog, d("appointment.undoNoShow")).click();
  await expect(dialog).toBeHidden();
  await expect(block(new RegExp(`^עומר דיין.*${d("day.noShow")}`))).toHaveCount(0);
  await block(/^עומר דיין/).click();
  await button(dialog, d("appointment.noShow")).click();
  await expect(dialog).toBeHidden();

  // The day as the owner sees it: from a fresh load, so no message is on it.
  await page.reload();
  await expect(block(new RegExp(`^עומר דיין.*${d("day.noShow")}`))).toBeVisible();
  await look(page, "day");
  await block(/^יעל ברק/).click();
  await expect(dialog).toContainText("יעל ברק");
  // On a phone the four buttons are one under the other, full width: move first, close last.
  await page.setViewportSize({ width: 390, height: 900 });
  const boxes = await Promise.all(
    ["move", "noShow", "cancel", "close"].map(
      async (key) => (await button(dialog, d(`appointment.${key}`)).boundingBox())!,
    ),
  );
  for (const [i, box] of boxes.slice(1).entries()) {
    expect.soft(box.y).toBeGreaterThanOrEqual(boxes[i]!.y + boxes[i]!.height);
    expect.soft(box.width).toBe(boxes[0]!.width);
  }
  await look(page, "appointment", false);
  await button(dialog, d("appointment.close")).click();

  // The days: the next one, the one before, back to today, and a date typed.
  const dayField = page.locator("#diary-day");
  await page.getByRole("link", { name: d("day.next"), exact: true }).click();
  await expect(dayField).toHaveValue(addDays(today, 1));
  await page.getByRole("link", { name: d("day.previous"), exact: true }).click();
  await expect(dayField).toHaveValue(today);
  await dayField.fill(later);
  await expect(page).toHaveURL(`${webUrl}${path}?day=${later}`);
  await expect(page.locator("[data-count]")).toHaveText("שני תורים");
  await page.getByRole("link", { name: d("day.today"), exact: true }).click();
  await expect(dayField).toHaveValue(today);

  // Add by hand with "whoever is free": the screen names who it chose, the one with the fewest that day.
  await page.goto(`${path}?day=${later}`);
  await page.evaluate(() => ((window as unknown as { same: boolean }).same = true));
  const open = button(page, d("day.add"));
  const times = dialog.locator("[data-times]");
  const time = (clock: string) => times.getByRole("radio", { name: clock, exact: true });
  const fill = async (name: string, who = "") => {
    await field(dialog, "new.name").fill(name);
    await field(dialog, "new.phone").fill("052-555-0177");
    await field(dialog, "new.service").selectOption({ label: "תספורת" });
    if (who) await field(dialog, "new.person").selectOption({ label: who });
  };
  await open.click();
  await expect(field(dialog, "new.date")).toHaveValue(later);
  await expect(dialog.locator(`option:has-text("צבע")`)).toBeDisabled();
  await expect(dialog).toContainText(d("new.noLengthHint"));
  await fill("תמר גולן");
  await time("12:00").check();
  await expect(dialog.locator("[data-chosen]")).toHaveText(d("new.chosen", { name: "מאיה" }));
  await look(page, "add", false);
  await button(dialog, d("new.saveAt", { name: "מאיה", time: "12:00" })).click();
  await expect(dialog).toBeHidden();
  await expect(notice).toContainText("תמר גולן");
  await expect(notice).toContainText(d("done.notTold"));
  await expect(block(/^תמר גולן, 12:00/)).toBeVisible();
  await expect(open).toBeFocused();
  expect(await page.evaluate(() => (window as unknown as { same: boolean }).same)).toBe(true);

  // On a phone, the same; and the list shows it.
  await page.setViewportSize({ width: 390, height: 844 });
  await open.click();
  await fill("אורי שלם", "נועה");
  await time("14:00").check();
  await button(dialog, d("new.saveAt", { name: "נועה", time: "14:00" })).click();
  await expect(dialog).toBeHidden();
  const list = page.locator("[data-list]");
  await expect(list.getByRole("button", { name: /14:00.*אורי שלם/ })).toBeVisible();
  await list.getByRole("button", { name: /תמר גולן/ }).waitFor();
  await page
    .getByRole("group", { name: d("day.filter") })
    .getByRole("button", { name: "מאיה", exact: true })
    .click();
  await expect(list.getByRole("button")).toHaveCount(1);
  await noSidewaysScroll(page);
  await page.setViewportSize({ width: 1280, height: 900 });

  // The time was taken meanwhile: it is said, what was typed stays, and the times are read again.
  await open.click();
  await fill("גיל נתן", "שירן");
  await time("15:00").check();
  await book(shiran, later, "15:00", "מהירה");
  await button(dialog, d("new.saveAt", { name: "שירן", time: "15:00" })).click();
  await expect(dialog.locator("[data-problem]")).toContainText(d("problems.time_taken"));
  await expect(field(dialog, "new.name")).toHaveValue("גיל נתן");
  await expect(field(dialog, "new.phone")).toHaveValue("052-555-0177");
  // The new list first: while it is read there are no times at all. The booking is 15:00 to 16:00.
  await expect(time("16:00")).toBeVisible();
  await expect(time("14:30")).toBeVisible();
  for (const taken of ["14:45", "15:00", "15:30"]) await expect(time(taken)).toHaveCount(0);

  // A phone the API refuses is said at its field, which takes the focus.
  await field(dialog, "new.phone").fill("123");
  await time("16:00").check();
  await button(dialog, d("new.saveAt", { name: "שירן", time: "16:00" })).click();
  await expect(dialog).toContainText(d("new.problems.phone"));
  await expect(field(dialog, "new.phone")).toBeFocused();
  await field(dialog, "new.phone").fill("052-555-0177");

  // A lost answer: the server saves, the browser hears nothing. The same details again make no second one.
  const loseNextAnswer = () =>
    page.route(
      (url) => url.pathname === path,
      async (route) => {
        if (route.request().method() !== "POST") return route.fallback();
        await route.fetch();
        await route.abort();
      },
      { times: 1 },
    );
  await loseNextAnswer();
  await button(dialog, d("new.saveAt", { name: "שירן", time: "16:00" })).click();
  await expect(dialog.locator("[data-problem]")).toContainText(d("new.lost"));
  await expect(field(dialog, "new.name")).toHaveValue("גיל נתן");
  await button(dialog, d("new.saveAt", { name: "שירן", time: "16:00" })).click();
  await expect(dialog).toBeHidden();
  await expect(block(/^גיל נתן, 16:00/)).toHaveCount(1);
  expect((await appointments(later)).filter((one) => one.customer_name === "גיל נתן")).toHaveLength(
    1,
  );

  // Closing after a lost answer reads the day again: what was saved is in the grid with no reload.
  const send = (at16: string) => button(dialog, d("new.saveAt", { name: "נועה", time: at16 }));
  const problem = dialog.locator("[data-problem]");
  await open.click();
  await fill("נועם פז", "נועה");
  await time("16:00").check();
  await loseNextAnswer();
  await send("16:00").click();
  await expect(problem).toContainText(d("new.lost"));
  await button(dialog, d("new.cancel")).click();
  await expect(dialog).toBeHidden();
  await expect.soft(block(/^נועם פז, 16:00/)).toBeVisible();

  // Edited after a lost answer, the time is taken by the owner's own first try: it is said that it may be.
  await open.click();
  await fill("שקד מור", "נועה");
  await time("18:00").check();
  await loseNextAnswer();
  await send("18:00").click();
  await expect(problem).toContainText(d("new.lost"));
  await field(dialog, "new.phone").fill("052-555-0188");
  await send("18:00").click();
  await expect.soft(problem).toContainText(d("problems.maybe_saved"));
  await button(dialog, d("new.cancel")).click();
  await expect(block(/^שקד מור, 18:00/)).toHaveCount(1);
  expect(await page.evaluate(() => (window as unknown as { same: boolean }).same)).toBe(true);

  // Move: refused first (the old time stays, and it is said), then to a free one, asked with old and new.
  await block(/^רונית שגב/).click();
  await button(dialog, d("appointment.move")).click();
  await time("10:30").check();
  await button(dialog, d("appointment.next")).click();
  await expect(dialog.locator("[data-now]")).toContainText("09:00");
  await expect(dialog.locator("[data-after]")).toContainText("10:30");
  await look(page, "move-confirm", false);
  await book(noa, later, "10:30", "קודמת בתור");
  await button(dialog, d("appointment.confirm")).click();
  await expect(dialog.locator("[data-problem]")).toContainText(d("appointment.notMoved"));
  await expect(dialog.locator("[data-problem]")).toContainText(d("problems.time_taken"));
  await expect(time("10:30")).toHaveCount(0);
  const before = (await appointments(later)).find((one) => one.customer_name === "רונית שגב")!;
  expect(Date.parse(before.starts_at)).toBe(Date.parse(at(later, "09:00")));
  await time("12:00").check();
  await button(dialog, d("appointment.next")).click();
  await button(dialog, d("appointment.confirm")).click();
  await expect(dialog).toBeHidden();
  await expect(notice).toContainText(d("done.notTold"));
  await expect(block(/^רונית שגב, 12:00/)).toBeVisible();

  // Cancel asks first; the appointment moves to the closed list and its time is free again.
  const start = Date.parse(at(later, "12:00"));
  expect(await freeFor(noa, later)).not.toContain(start);
  await block(/^רונית שגב/).click();
  await button(dialog, d("appointment.cancel")).click();
  await expect(dialog).toContainText("רונית שגב");
  await expect(dialog).toContainText(d("appointment.cancelNote"));
  await button(dialog, d("appointment.cancel")).click();
  await expect(dialog).toBeHidden();
  await expect(block(/^רונית שגב/)).toHaveCount(0);
  // What opened the dialog is gone: the focus goes to what is said.
  await expect(page.getByRole("status").filter({ has: notice })).toBeFocused();
  const cancelled = page.locator("[data-cancelled]");
  await expect(cancelled.getByRole("button", { name: /רונית שגב/ })).toBeHidden();
  await cancelled.locator("summary").click();
  await expect(cancelled.getByRole("button", { name: /רונית שגב/ })).toBeVisible();
  expect(await freeFor(noa, later)).toContain(start);

  // The block reads right on "צוות" too, by the diary's words, and is taken away here.
  await page.goto(`${path}/staff`);
  await page
    .getByRole("group", { name: d("pickerLabel"), exact: true })
    .getByRole("button", { name: /^מאיה/ })
    .click();
  await expect(page.locator("[data-time-off] [data-entry]")).toContainText("17:00 עד 18:30");
  await page.goto(path);
  const off = page.locator("[data-time-off]");
  await off.getByRole("button").click();
  await expect.soft(dialog.getByRole("heading")).toHaveText(d("block.removeTitle"));
  await button(dialog, d("timeOff.removeConfirm")).click();
  await expect(off).toHaveCount(0);
  await expect.soft(page.getByRole("main")).toContainText(d("results.unblocked"));
  await expect(grid.locator('[data-busy="blocked"]')).toHaveCount(0);

  // Google, with appointments of our diary still ahead: they stay to read, and nothing is offered (T354).
  await expect(button(page, d("day.block"))).toBeVisible();
  setDiaryMode(id, "google");
  await page.reload();
  await expect(page.locator('[data-locked="before"]')).toContainText(d("day.before"));
  await expect(button(page, d("day.add"))).toHaveCount(0);
  await expect(button(page, d("day.block"))).toHaveCount(0);
  await expect(entry).toHaveCount(0);
});

test("יומן: what the customer changed is marked, until the desk moves it", async ({ page }) => {
  await page.goto("/sign-up");
  await signUp(page, emailOf("diarymark"));
  await expect(page).toHaveURL(`${webUrl}/businesses`);
  const { id } = await callApi<{ id: string }>(page, "POST", "/v1/businesses", {
    name: `סטודיו שינויים ${runTag()}`,
    time_zone: ZONE,
    category: "hair_salon",
  });
  const api = `/v1/businesses/${id}`;
  const path = `/businesses/${id}/diary?day=${later}`;
  setDiaryMode(id, "own");
  const cut = (
    await callApi<{ id: string }>(page, "POST", `${api}/brain/services`, {
      name: "תספורת",
      duration_minutes: 60,
    })
  ).id;
  const person = async (name: string) =>
    (
      await callApi<{ id: string }>(page, "POST", `${api}/diary/staff`, {
        name,
        service_ids: [cut],
        hours: [0, 1, 2, 3, 4, 5, 6].map((weekday) => ({
          weekday,
          starts_at: "09:00",
          ends_at: "17:00",
        })),
      })
    ).id;
  const [noa, shiran] = [await person("נועה"), await person("שירן")];
  const book = (staff: string, clock: string, customer: string) =>
    callApi<Appointment>(page, "POST", `${api}/diary/appointments`, {
      request_key: crypto.randomUUID(),
      staff_id: staff,
      service_id: cut,
      starts_at: at(later, clock),
      customer_name: customer,
      phone: "050-555-0142",
    });
  const moved = await book(noa, "10:00", "דנה לוי");
  const cancelled = await book(shiran, "11:00", "יעל ברק");
  await book(noa, "14:00", "עומר דיין");
  // Only the receptionist's own write sets these (her tests are the integration ones); here the rows are edited.
  const uuid = /^[0-9a-f-]{36}$/;
  for (const value of [id, moved.id, cancelled.id]) expect(value).toMatch(uuid);
  runBusinessSql(
    "update public.diary_appointments set by_receptionist = true, customer_change = 'moved' " +
      `where business_id = '${id}' and id = '${moved.id}';` +
      "update public.diary_appointments set by_receptionist = true, status = 'cancelled', " +
      `customer_change = 'cancelled' where business_id = '${id}' and id = '${cancelled.id}';`,
  );

  const grid = page.locator("[data-grid]");
  const dialog = page.getByRole("dialog");
  const closedList = page.locator("[data-cancelled]");
  const dana = grid.getByRole("button", { name: /^דנה לוי/ });
  const open = async () => {
    await closedList.locator("summary").click();
    await expect(closedList).toContainText(d("day.cancelledByCustomer"));
  };

  await page.goto(path);
  await expect(dana).toHaveAccessibleName(new RegExp(d("day.movedByCustomer")));
  await open();
  await look(page, "customer-day");
  await dana.click();
  await expect(dialog).toContainText(d("appointment.customerMoved"));
  await look(page, "customer-moved", false);
  await button(dialog, d("appointment.close")).click();
  await closedList.getByRole("button", { name: /יעל ברק/ }).click();
  await expect(dialog).toContainText(d("appointment.customerCancelled"));
  await look(page, "customer-cancelled", false);
  await button(dialog, d("appointment.close")).click();

  await page.goto(`/en${path}`);
  await closedList.locator("summary").click();
  await expect(closedList).toContainText(en.Diary.day.cancelledByCustomer);
  await expect(dana).toHaveAccessibleName(new RegExp(en.Diary.day.movedByCustomer));
  await shot(page, "diary-customer-day-en-1280");
  await dana.click();
  await expect(dialog).toContainText(en.Diary.appointment.customerMoved);
  await shot(page, "diary-customer-moved-en-1280", false);

  // At the desk: a time that overlaps its own is offered, the one it stands at is not, and the mark goes.
  await page.goto(path);
  await dana.click();
  await button(dialog, d("appointment.move")).click();
  const times = dialog.locator("[data-times]");
  const time = (clock: string) => times.getByRole("radio", { name: clock, exact: true });
  await expect(time("10:30")).toBeVisible();
  await expect(time("10:00")).toHaveCount(0);
  await time("10:30").check();
  await button(dialog, d("appointment.next")).click();
  await button(dialog, d("appointment.confirm")).click();
  await expect(dialog).toBeHidden();
  await page.reload();
  await expect(grid.getByRole("button", { name: /^דנה לוי, 10:30/ })).toBeVisible();
  await expect(dana).not.toHaveAccessibleName(new RegExp(d("day.movedByCustomer")));
  await dana.click();
  await expect(dialog).not.toContainText(d("appointment.customerMoved"));
  await button(dialog, d("appointment.close")).click();
  await look(page, "after-desk-move");

  // A crowded day: the columns are at their narrowest, and the short slots have one line. The name is whole in each,
  // whatever follows it, and the mark is still said.
  const others: string[] = [];
  for (const name of ["מאיה", "טל", "רוני", "שקד"]) others.push(await person(name));
  const marked: string[] = [];
  const short = async (staff: string, clock: string, customer: string, minutes: number) => {
    const made = await callApi<Appointment>(page, "POST", `${api}/diary/appointments`, {
      request_key: crypto.randomUUID(),
      staff_id: staff,
      service_id: cut,
      starts_at: at(later, clock),
      customer_name: customer,
      phone: "050-555-0142",
      duration_minutes: minutes,
    });
    expect(made.id).toMatch(uuid);
    marked.push(made.id);
  };
  await short(others[0]!, "10:00", "שני עמר", 15);
  await short(others[1]!, "10:00", "מורן אלון", 30);
  await short(others[2]!, "10:00", "ליאור טל", 45);
  await short(others[3]!, "10:00", "אביגיל רוזנברג", 60);
  runBusinessSql(
    "update public.diary_appointments set by_receptionist = true, customer_change = 'moved' " +
      `where business_id = '${id}' and id in ('${marked.join("','")}');`,
  );
  await page.reload();
  const width = await grid
    .locator("[data-column]")
    .first()
    .evaluate((column) => column.getBoundingClientRect().width);
  expect(Math.round(width), "the narrowest column").toBeLessThanOrEqual(161);
  for (const customer of ["שני עמר", "מורן אלון", "ליאור טל", "אביגיל רוזנברג"]) {
    const one = grid.getByRole("button", { name: new RegExp(`^${customer}`) });
    await expect(one).toHaveAccessibleName(new RegExp(d("day.movedByCustomer")));
    const whole = await one
      .locator("bdi")
      .first()
      .evaluate((name) => {
        const [box, inside] = [name.closest("button")!, name.parentElement!];
        const [n, b] = [name.getBoundingClientRect(), box.getBoundingClientRect()];
        return (
          inside.scrollWidth <= inside.clientWidth &&
          n.left >= b.left &&
          n.right <= b.right &&
          n.top >= b.top &&
          n.bottom <= b.bottom
        );
      });
    expect(whole, `${customer} is whole inside the entry`).toBe(true);
  }
  await shot(page, "diary-customer-narrow-he-1280");
});

// Her own write of these records is the integration tests'; here they are added to a chat that was answered.
test("שיחות: says that the customer moved and cancelled an appointment", async ({ page }) => {
  const id = await newBusiness(page, "diarychat");
  const api = `/v1/businesses/${id}`;
  await callApi(page, "POST", `${api}/brain/services`, {
    name: "תספורת אישה",
    price_kind: "fixed",
    price_amount: 120,
    duration_minutes: 45,
  });
  await completeCriticalFacts(page, id);
  await publishDraft(page, id);
  const account = connectWhatsapp(id);
  const url = `${webUrl}/businesses/${id}/conversations`;
  const rows = page.getByRole("list", { name: he("Conversations.list.label") }).getByRole("link");
  const transcript = page.getByRole("region", { name: he("Conversations.detail.transcript") });
  const customer = { id: "IL.1000000000003", phone: "972501234567" };
  const writes = async (text: string, nonce: string, turns: number) => {
    customerWrites(account, customer, text, nonce);
    await expect(async () => {
      await page.goto(url);
      await rows.first().click({ timeout: 2_000 });
      // Each turn is answered before the next message.
      await expect(transcript.locator('[data-entry="turn"]')).toHaveCount(turns, {
        timeout: 2_000,
      });
      await expect(transcript).not.toContainText(he("Conversations.chat.running"), {
        timeout: 2_000,
      });
    }).toPass({ timeout: 90_000, intervals: [1_000, 2_000, 3_000] });
  };
  await writes("אפשר להעביר את התור?", "one", 1);
  await writes("ולבטל את התור של הבת שלי", "two", 2);
  expect(id).toMatch(/^[0-9a-f-]{36}$/);
  const action = (turn: number, result: string) =>
    "insert into public.conversation_events (business_id, conversation_id, seq, turn, kind, payload) " +
    `select business_id, conversation_id, max(seq) + 1, ${turn}, 'action', ` +
    `jsonb_build_object('tool', 'change_booking', 'version', 1, 'result', '${result}', ` +
    "'result_id', gen_random_uuid(), 'repeat', false) from public.conversation_events " +
    `where business_id = '${id}' group by business_id, conversation_id;`;
  runBusinessSql(action(1, "moved") + action(2, "cancelled"));

  await page.reload();
  for (const result of ["moved", "cancelled"]) {
    await expect(transcript).toContainText(he(`Playground.actions.${result}`));
    await expect(transcript).toContainText(he(`Playground.actions.status.${result}`));
  }
  await expect(transcript).not.toContainText(he("Playground.actions.other"));
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await noSidewaysScroll(page);
    await shot(page, `conversations-customer-changes-he-${width}`);
  }
});
