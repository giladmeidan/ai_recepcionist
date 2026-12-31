import { expect, test, type Locator, type Page } from "@playwright/test";
import {
  addInterview,
  addMember,
  emailOf,
  preferencesSource,
  runBusinessSql,
} from "./support/admin-sql";
import { callApi } from "./support/api";
import { expectHebrewRtl, signUp } from "./support/auth";
import { publishSalon, t as playground } from "./support/chat";
import { newBusiness } from "./support/details";
import { he, msg, type Locale } from "./support/messages";
import { webUrl } from "./support/ports";
import { publishDraft } from "./support/publish";
import { shot } from "./support/shots";
import { suggestFacts } from "./support/suggestions";

// T211 step 3, "הגדרות המזכירה" in a real browser. The API behind it has a scripted model (`support/chat_api.py`,
// `preferences_suggest`): from the interview below it suggests a tone, short replies, a greeting, English (its quote
// "דוברי אנגלית") and the handoff (its quote "תלונות תעבירו אליי"), and says nothing of topics, so code adds the fixed
// default. The interview is written straight to the table (no route writes the owner's side without a model turn).
// Screenshots go to `E2E_SHOTS` (`E2E_SHOTS=tasks/evidence/T211 make e2e E2E_ARGS='-g receptionist'`).

test.setTimeout(180_000);

const r = (key: string, values?: Record<string, string>, locale: Locale = "he") =>
  msg(locale, `Receptionist.${key}`, values);
const INTERVIEW = ["היי, אנחנו מספרה קטנה בחיפה. הרבה תיירים דוברי אנגלית.", "תלונות תעבירו אליי"];
const EDITED_GREETING = "שלום, כאן המזכירה הדיגיטלית של הסלון. נשמח לעזור!";

// T301: the screen has two forms and one Save, at the bottom of the page (the owner's decision of 2026-12-10); it sends
// the parts that were changed, each by its own request.
const pageSave = (main: Locator) =>
  main.getByRole("button", { name: he("DetailsForm.save"), exact: true });

type Stored = { preferences: { languages: string[]; tone?: string; reply_length?: string } };
const brainOf = (page: Page, id: string) =>
  callApi<Stored>(page, "GET", `/v1/businesses/${id}/brain`);

// One field's row of an open suggestion, and its choice.
const row = (card: Locator, field: string) =>
  card.getByRole("listitem").filter({
    has: card.page().getByRole("heading", { level: 3, name: r(`fields.${field}`), exact: true }),
  });
const pick = (card: Locator, field: string, value: "approve" | "edit" | "reject") =>
  row(card, field)
    .getByRole("radio", { name: r(`suggestion.choice.${value}`), exact: true })
    .check();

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
  // The page's Save is stuck to the foot of the window: the whole-page picture is taken from the foot, where it rests,
  // and the picture of the window as the owner first sees it (the bar over the cards) is its own file.
  await shot(page, `receptionist-${name}-${locale}-${width}-window`, false);
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  await shot(page, `receptionist-${name}-${locale}-${width}`);
}

