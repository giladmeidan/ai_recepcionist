import { expect, test } from "@playwright/test";
import { chooseCategory, expectHebrewRtl, signUp } from "./support/auth";
import { emailOf, runTag } from "./support/admin-sql";
import { he } from "./support/messages";
import { webUrl } from "./support/ports";

const CHOSEN_ZONE = "Europe/London";
const CHOSEN_CATEGORY = "barbershop";

// The Phase 0 journey: sign up, create a business, see its dashboard in Hebrew, right to left, and
// go back to the list of businesses from the dashboard and from the create page (T073).
test("journey: sign up, create a business, see the dashboard in Hebrew RTL", async ({ page }) => {
  // The name is test data (Hebrew, so the dashboard shows Hebrew text in the RTL page), not copy.
  const name = `מספרת בדיקה ${runTag()}`;

  await page.goto("/");
  await expectHebrewRtl(page);
  await page.getByRole("link", { name: he("Home.signUp") }).click();
  await expect(page).toHaveURL(`${webUrl}/sign-up`);
  await signUp(page, emailOf("journey"));

  // The list: no locale prefix, and empty even though other runs' users exist.
  await expect(page).toHaveURL(`${webUrl}/businesses`);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(he("Businesses.title"));
  await expect(page.getByText(he("Businesses.empty"))).toBeVisible();
  await page.getByRole("link", { name: he("Businesses.createCta") }).click();

  // The create page.
  await expect(page).toHaveURL(`${webUrl}/businesses/new`);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(he("CreateBusiness.title"));
  const zone = page.getByLabel(he("CreateBusiness.timeZoneLabel"));
  await expect(zone).toHaveValue("Asia/Jerusalem");

  // Unhappy path: an empty name is refused by the server (the form is noValidate).
  await page.getByRole("button", { name: he("CreateBusiness.submit") }).click();
  await expect(page).toHaveURL(`${webUrl}/businesses/new`);
  await expect(
    page.getByRole("alert").filter({ hasText: he("CreateBusiness.errorNameRequired") }),
  ).toBeVisible();

  // Values that are NOT the defaults (the preselected zone, the first category), so the dashboard
  // proves that what the person chose reached the API and came back, not that a default was saved.
  await page.getByLabel(he("CreateBusiness.nameLabel")).fill(name);
  await zone.selectOption(CHOSEN_ZONE);
  await chooseCategory(page, CHOSEN_CATEGORY);
  await page.getByRole("button", { name: he("CreateBusiness.submit") }).click();

  // The dashboard.
  await expect(page).toHaveURL(new RegExp(`^${webUrl}/businesses/[0-9a-f-]{36}$`));
  const reloaded = await page.reload();
  expect(reloaded?.status()).toBe(200);
  await expectHebrewRtl(page);
  await expect(page.locator("main")).toHaveCSS("direction", "rtl");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(he("Dashboard.title", { name }));
  const main = page.locator("main");
  // The time zone is a Latin name inside a right-to-left page: it must sit in its own
  // left-to-right isolate, or its slash would be reordered.
  const shownZone = main.getByText(CHOSEN_ZONE, { exact: true });
  await expect(shownZone).toBeVisible();
  await expect(shownZone).toHaveAttribute("dir", "ltr");
  await expect(shownZone).toHaveCSS("direction", "ltr");
  await expect(main.getByText("Asia/Jerusalem")).toHaveCount(0);
  await expect(main.getByText(he(`Categories.${CHOSEN_CATEGORY}`), { exact: true })).toBeVisible();
  await expect(main.getByText(he("Categories.hair_salon"), { exact: true })).toHaveCount(0);
  await expect(main.getByText(he("Businesses.roleOwner"), { exact: true })).toBeVisible();

  // The way back, from the dashboard: the sidebar's link, to a list that now has the business.
  const sidebar = page.getByRole("navigation", { name: he("Sidebar.navLabel") });
  await expect(sidebar).toBeVisible();
  await sidebar.getByRole("link", { name: he("Sidebar.allBusinesses") }).click();
  await expect(page).toHaveURL(`${webUrl}/businesses`);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(he("Businesses.title"));
  await expect(page.getByRole("link", { name })).toBeVisible();

  // And from the create page, which has no sidebar.
  await page.getByRole("link", { name: he("Businesses.createCta") }).click();
  await expect(page).toHaveURL(`${webUrl}/businesses/new`);
  await expect(sidebar).toHaveCount(0);
  await page.getByRole("link", { name: he("Sidebar.allBusinesses") }).click();
  await expect(page).toHaveURL(`${webUrl}/businesses`);
  await expect(page.getByRole("link", { name })).toBeVisible();
});
