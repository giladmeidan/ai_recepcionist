import { randomUUID } from "node:crypto";
import { expect, test, type Page } from "@playwright/test";
import { callApi } from "./support/api";
import { field, newBusiness } from "./support/details";
import { he } from "./support/messages";
import { webDownUrl, webUrl } from "./support/ports";
import { completeCriticalFacts, publishDraft, simulateDraft } from "./support/publish";
import { suggestFacts, type SuggestedFact } from "./support/suggestions";

const t = (key: string, values?: Record<string, string>) => he(`Suggestions.${key}`, values);
const c = (key: string, values?: Record<string, string>) => he(`Conflicts.${key}`, values);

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
  // Two sources that disagree about a service, but not about its price (T307: a disagreement about a price blocks the
  // publish, which `publish.spec.ts` shows; this one is still a conflict card, and the publish below goes through).
  {
    ...SITE,
    kind: "service",
    fields: { ...price("קראטין", "550.00"), description: "טיפול החלקה" },
    quote: "קראטין 550",
  },
  {
    ...PRICE_LIST,
    kind: "service",
    fields: { ...price("קראטין", "550.00"), description: "טיפול החלקה וחיזוק" },
    quote: "קראטין 550 – החלקה וחיזוק",
  },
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

// The salon both journeys start from: a service and a day the owner gave, and eight suggestions that wait.
const NOURISHING = { ...price("טיפול הזנה", "150"), duration_minutes: 30 };
async function salonWithSuggestions(page: Page, user: string) {
  const id = await newBusiness(page, user);
  const api = `/v1/businesses/${id}`;
  const service = await callApi<{ id: string }>(page, "POST", `${api}/brain/services`, NOURISHING);
  await callApi(page, "PUT", `${api}/brain/weekly-hours`, {
    days: [{ weekday: 0, is_closed: false, opens_at: "09:00", closes_at: "18:00" }],
  });
  await suggestFacts(page, id, FACTS);
  return { id, api, details: `${webUrl}/businesses/${id}/details`, service };
}

// The places on the screen that both journeys use.
function places(page: Page, details: string) {
  const main = page.locator("main");
  const waiting = main.getByRole("region", { name: t("title") });
  // A folded line, or a folded group, opened as a person does it: by its line. One that is open stays open.
  const open = async (text: string) => {
    const summary = waiting.locator("summary").filter({ hasText: text }).first();
    const shut = await summary.evaluate((one) => !(one.parentElement as HTMLDetailsElement).open);
    if (shut) await summary.click();
  };
  return {
    main,
    waiting,
    open,
    // The facts of one section, on their tab.
    section: (name: string) => page.goto(`${details}?view=facts&section=${name}`),
    said: page.locator(":focus"),
    badge: page
      .getByRole("navigation", { name: he("Sidebar.navLabel") })
      .getByRole("link", { name: he("Sidebar.details") }),
    tabs: main.getByRole("navigation", { name: he("Details.tabsLabel") }),
    chosen: waiting.getByRole("button", { name: t("approveChosen") }),
    save: main.getByRole("button", { name: t("save") }),
  };
}

type Waiting = {
  id: string;
  suggested: { name?: string; topic?: string };
  before: { updated_at: string } | null;
};

// Through the API, what the first journey decides on the screen before it publishes: five of the eight are decided
// and a version is live, so the two of "קראטין" and the question about parking are what still waits.
async function decideAndPublish(page: Page, id: string, api: string): Promise<void> {
  const { waiting } = await callApi<{ waiting: Waiting[] }>(page, "GET", `${api}/proposals`);
  const decide = async (what: string, action: "approve" | "reject") => {
    const one = waiting.find((w) => w.suggested.name === what || w.suggested.topic === what);
    if (!one) throw new Error(`no suggestion waits for ${what}`);
    const seen = encodeURIComponent(one.before?.updated_at ?? "none");
    const query = action === "approve" ? `?seen_updated_at=${seen}` : "";
    await callApi(page, "POST", `${api}/proposals/${one.id}/${action}${query}`);
  };
  for (const what of ["טיפול הזנה", "קיצוץ קצוות", "pets", "deposit"]) {
    await decide(what, "approve");
  }
  await decide("תספורת פעוטות", "reject");
  await completeCriticalFacts(page, id);
  await publishDraft(page, id);
}

