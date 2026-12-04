import { expect, test } from "@playwright/test";
import { field, form, newBusiness, saveButton } from "./support/details";
import { he } from "./support/messages";
import { webUrl } from "./support/ports";

// T102, the details of a business: filling them in on the real forms, and publishing.

test("details: the owner fills in the salon, publishes version 1, raises a price and publishes version 2", async ({
  page,
}) => {
  const id = await newBusiness(page, "details");
  const details = `${webUrl}/businesses/${id}/details`;

  // From the sidebar, whose one current item follows the page.
  await page.goto(`/businesses/${id}`);
  const sidebar = page.getByRole("navigation", { name: he("Sidebar.navLabel") });
  const current = sidebar.locator("[aria-current]");
  await expect(current).toHaveText(he("Sidebar.overview"));
  await expect(sidebar).toContainText(he("Categories.hair_salon"));
  await sidebar.getByRole("link", { name: he("Sidebar.details") }).click();
  await expect(page).toHaveURL(details);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(he("Details.title"));
  await expect(current).toHaveText(he("Sidebar.details"));

  const main = page.locator("main");
  const alert = main.getByRole("alert");
  const status = main.getByRole("status");
  const publish = main.getByRole("button", { name: he("Publish.submit") });
  const section = (name: string) =>
    main.getByRole("link", { name: he(`Details.sections.${name}.title`) });
  await expect(main.getByText(he("Details.notFilled"), { exact: true })).toHaveCount(7);
  await expect(main).toContainText(he("Details.draftNever"));

  // Nothing to publish: both reasons, each with a link to its section. The button has the focus again.
  await publish.click();
  await expect(alert).toContainText(he("Publish.refused"));
  const fixes = alert.getByRole("link");
  await expect(fixes).toHaveCount(2);
  await expect(fixes.nth(1)).toHaveAttribute("href", `/businesses/${id}/details/hours`);
  await expect(publish).toBeFocused();

  // A service, from the refusal's own link.
  await fixes.nth(0).click();
  await expect(page).toHaveURL(`${details}/services`);
  await main.getByRole("link", { name: form("services.add") }).click();
  await field(page, "services.name").fill("תספורת");
  await expect(field(page, "services.priceAmount")).toBeHidden();
  await field(page, "services.priceKind").selectOption("fixed");
  await field(page, "services.priceAmount").fill("120");
  await field(page, "services.duration").fill("45");
  await saveButton(page).click();
  await expect(page).toHaveURL(`${details}/services`);
  const service = main.getByRole("link", { name: "תספורת" });
  await expect(service).toContainText(/120.*₪.*45/);

  // The address. The city is in the sidebar without a reload, and what was typed is now what is stored.
  await main.getByRole("link", { name: he("Details.title") }).click();
  await section("contact").click();
  await field(page, "contact.city").fill("  גבעתיים ");
  await saveButton(page).click();
  await expect(status).toHaveText(form("saved"));
  await expect(saveButton(page)).toBeFocused();
  await expect(field(page, "contact.city")).toHaveValue("גבעתיים");
  await expect(sidebar).toContainText("גבעתיים");
  await expect(sidebar).not.toContainText(he("Categories.hair_salon"));

  // Two policies, one under a topic of T098, still there after a reload.
  await main.getByRole("link", { name: he("Details.title") }).click();
  await section("policies").click();
  await field(page, "policies.cancellation").fill("עד 24 שעות לפני התור.");
  await field(page, "policies.pets").fill("אפשר להגיע עם כלב קטן.");
  await saveButton(page).click();
  await expect(status).toHaveText(form("saved"));
  await page.reload();
  await expect(field(page, "policies.pets")).toHaveValue("אפשר להגיע עם כלב קטן.");

  // The week, on a phone, with one button: open, closed and not known.
  await page.setViewportSize({ width: 375, height: 812 });
  await main.getByRole("link", { name: he("Details.title") }).click();
  await section("hours").click();
  const day = (name: string) => main.getByRole("group", { name });
  const state = (name: string) => day(name).getByRole("combobox");
  const at = (name: string, key: string) => day(name).getByLabel(form(`day.${key}`));
  const OPEN = ["יום ראשון", "יום שני", "יום שלישי", "יום רביעי", "יום חמישי"];
  for (const name of OPEN) {
    await expect(state(name)).toHaveValue("");
    await expect(at(name, "opensAt")).toBeHidden();
    await state(name).selectOption("open");
    await at(name, "opensAt").fill("09:00");
    await at(name, "closesAt").fill("18:00");
  }
  await day("יום שלישי").getByText(form("day.more")).click();
  await at("יום שלישי", "breakStartsAt").fill("13:00");
  await at("יום שלישי", "breakEndsAt").fill("14:00");
  await state("יום שבת").selectOption("closed");
  await expect(at("יום שבת", "opensAt")).toBeHidden();
  await saveButton(page).click();
  await expect(status).toHaveText(form("saved"));
  await page.reload();
  for (const name of OPEN) {
    await expect(state(name)).toHaveValue("open");
    await expect(at(name, "opensAt")).toHaveValue("09:00");
    await expect(at(name, "closesAt")).toHaveValue("18:00");
  }
  await expect(at("יום שלישי", "breakEndsAt")).toHaveValue("14:00");
  await expect(state("יום שישי")).toHaveValue("");
  await expect(state("יום שבת")).toHaveValue("closed");

  // No page is wider than the phone.
  const pages = ["contact", "hours", "services", "staff", "policies", "faqs", "preferences"];
  const added = ["hours/new", "services/new", "staff/new", "faqs/new"];
  for (const path of ["", ...[...pages, ...added].map((name) => `/${name}`)]) {
    await page.goto(details + path);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow, `sideways scroll of ${path || "the landing page"}`).toBe(0);
  }
  await page.setViewportSize({ width: 1280, height: 720 });

  // A double click posts once, so the answer is "published" and not the second one's "nothing changed".
  await page.goto(details);
  await expect(main.getByText(he("Details.notFilled"), { exact: true })).toHaveCount(3);
  await expect(main).toContainText(he("Details.counts.weekdays", { count: "6" }));
  let posts = 0;
  page.on("request", (r) => (posts += r.url() === details && r.method() === "POST" ? 1 : 0));
  await publish.dblclick();
  await expect(status).toHaveText(he("Publish.done", { version: "1" }));
  expect(posts, "posts of the publish form").toBe(1);
  // The page around the form is the new one, without a reload.
  await expect(main).toContainText(he("Details.draftLive", { version: "1" }));
  await publish.click();
  await expect(status).toHaveText(he("Publish.unchanged", { version: "1" }));

  // A higher price makes the next version, and a reload shows the same.
  await section("services").click();
  await service.click();
  await expect(field(page, "services.priceAmount")).toHaveValue("120");
  await field(page, "services.priceAmount").fill("140");
  await saveButton(page).click();
  await expect(page).toHaveURL(`${details}/services`);
  await expect(service).toContainText("140");
  await main.getByRole("link", { name: he("Details.title") }).click();
  await publish.click();
  await expect(status).toHaveText(he("Publish.done", { version: "2" }));
  await page.reload();
  await expect(main).toContainText(he("Publish.liveVersion", { version: "2" }));
  await expect(main).toContainText(he("Details.draftLive", { version: "2" }));
});
