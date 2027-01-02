import { expect, test, type Locator, type Page } from "@playwright/test";
import { addDays, instantAt, localDay } from "../../apps/web/src/business/diary-time";
import { rangeOf } from "../../apps/web/src/business/diary-waitlist";
import { emailOf, runTag, setDiaryMode } from "./support/admin-sql";
import { callApi } from "./support/api";
import { signUp } from "./support/auth";
import { en, he } from "./support/messages";
import { webUrl } from "./support/ports";
import { completeCriticalFacts, publishDraft, setHandoff } from "./support/publish";
import { shot } from "./support/shots";

// T394, the waiting list in a real browser with the real API: the switch, adding by hand (both kinds, a replaced request,
// refusals at their fields), somebody cancels and the match shows in "יומן", on "סקירה" and in the list, "התקשרתי" and its
// undo, a move and a booking from the row, a time that was taken meanwhile, and the same row saved from two tabs.
// `E2E_SHOTS=tasks/evidence/T394 make e2e E2E_ARGS='--trace off diary-waitlist.spec.ts'`.

test.setTimeout(180_000);

const ZONE = "Asia/Jerusalem";
const today = localDay(new Date(), ZONE);
const day = (ahead: number) => addDays(today, ahead);
const at = (date: string, clock: string) => instantAt(date, clock, ZONE).toISOString();
const w = (key: string, values?: Record<string, string>) => he(`Diary.waitlist.${key}`, values);
const d = (key: string, values?: Record<string, string>) => he(`Diary.${key}`, values);

const button = (scope: Page | Locator, name: string) =>
  scope.getByRole("button", { name, exact: true });
// A button of a customer's row: her name is part of what it is called.
const press = (page: Page, customer: string, key: string) =>
  button(row(page, customer), w("rowLabel", { press: w(key), name: customer }));
const row = (page: Page, customer: string) => page.locator(`li[data-row="${customer}"]`);

async function noSidewaysScroll(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, "the page does not scroll sideways").toBe(0);
}

