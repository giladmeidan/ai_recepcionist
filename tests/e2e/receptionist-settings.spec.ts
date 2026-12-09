import { expect, test, type Locator, type Page } from "@playwright/test";
import { addInterview, addMember, emailOf, preferencesSource } from "./support/admin-sql";
import { callApi } from "./support/api";
import { expectHebrewRtl, signUp } from "./support/auth";
import { publishSalon, t as playground } from "./support/chat";
import { newBusiness } from "./support/details";
import { he, msg, type Locale } from "./support/messages";
import { webUrl } from "./support/ports";
import { shot } from "./support/shots";
import { suggestFacts } from "./support/suggestions";

// T211 step 3, "הגדרות מזכירה" in a real browser. The API behind it has a scripted model (`support/chat_api.py`,
// `preferences_suggest`): from the interview below it suggests a tone, short replies, a greeting, English (its quote
// "דוברי אנגלית") and the handoff (its quote "תלונות תעבירו אליי"), and says nothing of topics, so code adds the fixed
// default. The interview is written straight to the table (no route writes the owner's side without a model turn).
// Screenshots go to `E2E_SHOTS` (`E2E_SHOTS=tasks/evidence/T211 make e2e E2E_ARGS='-g receptionist'`).

test.setTimeout(180_000);

const r = (key: string, values?: Record<string, string>, locale: Locale = "he") =>
  msg(locale, `Receptionist.${key}`, values);
const INTERVIEW = ["היי, אנחנו מספרה קטנה בחיפה. הרבה תיירים דוברי אנגלית.", "תלונות תעבירו אליי"];
const EDITED_GREETING = "שלום, כאן המזכירה הדיגיטלית של הסלון. נשמח לעזור!";

type Stored = { preferences: { languages: string[]; tone?: string; reply_length?: string } };
const brainOf = (page: Page, id: string) =>
  callApi<Stored>(page, "GET", `/v1/businesses/${id}/brain`);

async function noSidewaysScroll(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, "the page does not scroll sideways").toBe(0);
}

// The page in a language at a width, with its screenshot.
async function look(page: Page, id: string, locale: Locale, width: number, name: string) {
  await page.setViewportSize({ width, height: 900 });
  await page.goto(`${locale === "en" ? "/en" : ""}/businesses/${id}/receptionist`);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(r("title", {}, locale));
  await expect(page.locator("html")).toHaveAttribute("dir", locale === "en" ? "ltr" : "rtl");
  await noSidewaysScroll(page);
  await shot(page, `receptionist-${name}-${locale}-${width}`);
}