// T201 criterion 13; T213: the suggestions fold, the facts are a tab of their own. Two journeys since T376: one test
// of both ran out of its 30 seconds on a slow machine.
test("suggestions: the owner approves, edits, rejects and approves a group, publishes, and the rest waits", async ({
  page,
}) => {
  const { id, api, details, service } = await salonWithSuggestions(page, "suggestions");
  const { main, waiting, open, section, said, badge, tabs, chosen, save } = places(page, details);
  const button = (key: string, name: string) =>
    waiting.getByRole("button", { name: t(key, { name }), exact: true });
  const hidden = { includeHidden: true } as const;
  const rejects = waiting.getByRole("button", { name: new RegExp(`^${t("reject")}`), ...hidden });
  const boxes = waiting.getByRole("checkbox", hidden);
  const facts = main.getByRole("row");

  // Eight wait. The two prices that differ are a card, and the price that replaces the Brain's another (T209): a card
  // is decided by its radios and has no line, so five lines are left. Only the five that may go in bulk can be chosen,
  // and all of them at once in the bar.
  await page.goto(details);
  await expect(badge).toContainText("8");
  await expect(rejects).toHaveCount(5);
  await expect(boxes).toHaveCount(5 + 1);
  await expect(waiting).toContainText(c("hint"));
  await expect(waiting.locator('[data-slot="card"]')).toHaveCount(2);
  await expect(tabs.getByRole("link", { name: he("Details.tabs.suggestions") })).toHaveAttribute(
    "aria-current",
    "page",
  );

  // A changed price is a card: the Brain's value beside the suggestion's. It was changed again since the page was
  // opened: nothing is approved, and what it says now is there. Then it is approved, with one post of two clicks.
  const raised = waiting.locator('[data-slot="card"]').filter({ hasText: "טיפול הזנה" });
  const approveRaised = raised.getByRole("button", {
    name: c("approveChosenOf", { name: "טיפול הזנה" }),
    exact: true,
  });
  await expect(raised).toContainText(c("brainNow"));
  await expect(raised).toContainText(/150.*170/s);
  await expect(approveRaised).toBeDisabled();
  await raised.getByRole("radio", { name: /170/ }).check();
  await callApi(page, "PUT", `${api}/brain/services/${service.id}`, {
    ...NOURISHING,
    price_amount: "155",
  });
  await approveRaised.click();
  await expect(said).toHaveText(t("problems.changed"));
  await expect(raised).toContainText(/155.*170/s);
  // A line opened below it stays open when it goes (R1).
  await open("קיצוץ קצוות");
  const trim = waiting.locator('details[class*="group/row"]').filter({
    has: page.getByRole("button", { name: t("approveOf", { name: "קיצוץ קצוות" }) }),
  });
  expect((await trim.boundingBox())!.y, "the line below").toBeGreaterThan(
    (await raised.boundingBox())!.y,
  );
  let posts = 0;
  page.on("request", (r) => (posts += r.url() === details && r.method() === "POST" ? 1 : 0));
  await raised.getByRole("radio", { name: /170/ }).check();
  await approveRaised.dblclick();
  await expect(said).toHaveText(t("approved"));
  expect(posts, "posts of one approval").toBe(1);
  await expect(raised).toHaveCount(0);
  await expect(trim).toHaveAttribute("open", "");
  await expect(badge).toContainText("7");
  await section("services");
  const nourishing = facts.filter({ hasText: "טיפול הזנה" });
  await expect(nourishing).toContainText(/170.*30.*מחירון\.pdf/s);

  // Edited and approved, on its own page. The service is the owner's now, and says where it came from.
  await page.goto(details);
  await open("קיצוץ קצוות");
  await waiting.getByRole("link", { name: t("editOf", { name: "קיצוץ קצוות" }) }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("קיצוץ קצוות");
  await expect(main).toContainText("קיצוץ קצוות – 70 ₪");
  await expect(field(page, "services.priceAmount")).toHaveValue("70");
  await field(page, "services.priceAmount").fill("הרבה");
  await save.click();
  await expect(field(page, "services.priceAmount")).toBeFocused();
  await expect(field(page, "services.priceAmount")).toHaveValue("הרבה");
  await field(page, "services.priceAmount").fill("75");
  await save.click();
  await expect(page).toHaveURL(details);
  await expect(said).toHaveText(t("approved"));
  await expect(badge).toContainText("6");
  await section("services");
  await expect(facts.filter({ hasText: "קיצוץ קצוות" })).toContainText(
    new RegExp(`75.*${he("Sources.edited.website")}`, "s"),
  );

  // Rejected: gone from here, and not in the Brain.
  await page.goto(details);
  await open("תספורת פעוטות");
  await button("rejectOf", "תספורת פעוטות").click();
  await expect(said).toHaveText(t("rejected"));
  await expect(badge).toContainText("5");
  await expect(main).not.toContainText("תספורת פעוטות");

  // The API fails every write: what was chosen is still chosen. Then two, with the keyboard.
  const everything = waiting.getByRole("checkbox", { name: t("selectEvery", { count: "3" }) });
  await page.goto(`${webDownUrl}/businesses/${id}/details`);
  await everything.check();
  await chosen.click();
  await expect(said).toHaveText(t("problems.unavailable"));
  await expect(everything).toBeChecked();
  await page.goto(details);
  await open(t("groups.policies"));
  const select = (name: string) =>
    waiting.getByRole("checkbox", {
      name: t("select", { name: he(`DetailsForm.policies.${name}`) }),
    });
  await select("pets").check();
  await select("deposit").focus();
  const place = await select("deposit").boundingBox();
  await page.keyboard.press("Space");
  await expect(select("deposit")).toBeChecked();
  await expect(chosen).toBeInViewport();
  expect(await select("deposit").boundingBox(), "the box after it was ticked").toEqual(place);
  await page.keyboard.press("Tab");
  await expect(said).toHaveText(t("toChosen"));
  await page.keyboard.press("Enter");
  await expect(chosen).toBeFocused();
  await page.keyboard.press("Enter");
  const two = /two \{(.*?)\}/.exec(t("approvedMany"))![1]!;
  await expect(said).toHaveText(two);
  await expect(badge).toContainText("3");
  await section("policies");
  await expect(facts.filter({ hasText: "אין צורך במקדמה." })).toContainText("salon.example");

  // Published, from the screen of its own (T307), once what the gates want besides is there; what waits still waits,
  // also after a reload.
  await completeCriticalFacts(page, id);
  simulateDraft(id);
  await page.goto(`${webUrl}/businesses/${id}/publish`);
  await page.getByRole("checkbox", { name: he("Publish.action.firstConfirm") }).check();
  await page.getByRole("button", { name: he("Publish.action.submit", { version: "1" }) }).click();
  await expect(main.getByRole("status").filter({ hasText: /./ })).toHaveText(
    he("Publish.result.done", { version: "1" }),
  );
  await page.goto(details);
  await expect(badge).toContainText("3");
  await expect(rejects).toHaveCount(1);
  const stats = main.getByRole("list", { name: he("Details.statsLabel") }).getByRole("link");
  await expect(stats.nth(1)).toContainText("3");
  await expect(stats.nth(2)).toContainText("1");

  // An approved fact opens what its source says.
  await section("services");
  await expect(nourishing.getByRole("blockquote")).toBeHidden();
  await nourishing.locator("summary").click();
  await expect(nourishing.getByRole("blockquote")).toHaveText("טיפול הזנה ........ 170 ₪");
});

// T201 criteria 16 and 17 (the width), and what changes while the owner is looking.
test("suggestions: what waits is text that fits a phone, and a change meanwhile is said", async ({
  page,
}) => {
  const { id, api, details } = await salonWithSuggestions(page, "suggestionsopen");
  await decideAndPublish(page, id, api);
  const { main, waiting, open, said, badge, tabs, chosen, save } = places(page, details);

  // What a page says is text, and nothing is wider than the screen: the list with everything opened, and the
  // suggestion's own page.
  await page.goto(details);
  await expect(badge).toContainText("3");
  await open(t("groups.rest"));
  await open("איפה חונים?");
  await expect(waiting.getByRole("blockquote").filter({ hasText: LONG })).toHaveText(MARKUP);
  await expect(waiting.getByRole("link", { name: "click" })).toHaveCount(0);
  const parking = waiting.getByRole("link", { name: t("editOf", { name: "איפה חונים?" }) });
  const address = new URL((await parking.getAttribute("href"))!, webUrl).href;
  for (const url of [details, address, `${webUrl}/en/businesses/${id}/details`]) {
    await page.goto(url);
    await main
      .locator("details")
      .evaluateAll((all) => all.forEach((one) => ((one as HTMLDetailsElement).open = true)));
    await expect(main.getByRole("blockquote").filter({ hasText: LONG })).toBeVisible();
    for (const width of [375, 1280]) {
      await page.setViewportSize({ width, height: 800 });
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      );
      expect(overflow, `sideways scroll of ${url} at ${width}`).toBe(0);
    }
  }

  // The facts on a phone, with the dot of a section where a suggestion waits: no sideways scroll either.
  await page.setViewportSize({ width: 375, height: 800 });
  await page.goto(`${details}?view=facts&section=faqs`);
  const sideways = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(sideways, "sideways scroll of the facts at 375").toBe(0);

  // On a phone every link, button, line that opens and quote is big enough for a thumb, and the facts are one tap
  // away.
  await page.setViewportSize({ width: 375, height: 800 });
  await page.goto(details);
  const small = await main.locator("a, button, summary, label").evaluateAll((all) =>
    all
      .map((one) => ({ text: one.textContent, box: one.getBoundingClientRect() }))
      .filter(({ box }) => box.width > 0 && (box.height < 43.5 || box.width < 43.5))
      .map(({ text, box }) => `${text}: ${box.width} x ${box.height}`),
  );
  expect(small, "smaller than 44 px").toEqual([]);
  // The bar of what was chosen comes only once something is, as one row that the scroll margin of 128 px clears (R2).
  await expect(chosen).toHaveCount(0);
  await open(t("groups.rest"));
  await waiting.getByRole("checkbox", { name: t("select", { name: "איפה חונים?" }) }).check();
  const barBox = (await waiting.locator("form.sticky").boundingBox())!;
  expect(800 - barBox.y, "the bar's height from the bottom").toBeLessThanOrEqual(128);
  // The current tab and the current section chip are in view, not cut off at the edge of their row (R3).
  for (const [query, row, name] of [
    ["?view=changes", tabs, he("Details.tabs.changes")],
    [
      "?view=facts&section=preferences",
      main.getByRole("navigation", { name: he("Details.sectionsLabel") }),
      he("Details.sections.preferences.title"),
    ],
  ] as const) {
    await page.goto(details + query);
    const box = (await row.getByRole("link", { name }).boundingBox())!;
    expect(box.x, `${name} from the left`).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width, `${name} to the right`).toBeLessThanOrEqual(375);
  }
  await page.goto(details);
  await tabs.getByRole("link", { name: he("Details.tabs.facts") }).click();
  await expect(page).toHaveURL(`${details}?view=facts`);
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
  await open(t("groups.rest"));
  await open(contact);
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
