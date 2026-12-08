import { expect, test } from "@playwright/test";
import { callApi } from "./support/api";
import { field, newBusiness } from "./support/details";
import { he, msg } from "./support/messages";
import { webUrl } from "./support/ports";
import { shot } from "./support/shots";
import { suggestFacts, type SuggestedFact } from "./support/suggestions";

// T209, settling a disagreement in a real browser: a card for two sources that differ, one for the Brain against a
// source, one for what is kept, a near name that is linked, a duplicate that is one line and goes in bulk, "another
// value" on its own page, the amount warning, the keyboard, and the phone. One sign-up, one business.
test.setTimeout(240_000);
test.use({ actionTimeout: 20_000 });

const t = (key: string, values?: Record<string, string>) => he(`Suggestions.${key}`, values);
const c = (key: string, values?: Record<string, string>) => he(`Conflicts.${key}`, values);

const SITE = {
  source: "website",
  source_name: "salon.example",
  source_place: "https://salon.example/prices",
  source_date: "2026-12-01",
  source_date_kind: "read",
  confidence: "high",
} as const;
const FILE = {
  source: "file",
  source_name: "מחירון.pdf",
  source_place: "1",
  source_date: "2026-11-01",
  source_date_kind: "document",
  confidence: "high",
} as const;
const price = (name: string, amount: string, more: object = {}) => ({
  name,
  price_kind: "fixed",
  price_amount: amount,
  ...more,
});
const FACTS: SuggestedFact[] = [
  // Two sources that differ, and the Brain has neither.
  { ...SITE, kind: "service", fields: price("קראטין", "550.00"), quote: "קראטין 550" },
  { ...FILE, kind: "service", fields: price("קראטין", "600.00"), quote: "קראטין 600" },
  // A source against the Brain (90), and a near name that is the same service.
  { ...SITE, kind: "service", fields: price("תספורת גבר", "100.00"), quote: "תספורת גבר 100" },
  { ...FILE, kind: "service", fields: price("תספורת גברים", "80.00"), quote: "תספורת גברים 80" },
  // The same fact from two places: one line.
  { ...SITE, kind: "service", fields: price("גבות", "50.00"), quote: "גבות 50" },
  { ...FILE, kind: "service", fields: price("גבות", "50.00"), quote: "גבות 50 ₪" },
  // A description with another amount than the price.
  {
    ...SITE,
    kind: "service",
    fields: price("פן", "80.00", { description: "כולל פן בתוספת 50 ש״ח" }),
  },
  // Against the Brain, and the Brain is kept.
  { ...SITE, kind: "service", fields: price("שטיפה", "35.00"), quote: "שטיפה 35" },
  // Two that differ, settled with a value of the owner's own.
  { ...SITE, kind: "service", fields: price("לק ג׳ל", "120.00"), quote: "לק ג׳ל 120" },
  { ...FILE, kind: "service", fields: price("לק ג׳ל", "140.00"), quote: "לק ג׳ל 140" },
];
// Nine lines: the two גבות are one.
const LINES = 9;