test("receptionist settings: suggest, approve, edit and approve, reject, save with undo, English, publish, the playground speaks by them", async ({
  page,
}) => {
  const id = await newBusiness(page, "receptionist");
  const api = `/v1/businesses/${id}`;
  await publishSalon(page, id);
  // Version 1 needed a "when to hand over" to be published (T307's gate: here the owner's words); the draft this spec starts from has no
  // preferences, as its first step below expects, so the row that made it publishable is removed.
  runBusinessSql(`delete from public.preferences where business_id = '${id}'`);
  addInterview(id, INTERVIEW);
  const screen = `${webUrl}/businesses/${id}/receptionist`;

  // From the sidebar, whose one current item follows the page; the draft banner names the live version.
  await page.goto(`/businesses/${id}`);
  const sidebar = page.getByRole("navigation", { name: he("Sidebar.navLabel") });
  const names = await sidebar.getByRole("link").allInnerTexts();
  // The receptionist's own group comes before the business's (T366).
  const places = [he("Sidebar.receptionist"), he("Sidebar.playground"), he("Sidebar.details")];
  expect(names.filter((name) => places.includes(name.trim()))).toEqual(places);
  await sidebar.getByRole("link", { name: he("Sidebar.receptionist") }).click();
  await expect(page).toHaveURL(screen);
  await expectHebrewRtl(page);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(r("title"));
  await expect(sidebar.locator("[aria-current]")).toHaveText(he("Sidebar.receptionist"));

  const main = page.locator("main");
  const said = page.locator(":focus");
  const field = (key: string) => main.getByLabel(r(key), { exact: true });
  const save = pageSave(main);
  const english = main.getByRole("switch", { name: r("languages.english") });
  const length = (name: "short" | "balanced" | "detailed") =>
    main.getByRole("radio", { name: r(`lengths.${name}`), exact: true });
  const suggest = main.getByRole("button", { name: r("suggest.button") });
  const cards = main.locator('[data-slot="card"]').filter({
    has: page.getByRole("button", { name: r("suggestion.save") }),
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
  const fields = [
    "tone",
    "reply_length",
    "greeting",
    "languages",
    "topics_to_avoid",
    "handoff_rules",
  ];
  await expect(card.getByRole("heading", { level: 3 })).toHaveText(
    fields.map((name) => r(`fields.${name}`)),
  );
  await expect(card).toContainText("חם וידידותי");
  await expect(card).toContainText(r("lengths.short"));
  await expect(card.getByText(r("suggestion.default"), { exact: true })).toHaveCount(1);
  await expect(
    row(card, "topics_to_avoid").getByText(r("suggestion.default"), { exact: true }),
  ).toBeVisible();
  await expect(
    row(card, "handoff_rules").getByText(r("suggestion.default"), { exact: true }),
  ).toHaveCount(0);
  // Each field says where it came from once, in words of code (never the model's): the handoff has the owner's words
  // behind it, so it says the interview; the tone had none, so it is the agent's guess and never "from what you said".
  await expect(row(card, "handoff_rules")).toContainText(he("Sources.interview"));
  await expect(row(card, "handoff_rules")).not.toContainText(r("suggestion.reason.guessed"));
  await expect(row(card, "tone")).toContainText(r("suggestion.reason.guessed"));
  await expect(row(card, "tone").getByText(r("suggestion.guessed"), { exact: true })).toBeVisible();
  await expect(row(card, "tone")).not.toContainText(he("Sources.interview"));
  await expect(row(card, "topics_to_avoid")).toContainText(r("suggestion.reason.default"));
  await expect(card.getByText(r("suggestion.quote.interview"))).toBeVisible();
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

  // Approved all as it is: the Brain has it, as the agent's (source interview), and the form shows it. The press'
  // "there is a new suggestion" is gone once the suggestion is decided: the page never says two things that disagree.
  // "Approve all" would override a choice made on the screen, so it is not offered once one differs from the start.
  const approveAll = card.getByRole("button", { name: r("suggestion.approveAll"), exact: true });
  await expect(approveAll).toBeVisible();
  await pick(card, "handoff_rules", "reject");
  await expect(approveAll).toHaveCount(0);
  await pick(card, "handoff_rules", "approve");
  await expect(approveAll).toBeVisible();
  await approveAll.click();
  await expect(said).toHaveText(r("suggestion.approved"));
  await expect(cards).toHaveCount(0);
  await expect(main).not.toContainText(r("suggest.done.suggested"));
  await expect(main).not.toContainText(r("suggest.done.all_set"));
  expect(preferencesSource(id)).toBe("interview");
  await expect(field("style.tone")).toHaveValue("חם וידידותי");
  await expect(length("short")).toBeChecked();
  await expect(field("topics.label")).toHaveValue("ייעוץ רפואי, והמלצות על עסקים אחרים");
  await expect(field("handoff.label")).toHaveValue("תלונות, ובקשה לדבר עם הבעלים");
  await expect(english).toBeChecked();
  expect((await brainOf(page, id)).preferences.languages, "Hebrew first").toEqual(["he", "en"]);

  // Edited on the spot (the control of its kind, started from the suggestion) and saved: it is the owner's. The
  // suggestion's own page, which the Business Brain's list links to, still approves and comes back here.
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
  await pick(cards.first(), "greeting", "edit");
  const edit = row(cards.first(), "greeting").getByRole("textbox");
  await expect(edit).toHaveValue("שלום מהסוכן");
  await edit.fill(EDITED_GREETING);
  await cards
    .first()
    .getByRole("button", { name: r("suggestion.save") })
    .click();
  await expect(said).toHaveText(r("suggestion.approved"));
  await expect(cards).toHaveCount(0);
  await expect(field("style.greeting")).toHaveValue(EDITED_GREETING);
  expect(preferencesSource(id), "edited and approved is the owner's").toBe("owner");

  await suggestFacts(page, id, [
    {
      kind: "preferences",
      source: "interview",
      fields: { handoff_rules: "תלונות ושאלות על מחירים" },
      quote: INTERVIEW[1]!,
    },
  ]);
  const own = (await callApi<{ waiting: { id: string }[] }>(page, "GET", `${api}/proposals`))
    .waiting[0]!;
  await page.goto(`/businesses/${id}/details/suggestions/${own.id}`);
  await main.getByRole("button", { name: he("Suggestions.save") }).click();
  await expect(page).toHaveURL(screen);
  await expect(said).toHaveText(r("suggestion.approved"));
  await expect(field("handoff.label")).toHaveValue("תלונות ושאלות על מחירים");

  // Rejected: every field rejected is the suggestion rejected; gone from the page, and the Brain is as it was.
  await suggestFacts(page, id, [
    {
      kind: "preferences",
      source: "interview",
      fields: { topics_to_avoid: "נושא שלא יאושר" },
    },
  ]);
  await page.goto(screen);
  await expect(cards).toHaveCount(1);
  await pick(cards.first(), "topics_to_avoid", "reject");
  await cards
    .first()
    .getByRole("button", { name: r("suggestion.save") })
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
  await publishDraft(page, id);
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
  const save = pageSave(main);
  const unsaved = main.getByText(he("DetailsForm.unsaved"));
  const english = main.getByRole("switch", { name: r("languages.english") });
  const approve = main.getByRole("button", { name: r("suggestion.approveAll"), exact: true });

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
  const save = pageSave(main);
  const saved = main.getByRole("status").filter({ hasText: he("DetailsForm.saved") });

  await main.getByRole("button", { name: r("suggest.button") }).click();
  await expect(said).toHaveText(r("suggest.done.suggested"));

  // A greeting of 301 characters is refused, and the field says so.
  await field("style.greeting").fill("ש".repeat(301));
  await save.click();
  await expect(field("style.greeting")).toHaveAttribute("aria-invalid", "true");
  expect((await brainOf(page, id)).preferences, "nothing was saved").toBeNull();

  // The suggestion is approved: the tone and the handoff are the Brain's, and the form shows them.
  await main.getByRole("button", { name: r("suggestion.approveAll"), exact: true }).click();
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

test("receptionist settings: a viewer and an operator see the values and a waiting suggestion and have no control", async ({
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

  // A viewer and an operator read it the same way: the owner and an administrator edit, nobody else (review Q7).
  for (const role of ["viewer", "operator"] as const) {
    const other = await browser.newContext({ baseURL: webUrl });
    const viewer = await other.newPage();
    await viewer.goto("/sign-up");
    await signUp(viewer, emailOf(`recept${role}`));
    await expect(viewer).toHaveURL(`${webUrl}/businesses`);
    addMember(id, emailOf(`recept${role}`), role);

    await viewer.goto(`/businesses/${id}/receptionist`);
    const main = viewer.locator("main");
    await expect(main).toContainText(r("readOnly"));
    await expect(main).toContainText("חם וידידותי");
    await expect(main).toContainText("ייעוץ רפואי");
    await expect(main).toContainText(r("lengths.short"));
    await expect(
      main.locator("dt").getByText(r("languages.english"), { exact: true }),
    ).toBeVisible();
    // The profile is there to read, with no hint that asks to edit.
    await expect(main.getByRole("heading", { level: 2, name: "חם וידידותי" })).toBeVisible();
    await expect(main).not.toContainText(r("profile.hintsTitle"));
    // The suggestion is shown with its source and reason, with no way to decide it, no box to describe the receptionist
    // in, no button to ask for one, no field, no save.
    await expect(main).toContainText("רשמי ומנומס");
    await expect(main).toContainText(he("Sources.interview"));
    await expect(main).toContainText(r("suggestion.reason.replaces"));
    await expect(main.getByRole("button")).toHaveCount(0);
    await expect(main.getByRole("textbox")).toHaveCount(0);
    await expect(main.getByRole("switch")).toHaveCount(0);
    await expect(main.getByRole("radio")).toHaveCount(0);
    // What she may do is there to read as well (T301): the values, no control.
    await expect(main).toContainText(r("configuration.permissions.title"));
    await expect(main).toContainText(r("configuration.rules.conditions.complaint"));
    await expect(main).toContainText(r("configuration.outside.options.as_usual"));
    await noSidewaysScroll(viewer);
    if (role === "viewer") await shot(viewer, "receptionist-viewer-he-1280");
    await viewer.setViewportSize({ width: 390, height: 900 });
    await noSidewaysScroll(viewer);
    if (role === "viewer") await shot(viewer, "receptionist-viewer-he-390");
    await other.close();
  }
});

// T227: the owner describes the receptionist. The scripted model (`support/chat_api.py`) listens to the words of the
// description: "נעימה ומקצועית" is a tone, "בקצרה" short replies, "אם לקוח מתלונן" the handoff, each with those words as
// its quote; it says nothing of topics, so code adds the fixed default.
const DESCRIBED = "אני רוצה מזכירה נעימה ומקצועית, שעונה בקצרה. אם לקוח מתלונן, שתעביר אותו אלינו.";

const screenOf = (page: Page) => {
  const main = page.locator("main");
  return {
    main,
    said: page.locator(":focus"),
    field: (key: string) => main.getByLabel(r(key), { exact: true }),
    box: main.getByLabel(r("suggest.describe.label")),
    describe: main.getByRole("button", { name: r("suggest.describe.button") }),
    interview: main.getByRole("button", { name: r("suggest.button") }),
    save: pageSave(main),
    cards: main.locator('[data-slot="card"]').filter({
      has: page.getByRole("button", { name: r("suggestion.save") }),
    }),
  };
};

test("receptionist settings: describe it, review every field (one replaces a held value), decide, and the same words are not pushed again", async ({
  page,
}) => {
  const id = await newBusiness(page, "recepdescribe");
  const api = `/v1/businesses/${id}`;
  await callApi(page, "PUT", `${api}/brain/preferences`, {
    tone: "רשמי ומנומס",
    reply_length: null,
    greeting: null,
    languages: ["he"],
    topics_to_avoid: null,
    handoff_rules: null,
  });
  const screen = `${webUrl}/businesses/${id}/receptionist`;
  await page.goto(screen);
  const { main, said, field, box, describe, cards } = screenOf(page);

  // The box is the primary way, the interview's button is kept as the secondary one.
  await expect(main.getByRole("button", { name: r("suggest.button") })).toBeVisible();
  await box.fill(DESCRIBED);
  await describe.click();
  await expect(said).toHaveText(r("suggest.done.suggested"));
  await expect(box).toHaveValue("");
  await expect(cards).toHaveCount(1);
  const card = cards.first();
  await expect(card.getByRole("heading", { level: 3 })).toHaveText(
    ["tone", "reply_length", "topics_to_avoid", "handoff_rules"].map((name) => r(`fields.${name}`)),
  );
  expect(preferencesSource(id), "the row is still the owner's own save").toBe("owner");

  // The held tone: what is written now beside what is proposed, the replacement said, no choice made for the owner,
  // and no "approve all" (it would replace something).
  const tone = row(card, "tone");
  await expect(tone).toContainText(r("suggestion.current"));
  await expect(tone).toContainText("רשמי ומנומס");
  await expect(tone).toContainText("נעימה ומקצועית");
  await expect(tone).toContainText(r("suggestion.reason.replaces"));
  await expect(tone).toContainText(he("Sources.description"));
  for (const value of ["approve", "edit", "reject"] as const) {
    await expect(
      tone.getByRole("radio", { name: r(`suggestion.choice.${value}`) }),
    ).not.toBeChecked();
  }
  await expect(card.getByRole("button", { name: r("suggestion.approveAll") })).toHaveCount(0);
  // The others start approved; the fixed text is marked and says why; the quote is said once.
  const length = row(card, "reply_length");
  // The label says it is from the description, once, where her words stand behind the field (the handoff); the length
  // has none, so it is the agent's guess and never "from your description" (review U3, E2).
  await expect(row(card, "handoff_rules")).toContainText(he("Sources.description"));
  await expect(row(card, "handoff_rules")).not.toContainText(r("suggestion.reason.guessed"));
  await expect(length).toContainText(r("suggestion.reason.guessed"));
  await expect(length).not.toContainText(he("Sources.description"));
  await expect(length.getByRole("radio", { name: r("suggestion.choice.approve") })).toBeChecked();
  await expect(row(card, "topics_to_avoid")).toContainText(r("suggestion.default"));
  await expect(row(card, "topics_to_avoid")).toContainText(r("suggestion.reason.default"));
  await expect(card.getByText(r("suggestion.quote.description"))).toBeVisible();
  await expect(card).toContainText("אם לקוח מתלונן");
  await expect(main).not.toContainText("owner_description");
  for (const width of [390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await noSidewaysScroll(page);
    await shot(page, `receptionist-described-he-${width}`);
  }
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto(`${webUrl}/en/businesses/${id}/receptionist`);
  await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
  await noSidewaysScroll(page);
  await shot(page, "receptionist-described-en-1280");
  // Review U4: the owner's Hebrew words are laid out right to left inside the block of an English page, the bar on the
  // side the text starts from (the right).
  const quote = page.locator("blockquote").first();
  await expect(quote).toContainText("אם לקוח מתלונן");
  await expect(quote).toHaveCSS("border-right-width", "2px");
  await expect(quote).toHaveCSS("border-left-width", "0px");
  await page.setViewportSize({ width: 390, height: 900 });
  await noSidewaysScroll(page);
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto(screen);

  // Saved with a field that has no choice: nothing is written; the message names the field, its row is marked and has
  // the focus (review U2).
  await card.getByRole("button", { name: r("suggestion.save") }).click();
  await expect(main.getByRole("status").filter({ hasText: r("fields.tone") })).toHaveText(
    r("suggestion.problems.unchosen", { fields: r("fields.tone") }),
  );
  await expect(tone.getByRole("radiogroup")).toHaveAttribute("aria-invalid", "true");
  await expect(tone.getByText(r("suggestion.rowUnchosen"))).toBeVisible();
  await expect(tone.getByRole("radio").first()).toBeFocused();
  await expect(cards).toHaveCount(1);
  expect((await brainOf(page, id)).preferences).toMatchObject({ tone: "רשמי ומנומס" });

  // The keyboard reaches every control of a row: the radios are one stop, arrow keys move between the three.
  await tone.getByRole("radio", { name: r("suggestion.choice.approve") }).focus();
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("ArrowLeft");
  await expect(tone.getByRole("radio", { name: r("suggestion.choice.approve") })).toBeFocused();

  // The tone and the length edited with their own controls, the fixed topics text edited and left empty, the handoff
  // approved. The save is refused (an edit left empty); what was typed is still in the controls, and the second save
  // sends it (review minor 2: React empties the uncontrolled fields of a form after every action).
  const typed = "חם ומקצועי, כמו שאני כותבת";
  await pick(card, "tone", "edit");
  await row(card, "tone")
    .getByLabel(r("suggestion.editLabel", { field: r("fields.tone") }))
    .fill(typed);
  await pick(card, "reply_length", "edit");
  await row(card, "reply_length")
    .getByRole("radio", { name: r("lengths.detailed") })
    .check();
  await pick(card, "topics_to_avoid", "edit");
  await row(card, "topics_to_avoid")
    .getByLabel(r("suggestion.editLabel", { field: r("fields.topics_to_avoid") }))
    .fill("");
  await pick(card, "handoff_rules", "approve");
  await card.getByRole("button", { name: r("suggestion.save") }).click();
  await expect(said).toHaveText(r("suggestion.problems.editEmpty"));
  expect((await brainOf(page, id)).preferences).toMatchObject({ tone: "רשמי ומנומס" });
  await expect(
    row(card, "tone").getByLabel(r("suggestion.editLabel", { field: r("fields.tone") })),
  ).toHaveValue(typed);
  await expect(
    row(card, "reply_length").getByRole("radio", { name: r("lengths.detailed") }),
  ).toBeChecked();
  await pick(card, "topics_to_avoid", "reject");
  await card.getByRole("button", { name: r("suggestion.save") }).click();
  await expect(said).toHaveText(r("suggestion.partly"));
  await expect(cards).toHaveCount(0);
  await expect(main).not.toContainText(r("suggest.done.suggested"));
  await expect(field("style.tone")).toHaveValue(typed);
  await expect(main.getByRole("radio", { name: r("lengths.detailed"), exact: true })).toBeChecked();
  await expect(field("handoff.label")).toHaveValue("כשלקוח מתלונן");
  await expect(field("topics.label")).toHaveValue("");
  expect((await brainOf(page, id)).preferences).toMatchObject({
    tone: typed,
    reply_length: "detailed",
    handoff_rules: "כשלקוח מתלונן",
    topics_to_avoid: null,
  });

  // The same words again: what was decided is not pushed at the owner again, and that is information, not a fault.
  await box.fill(DESCRIBED);
  await describe.click();
  await expect(said).toHaveText(r("suggest.done.nothing_to_suggest"));
  await expect(said.locator('[data-slot="alert"]')).toHaveAttribute("data-tone", "info");
  await expect(cards).toHaveCount(0);
  await expect(box).toHaveValue(DESCRIBED);
});

test("receptionist settings: every way the box can fail says so, writes nothing and leaves it usable; a slow press holds nothing up", async ({
  page,
}) => {
  const id = await newBusiness(page, "recepstates");
  const screen = `${webUrl}/businesses/${id}/receptionist`;
  await page.goto(screen);
  const { main, said, field, box, describe, interview, save, cards } = screenOf(page);
  const problem = (key: string) => r(`suggest.problems.${key}`);

  // Too short and too long: nothing is asked, what was typed stays, the box is marked and the button works again.
  await box.fill("א");
  await describe.click();
  await expect(said).toHaveText(problem("descriptionEmpty"));
  await expect(said.locator('[data-slot="alert"]')).toHaveAttribute("data-tone", "danger");
  await expect(box).toHaveValue("א");
  await expect(box).toHaveAttribute("aria-invalid", "true");
  await expect(describe).toBeEnabled();
  await box.fill("ש".repeat(2001));
  await describe.click();
  await expect(said).toHaveText(problem("descriptionLong"));
  await expect(box).toHaveValue("ש".repeat(2001));
  // The interview has nothing yet: information with the way on, not a fault.
  await interview.click();
  await expect(said).toContainText(r("suggest.done.no_interview"));
  await expect(said.locator('[data-slot="alert"]')).toHaveAttribute("data-tone", "info");
  await expect(main.getByRole("link", { name: r("suggest.done.no_interview_link") })).toBeVisible();

  // The model failed (502): its word, the text is kept, nothing is written, and pressing again works.
  const text = "תקלה, אני רוצה מזכירה נעימה ומקצועית";
  await box.fill(text);
  await describe.click();
  await expect(said).toHaveText(problem("model_failed"));
  await expect(box).toHaveValue(text);
  await expect(describe).toBeEnabled();
  await expect(interview).toBeEnabled();
  await expect(cards).toHaveCount(0);
  expect(preferencesSource(id)).toBe("");
  await describe.click();
  await expect(said).toHaveText(r("suggest.done.suggested"));
  await expect(cards).toHaveCount(1);

  // A slow press: both buttons say it is working, and the rest of the page is still there to use. The decisions' save
  // and the form's Save are enabled, and a save made meanwhile succeeds.
  await box.fill("המתנה, ושעונה בקצרה");
  await describe.click();
  await expect(interview).toBeDisabled();
  await expect(main.getByRole("button", { name: r("suggest.describe.pending") })).toHaveAttribute(
    "aria-busy",
    "true",
  );
  await expect(cards.first().getByRole("button", { name: r("suggestion.save") })).toBeEnabled();
  await field("style.greeting").fill("שלום מהסלון, כאן המזכירה הדיגיטלית");
  await expect(save).toBeEnabled();
  await save.click();
  await expect(main.getByRole("status").filter({ hasText: he("DetailsForm.saved") })).toBeVisible({
    timeout: 20_000,
  });
  expect((await brainOf(page, id)).preferences).toMatchObject({
    greeting: "שלום מהסלון, כאן המזכירה הדיגיטלית",
  });
  await expect(describe).toBeEnabled();
});

// No model wired in (503 `model_unavailable`): the API of this run always has one, so the answer is the action's own
// "failed, model_unavailable" put in place of the one of the refused description (the page draws what the action says).
test("receptionist settings: with no model the agent says so as information, and the settings can be filled in by hand", async ({
  page,
}) => {
  const id = await newBusiness(page, "recepnomodel");
  const screen = `${webUrl}/businesses/${id}/receptionist`;
  await page.route(screen, async (route) => {
    const sent = route.request();
    if (sent.method() !== "POST" || sent.headers()["next-action"] === undefined) {
      return route.continue();
    }
    const answer = await route.fetch();
    const body = (await answer.text()).replace("descriptionEmpty", "model_unavailable");
    return route.fulfill({ response: answer, body });
  });
  await page.goto(screen);
  const { main, said, field, box, describe, save } = screenOf(page);
  await box.fill("א");
  await describe.click();
  await expect(said).toHaveText(r("suggest.problems.model_unavailable"));
  await expect(said.locator('[data-slot="alert"]')).toHaveAttribute("data-tone", "info");
  await expect(describe).toBeEnabled();
  await noSidewaysScroll(page);
  await shot(page, "receptionist-no-model-he-1280");
  await page.setViewportSize({ width: 390, height: 900 });
  await noSidewaysScroll(page);
  await shot(page, "receptionist-no-model-he-390");
  await page.setViewportSize({ width: 1280, height: 900 });
  // By hand it works as ever.
  await field("style.tone").fill("חם וידידותי");
  await save.click();
  await expect(main.getByRole("status").filter({ hasText: he("DetailsForm.saved") })).toBeVisible();
  expect((await brainOf(page, id)).preferences).toMatchObject({ tone: "חם וידידותי" });
});

// T301 step 1: what the receptionist may do. Nothing is stored at first: the defaults show, with the message on and locked
// and the line that says no calendar is there. A save is one change with its undo, and the screen shows what is stored.
const stored = (page: Page, id: string) =>
  callApi<{
    configuration: null | {
      book: boolean;
      capture_lead: boolean;
      outside_hours: string;
      handoff_rules: { condition: string; action: string }[];
    };
  }>(page, "GET", `/v1/businesses/${id}/brain`).then((brain) => brain.configuration);
const c = (key: string, locale: Locale = "he") => r(`configuration.${key}`, {}, locale);

test("receptionist configuration: the defaults, a save with undo, typed rules, the owner's look in he and en", async ({
  page,
}) => {
  const id = await newBusiness(page, "recepconfig");
  await page.goto(`/businesses/${id}/receptionist`);
  const main = page.locator("main");
  const box = main
    .locator("form")
    .filter({ has: page.locator('input[name="form"][value="configuration"]') });
  const save = pageSave(main);
  const sw = (key: string) => box.getByRole("switch", { name: c(key) });
  await expectHebrewRtl(page);

  // The defaults: the message on and locked, the handoff on, the rest off, as usual, two rules; the e2e API has an in-memory calendar (T301 step 4), so the demo line.
  await expect(box.getByRole("switch", { name: c("message.label") })).toBeChecked();
  const locked = box.getByRole("switch", { name: c("message.label") });
  await expect(locked).toBeDisabled();
  await expect(locked).toHaveAttribute("aria-disabled", "true");
  // Locked is not dimmed (review M1): it is on, and it looks on, at full strength.
  expect(await locked.evaluate((el) => getComputedStyle(el.closest("label")!).opacity)).toBe("1");
  await locked.click({ force: true });
  await expect(locked, "a click does not turn it off").toBeChecked();
  await expect(sw("handoff.label")).toBeChecked();
  for (const key of ["lead.label", "book.label", "upselling.label"]) {
    await expect(sw(key)).not.toBeChecked();
  }
  await expect(box.getByRole("radio", { name: c("outside.options.as_usual") })).toBeChecked();
  await expect(box.getByRole("listitem")).toHaveCount(2);
  await expect(box).toContainText(c("calendar.demo.line"));
  expect(await stored(page, id), "nothing is stored until the first save").toBeNull();
  await expect(save, "nothing is changed, so there is nothing to save").toBeDisabled();

  // Choose, add the rule for a question with no answer, remove the complaint's, save.
  await sw("book.label").check();
  await sw("lead.label").check();
  await box.getByRole("radio", { name: c("outside.options.message_only") }).check();
  await box.getByRole("button", { name: c("rules.add") }).click();
  await expect(box.getByRole("listitem")).toHaveCount(3);
  // The new rule has the focus, and the page says so (review U2).
  await expect(box.getByRole("listitem").last().getByLabel(c("rules.whenLabel"))).toBeFocused();
  await expect(box.getByRole("status")).toHaveText(c("rules.added"));
  // Changing "when" in a row keeps the focus on it: the row is not drawn again (review M2).
  const when = box.getByRole("listitem").last().getByLabel(c("rules.whenLabel"));
  await when.selectOption({ label: c("rules.conditions.booking_failed") });
  await expect(when).toBeFocused();
  await when.selectOption({ label: c("rules.conditions.unknown_answer") });
  await expect(when).toBeFocused();
  // The remove button is named by its visible word first (review U1, WCAG 2.5.3).
  const complaint = box.getByRole("button", {
    name: r("configuration.rules.remove", { condition: c("rules.conditions.complaint") }),
  });
  await expect(complaint).toHaveText(c("rules.removeShort"));
  await expect(complaint).toHaveAccessibleName(new RegExp(`^${c("rules.removeShort")}`));
  // Handing over off: a rule that hands over says it is not in effect (review U3).
  await sw("handoff.label").uncheck();
  await expect(box.getByText(c("rules.handoffOff")).first()).toBeVisible();
  await sw("handoff.label").check();
  await expect(box.getByText(c("rules.handoffOff"))).toHaveCount(0);
  await complaint.click();
  await expect(box.getByRole("listitem")).toHaveCount(2);
  await expect(box.getByRole("status")).toHaveText(c("rules.removed"));
  // After a removal the focus goes to a rule that is left, not to the top of the page.
  await expect(box.getByRole("listitem").last().getByLabel(c("rules.whenLabel"))).toBeFocused();
  await expect(main.getByText(he("DetailsForm.unsaved"))).toBeVisible();
  await save.click();
  await expect(main.getByRole("status").filter({ hasText: he("DetailsForm.saved") })).toBeVisible();
  expect(await stored(page, id)).toMatchObject({
    book: true,
    capture_lead: true,
    outside_hours: "message_only",
    handoff_rules: [
      { condition: "asks_for_person", action: "hand_off" },
      { condition: "unknown_answer", action: "hand_off" },
    ],
  });

  // It is what the screen starts with after a reload.
  await page.reload();
  await expect(sw("book.label")).toBeChecked();
  await expect(box.getByRole("radio", { name: c("outside.options.message_only") })).toBeChecked();
  await expect(box.getByRole("listitem")).toHaveCount(2);

  // Undo takes the save back: the defaults again, and a row that says so.
  await page.goto(`/businesses/${id}/receptionist`);
  await sw("book.label").uncheck();
  await save.click();
  await expect(main.getByRole("status").filter({ hasText: he("DetailsForm.saved") })).toBeVisible();
  await main.getByRole("button", { name: he("Undo.submit") }).click();
  await expect(main).toContainText(he("Undo.done"));
  expect(await stored(page, id)).toMatchObject({ book: true });

  // The one Save stays in view where the page is long (review M3): at the top of the page, at both widths.
  for (const width of [390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto(`/businesses/${id}/receptionist`);
    await sw("upselling.label").check();
    await page.evaluate(() => window.scrollTo(0, 0));
    await expect(save, `Save is in view at ${width}`).toBeInViewport({ ratio: 1 });
    await expect(
      main.getByText(he("DetailsForm.unsaved")),
      `the unsaved marker too`,
    ).toBeInViewport({
      ratio: 1,
    });
  }
  await page.goto(`/businesses/${id}/receptionist`);

  // The owner's look: chosen values at the two widths in Hebrew and at one in English.
  await look(page, id, "he", 390, "configuration");
  await look(page, id, "he", 1280, "configuration");
  await look(page, id, "en", 1280, "configuration");
  await expect(page.locator("main")).toContainText(c("permissions.title", "en"));
});

// T301, verifier F1: adding a rule, or removing one, and nothing else is a change: the page says "not saved", the one
// Save is enabled, and what it saves is what a reload shows. (Adding is not a change of a field the form can see:
// React's change event does not fire for a hidden input.)
test("receptionist configuration: adding a rule and nothing else can be saved, and so can removing one", async ({
  page,
}) => {
  const id = await newBusiness(page, "recepruleonly");
  await page.goto(`/businesses/${id}/receptionist`);
  const main = page.locator("main");
  const box = main
    .locator("form")
    .filter({ has: page.locator('input[name="form"][value="configuration"]') });
  const save = pageSave(main);
  const unsaved = main.getByText(he("DetailsForm.unsaved"));
  const saved = main.getByRole("status").filter({ hasText: he("DetailsForm.saved") });
  await expect(box.getByRole("listitem")).toHaveCount(2);
  await expect(save).toBeDisabled();

  await box.getByRole("button", { name: c("rules.add") }).click();
  await expect(box.getByRole("listitem")).toHaveCount(3);
  await expect(unsaved).toBeVisible();
  await expect(save).toBeEnabled();
  await save.click();
  await expect(saved).toBeVisible();
  expect((await stored(page, id))?.handoff_rules).toHaveLength(3);
  await page.reload();
  await expect(box.getByRole("listitem")).toHaveCount(3);
  await expect(unsaved).toHaveCount(0);
  await expect(save).toBeDisabled();

  await box
    .getByRole("button", {
      name: r("configuration.rules.remove", { condition: c("rules.conditions.complaint") }),
    })
    .click();
  await expect(box.getByRole("listitem")).toHaveCount(2);
  await expect(unsaved).toBeVisible();
  await expect(save).toBeEnabled();
  await save.click();
  await expect(saved).toBeVisible();
  expect((await stored(page, id))?.handoff_rules).toHaveLength(2);
  await page.reload();
  await expect(box.getByRole("listitem")).toHaveCount(2);
});

// T301, the owner's decision of 2026-12-10: one Save for the page. It sends the parts that were changed, each by its own
// request, and says by name what was saved and what was not.
test("receptionist settings: one Save sends what changed in both parts, says which part failed and keeps its edits", async ({
  page,
}) => {
  const id = await newBusiness(page, "receponesave");
  // A render loop after an undo is a console error ("Maximum update depth exceeded") in development and, in the built
  // app these tests run, only a page that draws itself over and over. Both are watched: the errors, and the number of
  // times React commits, through the hook the developer tools use.
  const broken: string[] = [];
  page.on("console", (message) => message.type() === "error" && broken.push(message.text()));
  page.on("pageerror", (error) => broken.push(error.message));
  await page.addInitScript(() => {
    const counted = window as unknown as { __commits: number };
    counted.__commits = 0;
    Object.defineProperty(window, "__REACT_DEVTOOLS_GLOBAL_HOOK__", {
      configurable: true,
      value: {
        supportsFiber: true,
        isDisabled: false,
        renderers: new Map(),
        inject: () => 1,
        checkDCE: () => {},
        onCommitFiberRoot: () => void (counted.__commits += 1),
        onPostCommitFiberRoot: () => {},
        onCommitFiberUnmount: () => {},
      },
    });
  });
  await page.goto(`/businesses/${id}/receptionist`);
  const main = page.locator("main");
  const save = pageSave(main);
  const field = (key: string) => main.getByLabel(r(key), { exact: true });
  const sw = (key: string) => main.getByRole("switch", { name: c(key) });
  // The page's own news, under its Save (the page has other live regions).
  const said = (text: string) => main.getByRole("status").filter({ hasText: text });
  const configuration = he("DetailsForm.group.part.configuration");
  const speech = he("DetailsForm.group.part.preferences");
  const undoOf = (name: string) =>
    main.getByRole("button", { name: he("Undo.submitOf", { name }) });
  expect(main.getByRole("button", { name: he("DetailsForm.save"), exact: true })).toHaveCount(1);
  await expect(save).toBeDisabled();

  // One part changed: only it is sent, and the news is the plain one, with the one undo.
  await sw("book.label").check();
  await expect(save).toBeEnabled();
  await save.click();
  await expect(said(he("DetailsForm.saved"))).toBeVisible();
  await expect(said(configuration)).toHaveCount(0);
  expect(await stored(page, id)).toMatchObject({ book: true });
  expect((await brainOf(page, id)).preferences, "the other part was not sent").toBeNull();
  await expect(save).toBeDisabled();

  // Both changed: both are sent; each is said by name and has its own undo.
  await sw("upselling.label").check();
  await field("style.tone").fill("רשמי ומנומס");
  await save.click();
  await expect(said(he("DetailsForm.group.saved", { part: configuration }))).toBeVisible();
  await expect(said(he("DetailsForm.group.saved", { part: speech }))).toBeVisible();
  expect(await stored(page, id)).toMatchObject({ book: true });
  expect((await brainOf(page, id)).preferences).toMatchObject({ tone: "רשמי ומנומס" });
  await expect(undoOf(configuration)).toBeVisible();
  await expect(undoOf(speech)).toBeVisible();

  // An undo takes back its own part and nothing else.
  await undoOf(configuration).click();
  await expect(main).toContainText(he("Undo.done"));
  await page.evaluate(() => void ((window as unknown as { __commits: number }).__commits = 0));
  await page.waitForTimeout(1000);
  const commits = await page.evaluate(() => (window as unknown as { __commits: number }).__commits);
  expect(
    commits,
    "after an undo the page is still, it does not draw itself over and over",
  ).toBeLessThan(5);
  expect(broken, "an undo draws the page again without an error").toEqual([]);
  await expect(sw("upselling.label")).not.toBeChecked();
  await expect(field("style.tone")).toHaveValue("רשמי ומנומס");
  expect((await brainOf(page, id)).preferences).toMatchObject({ tone: "רשמי ומנומס" });

  // One fails: a greeting of 301 characters is refused. The other part is saved, the page says which was not, and the
  // greeting is still in its field.
  await sw("lead.label").check();
  await field("style.greeting").fill("ש".repeat(301));
  await save.click();
  await expect(
    page.getByRole("alert").filter({ hasText: he("DetailsForm.group.notSaved", { part: speech }) }),
  ).toBeVisible();
  await expect(said(he("DetailsForm.group.saved", { part: configuration }))).toBeVisible();
  await expect(said(he("DetailsForm.group.saved", { part: speech }))).toHaveCount(0);
  await expect(field("style.greeting")).toHaveAttribute("aria-invalid", "true");
  await expect(field("style.greeting")).toHaveValue("ש".repeat(301));
  expect(await stored(page, id)).toMatchObject({ capture_lead: true });
  expect((await brainOf(page, id)).preferences).not.toMatchObject({ greeting: "ש".repeat(301) });
  await expect(main.getByText(he("DetailsForm.unsaved"))).toBeVisible();
  await page.setViewportSize({ width: 1280, height: 900 });
  await shot(page, "receptionist-onesave-he-1280", false);
});
