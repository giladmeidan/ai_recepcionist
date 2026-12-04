import { randomUUID } from "node:crypto";
import { expect, test } from "@playwright/test";
import { callApi } from "./support/api";
import { field, newBusiness } from "./support/details";
import { he } from "./support/messages";
import { webDownUrl, webUrl } from "./support/ports";
import { suggestFacts, type SuggestedFact } from "./support/suggestions";

const t = (key: string, values?: Record<string, string>) => he(`Suggestions.${key}`, values);

// Text with no place to break, and markup: from a page nobody here wrote.
const LONG = "a".repeat(220);
const MARKUP = `<b>חניה</b> <a href="https://evil.example">click</a> ${LONG}`;
const SITE = {
  source: "website",
  source_name: "salon.example",
  source_place: "https://salon.example/prices",
  source_date: "2026-12-01",
  source_date_kind: "read",
  confidence: "high",
} as const;
const PRICE_LIST = { source: "file", source_name: "מחירון.pdf", source_place: "עמוד 1" } as const;
const price = (name: string, amount: string) => ({
  name,
  price_kind: "fixed",
  price_amount: amount,
});
const FACTS: SuggestedFact[] = [
  {
    ...PRICE_LIST,
    kind: "service",
    fields: price("טיפול הזנה", "170.00"),
    quote: "טיפול הזנה ........ 170 ₪",
  },
  { ...SITE, kind: "service", fields: price("קיצוץ קצוות", "70.00"), quote: "קיצוץ קצוות – 70 ₪" },
  { ...SITE, kind: "service", fields: price("תספורת פעוטות", "50.00") },
  { ...SITE, kind: "service", fields: price("קראטין", "550.00"), quote: "קראטין 550" },
  { ...PRICE_LIST, kind: "service", fields: price("קראטין", "600.00"), quote: "קראטין 600" },
  { ...SITE, kind: "policy", fields: { topic: "pets", statement: "אפשר להגיע עם כלב קטן." } },
  { ...SITE, kind: "policy", fields: { topic: "deposit", statement: "אין צורך במקדמה." } },
  {
    ...SITE,
    kind: "faq",
    fields: { question: "איפה חונים?", answer: "ברחוב." },
    source_place: `https://salon.example/${LONG}?q=${LONG}`,
    quote: MARKUP,
  },
];

