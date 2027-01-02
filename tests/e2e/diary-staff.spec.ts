import { expect, test, type Locator, type Page } from "@playwright/test";
import { runTag, setDiaryMode } from "./support/admin-sql";
import { callApi } from "./support/api";
import { newBusiness } from "./support/details";
import { he } from "./support/messages";
import { webDownUrl, webUrl } from "./support/ports";
import { shot } from "./support/shots";

// T348, "צוות" in a real browser with the real API: three people with their days, breaks and treatments (and they are
// there after a reload), a day off for one and for everyone with its review before the save, and making a person with
// appointments inactive and active again. The appointments are made through the API (the diary's own screen is T349).
// Screenshots go to `E2E_SHOTS` (`E2E_SHOTS=tasks/evidence/T348 make e2e E2E_ARGS='diary-staff.spec.ts'`).

test.setTimeout(150_000);

const d = (key: string, values?: Record<string, string>) => he(`Diary.${key}`, values);
const weekday = (day: number) =>
  new Intl.DateTimeFormat("he", { weekday: "long", timeZone: "UTC" }).format(
    new Date(Date.UTC(2023, 0, 1 + day)),
  );
// A date `days` from now, as the date field takes it. Far enough from midnight for any zone's "today".
const dayFromNow = (days: number) =>
  new Date(Date.now() + days * 86_400_000).toISOString().slice(0, 10);

type Person = {
  id: string;
  name: string;
  is_active: boolean;
  service_ids: string[];
  hours: { weekday: number; starts_at: string; ends_at: string }[];
};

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
    await shot(page, `staff-${name}-he-${width}`, fullPage);
  }
  await page.setViewportSize({ width: 1280, height: 900 });
}

const button = (scope: Page | Locator, name: string) =>
  scope.getByRole("button", { name, exact: true });

// Fills one day of the open form: the checkbox, the hours and, when given, the break.
async function setDay(page: Page, day: number, times: string[]) {
  const row = page.getByRole("group", { name: weekday(day), exact: true });
  await row.getByRole("checkbox").check();
  const labels = ["from", "to", "breakFrom", "breakTo"];
  for (const [i, time] of times.entries()) {
    await row.getByLabel(d(`form.${labels[i]}`), { exact: true }).fill(time);
  }
}

// Adds one person through the screen; the form is open. Enter in the name field saves (keyboard).
async function addPerson(page: Page, name: string, treatments: string[], days: number[]) {
  await page.getByLabel(d("form.name"), { exact: true }).fill(name);
  for (const treatment of treatments) {
    await page.getByRole("checkbox", { name: new RegExp(`^${treatment}`) }).check();
  }
  for (const day of days) await setDay(page, day, ["09:00", "17:00", "12:30", "13:00"]);
  await page.getByLabel(d("form.name"), { exact: true }).press("Enter");
  const heading = page.getByRole("heading", { level: 2, name, exact: true });
  // Saved: the person is chosen, and the focus is on their name.
  await expect(heading).toBeFocused();
}