// `fullPage` false for a dialog: its scrim covers the window, not the whole page.
async function look(page: Page, name: string, fullPage = true) {
  for (const width of [390, 768, 1024, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await noSidewaysScroll(page);
    await shot(page, `built-${name}-${width}`, fullPage);
  }
}

test("רשימת המתנה: add, somebody cancels, the match, and booking from the row", async ({
  page,
  context,
}) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/sign-up");
  await signUp(page, emailOf("waitlist"));
  await expect(page).toHaveURL(`${webUrl}/businesses`);
  const { id } = await callApi<{ id: string }>(page, "POST", "/v1/businesses", {
    name: `סטודיו המתנה ${runTag()}`,
    time_zone: ZONE,
    category: "hair_salon",
  });
  const api = `/v1/businesses/${id}`;
  const root = `/businesses/${id}`;
  const list = `${root}/diary/waitlist`;
  setDiaryMode(id, "own");
  const service = async (name: string) =>
    (
      await callApi<{ id: string }>(page, "POST", `${api}/brain/services`, {
        name,
        price_kind: "fixed",
        price_amount: 120,
        duration_minutes: 60,
      })
    ).id;
  const [cut, dye] = [await service("תספורת אישה"), await service("צבע")];
  // Noa does both and works one hour a day, which the test fills; the other treatment has nobody else.
  const noa = (
    await callApi<{ id: string }>(page, "POST", `${api}/diary/staff`, {
      name: "נועה",
      service_ids: [cut, dye],
      hours: [0, 1, 2, 3, 4, 5, 6].map((weekday) => ({
        weekday,
        starts_at: "17:00",
        ends_at: "18:00",
      })),
    })
  ).id;
  const book = (date: string, customer: string, phone: string, treatment = cut) =>
    callApi<{ id: string }>(page, "POST", `${api}/diary/appointments`, {
      request_key: crypto.randomUUID(),
      staff_id: noa,
      service_id: treatment,
      starts_at: at(date, "17:00"),
      customer_name: customer,
      phone,
    });
  // Every day of the month is full. Tal's own is in five days.
  const held: string[] = [];
  for (let ahead = 1; ahead <= 30; ahead += 1) {
    const [name, phone] = ahead === 5 ? ["טל רוזן", "054-555-0163"] : ["תפוס", "050-555-0199"];
    held[ahead] = (await book(day(ahead), name!, phone!)).id;
  }
  await callApi(page, "POST", `${api}/diary/time-off`, {
    staff_id: null,
    starts_at: at(today, "00:00"),
    ends_at: at(day(1), "00:00"),
  });
  const cancel = (ahead: number) =>
    callApi(page, "POST", `${api}/diary/appointments/${held[ahead]}/cancel`);

  await completeCriticalFacts(page, id);
  await setHandoff(page, id, true);
  await publishDraft(page, id);

  // Off at first: no button in the diary, and the list says where it is turned on.
  await page.goto(`${root}/diary`);
  await expect(button(page, d("day.add"))).toBeVisible();
  await expect(page.locator("[data-waitlist]")).toHaveCount(0);
  await page.goto(list);
  await expect(page.locator('[data-no-list="off"]')).toContainText(w("none.off"));
  await page.getByRole("link", { name: w("none.toSettings"), exact: true }).click();
  const toggle = page.getByRole("switch", { name: w("switch.label"), exact: true });
  await expect(toggle).not.toBeChecked();
  await toggle.press("Space");
  await expect(toggle).toBeChecked();
  await expect(page.locator('[data-waitlist-switch="on"]')).toContainText(w("switch.adds"));
  await look(page, "settings-first", false);
  await button(page, d("setup.cards.without")).click();
  await expect(toggle).toBeChecked();
  await look(page, "settings", false);

  // Nobody on the list yet.
  await page.getByRole("link", { name: w("switch.open"), exact: true }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(w("title"));
  await expect(
    page
      .getByRole("navigation", { name: he("Sidebar.navLabel") })
      .getByRole("link", { name: he("Sidebar.diary"), exact: true }),
  ).toHaveAttribute("aria-current", "page");
  await look(page, "empty");

  // By hand. What is missing is said at its field, and the first one takes the focus.
  const dialog = page.getByRole("dialog");
  const field = (key: string) => dialog.getByLabel(key, { exact: true });
  const open = button(page, w("add"));
  await open.click();
  await button(dialog, w("form.save")).click();
  await expect(dialog).toContainText(w("form.problems.nameRequired"));
  await expect(field(d("new.name"))).toBeFocused();
  const fill = async (name: string, phone: string, treatment: string) => {
    await field(d("new.name")).fill(name);
    await field(d("new.phone")).fill(phone);
    await field(d("new.service")).selectOption({ label: treatment });
  };
  await fill("מיכל אדרי", "123", "תספורת אישה");
  await field(w("form.days")).check();
  await expect(button(dialog, w("form.presets.nextWeek"))).toBeVisible();
  await button(dialog, w("form.presets.nextMonth")).click();
  await expect(field(w("form.first"))).toHaveValue(today);
  await expect(field(w("form.last"))).toHaveValue(day(30));
  await expect(button(dialog, w("form.presets.nextMonth"))).toHaveAttribute("aria-pressed", "true");
  await button(dialog, w("form.presets.nextWeek")).click();
  const next = rangeOf("nextWeek", today);
  await expect(field(w("form.first"))).toHaveValue(next.first);
  await expect(field(w("form.last"))).toHaveValue(next.last);
  await look(page, "add", false);
  await button(dialog, w("form.save")).click();
  await expect(dialog).toContainText(w("form.problems.phone"));
  await expect(field(d("new.phone"))).toBeFocused();
  await field(d("new.phone")).fill("052-555-0118");
  await button(dialog, w("form.save")).click();
  await expect(dialog).toBeHidden();
  const notice = page.locator("[data-notice]");
  await expect(notice).toContainText("מיכל אדרי");
  await expect(page.locator('[data-part="waiting"]')).toContainText("מיכל אדרי");
  await expect(page.locator('[data-part="fits"]')).toContainText(w("fitsNone"));

  // The same number, written another way, for the same treatment: the new request takes its place, and it is said. A last
  // day past a month is cut, and that is said too.
  await open.click();
  await fill("מיכל אדרי", "+972 52-555-0118", "תספורת אישה");
  await field(w("form.days")).check();
  await field(w("form.first")).fill(today);
  await field(w("form.last")).fill(day(45));
  await button(dialog, w("form.save")).click();
  await expect(notice.locator("[data-replaced]")).toHaveText(w("replaced"));
  await expect(notice.locator("p")).toHaveCount(3);
  await expect(row(page, "מיכל אדרי")).toHaveCount(1);

  // Any time, with hours and weekdays; and somebody who has an appointment already.
  await open.click();
  await fill("אורית כץ", "050-555-0129", "צבע");
  await dialog.locator("[data-narrow] summary").click();
  await look(page, "add-hours", false);
  await field(w("form.from")).fill("19:00");
  await field(w("form.until")).fill("18:00");
  await button(dialog, w("form.save")).click();
  await expect(dialog).toContainText(w("form.problems.hoursOrder"));
  await field(w("form.until")).fill("20:00");
  await button(dialog, w("form.save")).click();
  await expect(dialog).toBeHidden();
  await open.click();
  await fill("טל רוזן", "054-555-0163", "תספורת אישה");
  await button(dialog, w("form.save")).click();
  await expect(dialog).toBeHidden();
  await expect(page.locator('[data-part="waiting"] li[data-row]')).toHaveCount(3);

  // Somebody cancels: with nothing else done the diary, "סקירה" and the list all say who fits. "סקירה" is drawn while
  // the count is held back, and "nothing waits" is not said before it comes.
  await cancel(2);
  let release!: () => void;
  let gate = new Promise<void>((resolve) => (release = resolve));
  const count = (url: URL) => url.pathname === `${list}/count`;
  await page.route(count, async (route) => {
    await gate;
    await route.continue();
  });
  const face = page.locator("[data-waitlist]");
  // The count moves nothing when it arrives, at any width.
  for (const width of [390, 768, 1024, 1280]) {
    gate = new Promise<void>((resolve) => (release = resolve));
    await page.setViewportSize({ width, height: 900 });
    await page.goto(`${root}/diary?day=${day(2)}`);
    const places = () =>
      Promise.all(
        [face, button(page, d("day.block")), button(page, d("day.add"))].map((one) =>
          one.boundingBox(),
        ),
      );
    await expect(face).toHaveAttribute("data-waitlist", "asking");
    const before = await places();
    release();
    await expect(face).toHaveAttribute("data-waitlist", "known");
    expect(await places()).toEqual(before);
  }
  gate = new Promise<void>((resolve) => (release = resolve));
  await expect(face).toContainText("3");
  await expect(face).toContainText("2 מתאימים עכשיו");
  await look(page, "diary");

  await page.goto(root);
  const waiting = page.locator("main section").filter({
    has: page.getByRole("heading", { name: he("Dashboard.waiting.title"), exact: true }),
  });
  await expect(waiting).toContainText(he("Dashboard.waiting.waitlistAsking"));
  await expect(waiting.getByText(he("Dashboard.waiting.none"))).toHaveCount(0);
  release();
  const line = waiting.locator("[data-waitlist-line]");
  await expect(line).toContainText("2");
  // A count, never a name.
  await expect(line).not.toContainText("מיכל");
  await page.unrouteAll({ behavior: "wait" });
  await look(page, "overview");
  await line.click();
  await expect(page).toHaveURL(`${webUrl}${list}`);

  await page.goto(list);
  const fits = page.locator('[data-part="fits"]');
  await expect(fits.locator("li[data-row]")).toHaveCount(2);
  // Tal's ends first: her own appointment is in five days.
  await expect(fits.locator("li[data-row]").first()).toContainText("טל רוזן");
  await expect(press(page, "טל רוזן", "move")).toBeVisible();
  await expect(press(page, "מיכל אדרי", "book")).toBeVisible();

  // "We phoned": the time does not count for her any more, and the undo brings it back.
  // On a small screen: a lost answer is said in the row, and a mark that worked takes the focus to the row's new place.
  await page.setViewportSize({ width: 390, height: 700 });
  const mark = press(page, "מיכל אדרי", "called");
  await page.route(`**${list}`, (route) =>
    route.request().method() === "POST" ? route.abort() : route.continue(),
  );
  await mark.click();
  const problem = row(page, "מיכל אדרי").getByRole("alert");
  await expect(problem).toHaveText(d("results.unavailable"));
  await expect(problem).toBeInViewport({ ratio: 1 });
  await page.unrouteAll({ behavior: "wait" });
  await mark.click();
  await expect(page.locator('[data-part="waiting"]')).toContainText("מיכל אדרי");
  await expect(problem).toBeEmpty();
  const said = page.getByRole("status").filter({ has: page.locator("[data-notice]") });
  await expect(said).toHaveText(w("calledNone", { name: "מיכל אדרי" }));
  const name = row(page, "מיכל אדרי").getByRole("heading");
  await expect(name).toBeFocused();
  await expect(name).toBeInViewport({ ratio: 1 });
  await shot(page, "built-called-phone", false);
  await expect(row(page, "מיכל אדרי").locator("[data-called]")).toContainText("17:00");
  await look(page, "called");
  await page.setViewportSize({ width: 390, height: 700 });
  await row(page, "מיכל אדרי")
    .getByRole("button", { name: w("undoCall") })
    .click();
  await expect(fits).toContainText("מיכל אדרי");
  await expect(said).toContainText("מיכל אדרי");
  await expect(name).toBeFocused();
  await expect(name).toBeInViewport({ ratio: 1 });
  await expect(row(page, "מיכל אדרי").locator("[data-called]")).toHaveCount(0);
  await look(page, "list");

  // English once: the list and both forms.
  await page.goto(`/en${list}`);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(en("Diary.waitlist.title"));
  await look(page, "en-list");
  for (const key of ["add", "book", "move"]) {
    await page
      .getByRole("button", { name: new RegExp(`^${en(`Diary.waitlist.${key}`)}($|:)`) })
      .click();
    await expect(dialog).toBeVisible();
    await look(page, `en-${key}`, false);
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();
  }
  await page.goto(list);

  // A move from the row, by keyboard: everything is chosen, the old time and the new one are said, and the request ends.
  await press(page, "טל רוזן", "move").press("Enter");
  await expect(dialog.locator("[data-from-waitlist]")).toHaveText(d("appointment.fromWaitlist"));
  await expect(dialog.getByRole("radio", { name: "17:00", exact: true })).toBeChecked();
  await look(page, "move", false);
  await button(dialog, d("appointment.next")).click();
  await expect(dialog.locator("[data-from-waitlist]")).toBeVisible();
  // Closed and not saved: nothing changed.
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(press(page, "טל רוזן", "move")).toBeFocused();

  // The booking form from the row, filled in; the time is taken before the save: it says so and keeps the rest.
  // On a small screen the time, which has the focus, and the button that saves are both in view.
  await page.setViewportSize({ width: 390, height: 700 });
  await press(page, "מיכל אדרי", "book").click();
  const time = dialog.getByRole("radio", { name: "17:00", exact: true });
  const save = button(dialog, d("new.saveAt", { name: "נועה", time: "17:00" }));
  await expect(time).toBeFocused();
  for (const one of [time, save, dialog.locator("[data-from-waitlist]")]) {
    await expect(one).toBeInViewport({ ratio: 1 });
  }
  await shot(page, "built-book-phone", false);
  await expect(dialog.locator("[data-from-waitlist]")).toHaveText(d("new.fromWaitlist"));
  await expect(field(d("new.name"))).toHaveValue("מיכל אדרי");
  await expect(field(d("new.date"))).toHaveValue(day(2));
  await expect(time).toBeChecked();
  await look(page, "book", false);
  const taken = await book(day(2), "מהירה", "050-555-0177");
  await save.click();
  await expect(dialog.locator("[data-problem]")).toContainText(d("problems.time_taken"));
  await expect(field(d("new.name"))).toHaveValue("מיכל אדרי");
  await button(dialog, d("new.cancel")).click();
  await expect(dialog).toBeHidden();
  await callApi(page, "POST", `${api}/diary/appointments/${taken.id}/cancel`);

  // The same row in two tabs: one appointment, and the other tab is told that the request is gone.
  await page.goto(list);
  const other = await context.newPage();
  await other.goto(list);
  const second = other.getByRole("dialog");
  await press(other, "מיכל אדרי", "book").click();
  await expect(second.getByRole("radio", { name: "17:00", exact: true })).toBeChecked();
  await press(page, "מיכל אדרי", "book").click();
  await expect(time).toBeChecked();
  await save.click();
  await expect(dialog).toBeHidden();
  await expect(notice).toContainText(w("closed"));
  await expect(notice).toContainText(d("done.notTold"));
  await expect(row(page, "מיכל אדרי")).toHaveCount(0);
  // Another day opens, so the other tab can choose a free time; its request is over all the same.
  await cancel(4);
  await second.getByLabel(d("new.date"), { exact: true }).fill(day(4));
  await second.getByRole("radio", { name: "17:00", exact: true }).check();
  await button(second, d("new.saveAt", { name: "נועה", time: "17:00" })).click();
  await expect(second.locator("[data-problem]")).toContainText(d("problems.waitlist_gone"));
  await expect(second.getByLabel(d("new.name"), { exact: true })).toHaveValue("מיכל אדרי");
  await other.close();

  // The move, for real, and to a day past the ones that she asked for: only a move that names the request ends it.
  await page.reload();
  await press(page, "טל רוזן", "move").click();
  await field(d("appointment.date")).fill(day(33));
  await time.check();
  await button(dialog, d("appointment.next")).click();
  await button(dialog, d("appointment.confirm")).click();
  await expect(dialog).toBeHidden();
  await expect(notice).toContainText("טל רוזן");
  await expect(row(page, "טל רוזן")).toHaveCount(0);

  // Removed, after a question.
  await row(page, "אורית כץ")
    .getByRole("button", { name: /אורית כץ/ })
    .click();
  await expect(dialog).toContainText(w("removeText"));
  await button(dialog, w("removeConfirm")).click();
  await expect(notice).toHaveText(w("unlisted", { name: "אורית כץ" }));
  await expect(page.getByText(w("emptyTitle"))).toBeVisible();

  // On Google there is none, and the diary is as it was.
  setDiaryMode(id, "google");
  await page.goto(list);
  await expect(page.locator('[data-no-list="google"]')).toBeVisible();
});