// T201 criterion 13, with 16 and the width of 17.
test("suggestions: the owner approves, edits, rejects and approves a group, publishes, and the rest waits", async ({
  page,
}) => {
  const id = await newBusiness(page, "suggestions");
  const details = `${webUrl}/businesses/${id}/details`;
  const api = `/v1/businesses/${id}`;
  const known = { ...price("טיפול הזנה", "150"), duration_minutes: 30 };
  const service = await callApi<{ id: string }>(page, "POST", `${api}/brain/services`, known);
  await callApi(page, "PUT", `${api}/brain/weekly-hours`, {
    days: [{ weekday: 0, is_closed: false, opens_at: "09:00", closes_at: "18:00" }],
  });
  await suggestFacts(page, id, FACTS);

  const main = page.locator("main");
  const waiting = main.getByRole("region", { name: t("title") });
  const button = (key: string, name: string) =>
    waiting.getByRole("button", { name: t(key, { name }), exact: true });
  const rejects = waiting.getByRole("button", { name: new RegExp(`^${t("reject")}`) });
  const boxes = waiting.getByRole("checkbox");
  const facts = main.getByRole("listitem").filter({ hasText: he("Details.approved") });
  const said = page.locator(":focus");
  const badge = page
    .getByRole("navigation", { name: he("Sidebar.navLabel") })
    .getByRole("link", { name: he("Sidebar.details") });

  // Eight wait. Only the five that may go in bulk can be chosen, beside the three groups that have any.
  await page.goto(details);
  await expect(badge).toContainText("8");
  await expect(rejects).toHaveCount(8);
  await expect(boxes).toHaveCount(5 + 3);
  await expect(waiting).toContainText(t("differHint"));
  await expect(facts).toHaveCount(2);

  // A changed price shows before and after. It was changed again since the page was opened: nothing is approved, and
  // what it says now is there. Then it is approved, with one post of two clicks.
  const raised = waiting.getByRole("listitem").filter({
    has: page.getByRole("button", { name: t("approveOf", { name: "טיפול הזנה" }) }),
  });
  await expect(raised).toContainText(new RegExp(`${t("before")}.*150.*${t("after")}.*170`, "s"));
  await expect(raised.getByRole("checkbox")).toHaveCount(0);
  await callApi(page, "PUT", `${api}/brain/services/${service.id}`, {
    ...known,
    price_amount: "155",
  });
  await button("approveOf", "טיפול הזנה").click();
  await expect(said).toHaveText(t("problems.changed"));
  await expect(raised).toContainText(new RegExp(`${t("before")}.*155.*${t("after")}.*170`, "s"));
  let posts = 0;
  page.on("request", (r) => (posts += r.url() === details && r.method() === "POST" ? 1 : 0));
  await button("approveOf", "טיפול הזנה").dblclick();
  await expect(said).toHaveText(t("approved"));
  expect(posts, "posts of one approval").toBe(1);
  await expect(raised).toHaveCount(0);
  await expect(badge).toContainText("7");
  const nourishing = facts.filter({ hasText: "טיפול הזנה" });
  await expect(nourishing).toContainText(/170.*30.*מחירון\.pdf/s);

  // Edited and approved, on its own page. The service is the owner's now, and says where it came from.
  await waiting.getByRole("link", { name: t("editOf", { name: "קיצוץ קצוות" }) }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("קיצוץ קצוות");
  await expect(main).toContainText("קיצוץ קצוות – 70 ₪");
  await expect(field(page, "services.priceAmount")).toHaveValue("70");
  const save = main.getByRole("button", { name: t("save") });
  await field(page, "services.priceAmount").fill("הרבה");
  await save.click();
  await expect(field(page, "services.priceAmount")).toBeFocused();
  await expect(field(page, "services.priceAmount")).toHaveValue("הרבה");
  await field(page, "services.priceAmount").fill("75");
  await save.click();
  await expect(page).toHaveURL(details);
  await expect(said).toHaveText(t("approved"));
  await expect(badge).toContainText("6");
  await expect(facts.filter({ hasText: "קיצוץ קצוות" })).toContainText(
    new RegExp(`75.*${he("Sources.edited.website")}`, "s"),
  );

  // Rejected: gone from here, and not in the Brain.
  await button("rejectOf", "תספורת פעוטות").click();
  await expect(said).toHaveText(t("rejected"));
  await expect(badge).toContainText("5");
  await expect(main).not.toContainText("תספורת פעוטות");

  // The API fails every write: what was chosen is still chosen. Then a whole group, with the keyboard.
  const policies = waiting.getByRole("checkbox", { name: t("groups.policies") });
  const chosen = waiting.getByRole("button", { name: t("approveChosen") });
  await page.goto(`${webDownUrl}/businesses/${id}/details`);
  await policies.check();
  await chosen.click();
  await expect(said).toHaveText(t("problems.unavailable"));
  await expect(policies).toBeChecked();
  await page.goto(details);
  await policies.focus();
  const place = await policies.boundingBox();
  await page.keyboard.press("Space");
  await expect(policies).toBeChecked();
  await expect(chosen).toBeInViewport();
  expect(await policies.boundingBox(), "the box after the bar came").toEqual(place);
  await page.keyboard.press("Tab");
  await expect(said).toHaveText(t("toChosen"));
  await page.keyboard.press("Enter");
  await expect(chosen).toBeFocused();
  await page.keyboard.press("Enter");
  const two = /two \{(.*?)\}/.exec(t("approvedMany"))![1]!;
  await expect(said).toHaveText(two);
  await expect(chosen).toHaveCount(0);
  await expect(badge).toContainText("3");
  await expect(facts.filter({ hasText: "אין צורך במקדמה." })).toContainText("salon.example");

  // Published; what waits still waits, also after a reload.
  await main.getByRole("button", { name: he("Publish.submit") }).click();
  await expect(main.getByRole("status")).toHaveText(he("Publish.done", { version: "1" }));
  await page.reload();
  await expect(badge).toContainText("3");
  await expect(rejects).toHaveCount(3);
  await expect(facts).toHaveCount(2 + 1 + 2);

  // An approved fact opens what its source says.
  await expect(nourishing.getByRole("blockquote")).toBeHidden();
  await nourishing.locator("summary").click();
  await expect(nourishing.getByRole("blockquote")).toHaveText("טיפול הזנה ........ 170 ₪");

  // What a page says is text, and nothing is wider than the screen: the list, and the suggestion's own page.
  await expect(waiting.getByRole("blockquote").filter({ hasText: LONG })).toHaveText(MARKUP);
  await expect(waiting.getByRole("link", { name: "click" })).toHaveCount(0);
  const parking = waiting.getByRole("link", { name: t("editOf", { name: "איפה חונים?" }) });
  const address = new URL((await parking.getAttribute("href"))!, webUrl).href;
  for (const url of [details, address, `${webUrl}/en/businesses/${id}/details`]) {
    await page.goto(url);
    await expect(main.getByRole("blockquote").filter({ hasText: LONG })).toBeVisible();
    for (const width of [375, 1280]) {
      await page.setViewportSize({ width, height: 800 });
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      );
      expect(overflow, `sideways scroll of ${url} at ${width}`).toBe(0);
    }
  }

  // On a phone every link, button and quote is big enough for a thumb, and the facts are one tap away.
  await page.setViewportSize({ width: 375, height: 800 });
  await page.goto(details);
  const small = await main.locator("a, button, summary, label").evaluateAll((all) =>
    all
      .map((one) => ({ text: one.textContent, box: one.getBoundingClientRect() }))
      .filter(({ box }) => box.width > 0 && (box.height < 43.5 || box.width < 43.5))
      .map(({ text, box }) => `${text}: ${box.width} x ${box.height}`),
  );
  expect(small, "smaller than 44 px").toEqual([]);
  await waiting.getByRole("link", { name: he("Details.sectionsTitle") }).click();
  await expect(said).toHaveText(he("Details.sectionsTitle"));
  await page.setViewportSize({ width: 1280, height: 800 });

  // Somebody else decides a suggestion while its page is open: that is said, and not as an error.
  await page.goto(address);
  await callApi(page, "POST", `${api}/proposals/${address.split("/").pop()}/reject`);
  await save.click();
  await expect(said).toContainText(t("handled"));
  await expect(save).toHaveCount(0);
  await main.getByRole("link", { name: t("back") }).click();
  await expect(page).toHaveURL(details);
  await expect(badge).toContainText("2");

  // An address that is no id is not found; an id that does not wait here says only that.
  expect((await page.goto(`${details}/suggestions/x`))?.status()).toBe(404);
  await page.goto(`${details}/suggestions/${randomUUID()}`);
  await expect(main).toContainText(t("handled"));

  // The contact is saved elsewhere while a suggestion about it is being edited. Nothing is approved; what was typed
  // stays, and a field nobody touched is what is written now, on the page and in what the second click saves.
  const location = { city: "חולון", phone: "03-1111111" };
  await callApi(page, "PUT", `${api}/brain/location`, location);
  const notes = { arrival_notes: "קומה שנייה\nדלת ירוקה" };
  await suggestFacts(page, id, [{ ...SITE, kind: "location", fields: notes }]);
  await page.goto(details);
  const contact = he("Details.sections.contact.title");
  await waiting.getByRole("link", { name: t("editOf", { name: contact }) }).click();
  await field(page, "contact.street").fill("הרצל 1");
  const now = { ...location, phone: "03-2222222", email: "dana@salon.example" };
  await callApi(page, "PUT", `${api}/brain/location`, now);
  await save.click();
  await expect(main.getByRole("alert").filter({ hasText: t("changedEdited") })).toBeVisible();
  await expect(field(page, "contact.phone")).toHaveValue(now.phone);
  await expect(field(page, "contact.street")).toHaveValue("הרצל 1");
  await expect(main.getByRole("definition").filter({ hasText: now.phone }).first()).toBeVisible();
  await save.click();
  await expect(page).toHaveURL(details);
  const brain = await callApi<{ location: object }>(page, "GET", `${api}/brain`);
  expect(brain.location).toMatchObject({ ...now, ...notes, street: "הרצל 1" });
});
