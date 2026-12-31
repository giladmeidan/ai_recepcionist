import { expect, test } from "@playwright/test";
import { chooseCategory, signUp } from "./support/auth";
import { businessCountOf, emailOf, runTag } from "./support/admin-sql";
import { he } from "./support/messages";
import { webDownUrl } from "./support/ports";

// T072 QA-1. The create call is a server action, so the 503 has to come from a real server: this
// web server's API_BASE_URL is the stub that answers every /v1 call with 503. The submitted name,
// time zone and category must all come back in the form.
test("create error round trip: the API answers 503 and the form keeps everything", async ({
  page,
}) => {
  const email = emailOf("roundtrip");
  const name = `Round trip ${runTag()}`; // test data
  const zone = "Europe/London"; // not the preselected zone

  await page.goto(`${webDownUrl}/sign-up?next=/businesses/new`);
  await signUp(page, email);
  await expect(page).toHaveURL(`${webDownUrl}/businesses/new`);

  await page.getByLabel(he("CreateBusiness.nameLabel")).fill(name);
  await page.getByRole("button", { name: he("CreateBusiness.timeZoneOther") }).click();
  await page.getByLabel(he("CreateBusiness.timeZoneLabel")).selectOption(zone);
  // nail_studio is not the first category.
  await chooseCategory(page, "nail_studio");
  await page.getByRole("button", { name: he("CreateBusiness.submit") }).click();

  await expect(
    page.getByRole("alert").filter({ hasText: he("CreateBusiness.errorUnavailable") }),
  ).toBeVisible();
  await expect(page).toHaveURL(`${webDownUrl}/businesses/new`);
  await expect(page.getByLabel(he("CreateBusiness.nameLabel"))).toHaveValue(name);
  await expect(page.getByLabel(he("CreateBusiness.timeZoneLabel"))).toHaveValue(zone);
  const radios = page.getByRole("radio");
  await expect(radios).toHaveCount(5);
  for (const code of ["hair_salon", "barbershop", "beauty_salon", "other"]) {
    await expect(page.getByRole("radio", { name: he(`Categories.${code}`) })).not.toBeChecked();
  }
  await expect(page.getByRole("radio", { name: he("Categories.nail_studio") })).toBeChecked();

  // The stub took the call, so no business was made for this user. This is a belt: with the stub
  // the real API is never reached, so it says nothing about the real API's own 503 behaviour, and
  // nothing about other users or businesses (tests/tenant-isolation covers those).
  expect(businessCountOf(email)).toBe(0);
});
