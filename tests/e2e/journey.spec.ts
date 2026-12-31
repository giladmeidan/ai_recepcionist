import { expect, test } from "@playwright/test";
import { chooseCategory, expectHebrewRtl, signUp } from "./support/auth";
import { emailOf, runTag } from "./support/admin-sql";
import { en, he } from "./support/messages";
import { webUrl } from "./support/ports";

const CHOSEN_ZONE = "Europe/London";
const CHOSEN_CATEGORY = "barbershop";

// The Phase 0 journey: sign up, create a business, see its dashboard in Hebrew, right to left, and
// go back to the list of businesses from the dashboard and from the create page (T073). The create
// form keeps what was typed across the language switch, both ways, and the business is made with it
// (T075 B1). At the end the account page is reached from the sidebar and the owner signs out from the
// shell (T075 Part 1).
test("journey: sign up, create a business, see the dashboard in Hebrew RTL", async ({ page }) => {
  // The name is test data (Hebrew, so the dashboard shows Hebrew text in the RTL page), not copy.
  const name = `מספרת בדיקה ${runTag()}`;
  const email = emailOf("journey");

  await page.goto("/");
  await expectHebrewRtl(page);
  await page.getByRole("link", { name: he("Home.signUp") }).click();
  await expect(page).toHaveURL(`${webUrl}/sign-up`);
  await signUp(page, email);

  // The list: no locale prefix, and empty even though other runs' users exist.
  await expect(page).toHaveURL(`${webUrl}/businesses`);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(he("Businesses.title"));
  await expect(page.getByText(he("Businesses.empty"))).toBeVisible();
  await page.getByRole("link", { name: he("Businesses.createCta") }).click();

  // The create page.
  await expect(page).toHaveURL(`${webUrl}/businesses/new`);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(he("CreateBusiness.title"));
  // T361: Israel's time zone is ready and no list of zones is shown.
  const zone = page.getByLabel(he("CreateBusiness.timeZoneLabel"));
  await expect(page.getByText(he("CreateBusiness.timeZoneIsrael"), { exact: true })).toBeVisible();
  await expect(page.getByRole("combobox")).toHaveCount(0);

  // By keyboard: Tab from the name reaches the button, which gives its place to the list, with the focus on it.
  const another = page.getByRole("button", { name: he("CreateBusiness.timeZoneOther") });
  await page.getByLabel(he("CreateBusiness.nameLabel")).focus();
  await page.keyboard.press("Tab");
  await expect(another).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(zone).toBeFocused();
  await expect(zone).toHaveValue("Asia/Jerusalem");
  await expect(another).toHaveCount(0);

  // Unhappy path: an empty name is refused by the server (the form is noValidate).
  await page.getByRole("button", { name: he("CreateBusiness.submit") }).click();
  await expect(page).toHaveURL(`${webUrl}/businesses/new`);
  await expect(
    page.getByRole("alert").filter({ hasText: he("CreateBusiness.errorNameRequired") }),
  ).toBeVisible();
  // Once shown, the list stays, also on Israel's zone.
  await expect(zone).toHaveValue("Asia/Jerusalem");

  // Values that are NOT the defaults (the preselected zone, the first category), so the dashboard
  // proves that what the person chose reached the API and came back, not that a default was saved.
  await page.getByLabel(he("CreateBusiness.nameLabel")).fill(name);
  await zone.selectOption(CHOSEN_ZONE);
  await chooseCategory(page, CHOSEN_CATEGORY);

  // T075 B1. The language switch is a client-side navigation to the same form in the other language,
  // and the three values come along, both ways. (Only `getByLabel` and a role, by the page's own
  // words, so a wrong value cannot hide behind a default.)
  await page.getByRole("link", { name: he("LocaleSwitch.names.en") }).click();
  await expect(page).toHaveURL(`${webUrl}/en/businesses/new`);
  await expect(page.locator("html")).toHaveAttribute("lang", "en");
  await expect(page.getByLabel(en("CreateBusiness.nameLabel"))).toHaveValue(name);
  await expect(page.getByLabel(en("CreateBusiness.timeZoneLabel"))).toHaveValue(CHOSEN_ZONE);
  await expect(
    page.getByRole("radio", { name: en(`Categories.${CHOSEN_CATEGORY}`) }),
  ).toBeChecked();
  await page.getByRole("link", { name: en("LocaleSwitch.names.he") }).click();
  await expect(page).toHaveURL(`${webUrl}/businesses/new`);
  await expectHebrewRtl(page);
  await expect(page.getByLabel(he("CreateBusiness.nameLabel"))).toHaveValue(name);
  await expect(zone).toHaveValue(CHOSEN_ZONE);
  await expect(
    page.getByRole("radio", { name: he(`Categories.${CHOSEN_CATEGORY}`) }),
  ).toBeChecked();

  await page.getByRole("button", { name: he("CreateBusiness.submit") }).click();

  // A new business lands on the setup agent (T203, owner decision 5); the dashboard is one link away.
  await expect(page).toHaveURL(new RegExp(`^${webUrl}/businesses/[0-9a-f-]{36}/setup$`));
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(he("Setup.title"));
  await page
    .getByRole("navigation", { name: he("Sidebar.navLabel") })
    .getByRole("link", { name: he("Sidebar.overview") })
    .click();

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
  await expect(main.getByText(he("CreateBusiness.timeZoneIsrael"))).toHaveCount(0);
  await expect(main.getByText(he(`Categories.${CHOSEN_CATEGORY}`), { exact: true })).toBeVisible();
  await expect(main.getByText(he("Categories.hair_salon"), { exact: true })).toHaveCount(0);
  await expect(main.getByText(he("Businesses.roleOwner"), { exact: true })).toBeVisible();

  // "Overview" must load the whole page again, so the layout checks again and the sidebar can never
  // outlive its business (T073 R1). A value on `window` is gone after a full load and would survive a
  // client-side navigation; the two look the same in every other way.
  const sidebar = page.getByRole("navigation", { name: he("Sidebar.navLabel") });
  await expect(sidebar).toBeVisible();
  await page.evaluate(() => Object.assign(window, { beforeOverview: true }));
  await sidebar.getByRole("link", { name: he("Sidebar.overview") }).click();
  await page.waitForFunction(() => !("beforeOverview" in window), undefined, { timeout: 10_000 });
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(he("Dashboard.title", { name }));
  await expect(sidebar).toBeVisible();

  // On a phone the sidebar is above the page and closed (T102 decision 6): the mark, the menu button, and the
  // business with the way back to the list (T366). What is behind the button opens by keyboard and is reached by Tab,
  // in the order seen.
  const back = sidebar.getByRole("link", { name: he("Sidebar.allBusinesses") });
  const menu = sidebar.getByRole("button", { name: he("Sidebar.menu") });
  await expect(menu).toBeHidden();
  const desktop = page.viewportSize()!;
  await page.setViewportSize({ width: 375, height: 812 });
  const overview = sidebar.getByRole("link", { name: he("Sidebar.overview") });
  await expect(menu).toHaveAttribute("aria-expanded", "false");
  await expect(overview).toBeHidden();
  await expect(back).toBeVisible();
  await expect(sidebar).toContainText(name);
  await expect(page.getByRole("heading", { level: 1 })).toBeInViewport({ ratio: 1 });
  const phone = await page.evaluate(() => ({
    sidebar: document.querySelector("nav")!.getBoundingClientRect().height,
    overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
  }));
  expect(phone.sidebar, "the closed sidebar's height").toBeLessThanOrEqual(150);
  expect(phone.overflow, "the page does not scroll sideways").toBe(0);
  await menu.focus();
  await page.keyboard.press("Enter");
  await expect(menu).toHaveAttribute("aria-expanded", "true");
  await page.keyboard.press("Tab");
  await expect(back).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(overview).toBeFocused();
  await expect(sidebar.getByRole("link", { name: he("Account.title") })).toBeVisible();
  await expect(sidebar.getByRole("button", { name: he("Account.signOut") })).toBeVisible();
  await expect(sidebar.getByRole("link", { name: he("LocaleSwitch.names.en") })).toBeVisible();
  // T216: Escape, from a link inside the open menu, closes it and gives the focus back to the button.
  await page.keyboard.press("Escape");
  await expect(menu).toHaveAttribute("aria-expanded", "false");
  await expect(menu).toBeFocused();
  await expect(overview).toBeHidden();
  // T216 review U1: the open menu dims the page; a press on it closes the menu, so does Tab past its
  // last item (the focus would be on the page under the panel), and Escape closes it wherever the focus
  // is. A press on the panel's own padding leaves it open.
  const panel = page.locator(`[id="${await menu.getAttribute("aria-controls")}"]`);
  await menu.click();
  await expect(menu).toHaveAttribute("aria-expanded", "true");
  const box = (await panel.boundingBox())!;
  await page.mouse.click(box.x + box.width / 2, box.y + box.height + 40);
  await expect(menu).toHaveAttribute("aria-expanded", "false");
  await menu.click();
  await sidebar.getByRole("button", { name: he("Account.signOut") }).focus();
  await page.keyboard.press("Tab");
  await expect(menu).toHaveAttribute("aria-expanded", "false");
  await expect(overview).toBeHidden();
  await menu.click();
  await sidebar.getByText(he("Sidebar.groupReceptionist"), { exact: true }).click();
  await expect(menu).toHaveAttribute("aria-expanded", "true");
  await page.keyboard.press("Escape");
  await expect(menu).toHaveAttribute("aria-expanded", "false");
  await expect(menu).toBeFocused();
  await page.setViewportSize(desktop);

  // The way back, from the dashboard: the sidebar's link, to a list that now has the business.
  await back.click();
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

  // T075: the account, from the sidebar of the dashboard. `/account` marks its own link as the current
  // page, shows who is signed in, has one sign-out button (the header's), and goes back to the list.
  await page.getByRole("link", { name }).click();
  await expect(page).toHaveURL(new RegExp(`^${webUrl}/businesses/[0-9a-f-]{36}$`));
  await sidebar.getByRole("link", { name: he("Account.title") }).click();
  await expect(page).toHaveURL(`${webUrl}/account`);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(he("Account.title"));
  await expect(page.getByText(email, { exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: he("Account.title") })).toHaveAttribute(
    "aria-current",
    "page",
  );
  await expect(page.getByRole("button", { name: he("Account.signOut") })).toHaveCount(1);
  await page.getByRole("link", { name: he("Sidebar.allBusinesses") }).click();
  await expect(page).toHaveURL(`${webUrl}/businesses`);

  // Signed out in another tab first (T075 S1): the cookie is gone before this tab presses the button, so
  // the action changes no cookie. The tab has the dashboard, the account and the list in the router's
  // memory (it got here by client-side links only).
  const other = await page.context().newPage();
  await other.goto("/account");
  await other.getByRole("button", { name: he("Account.signOut") }).click();
  await expect(other).toHaveURL(`${webUrl}/sign-in`);
  await other.close();

  // Sign out from the shell (the list's header). It ends at the sign-in page, and the list is closed,
  // also on Back: the router forgets what it showed, so the list is asked for again and is refused.
  await page.getByRole("button", { name: he("Account.signOut") }).click();
  await expect(page).toHaveURL(`${webUrl}/sign-in`);
  await page.goBack();
  await expect(page).toHaveURL(`${webUrl}/sign-in?next=%2Fbusinesses`);
  await expect(page.getByRole("link", { name })).toHaveCount(0);
  await page.goto("/businesses");
  await expect(page).toHaveURL(`${webUrl}/sign-in?next=%2Fbusinesses`);
});

// T361: the form as it opens, the list of zones never asked for, makes the business in Israel's time zone.
test("create: the fresh form makes a business in Asia/Jerusalem", async ({ page }) => {
  await page.goto("/sign-up?next=/businesses/new");
  await signUp(page, emailOf("israel"));
  await expect(page).toHaveURL(`${webUrl}/businesses/new`);

  await page.getByLabel(he("CreateBusiness.nameLabel")).fill(`Israel ${runTag()}`); // test data
  await chooseCategory(page, "hair_salon");
  await page.getByRole("button", { name: he("CreateBusiness.submit") }).click();
  await expect(page).toHaveURL(new RegExp(`^${webUrl}/businesses/[0-9a-f-]{36}/setup$`));

  await page.goto(page.url().replace(/\/setup$/, ""));
  // The dashboard reads it by its name (T366); the zone itself is `Asia/Jerusalem`.
  const israel = page
    .locator("main")
    .getByText(he("CreateBusiness.timeZoneIsrael"), { exact: true });
  await expect(israel).toBeVisible();
});
