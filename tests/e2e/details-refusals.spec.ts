import { randomUUID } from "node:crypto";
import { expect, test } from "@playwright/test";
import { callApi } from "./support/api";
import { field, form, newBusiness, saveButton } from "./support/details";
import { postFromForeignOrigin } from "./support/foreign-origin";
import { he } from "./support/messages";
import { webDownUrl, webUrl } from "./support/ports";

type Brain = {
  location: object | null;
  services: object[];
  employees: object[];
  faqs: { id: string }[];
  hours: object[];
};

// T102. What a details form does when a save is refused, repeated, or not the owner's, and deleting. One test
// because it needs one sign-up: each part has a section of its own.
test("details: refused saves keep what was typed, a repeated one counts once, and delete asks first", async ({
  page,
}) => {
  const id = await newBusiness(page, "refusals");
  const details = `${webUrl}/businesses/${id}/details`;
  const api = `/v1/businesses/${id}/brain`;
  const brain = () => callApi<Brain>(page, "GET", api);
  const main = page.locator("main");
  const alert = main.getByRole("alert");

  // A taken name: said at the name, which has the focus, and the choices are still made.
  const service = { name: "צבע", price_kind: "from", price_amount: "350", duration_minutes: 90 };
  const { id: serviceId } = await callApi<{ id: string }>(page, "POST", `${api}/services`, service);
  await page.goto(`${details}/services/new`);
  await field(page, "services.name").fill("צבע");
  await field(page, "services.priceKind").selectOption("fixed");
  await field(page, "services.priceAmount").fill("200");
  await saveButton(page).click();
  await expect(alert.filter({ hasText: form("problems.nameTaken") })).toBeVisible();
  await expect(field(page, "services.name")).toBeFocused();
  await expect(field(page, "services.name")).toHaveValue("צבע");
  await expect(field(page, "services.priceKind")).toHaveValue("fixed");
  await expect(field(page, "services.priceAmount")).toHaveValue("200");

  // Clearing the price and the duration makes them not known, and the list says so.
  await page.goto(`${details}/services/${serviceId}`);
  await field(page, "services.priceKind").selectOption("");
  await field(page, "services.duration").fill("");
  await saveButton(page).click();
  await expect(page).toHaveURL(`${details}/services`);
  const row = main.getByRole("listitem");
  await expect(row).toHaveText(`צבע${form("services.noPrice")}`);
  expect((await brain()).services).toMatchObject([
    { name: "צבע", price_kind: null, price_amount: null, duration_minutes: null },
  ]);

  // A double click on a list with no unique key adds one person.
  await page.goto(`${details}/staff/new`);
  await field(page, "staff.name").fill("נועה");
  await saveButton(page).dblclick();
  await expect(page).toHaveURL(`${details}/staff`);
  await page.waitForLoadState("networkidle");
  await expect(row).toHaveCount(1);
  expect((await brain()).employees).toHaveLength(1);

  // The API fails every write: the week stays as it was chosen, the message is above the button. The
  // session is the same one, because cookies do not know a port.
  await page.goto(`${webDownUrl}/businesses/${id}/details/hours`);
  const sunday = main.getByRole("group", { name: "יום ראשון" });
  const saturday = main.getByRole("group", { name: "יום שבת" });
  await sunday.getByRole("combobox").selectOption("open");
  await sunday.getByLabel(form("day.opensAt")).fill("09:00");
  await sunday.getByLabel(form("day.closesAt")).fill("18:00");
  await saturday.getByRole("combobox").selectOption("closed");
  await saveButton(page).click();
  await expect(alert.filter({ hasText: form("problems.unavailable") })).toBeVisible();
  await expect(saveButton(page)).toBeFocused();
  await expect(sunday.getByRole("combobox")).toHaveValue("open");
  await expect(sunday.getByLabel(form("day.opensAt"))).toHaveValue("09:00");
  await expect(sunday.getByLabel(form("day.closesAt"))).toHaveValue("18:00");
  await expect(saturday.getByRole("combobox")).toHaveValue("closed");
  expect((await brain()).hours).toEqual([]);

  // Leaving and going Back: the browser puts the choices back, and the hours show with them. An open day with
  // no times is then refused at that day, which is the second one sent and the third of the week.
  await page.goto(`${details}/hours`);
  const tuesday = main.getByRole("group", { name: "יום שלישי" });
  const opens = tuesday.getByLabel(form("day.opensAt"));
  await sunday.getByRole("combobox").selectOption("closed");
  await tuesday.getByRole("combobox").selectOption("open");
  await main.getByRole("link", { name: he("Details.title") }).click();
  await expect(page).toHaveURL(`${details}?view=facts&section=hours`);
  await page.goBack();
  await expect(tuesday.getByRole("combobox")).toHaveValue("open");
  await expect(opens).toBeVisible();
  await saveButton(page).click();
  await expect(tuesday.getByRole("alert").filter({ hasText: /./ })).toHaveText([
    form("problems.timesMissing"),
  ]);
  await expect(opens).toBeFocused();
  await opens.fill("09:00");
  await tuesday.getByLabel(form("day.closesAt")).fill("18:00");

  // With no network the form stays, with what was typed. Back on the network it is saved.
  await page.context().setOffline(true);
  await saveButton(page).click();
  await expect(alert.filter({ hasText: form("problems.unavailable") })).toBeVisible();
  await expect(opens).toHaveValue("09:00");
  await page.context().setOffline(false);
  await saveButton(page).click();
  await expect(main.getByRole("status")).toHaveText(form("saved"));

  // A special date, closed unless it is said to be open, is added after the week.
  await page.goto(`${details}/hours/new`);
  await field(page, "dates.date").fill("2027-04-21");
  await saveButton(page).click();
  await expect(page).toHaveURL(`${details}/hours`);
  await expect(row).toHaveText(new RegExp(`21 באפריל 2027.*${form("day.closed")}`));
  expect((await brain()).hours).toMatchObject([
    { weekday: 0, is_closed: true },
    { weekday: 2, opens_at: "09:00", closes_at: "18:00" },
    { on_date: "2027-04-21", is_closed: true },
  ]);

  // The real form posted from another site is refused before the action runs; from here it is taken.
  const contact = `${details}/contact`;
  await page.goto(contact);
  await field(page, "contact.city").fill("חולון");
  const refused = await postFromForeignOrigin(page, contact);
  await saveButton(page).click();
  await expect.poll(() => refused).toEqual([500]);
  expect((await brain()).location).toBeNull();
  await page.unroute(contact);
  await page.goto(contact);
  await field(page, "contact.city").fill("חולון");
  await saveButton(page).click();
  await expect(main.getByRole("status")).toHaveText(form("saved"));
  expect((await brain()).location).toMatchObject({ city: "חולון" });

  // Undoing that save (T201). Somebody else changed it meanwhile: refused, said, and what was typed since stays.
  const undo = main.getByRole("button", { name: he("Undo.submit") });
  const said = page.locator(":focus");
  await callApi(page, "PUT", `${api}/location`, { city: "בת ים" });
  await field(page, "contact.street").fill("סוקולוב 10");
  await undo.click();
  await expect(said).toHaveText(he("Undo.problems.changed_again"));
  await expect(undo).toHaveCount(0);
  await expect(field(page, "contact.street")).toHaveValue("סוקולוב 10");
  // A save of its own can be undone here, and the form then has what is stored.
  await saveButton(page).click();
  await expect(main.getByRole("status")).toHaveText(form("saved"));
  await undo.click();
  await expect(said).toHaveText(he("Undo.done"));
  await expect(field(page, "contact.city")).toHaveValue("בת ים");
  await expect(field(page, "contact.street")).toHaveValue("");
  expect((await brain()).location).toMatchObject({ city: "בת ים", street: null });

  // Delete, by keyboard only: the first Enter asks, the second deletes. One that somebody else has deleted
  // ends at the list too.
  const ids: string[] = [];
  for (const question of ["א?", "ב?", "ג?"]) {
    const faq = await callApi<{ id: string }>(page, "POST", `${api}/faqs`, {
      question,
      answer: "כן",
    });
    ids.push(faq.id);
  }
  const confirm = main.getByRole("button", { name: form("delete.confirm") });
  for (const [index, goneAlready] of [false, true].entries()) {
    await page.goto(`${details}/faqs/${ids[index]}`);
    await expect(confirm).toBeHidden();
    await saveButton(page).focus();
    await page.keyboard.press("Tab");
    await page.keyboard.press("Enter");
    await expect(confirm).toBeVisible();
    if (goneAlready) await callApi(page, "DELETE", `${api}/faqs/${ids[index]}`);
    await page.keyboard.press("Tab");
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(`${details}/faqs`);
    await expect(row).toHaveCount(2 - index);
    if (goneAlready) continue;
    // What this delete took can come back, the same entry; then it is deleted again.
    await expect(said).toContainText(he("Undo.deleted"));
    await page.keyboard.press("Tab");
    await page.keyboard.press("Enter");
    await expect(said).toHaveText(he("Undo.done"));
    await expect(row).toHaveCount(3);
    expect((await brain()).faqs.map((faq) => faq.id)).toContain(ids[index]);
    await callApi(page, "DELETE", `${api}/faqs/${ids[index]}`);
  }
  expect((await brain()).faqs.map((faq) => faq.id)).toEqual([ids[2]]);

  // Addresses with nothing behind them, in a business that is there.
  for (const path of ["nope", "contact/new", "services/x", `services/${randomUUID()}`]) {
    const response = await page.goto(`${details}/${path}`);
    expect(response?.status(), path).toBe(404);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(he("NotFound.title"));
  }
});