test("receptionist settings: suggest, approve, edit and approve, reject, save with undo, English, publish, the playground speaks by them", async ({
  page,
}) => {
  const id = await newBusiness(page, "receptionist");
  const api = `/v1/businesses/${id}`;
  await publishSalon(page, id);
  addInterview(id, INTERVIEW);
  const screen = `${webUrl}/businesses/${id}/receptionist`;

  // From the sidebar, whose one current item follows the page; the draft banner names the live version.
  await page.goto(`/businesses/${id}`);
  const sidebar = page.getByRole("navigation", { name: he("Sidebar.navLabel") });
  const names = await sidebar.getByRole("link").allInnerTexts();
  const places = [he("Sidebar.details"), he("Sidebar.receptionist"), he("Sidebar.playground")];
  expect(names.filter((name) => places.includes(name.trim()))).toEqual(places);
  await sidebar.getByRole("link", { name: he("Sidebar.receptionist") }).click();
  await expect(page).toHaveURL(screen);
  await expectHebrewRtl(page);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(r("title"));
  await expect(sidebar.locator("[aria-current]")).toHaveText(he("Sidebar.receptionist"));

  const main = page.locator("main");
  const said = page.locator(":focus");
  const field = (key: string) => main.getByLabel(r(key), { exact: true });
  const save = main.getByRole("button", { name: he("DetailsForm.save") });
  const english = main.getByRole("switch", { name: r("languages.english") });
  const length = (name: "short" | "balanced" | "detailed") =>
    main.getByRole("radio", { name: r(`lengths.${name}`) });
  const suggest = main.getByRole("button", { name: r("suggest.button") });
  const cards = main.locator('[data-slot="card"]').filter({
    has: page.getByRole("link", { name: r("suggestion.edit") }),
  });

  // Nothing is stored: the profile invites the first one and names what is empty, each a link to its group; the status
  // names the version customers hear; the six fields are there with their hints, empty, English off, no length chosen.
  await expect(main).toContainText(r("status.live", { version: "1" }));
  await expect(
    main.getByRole("heading", { level: 2, name: r("profile.emptyTitle") }),
  ).toBeVisible();
  await expect(main).not.toContainText(r("status.savedAfter", { version: "1" }));
  for (const group of ["speech", "greeting", "boundaries"]) {
    await expect(main.locator(`#receptionist-${group}`)).toBeVisible();
  }
  await page.setViewportSize({ width: 390, height: 900 });
  await noSidewaysScroll(page);
  await shot(page, "receptionist-empty-he-390");
  await page.setViewportSize({ width: 1280, height: 900 });
  await main
    .getByRole("link", { name: r("fields.greeting"), exact: true })
    .first()
    .click();
  await expect(page).toHaveURL(`${screen}#receptionist-greeting`);
  for (const [label, hint] of [
    ["style.tone", "style.toneHint"],
    ["style.greeting", "style.greetingHint"],
    ["handoff.label", "handoff.hint"],
    ["topics.label", "topics.hint"],
  ] as const) {
    await expect(main.getByLabel(r(label), { exact: true })).toHaveValue("");
    await expect(main.getByText(r(hint))).toBeVisible();
  }
  await expect(main.getByText(r("style.replyLengthHint"))).toBeVisible();
  await expect(main.getByText(r("languages.englishHint"))).toBeVisible();
  await expect(english).not.toBeChecked();
  for (const name of ["short", "balanced", "detailed"] as const) {
    await expect(length(name)).not.toBeChecked();
  }
  expect(preferencesSource(id), "no row yet").toBe("");

  // The button: one suggestion, field by field, the owner's words once, the fixed text marked as such.
  await suggest.click();
  await expect(said).toHaveText(r("suggest.done.suggested"));
  await expect(cards).toHaveCount(1);
  const card = cards.first();
  await expect(card.locator("dt")).toHaveText(
    ["tone", "reply_length", "greeting", "languages", "topics_to_avoid", "handoff_rules"].map(
      (name) => r(`fields.${name}`),
    ),
  );
  await expect(card).toContainText("חם וידידותי");
  await expect(card).toContainText(r("lengths.short"));
  await expect(card.getByText(r("suggestion.default"), { exact: true })).toHaveCount(1);
  const topics = card.locator("dd").filter({ hasText: "ייעוץ רפואי" });
  await expect(topics.getByText(r("suggestion.default"), { exact: true })).toBeVisible();
  const handoff = card.locator("dd").filter({ hasText: "ובקשה לדבר עם הבעלים" });
  await expect(handoff.getByText(r("suggestion.default"), { exact: true })).toHaveCount(0);
  await expect(card.getByText(r("suggestion.quote"))).toBeVisible();
  await expect(card).toContainText("תלונות תעבירו אליי");
  await expect(card).toContainText("דוברי אנגלית");
  await expect(main).not.toContainText(r("suggest.problems.generic"));
  expect(preferencesSource(id), "a suggestion writes nothing").toBe("");
  for (const width of [390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await noSidewaysScroll(page);
    await shot(page, `receptionist-suggestion-he-${width}`);
  }
  await page.setViewportSize({ width: 1280, height: 900 });

  // Pressed again while it waits: every field is covered, so there is nothing to suggest (no second suggestion).
  await suggest.click();
  await expect(said).toHaveText(r("suggest.done.all_set"));
  await expect(cards).toHaveCount(1);

  // Approved as it is: the Brain has it, as the agent's (source interview), and the form shows it.
  await card.getByRole("button", { name: r("suggestion.approve"), exact: true }).click();
  await expect(said).toHaveText(r("suggestion.approved"));
  await expect(cards).toHaveCount(0);
  expect(preferencesSource(id)).toBe("interview");
  await expect(field("style.tone")).toHaveValue("חם וידידותי");
  await expect(length("short")).toBeChecked();
  await expect(field("topics.label")).toHaveValue("ייעוץ רפואי, והמלצות על עסקים אחרים");
  await expect(field("handoff.label")).toHaveValue("תלונות, ובקשה לדבר עם הבעלים");
  await expect(english).toBeChecked();
  expect((await brainOf(page, id)).preferences.languages, "Hebrew first").toEqual(["he", "en"]);

  // Edited and approved, on its own page: it comes back here, and what is stored is the owner's.
  await suggestFacts(page, id, [
    {
      kind: "preferences",
      source: "interview",
      fields: { greeting: "שלום מהסוכן" },
      quote: INTERVIEW[1]!,
    },
  ]);
  await page.goto(screen);
  await expect(cards).toHaveCount(1);
  await expect(cards.first()).toContainText("שלום מהסוכן");
  await cards
    .first()
    .getByRole("link", { name: r("suggestion.edit") })
    .click();
  await expect(page).toHaveURL(/\/details\/suggestions\//);
  await page
    .getByLabel(he("DetailsForm.preferences.greeting"), { exact: true })
    .fill(EDITED_GREETING);
  await main.getByRole("button", { name: he("Suggestions.save") }).click();
  await expect(page).toHaveURL(screen);
  await expect(said).toHaveText(r("suggestion.approved"));
  await expect(field("style.greeting")).toHaveValue(EDITED_GREETING);
  expect(preferencesSource(id), "edited and approved is the owner's").toBe("owner");

  // Rejected: gone from the page, and the Brain is as it was.
  await suggestFacts(page, id, [
    {
      kind: "preferences",
      source: "interview",
      fields: { topics_to_avoid: "נושא שלא יאושר" },
    },
  ]);
  await page.goto(screen);
  await expect(cards).toHaveCount(1);
  await cards
    .first()
    .getByRole("button", { name: r("suggestion.reject"), exact: true })
    .click();
  await expect(said).toHaveText(r("suggestion.rejected"));
  await expect(cards).toHaveCount(0);
  await expect(main).not.toContainText("נושא שלא יאושר");
  await expect(field("topics.label")).toHaveValue("ייעוץ רפואי, והמלצות על עסקים אחרים");
  await page.reload();
  await expect(cards).toHaveCount(0);

  // Saved in one go, with an undo that gives the text back; the focus goes to the outcome.
  await field("style.tone").fill("רשמי ומנומס");
  await length("detailed").check();
  await save.click();
  await expect(main.getByRole("status").filter({ hasText: he("DetailsForm.saved") })).toBeVisible();
  await expect(save).toBeFocused();
  expect(preferencesSource(id)).toBe("owner");
  expect((await brainOf(page, id)).preferences).toMatchObject({
    tone: "רשמי ומנומס",
    reply_length: "detailed",
  });
  await main.getByRole("button", { name: he("Undo.submit") }).click();
  await expect(main).toContainText(he("Undo.done"));
  await expect(field("style.tone")).toHaveValue("חם וידידותי");
  await expect(length("short")).toBeChecked();
  expect((await brainOf(page, id)).preferences).toMatchObject({
    tone: "חם וידידותי",
    reply_length: "short",
  });

  // English off and on: Hebrew stays first in what is stored, both ways.
  await english.uncheck();
  await save.click();
  await expect(main.getByRole("status").filter({ hasText: he("DetailsForm.saved") })).toBeVisible();
  expect((await brainOf(page, id)).preferences.languages).toEqual(["he"]);
  await english.check();
  await length("detailed").check();
  await save.click();
  await expect(main.getByRole("status").filter({ hasText: he("DetailsForm.saved") })).toBeVisible();
  expect((await brainOf(page, id)).preferences).toMatchObject({
    languages: ["he", "en"],
    reply_length: "detailed",
  });
  await page.reload();
  await expect(english).toBeChecked();
  await expect(length("detailed")).toBeChecked();

  // Saved is not published: the screen says that saves came after version 1, and a new chat still opens with the
  // greeting of version 1.
  await page.goto(screen);
  await expect(main).toContainText(r("status.savedAfter", { version: "1" }));
  await expect(main.getByRole("heading", { level: 2, name: "חם וידידותי" })).toBeVisible();
  const chat = (locale: Locale) => ({
    start: page.getByRole("button", {
      name: playground("newChatOn", { version: "2" }, locale),
    }),
    started: page.getByRole("region", { name: playground("transcript", {}, locale) }),
  });
  const base = (locale: Locale) =>
    `${webUrl}${locale === "en" ? "/en" : ""}/businesses/${id}/playground`;
  await page.goto(base("he"));
  await page.getByRole("button", { name: playground("newChatOn", { version: "1" }) }).click();
  await expect(page).toHaveURL(/[?&]chat=[0-9a-f-]{36}$/);
  const transcript = page.getByRole("region", { name: playground("transcript") });
  await expect(transcript).toContainText("שלום, אני המזכירה הדיגיטלית של");
  await expect(transcript).not.toContainText(EDITED_GREETING);

  // Published: version 2, and a new chat opens with the new greeting, in both languages of the screen.
  await callApi(page, "POST", `${api}/snapshots`);
  await page.goto(screen);
  await expect(main).toContainText(r("status.live", { version: "2" }));
  await expect(main).not.toContainText(r("status.savedAfter", { version: "2" }));
  for (const locale of ["he", "en"] as const) {
    await page.goto(base(locale));
    await chat(locale).start.click();
    await expect(page).toHaveURL(/[?&]chat=[0-9a-f-]{36}$/);
    await expect(chat(locale).started).toContainText(EDITED_GREETING);
    await noSidewaysScroll(page);
    await shot(page, `receptionist-playground-${locale}-1280`);
  }
  await page.setViewportSize({ width: 390, height: 900 });
  await shot(page, "receptionist-playground-en-390");
  await page.setViewportSize({ width: 1280, height: 900 });

  // The old section address lands here, in each language, and the facts tab's preferences row leads here too.
  await page.goto(`${webUrl}/businesses/${id}/details/preferences`);
  await expect(page).toHaveURL(screen);
  await page.goto(`${webUrl}/en/businesses/${id}/details/preferences`);
  await expect(page).toHaveURL(`${webUrl}/en/businesses/${id}/receptionist`);
  await page.goto(`${webUrl}/businesses/${id}/details?view=facts&section=preferences`);
  await expect(main.locator(`a[href$="/businesses/${id}/receptionist"]`).first()).toBeVisible();

  // The screen in both languages at a phone's width and a desk's: no sideways scroll, the same fields.
  for (const locale of ["he", "en"] as const) {
    for (const width of [390, 1280]) await look(page, id, locale, width, "settings");
  }
  await expect(page.getByLabel(r("style.tone", {}, "en"), { exact: true })).toHaveValue(
    "חם וידידותי",
  );
  await expect(page.getByRole("switch", { name: r("languages.english", {}, "en") })).toBeChecked();
});

// The form has one Save, so what is typed and not saved must survive what else happens on the page (review C1, C2).
// The interview says nothing of English, so the scripted agent suggests no language: the switch can only be the owner's.
const NO_ENGLISH = ["היי, אנחנו מספרה קטנה בחיפה.", "תלונות תעבירו אליי"];

test("receptionist settings: unsaved changes survive an approval, and a refused save never reaches the next one", async ({
  page,
}) => {
  const id = await newBusiness(page, "recepdraft");
  addInterview(id, NO_ENGLISH);
  await page.goto(`/businesses/${id}/receptionist`);
  const main = page.locator("main");
  const said = page.locator(":focus");
  const field = (key: string) => main.getByLabel(r(key), { exact: true });
  const save = main.getByRole("button", { name: he("DetailsForm.save") });
  const unsaved = main.getByText(he("DetailsForm.unsaved"));
  const english = main.getByRole("switch", { name: r("languages.english") });
  const approve = main.getByRole("button", { name: r("suggestion.approve"), exact: true });

  await expect(unsaved).toHaveCount(0);

  // The agent's card sits one gap above the form, like every card of the page (the empty live region under it takes
  // no room of its own): 20 px, not 36.
  const top = async (card: Locator) => (await card.boundingBox())!;
  const asking = main
    .locator('[data-slot="card"]')
    .filter({ has: page.getByRole("button", { name: r("suggest.button") }) });
  const first = main
    .locator('[data-slot="card"]')
    .filter({ has: page.getByLabel(r("style.tone"), { exact: true }) });
  const above = await top(asking);
  const below = await top(first);
  expect(below.y - (above.y + above.height), "the gap under the agent's card").toBeLessThanOrEqual(
    21,
  );

  await main.getByRole("button", { name: r("suggest.button") }).click();
  await expect(said).toHaveText(r("suggest.done.suggested"));
  await expect(approve).toBeVisible();

  // An empty text field keeps the page's direction (its placeholder is on the right in Hebrew); one with text follows its
  // first letter, which the owner's own words, in either language, need.
  for (const key of ["style.tone", "style.greeting", "handoff.label", "topics.label"]) {
    await expect(field(key)).not.toHaveAttribute("dir", /./);
    expect(await field(key).evaluate((el) => getComputedStyle(el).direction), key).toBe("rtl");
  }
  await field("style.tone").fill("friendly");
  await expect(field("style.tone")).toHaveAttribute("dir", "auto");
  await field("style.tone").fill("");
  await expect(field("style.tone")).not.toHaveAttribute("dir", /./);

  // The greeting's preview follows what is typed, before anything is saved.
  const preview = main.locator("#receptionist-greeting");
  await expect(preview).toContainText(r("greetingPreview.empty"));
  await field("style.greeting").fill("שלום מהסלון");
  await expect(preview).toContainText("שלום מהסלון");
  await expect(preview).not.toContainText(r("greetingPreview.empty"));
  await field("style.greeting").fill("");
  await expect(preview).toContainText(r("greetingPreview.empty"));

  // Typed and not saved: a handoff text and English. The marker says so.
  const typed = "תלונות רק אליי, ובקשות מיוחדות לצוות";
  await field("handoff.label").fill(typed);
  await english.check();
  await expect(unsaved).toBeVisible();
  await shot(page, "receptionist-unsaved-he-1280");

  // The suggestion is approved: what was not touched shows what the Brain has now, what was typed stays.
  await approve.click();
  await expect(said).toHaveText(r("suggestion.approved"));
  await expect(field("style.tone")).toHaveValue("חם וידידותי");
  await expect(field("handoff.label")).toHaveValue(typed);
  await expect(english).toBeChecked();
  await expect(unsaved).toBeVisible();
  const before = (await brainOf(page, id)).preferences;
  expect(before.languages, "English is not saved yet").toEqual(["he"]);
  expect(before).toMatchObject({ tone: "חם וידידותי", reply_length: "short" });

  // One Save: the owner's text and English are stored on top of what was approved, and the marker is gone.
  await save.click();
  await expect(main.getByRole("status").filter({ hasText: he("DetailsForm.saved") })).toBeVisible();
  await expect(unsaved).toHaveCount(0);
  expect((await brainOf(page, id)).preferences).toMatchObject({
    tone: "חם וידידותי",
    handoff_rules: typed,
    languages: ["he", "en"],
  });
});

test("receptionist settings: a save that was refused does not undo a suggestion approved after it", async ({
  page,
}) => {
  const id = await newBusiness(page, "recepstale");
  addInterview(id, NO_ENGLISH);
  await page.goto(`/businesses/${id}/receptionist`);
  const main = page.locator("main");
  const said = page.locator(":focus");
  const field = (key: string) => main.getByLabel(r(key), { exact: true });
  const save = main.getByRole("button", { name: he("DetailsForm.save") });
  const saved = main.getByRole("status").filter({ hasText: he("DetailsForm.saved") });

  await main.getByRole("button", { name: r("suggest.button") }).click();
  await expect(said).toHaveText(r("suggest.done.suggested"));

  // A greeting of 301 characters is refused, and the field says so.
  await field("style.greeting").fill("ש".repeat(301));
  await save.click();
  await expect(field("style.greeting")).toHaveAttribute("aria-invalid", "true");
  expect((await brainOf(page, id)).preferences, "nothing was saved").toBeNull();

  // The suggestion is approved: the tone and the handoff are the Brain's, and the form shows them.
  await main.getByRole("button", { name: r("suggestion.approve"), exact: true }).click();
  await expect(said).toHaveText(r("suggestion.approved"));
  await expect(field("style.tone")).toHaveValue("חם וידידותי");
  await expect(field("handoff.label")).toHaveValue("תלונות, ובקשה לדבר עם הבעלים");

  // The greeting is fixed and saved: the approved tone and handoff are still there afterwards, not blanked.
  await field("style.greeting").fill("שלום, כאן המזכירה הדיגיטלית");
  await save.click();
  await expect(saved).toBeVisible();
  expect((await brainOf(page, id)).preferences).toMatchObject({
    tone: "חם וידידותי",
    handoff_rules: "תלונות, ובקשה לדבר עם הבעלים",
    greeting: "שלום, כאן המזכירה הדיגיטלית",
  });
});

test("receptionist settings: a viewer sees the values and a waiting suggestion and has no control", async ({
  page,
  browser,
}) => {
  const id = await newBusiness(page, "receptowner");
  const api = `/v1/businesses/${id}`;
  await callApi(page, "PUT", `${api}/brain/preferences`, {
    tone: "חם וידידותי",
    reply_length: "short",
    greeting: "שלום, כאן המזכירה הדיגיטלית",
    languages: ["he", "en"],
    topics_to_avoid: "ייעוץ רפואי",
    handoff_rules: "תלונות",
  });
  await suggestFacts(page, id, [
    {
      kind: "preferences",
      source: "interview",
      fields: { tone: "רשמי ומנומס" },
      quote: "תלונות תעבירו אליי",
    },
  ]);

  const other = await browser.newContext({ baseURL: webUrl });
  const viewer = await other.newPage();
  await viewer.goto("/sign-up");
  await signUp(viewer, emailOf("receptviewer"));
  await expect(viewer).toHaveURL(`${webUrl}/businesses`);
  addMember(id, emailOf("receptviewer"), "viewer");

  await viewer.goto(`/businesses/${id}/receptionist`);
  const main = viewer.locator("main");
  await expect(main).toContainText(r("readOnly"));
  await expect(main).toContainText("חם וידידותי");
  await expect(main).toContainText("ייעוץ רפואי");
  await expect(main).toContainText(r("lengths.short"));
  await expect(main.locator("dt").getByText(r("languages.english"), { exact: true })).toBeVisible();
  // The profile is there to read, with no hint that asks to edit.
  await expect(main.getByRole("heading", { level: 2, name: "חם וידידותי" })).toBeVisible();
  await expect(main).not.toContainText(r("profile.hintsTitle"));
  // The suggestion is shown, with no way to decide it, and no button to ask for one, no field, no save.
  await expect(main).toContainText("רשמי ומנומס");
  await expect(main.getByRole("button")).toHaveCount(0);
  await expect(main.getByRole("link", { name: r("suggestion.edit") })).toHaveCount(0);
  await expect(main.getByRole("textbox")).toHaveCount(0);
  await expect(main.getByRole("switch")).toHaveCount(0);
  await expect(main.getByRole("radio")).toHaveCount(0);
  await noSidewaysScroll(viewer);
  await shot(viewer, "receptionist-viewer-he-1280");
  await viewer.setViewportSize({ width: 390, height: 900 });
  await noSidewaysScroll(viewer);
  await shot(viewer, "receptionist-viewer-he-390");
  await other.close();
});