test("צוות: three people with hours, breaks and days off; inactive and active again", async ({
  page,
}) => {
  const id = await newBusiness(page, "diarystaff");
  const api = `/v1/businesses/${id}`;
  const path = `/businesses/${id}/diary/staff`;
  const service = async (name: string, minutes: number | null) =>
    (
      await callApi<{ id: string }>(page, "POST", `${api}/brain/services`, {
        name,
        duration_minutes: minutes,
      })
    ).id;
  const cut = await service("תספורת", 30);
  await service("צבע", null);
  const staff = async () =>
    (await callApi<{ staff: Person[] }>(page, "GET", `${api}/diary/staff`)).staff;

  // Google (the default): no entry in the sidebar; the page itself opens.
  await page.goto(path);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(d("title"));
  const entry = page
    .getByRole("navigation")
    .getByRole("link", { name: he("Sidebar.staff"), exact: true });
  await expect(entry).toHaveCount(0);

  // The switch on "חיבורים" (this machine is a local setup): the entry appears, and the card leads here.
  await page.goto(`/businesses/${id}/integrations`);
  const mode = page.locator("[data-diary-mode]");
  // A switch whose call is lost says so in the same card, under the button, which gets the focus back.
  await page.route(/\/integrations$/, (route) =>
    route.request().method() === "POST" ? route.abort() : route.continue(),
  );
  await button(mode, d("mode.toOwn")).click();
  const ours = page.locator("[data-own-diary]");
  await expect(ours.getByRole("alert")).toHaveText(d("results.unavailable"));
  await expect(button(ours, d("mode.toOwn"))).toBeFocused();
  await page.unroute(/\/integrations$/);
  // The switch is refused while nobody is in our diary (T354).
  await button(mode, d("mode.toOwn")).click();
  await expect(ours.getByRole("alert")).toHaveText(d("results.error"));
  await expect(mode).toHaveAttribute("data-diary-mode", "google");
  setDiaryMode(id, "own");
  await page.reload();
  await expect(mode).toHaveAttribute("data-diary-mode", "own");
  await expect(entry).toBeVisible();
  await mode.getByRole("link", { name: d("mode.staff"), exact: true }).click();
  await page.waitForURL(`${webUrl}${path}`);
  await expect(entry).toHaveAttribute("aria-current", "page");
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  await expect(page.getByText(d("emptyTitle"))).toBeVisible();
  await look(page, "empty");

  // The first one on a phone, with a mistake first: a day with no times says so there and takes the focus.
  await page.setViewportSize({ width: 390, height: 844 });
  await button(page, d("add")).click();
  await page.getByLabel(d("form.name"), { exact: true }).fill("נועה");
  await setDay(page, 0, []);
  await button(page, d("form.save")).click();
  const sunday = page.getByRole("group", { name: weekday(0), exact: true });
  await expect(sunday).toContainText(d("form.problems.timesRequired"));
  await expect(sunday.getByLabel(d("form.from"), { exact: true })).toBeFocused();
  await noSidewaysScroll(page);
  await addPerson(page, "נועה", ["תספורת", "צבע"], [0, 1]);
  await noSidewaysScroll(page);
  await page.setViewportSize({ width: 1280, height: 900 });
  await button(page, d("add")).click();
  await addPerson(page, "שירן", ["תספורת"], [2]);
  await button(page, d("add")).click();
  await addPerson(page, "מאיה", ["צבע"], [4]);

  await page.reload();
  const picker = page.getByRole("group", { name: d("pickerLabel"), exact: true });
  await expect(picker.getByRole("button")).toHaveCount(3);
  await picker.getByRole("button", { name: /^נועה/ }).click();
  const row = (day: number) => page.locator(`tr[data-weekday="${day}"]`);
  await expect(row(0)).toContainText("09:00–17:00");
  await expect(row(0)).toContainText("12:30–13:00");
  await expect(row(2)).toContainText(d("hours.off"));
  await expect(page.locator("[data-treatments]")).toContainText(d("treatments.noLength"));
  const noa = (await staff()).find((one) => one.name === "נועה")!;
  expect(noa.hours).toHaveLength(4);
  expect(noa.service_ids).toHaveLength(2);

  // Editing shows what is stored. Cancel gives the focus back to the button.
  await button(page, d("person.edit")).click();
  await expect(sunday.getByLabel(d("form.breakTo"), { exact: true })).toHaveValue("13:00");
  await look(page, "edit");
  await button(page, d("form.cancel")).click();
  await expect(button(page, d("person.edit"))).toBeFocused();

  // No answer (the stub's 503): what was typed stays, and it is said that it may or may not have been saved.
  await page.goto(`${webDownUrl}${path}`);
  await button(page, d("add")).click();
  await page.getByLabel(d("form.name"), { exact: true }).fill("טל");
  await button(page, d("form.save")).click();
  await expect(page.getByRole("alert").filter({ hasText: d("results.unavailable") })).toBeVisible();
  await expect(page.getByText(d("form.kept"))).toBeVisible();
  await expect(page.getByLabel(d("form.name"), { exact: true })).toHaveValue("טל");
  await page.goto(`${webUrl}${path}`);

  // Two appointments on one day, one with Noa and one with Shiran.
  const day = dayFromNow(10);
  const shiran = (await staff()).find((one) => one.name === "שירן")!;
  for (const [person, customer, hour] of [
    [noa.id, `לקוחה א ${runTag()}`, "09"],
    [shiran.id, `לקוחה ב ${runTag()}`, "10"],
  ]) {
    await callApi(page, "POST", `${api}/diary/appointments`, {
      request_key: crypto.randomUUID(),
      staff_id: person,
      service_id: cut,
      starts_at: `${day}T${hour}:00:00Z`,
      customer_name: customer,
      phone: "050-0000000",
      outside_rules: true,
    });
  }
  const around = `from=${dayFromNow(1)}T00:00:00Z&to=${dayFromNow(30)}T00:00:00Z`;
  const appointments = async () =>
    (await callApi<{ appointments: object[] }>(page, "GET", `${api}/diary/appointments?${around}`))
      .appointments;
  const timeOff = async () =>
    (await callApi<{ time_off: object[] }>(page, "GET", `${api}/diary/time-off?${around}`))
      .time_off;
  const before = await appointments();
  await page.reload();
  await picker.getByRole("button", { name: /^נועה/ }).click();

  // A day off, by keyboard. Escape closes and gives the focus back.
  const card = page.locator("[data-time-off]");
  const add = button(card, d("timeOff.add"));
  const dialog = page.getByRole("dialog");
  await add.press("Enter");
  await expect(dialog).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(add).toBeFocused();

  const fill = async () => {
    await dialog.getByLabel(d("timeOff.first"), { exact: true }).fill(day);
    await dialog.getByLabel(d("timeOff.last"), { exact: true }).fill(day);
    await button(dialog, d("timeOff.next")).click();
  };
  await add.click();
  await fill();
  await expect(dialog).toContainText(`לקוחה א ${runTag()}`);
  await expect(dialog).not.toContainText(`לקוחה ב ${runTag()}`);
  await expect(dialog).toContainText(d("timeOff.stay"));
  expect(await timeOff(), "nothing is saved by the review").toHaveLength(0);
  await look(page, "time-off-review", false);
  await button(dialog, d("timeOff.save")).click();
  await expect(dialog).toBeHidden();
  await expect(card.locator("[data-added]")).toContainText(`לקוחה א ${runTag()}`);
  await expect(card.locator("[data-entry]")).toHaveCount(1);
  await expect(add).toBeFocused();

  // For everyone: both appointments, each with whose it is; it shows on every person, marked.
  await add.click();
  await dialog.getByLabel(d("timeOff.everyone"), { exact: true }).check();
  await fill();
  await expect(dialog.locator("[data-affected] li")).toHaveCount(2);
  await expect(dialog).toContainText("שירן");
  await button(dialog, d("timeOff.save")).click();
  await expect(dialog).toBeHidden();
  await expect(card.locator("[data-entry]")).toHaveCount(2);
  await look(page, "list");

  // Removing asks first, and "removed" does not stand under the older "saved". The person's own one goes.
  await card
    .locator("[data-entry]")
    .filter({ hasNotText: d("timeOff.everyone") })
    .getByRole("button")
    .click();
  await button(dialog, d("timeOff.removeConfirm")).click();
  await expect(card.locator('[data-result="removed"]')).toBeVisible();
  await expect(card.locator("[data-added]")).toHaveCount(0);
  await expect(card.locator("[data-entry]")).toHaveCount(1);
  await picker.getByRole("button", { name: /^מאיה/ }).click();
  await expect(card.locator("[data-entry]")).toHaveCount(1);
  await expect(card.locator("[data-entry]")).toContainText(d("timeOff.everyone"));
  expect(await appointments(), "no appointment moved").toEqual(before);

  // The focus goes to the card's heading, as the button that opened the question is gone.
  await card.locator("[data-entry] button").click();
  await button(dialog, d("timeOff.removeConfirm")).click();
  await expect(card.locator("[data-entry]")).toHaveCount(0);
  await expect(card.getByRole("heading", { level: 3 })).toBeFocused();

  // Inactive asks first and says how many appointments stay; the person, their hours and appointments remain.
  await picker.getByRole("button", { name: /^נועה/ }).click();
  const off = button(page, d("person.deactivate"));
  await off.click();
  await expect(dialog).toContainText("תור קרוב אחד נשאר ביומן");
  await button(dialog, d("inactiveDialog.confirm")).click();
  await expect(dialog).toBeHidden();
  const on = button(page, d("person.activate"));
  await expect(on).toBeFocused();
  await expect(picker.getByRole("button")).toHaveCount(3);
  await expect(picker.getByRole("button").last()).toContainText("נועה");
  await expect(picker.getByRole("button").last()).toContainText(d("inactive"));
  await expect(row(0)).toContainText("09:00–17:00");
  expect((await staff()).find((one) => one.id === noa.id)).toMatchObject({
    is_active: false,
    hours: noa.hours,
    service_ids: noa.service_ids,
  });
  expect(await appointments()).toEqual(before);
  await on.click();
  await expect(off).toBeVisible();
  expect((await staff()).find((one) => one.id === noa.id)!.is_active).toBe(true);
});
