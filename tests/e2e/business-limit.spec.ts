import { expect, test } from "@playwright/test";
import { chooseCategory, signUp } from "./support/auth";
import { businessCountOf, emailOf, giveBusinesses, runTag } from "./support/admin-sql";
import { en, he } from "./support/messages";
import { webUrl } from "./support/ports";

// T051: an account that already has the most businesses (10) meets the API's 409 `business_limit_reached` on the create
// form. The line is the form's own (`CreateBusiness.errorLimit`), in the language of the page; the person stays on
// /businesses/new and what she typed stays. The ten are given by SQL, as the other specs seed what has no route.
test("business limit: the 11th is refused on the form, in Hebrew and in English, and nothing is made", async ({
  page,
}) => {
  const email = emailOf("limit");
  const name = `Limit ${runTag()}`; // test data
  const zone = "Europe/London"; // not the preselected zone

  await page.goto(`${webUrl}/sign-up?next=/businesses/new`);
  await signUp(page, email);
  await expect(page).toHaveURL(`${webUrl}/businesses/new`);
  giveBusinesses(email, 10);
  expect(businessCountOf(email)).toBe(10);

  await page.getByLabel(he("CreateBusiness.nameLabel")).fill(name);
  await page.getByRole("button", { name: he("CreateBusiness.timeZoneOther") }).click();
  await page.getByLabel(he("CreateBusiness.timeZoneLabel")).selectOption(zone);
  await chooseCategory(page, "nail_studio");
  await page.getByRole("button", { name: he("CreateBusiness.submit") }).click();

  await expect(
    page.getByRole("alert").filter({ hasText: he("CreateBusiness.errorLimit") }),
  ).toBeVisible();
  await expect(page).toHaveURL(`${webUrl}/businesses/new`);
  await expect(page.getByLabel(he("CreateBusiness.nameLabel"))).toHaveValue(name);
  await expect(page.getByLabel(he("CreateBusiness.timeZoneLabel"))).toHaveValue(zone);
  await expect(page.getByRole("radio", { name: he("Categories.nail_studio") })).toBeChecked();
  expect(businessCountOf(email)).toBe(10);

  // The same account on the English page: the English line, again no business.
  await page.goto(`${webUrl}/en/businesses/new`);
  await page.getByLabel(en("CreateBusiness.nameLabel")).fill(name);
  await page.getByText(en("Categories.nail_studio"), { exact: true }).click();
  await page.getByRole("button", { name: en("CreateBusiness.submit") }).click();
  await expect(
    page.getByRole("alert").filter({ hasText: en("CreateBusiness.errorLimit") }),
  ).toBeVisible();
  await expect(page).toHaveURL(`${webUrl}/en/businesses/new`);
  await expect(page.getByLabel(en("CreateBusiness.nameLabel"))).toHaveValue(name);
  expect(businessCountOf(email)).toBe(10);
});