test("conflicts: the owner settles each kind of disagreement, and the rest closes with it", async ({
  page,
}) => {
  const id = await newBusiness(page, "conflicts");
  const details = `${webUrl}/businesses/${id}/details`;
  const api = `/v1/businesses/${id}`;
  await callApi(
    page,
    "POST",
    `${api}/brain/services`,
    price("תספורת גבר", "90", { duration_minutes: 30 }),
  );
  await callApi(page, "POST", `${api}/brain/services`, price("שטיפה", "30"));
  await suggestFacts(page, id, FACTS);

  const main = page.locator("main");
  const waiting = main.getByRole("region", { name: t("title") });
  const card = (name: string) =>
    waiting.locator('[data-slot="card"]').filter({ has: page.getByRole("heading", { name }) });
  const settle = (name: string) =>
    card(name).getByRole("button", { name: c("approveChosenOf", { name }), exact: true });
  const said = page.locator(":focus");
  const badge = page
    .getByRole("navigation", { name: he("Sidebar.navLabel") })
    .getByRole("link", { name: he("Sidebar.details") });
  const services = async () =>
    (
      await callApi<{ services: { name: string; price_amount: string }[] }>(
        page,
        "GET",
        `${api}/brain`,
      )
    ).services;
  const priceOf = async (name: string) =>
    Number((await services()).find((one) => one.name === name)?.price_amount);
  const open = async (text: string) => {
    const summary = waiting.locator("summary").filter({ hasText: text }).first();
    const shut = await summary.evaluate((one) => !(one.parentElement as HTMLDetailsElement).open);
    if (shut) await summary.click();
  };

  // Ten suggestions, nine lines: the page, the tab and the badge count a duplicate once. Four cards: no value is chosen
  // and nothing can be approved before one is.
  await page.goto(details);
  await expect(badge).toContainText(String(LINES));
  await expect(waiting.locator('[data-slot="card"]')).toHaveCount(4);
  await expect(waiting.getByRole("radio", { checked: true })).toHaveCount(0);
  await expect(settle("קראטין")).toBeDisabled();
  await expect(card("קראטין").getByRole("radio")).toHaveCount(2);
  await expect(card("תספורת גבר").getByRole("radio")).toHaveCount(2);
  await expect(card("תספורת גבר")).toContainText(c("brainNow"));
  await expect(card("תספורת גבר")).toContainText("הוזן על ידך ב־");
  // Each value has its place, quote and the date with its kind.
  await expect(card("קראטין")).toContainText(/מחירון\.pdf.*קראטין 600/s);
  await expect(card("קראטין")).toContainText(he("Sources.document", { date: "נובמבר 2026" }));
  await expect(card("קראטין")).toContainText(he("Sources.read", { date: "1 בדצמבר 2026" }));
  await shot(page, "cards-he-1280");

  // The same on a phone, in both languages, and the English page. Nothing is wider than the screen, and every box and
  // radio is a 44 px target (T221 audit, note 4).
  for (const [locale, prefix] of [
    ["he", ""],
    ["en", "/en"],
  ] as const) {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(`${webUrl}${prefix}/businesses/${id}/details`);
    const region = main.getByRole("region", {
      name: msg(locale, "Suggestions.title"),
    });
    await expect(region.locator('[data-slot="card"]')).toHaveCount(4);
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow, `sideways scroll in ${locale} at 390`).toBe(0);
    const small = await main
      .locator(
        'a, button, summary, label:has(input[type="checkbox"]), label:has(input[type="radio"])',
      )
      .evaluateAll((all) =>
        all
          .map((one) => ({ text: one.textContent, box: one.getBoundingClientRect() }))
          .filter(({ box }) => box.width > 0 && (box.height < 43.5 || box.width < 43.5))
          .map(({ text, box }) => `${text}: ${box.width} x ${box.height}`),
      );
    expect(small, `smaller than 44 px in ${locale} at 390`).toEqual([]);
    await shot(page, `cards-${locale}-390`);
  }
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto(`${webUrl}/en/businesses/${id}/details`);
  await shot(page, "cards-en-1280");

  // Two sources that differ: the keyboard picks one (arrows, then Tab to the button), and both close with it. The focus
  // lands on what came of it.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(details);
  const keratin = card("קראטין");
  await keratin.getByRole("radio").first().focus();
  await page.keyboard.press("ArrowDown");
  await expect(keratin.getByRole("radio").nth(1)).toBeChecked();
  await expect(settle("קראטין")).toBeEnabled();
  await page.keyboard.press("Tab");
  await expect(settle("קראטין")).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(said).toHaveText(c("settled"));
  await expect(card("קראטין")).toHaveCount(0);
  await page.setViewportSize({ width: 1280, height: 800 });
  await expect(badge).toContainText(String(LINES - 2));
  expect((await services()).filter((one) => one.name === "קראטין")).toHaveLength(1);
  expect(await priceOf("קראטין")).toBe(600);

  // The Brain's value is kept: nothing changes there, and the suggestion closes.
  await page.goto(details);
  const rinse = card("שטיפה");
  // The whole tile chooses, not only the line of the value: a tap on where the value came from is enough.
  await rinse.getByText("הוזן על ידך ב־").click();
  await expect(rinse.getByRole("radio", { name: new RegExp(c("brainNow")) })).toBeChecked();
  const keepIt = rinse.getByRole("button", { name: c("keepOf", { name: "שטיפה" }), exact: true });
  await expect(keepIt).toBeEnabled();
  await expect(rinse.getByRole("button", { name: c("approveChosen") })).toHaveCount(0);
  await keepIt.click();
  await expect(said).toHaveText(c("brainKept"));
  expect(await priceOf("שטיפה")).toBe(30);
  await expect(badge).toContainText(String(LINES - 3));

  // A near name: asked about, never assumed. Linking it makes it a value of the entry's card; the entry keeps its
  // name when the new price is approved.
  await page.goto(details);
  await expect(card("תספורת גבר").getByRole("radio")).toHaveCount(2);
  await open("תספורת גברים");
  await expect(waiting).toContainText(c("service.similar"));
  await waiting
    .getByRole("button", { name: c("service.sameOf", { name: "תספורת גבר" }) })
    .first()
    .click();
  await expect(said).toHaveText(c("linkedEntry"));
  await expect(card("תספורת גבר").getByRole("radio")).toHaveCount(3);
  await expect(waiting.locator("summary").filter({ hasText: "תספורת גברים" })).toHaveCount(0);
  await card("תספורת גבר").getByRole("radio", { name: /80/ }).check();
  await settle("תספורת גבר").click();
  await expect(said).toHaveText(c("settled"));
  expect(await priceOf("תספורת גבר")).toBe(80);
  const names = (await services()).map((one) => one.name);
  expect(names).toContain("תספורת גבר");
  expect(names).not.toContain("תספורת גברים");
  await expect(badge).toContainText(String(LINES - 5));

  // "Another value": the edit page of one of them lists the others, and saving closes them.
  await page.goto(details);
  await card("לק ג׳ל")
    .getByRole("link", { name: c("otherOf", { name: "לק ג׳ל" }) })
    .click();
  await expect(main).toContainText(c("otherValues"));
  await expect(main).toContainText("לק ג׳ל 140");
  await shot(page, "other-value-he-1280");
  await field(page, "services.priceAmount").fill("130");
  await main.getByRole("button", { name: t("save") }).click();
  await expect(page).toHaveURL(details);
  expect(await priceOf("לק ג׳ל")).toBe(130);
  await expect(card("לק ג׳ל")).toHaveCount(0);
  await expect(badge).toContainText(String(LINES - 7));

  // What is left is a duplicate (one line, both sources) and an amount that is not the price. Both go in bulk, and the
  // duplicate goes with every one of its ids: one entry, both suggestions approved.
  await page.goto(details);
  await expect(waiting.locator('[data-slot="card"]')).toHaveCount(0);
  await open("גבות");
  await expect(waiting).toContainText(c("alsoIn"));
  await expect(waiting).toContainText("מחירון.pdf");
  await open("פן");
  await expect(waiting).toContainText(c("priceWarning", { described: "50", price: "80" }));
  await shot(page, "line-merged-warning-he-1280");
  await waiting.getByRole("checkbox", { name: t("select", { name: "גבות" }) }).check();
  await waiting.getByRole("checkbox", { name: t("select", { name: "פן" }) }).check();
  await waiting.getByRole("button", { name: t("approveChosen") }).click();
  const two = /two \{(.*?)\}/.exec(t("approvedMany"))![1]!;
  await expect(said).toHaveText(two);
  const after = await services();
  expect(after.filter((one) => one.name === "גבות")).toHaveLength(1);
  expect(after.filter((one) => one.name === "פן")).toHaveLength(1);
  const left = await callApi<{ waiting: number }>(page, "GET", `${api}/proposals/count`);
  expect(left.waiting, "nothing waits").toBe(0);
});
