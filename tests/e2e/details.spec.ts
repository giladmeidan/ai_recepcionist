import { expect, test } from "@playwright/test";
import { field, form, newBusiness, saveButton } from "./support/details";
import { he } from "./support/messages";
import { completeCriticalFacts, simulateDraft } from "./support/publish";
import { webUrl } from "./support/ports";

// T102, the details of a business: filling them in on the real forms, and publishing.
// A long journey (two publishes): 11 s alone, 22-32 s on CI with three spec files side by side (T240), past the
// default 30 s; the same per-file budget the other long specs set.
test.setTimeout(90_000);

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
  // The one status that says something: the facts tab has the search's own, empty until a search (T213).
  const status = main.getByRole("status").filter({ hasText: /./ });
  const undo = main.getByRole("button", { name: he("Undo.submit") });
  // Publishing is its own screen (T307): this page only links to it.
  const toPublish = main.getByRole("link", { name: he("Publish.link"), exact: true });
  // The banner's own link (T363), there while something waits to be published.
  const toWaiting = main.getByRole("link", { name: he("Details.draftLink") });
  const waits = (version: string) => main.getByText(he("Details.draftWaiting", { version }));
  // No banner: neither of its sentences about a version, nor its link.
  const noBanner = async (version: string) => {
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(waits(version)).toHaveCount(0);
    await expect(main.getByText(he("Details.draftLive", { version }))).toHaveCount(0);
    await expect(toWaiting).toHaveCount(0);
  };
  const publishUrl = `${webUrl}/businesses/${id}/publish`;
  const tabs = main.getByRole("navigation", { name: he("Details.tabsLabel") });
  const menu = main.getByRole("navigation", { name: he("Details.sectionsLabel") });
  // A section's own page, the way a person gets there from the first page: the facts tab, the section in its
  // menu, then its link (T213).
  const section = async (name: string) => {
    const title = he(`Details.sections.${name}.title`);
    await tabs.getByRole("link", { name: he("Details.tabs.facts") }).click();
    await menu.getByRole("link", { name: title }).click();
    await main.getByRole("link", { name: new RegExp(`: ${title}$`) }).click();
  };
  await expect(main).toContainText(he("Details.draftNever"));
  await expect(toWaiting).toHaveAttribute("href", `/businesses/${id}/publish`);
  const stats = main.getByRole("list", { name: he("Details.statsLabel") }).getByRole("link");
  await expect(stats).toHaveText([/^0/, /^0/, /^0/]);

  // Nothing to publish: the document gate says both reasons, each with a link to its section.
  await toPublish.click();
  await expect(page).toHaveURL(publishUrl);
  const documentGate = page.locator('[data-gate="document"]');
  await expect(documentGate).toContainText(he("Publish.gates.document.no_services"));
  await expect(documentGate).toContainText(he("Publish.gates.document.no_weekly_hours"));
  const fixes = documentGate.getByRole("link");
  await expect(fixes).toHaveCount(2);
  await expect(fixes.nth(1)).toHaveAttribute("href", `/businesses/${id}/details/hours`);

  // A service, from the gate's own link.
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
  // Back from a section lands on that section of the facts tab (T213 R4).
  await expect(page).toHaveURL(`${details}?view=facts&section=services`);
  await section("contact");
  await field(page, "contact.city").fill("  גבעתיים ");
  await saveButton(page).click();
  await expect(status).toHaveText(form("saved"));
  await expect(saveButton(page)).toBeFocused();
  await expect(field(page, "contact.city")).toHaveValue("גבעתיים");
  await expect(sidebar).toContainText("גבעתיים");
  await expect(sidebar).not.toContainText(he("Categories.hair_salon"));

  // Two policies, one under a topic of T098, still there after a reload.
  await main.getByRole("link", { name: he("Details.title") }).click();
  await section("policies");
  await field(page, "policies.cancellation").fill("עד 24 שעות לפני התור.");
  await field(page, "policies.pets").fill("אפשר להגיע עם כלב קטן.");
  await saveButton(page).click();
  await expect(status).toHaveText(form("saved"));
  await page.reload();
  await expect(field(page, "policies.pets")).toHaveValue("אפשר להגיע עם כלב קטן.");

  // The week, on a phone, with one button: open, closed and not known.
  await page.setViewportSize({ width: 375, height: 812 });
  await main.getByRole("link", { name: he("Details.title") }).click();
  await section("hours");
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
  for (const path of [
    "",
    "?view=facts",
    "?view=changes",
    ...[...pages, ...added].map((name) => `/${name}`),
  ]) {
    await page.goto(details + path);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow, `sideways scroll of ${path || "the landing page"}`).toBe(0);
  }
  await page.setViewportSize({ width: 1280, height: 720 });

  // Every fact is on the first page's facts tab, a section at a time, with its value (T201, T213): a service, six
  // days, the address and two policies, all typed here, so each says "אתם" (T222). The search finds one in any section.
  await page.goto(`${details}?view=facts&section=hours`);
  await expect(main).toContainText(he("Details.counts.weekdays", { count: "6" }));
  const facts = main.getByRole("row");
  for (const [name, text] of [
    ["services", /תספורת.*120.*₪.*45/s],
    ["hours", /יום שלישי.*09:00–18:00.*13:00–14:00/s],
    ["contact", /גבעתיים/],
  ] as const) {
    await menu.getByRole("link", { name: he(`Details.sections.${name}.title`) }).click();
    // The source is the row's last cell.
    await expect(facts.filter({ hasText: text }).first().getByRole("cell").last()).toHaveText(
      he("Sources.you"),
    );
  }
  await expect(main.getByText(he("Details.notFilled"), { exact: true })).toHaveCount(0);
  await expect(stats.first()).toHaveText(/^10/);
  const search = main.getByRole("searchbox", { name: he("Details.search.label") });
  await search.fill("סוקולוב");
  await expect(main.getByText(he("Details.search.none", { query: "סוקולוב" }))).toBeVisible();
  // The words on the screen are found, not only what is stored: a closed day says "סגור" (R5), and how many were
  // found is said.
  await search.fill(he("DetailsForm.day.closed"));
  await expect(facts.filter({ hasText: "יום שבת" })).toBeVisible();
  await expect(main.getByRole("status").filter({ hasText: "נמצא פרט אחד" })).toBeVisible();
  await search.fill("תספורת");
  await expect(facts.getByRole("link", { name: "תספורת" })).toBeVisible();
  await search.fill("");
  await expect(facts.filter({ hasText: /גבעתיים/ })).toBeVisible();

  // Each save is in the last changes, a tab of their own; only the newest of a thing can be undone.
  await tabs.getByRole("link", { name: he("Details.tabs.changes") }).click();
  await expect(main.getByRole("heading", { name: he("Changes.title") })).toBeVisible();
  await expect(undo).toHaveCount(4);

  // What the gates still want (a phone, Friday, the other policies, handoff rules) is added through the API; the
  // publish itself is the screen's: tick the box, and a double click posts once, so the answer is "published" and
  // not the second one's "nothing changed".
  await completeCriticalFacts(page, id);
  simulateDraft(id);
  await page.goto(publishUrl);
  const approve = page.getByRole("checkbox", { name: he("Publish.action.firstConfirm") });
  const publish = page.getByRole("button", {
    name: he("Publish.action.submit", { version: "1" }),
  });
  const result = page.locator("main").getByRole("status").filter({ hasText: /./ });
  await expect(publish).toBeDisabled();
  await approve.check();
  let posts = 0;
  page.on("request", (r) => (posts += r.url() === publishUrl && r.method() === "POST" ? 1 : 0));
  await publish.dblclick();
  await expect(result).toHaveText(he("Publish.result.done", { version: "1" }));
  expect(posts, "posts of the publish form").toBe(1);
  // The page around the form is the new one, without a reload: nothing left to publish.
  await expect(main).toContainText(he("Publish.liveVersion", { version: "1" }));
  await expect(main).toContainText(he("Publish.nothingWaiting", { version: "1" }));
  // Nothing waits, so no "מוח עסקי" page has the banner: the first page, a section, an entry.
  await page.goto(details);
  await noBanner("1");
  await section("services");
  await noBanner("1");
  await service.click();
  await noBanner("1");
  await page.goto(details);

  // A higher price. The list it comes back to offers to undo exactly that save, by keyboard: the notice has the
  // focus, then its button, then what came of it. A page that is left does not offer it again.
  await section("services");
  await service.click();
  await expect(field(page, "services.priceAmount")).toHaveValue("120");
  await field(page, "services.priceAmount").fill("135");
  await saveButton(page).click();
  await expect(page).toHaveURL(`${details}/services`);
  await expect(service).toContainText("135");
  await expect(waits("1")).toBeVisible();
  await expect(toWaiting).toHaveAttribute("href", `/businesses/${id}/publish`);
  await expect(undo).toHaveCount(1);
  await expect(page.locator(":focus")).toContainText(form("saved"));
  await page.keyboard.press("Tab");
  await expect(undo).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.locator(":focus")).toHaveText(he("Undo.done"));
  await expect(service).toContainText("120");
  await expect(undo).toHaveCount(0);
  // The change is undone: the draft is the live version again.
  await noBanner("1");

  // The price is raised again; it makes the next version, and a reload shows the same.
  await service.click();
  await expect(field(page, "services.priceAmount")).toHaveValue("120");
  await field(page, "services.priceAmount").fill("140");
  await saveButton(page).click();
  await expect(page).toHaveURL(`${details}/services`);
  await expect(service).toContainText("140");
  await expect(undo).toHaveCount(1);
  await page.reload();
  await expect(service).toContainText("140");
  await expect(undo).toHaveCount(0);
  await main.getByRole("link", { name: he("Details.title") }).click();
  simulateDraft(id);
  await toPublish.click();
  await expect(page).toHaveURL(publishUrl);
  // What changes is the price, in its own row, before and after.
  const row = main.getByRole("row").filter({ hasText: "תספורת" });
  await expect(row).toContainText(he("Publish.changes.fields.price_amount"));
  await expect(row).toContainText("120");
  await expect(row).toContainText("140");
  await page.getByRole("checkbox", { name: he("Publish.action.confirm") }).check();
  await page.getByRole("button", { name: he("Publish.action.submit", { version: "2" }) }).click();
  await expect(result).toHaveText(he("Publish.result.done", { version: "2" }));
  await page.goto(details);
  await expect(main).toContainText(he("Publish.liveVersion", { version: "2" }));
  await noBanner("2");

  // Undoing a change that is published says when customers get it, on the tab it was made on, and the live
  // version stays.
  await page.goto(`${details}?view=changes`);
  await undo.first().click();
  await expect(page.locator(":focus")).toHaveText(he("Undo.donePublished"));
  await expect(page).toHaveURL(`${details}?view=changes`);
  await expect(main).toContainText(he("Publish.liveVersion", { version: "2" }));
  // It is a change the live version does not have.
  await expect(waits("2")).toBeVisible();
  await page.goto(`${details}?view=facts&section=services`);
  await expect(facts.filter({ hasText: "תספורת" })).toContainText("120");
  for (const width of [375, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow, `sideways scroll of the facts at ${width}`).toBe(0);
  }

  // With no script the tabs and the sections are links that work, and there is no search to type into.
  const noScript = await page
    .context()
    .browser()!
    .newContext({ storageState: await page.context().storageState(), javaScriptEnabled: false });
  const plain = await noScript.newPage();
  await plain.goto(details);
  const plainMain = plain.locator("main");
  await plainMain
    .getByRole("navigation", { name: he("Details.tabsLabel") })
    .getByRole("link", { name: he("Details.tabs.facts") })
    .click();
  await plainMain
    .getByRole("navigation", { name: he("Details.sectionsLabel") })
    .getByRole("link", { name: he("Details.sections.services.title") })
    .click();
  await expect(plain).toHaveURL(`${details}?view=facts&section=services`);
  await expect(plainMain.getByRole("row").filter({ hasText: "תספורת" })).toContainText("120");
  await expect(plainMain.getByRole("searchbox")).toHaveCount(0);
  await noScript.close();
});
