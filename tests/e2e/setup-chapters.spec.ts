import { expect, test, type Page } from "@playwright/test";
import { addInterview, addMember, emailOf, runTag } from "./support/admin-sql";
import { callApi } from "./support/api";
import { expectHebrewRtl, randomPassword, signUp } from "./support/auth";
import { msg, type Locale } from "./support/messages";
import { webUrl } from "./support/ports";
import { shot } from "./support/shots";
import { suggestFacts } from "./support/suggestions";

// T224 step 3 and 4, the way forward and the panel, in a real browser: the optional questions, the chapter's end card, the
// way back, "להשלמה", the phone's "N%" in the kit Dialog, the laptop's panel, and a viewer. The Brain is filled through
// the API where a test only needs a chapter done (the same routes as the owner's screens); the scripted model of
// `support/chat_api.py` answers the one turn ("לאט" records nothing and waits 3 s). The tests start from the setup's
// first chapter moved to `business`, as the owner's "אין לי, נמשיך" does.

test.setTimeout(180_000);

const s = (key: string, values?: Record<string, string>, locale: Locale = "he") =>
  msg(locale, `Setup.${key}`, values);
const label = (id: string, locale: Locale = "he") => msg(locale, `Catalog.${id}.label`);

async function newOwner(page: Page, user: string, password: string): Promise<string> {
  await page.goto("/sign-up");
  await signUp(page, emailOf(user), password);
  await expect(page).toHaveURL(`${webUrl}/businesses`);
  const { id } = await callApi<{ id: string }>(page, "POST", "/v1/businesses", {
    name: `מספרת פרקים ${runTag()}`,
    time_zone: "Asia/Jerusalem",
    category: "hair_salon",
  });
  return id;
}

const api = (id: string) => `/v1/businesses/${id}`;

// The session as the owner's first chapter leaves it with "אין לי, נמשיך": in the business chapter, no sources.
async function begin(page: Page, id: string) {
  await callApi(page, "POST", `${api(id)}/onboarding/session`);
  await callApi(page, "POST", `${api(id)}/onboarding/session/sources`, { has_sources: false });
}

const moveTo = (page: Page, id: string, from_chapter: string, to_chapter: string) =>
  callApi(page, "POST", `${api(id)}/onboarding/session/state`, { from_chapter, to_chapter });

type Session = { state: string; chapter: string; skipped: string[]; passed: string[] };
const sessionOf = (page: Page, id: string) =>
  callApi<Session>(page, "GET", `${api(id)}/onboarding/session`);

async function fillLocation(page: Page, id: string) {
  await callApi(page, "PUT", `${api(id)}/brain/location`, { city: "חולון", phone: "03-5550000" });
}
async function fillHours(page: Page, id: string) {
  await callApi(page, "PUT", `${api(id)}/brain/weekly-hours`, {
    days: [0, 1, 2, 3, 4, 5, 6].map((weekday) =>
      weekday === 6
        ? { weekday, is_closed: true }
        : { weekday, is_closed: false, opens_at: "09:00", closes_at: "18:00" },
    ),
  });
}

function screen(page: Page, locale: Locale = "he") {
  return {
    chat: page.getByRole("region", { name: s("chatLabel", undefined, locale) }),
    composer: page.getByLabel(s("composerLabel", undefined, locale)),
    panel: page.getByRole("complementary", { name: s("panel.title", undefined, locale) }),
    bar: page.getByRole("list", { name: s("chapters.barLabel", undefined, locale) }),
    stepLine: page.locator("header h2[tabindex='-1']"),
    end: page.locator('[data-card="end"]'),
    optional: page.locator('[data-card="optional"]'),
  };
}
const current = (page: Page) => screen(page).bar.locator('[aria-current="step"]');
const name = (chapter: string, locale: Locale = "he") =>
  s(`chapters.name.${chapter}`, undefined, locale);
const button = (page: Page, text: string) => page.getByRole("button", { name: text });

async function noSidewaysScroll(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, "the page does not scroll sideways").toBe(0);
}

test("setup chapters: the optional questions, the end card, the way back, a skipped item reopened", async ({
  page,
}) => {
  const id = await newOwner(page, "chaptersowner", randomPassword());
  await begin(page, id);
  await fillLocation(page, id);
  await fillHours(page, id);
  const setup = `/businesses/${id}/setup`;
  const view = screen(page);
  await page.goto(setup);
  await expectHebrewRtl(page);

  // Criterion 9: the critical details of the business are in, four useful ones are left: the optional card stands in
  // place of the question, and the composer waits.
  const status = await callApi<{
    missing: { id: string; group: string; tier: string; status: string }[];
  }>(page, "GET", `${api(id)}/onboarding-status`);
  const useful = status.missing
    .filter((item) => item.group === "business" && item.tier !== "critical")
    .map((item) => item.id)
    .sort();
  expect(useful.length).toBeGreaterThan(1);
  const n = String(useful.length);
  await expect(current(page)).toContainText(name("business"));
  await expect(view.optional).toContainText(s("chapters.end.optional", { n }));
  await expect(view.composer).toHaveCount(0);
  await expect(button(page, s("skip"))).toHaveCount(0);
  await shot(page, "chapters-optional-he-1280");

  // A tab that is behind: the session was moved elsewhere. "ממשיכים" is refused as stale, passes nothing, says so and
  // shows where the session is now.
  await moveTo(page, id, "business", "policies");
  await view.optional.getByRole("button", { name: s("chapters.end.continue") }).click();
  await expect(page.getByRole("alert").filter({ hasText: s("problems.stale") })).toBeVisible();
  await expect(current(page)).toContainText(name("policies"));
  expect((await sessionOf(page, id)).passed).toEqual([]);
  await moveTo(page, id, "policies", "business");
  await page.reload();

  // "לענות עליהן" keeps the chapter: the question and the composer are there, with "לא עכשיו" in the composer row beside
  // "שליחה". While a turn runs the way back and "לא עכשיו" are held (the scripted model waits 3 s on "לאט").
  await view.optional.getByRole("button", { name: s("chapters.end.answer") }).click();
  await expect(view.optional).toHaveCount(0);
  await expect(view.composer).toBeVisible();
  const form = page.locator("form").filter({ has: view.composer });
  await expect(form.getByRole("button", { name: s("send") })).toBeVisible();
  await expect(form.getByRole("button", { name: s("skip") })).toBeVisible();
  await view.composer.fill("לאט");
  await view.composer.press("Enter");
  await expect(view.chat).toContainText(s("chapters.stage.preparing"));
  await expect(form.getByRole("button", { name: s("skip") })).toBeDisabled();
  await expect(button(page, s("chapters.back"))).toBeDisabled();
  await expect(button(page, s("send"))).toBeVisible();
  await expect(button(page, s("chapters.back"))).toBeEnabled();
  // The page's own choice is not stored: after a reload the card is back.
  await page.reload();
  await expect(view.optional).toBeVisible();

  // "ממשיכים" passes the optional ones and goes on, in one move: the chapter after business with something to ask is
  // the services (the hours are in). The line under the title takes the focus and reads "פרק 4 מתוך 7: <name>".
  await view.optional.getByRole("button", { name: s("chapters.end.continue") }).click();
  await expect(current(page)).toContainText(name("services"));
  await expect(view.stepLine).toBeFocused();
  await expect(view.stepLine).toContainText(
    s("chapters.announce", { n: "4", total: "7", name: name("services") }),
  );
  const moved = await sessionOf(page, id);
  expect(moved.chapter).toBe("services");
  expect([...moved.passed].sort()).toEqual(useful);
  expect(moved.skipped).toEqual([]);

  // Criterion 8: a chapter with nothing left shows its end card in place of the next question, with what comes next; a
  // reload shows it again, "לפרק הקודם" shows the one before, and "ממשיכים" goes on.
  await moveTo(page, id, "services", "hours");
  await page.reload();
  await expect(view.end).toContainText(s("chapters.end.done.hours", { done: "7", total: "7" }));
  await expect(view.end).toContainText(
    s("chapters.end.next", {
      name: name("services"),
      estimate: s("chapters.estimate.services"),
    }),
  );
  await expect(view.composer).toHaveCount(0);
  await expect(view.chat).not.toContainText(msg("he", "Catalog.hours.sunday.hint"));
  await shot(page, "chapters-end-card-he-1280");
  await page.reload();
  await expect(view.end).toContainText(s("chapters.end.done.hours", { done: "7", total: "7" }));
  await button(page, s("chapters.back")).click();
  await expect(current(page)).toContainText(name("business"));
  await expect(view.end).toContainText(s("chapters.end.done.business", { done: "2", total: "6" }));
  await view.end.getByRole("button", { name: s("chapters.end.continue") }).click();
  await expect(current(page)).toContainText(name("services"));
  await expect(view.composer).toBeVisible();

  // `later`: what was put off is asked there, in the order of the chapters; what was passed is not. "ממשיכים" shows under
  // its question, "לא עכשיו" and the optional card do not.
  await callApi(page, "POST", `${api(id)}/onboarding/session/skip`, {
    requirement: "services.any",
  });
  await moveTo(page, id, "services", "later");
  await page.reload();
  await expect(current(page)).toHaveCount(0);
  await expect(view.chat).toContainText(msg("he", "Catalog.services.any.hint"));
  await expect(button(page, s("chapters.end.continue"))).toBeVisible();
  await expect(button(page, s("skip"))).toHaveCount(0);
  await expect(view.optional).toHaveCount(0);
  await expect(view.composer).toBeVisible();
  for (const passed of useful) {
    await expect(view.chat).not.toContainText(msg("he", `Catalog.${passed}.hint`));
  }
  const asked = await callApi<{ open_question: { requirement: string } | null }>(
    page,
    "GET",
    `${api(id)}/onboarding/messages`,
  );
  expect(asked.open_question?.requirement).toBe("services.any");

  // Chapter 7 lists what was passed as "דילגתם"; "להשלמה" opens its chapter with it as the question, and it is neither
  // skipped nor passed any more (criterion 10).
  // Three suggestions arrive while the page is open: "ממשיכים" into "בדיקה" says so with no reload (T345). The
  // catalogue's line has a form for zero, which `msg` does not read: its "other" form is taken here.
  await suggestFacts(
    page,
    id,
    ["איפה חונים?", "יש נגישות?", "אפשר להביא כלב?"].map((question) => ({
      kind: "faq",
      fields: { question, answer: "כן." },
      source: "website",
      source_name: "salon.example",
    })),
  );
  await button(page, s("chapters.end.continue")).click();
  const waitingLine = /other \{([^{}]*)\}/.exec(s("stepText.review"))![1]!.replace("#", "3");
  await expect(page.getByText(waitingLine)).toBeVisible();

  await moveTo(page, id, "review", "ready");
  await page.reload();
  const missingCard = page
    .locator('[data-slot="card"]')
    .filter({ has: page.getByRole("heading", { name: s("readyStep.missingTitle") }) });
  const fold = missingCard.getByRole("button", { expanded: false });
  if ((await fold.count()) > 0) await fold.click();
  const email = missingCard.locator("li").filter({ hasText: label("location.email") });
  await expect(email).toContainText(s("chapters.passed"));
  await shot(page, "chapters-ready-passed-he-1280");
  await email
    .getByRole("button", {
      name: s("chapters.completeItem", { item: label("location.email") }),
    })
    .click();
  await expect(current(page)).toContainText(name("business"));
  await expect(view.chat.locator(":scope > ol > li").last()).toContainText(
    msg("he", "Catalog.location.email.hint"),
  );
  await expect(view.composer).toBeVisible();
  await expect(view.optional).toHaveCount(0);
  // After a reload the server still says what "להשלמה" opened: the question stays, the optional card does not hide
  // it (review R1).
  await page.reload();
  await expect(view.chat.locator(":scope > ol > li").last()).toContainText(
    msg("he", "Catalog.location.email.hint"),
  );
  await expect(view.composer).toBeVisible();
  await expect(view.optional).toHaveCount(0);
  const reopened = await sessionOf(page, id);
  expect(reopened.chapter).toBe("business");
  expect(reopened.passed).not.toContain("location.email");
  expect(reopened.skipped).not.toContain("location.email");
  expect(reopened.passed.length).toBe(useful.length - 1);
});

test("setup chapters: the panel is the chapter's on a laptop, the phone's N% opens it in the Dialog", async ({
  page,
}) => {
  const id = await newOwner(page, "chapterspanel", randomPassword());
  await begin(page, id);
  const setup = `/businesses/${id}/setup`;
  const view = screen(page);

  // Criterion 12, he at 375: no panel under the chat; the header's "N%" opens the same panel in the kit Dialog; Escape
  // closes it and the focus goes back to the button.
  await page.setViewportSize({ width: 375, height: 800 });
  await page.goto(setup);
  await expectHebrewRtl(page);
  await expect(view.panel).toBeHidden();
  const open = button(page, s("chapters.panel.open", { percent: "0" }));
  await expect(open).toBeVisible();
  await expect(open).toHaveText("0%");
  expect((await open.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  await noSidewaysScroll(page);
  await shot(page, "chapters-phone-he-375");
  await open.click();
  const dialog = page.getByRole("dialog", { name: s("panel.title") });
  await expect(dialog).toBeVisible();
  await expect(dialog.locator("li", { hasText: label("location.city") })).toBeVisible();
  await expect(dialog.getByText(s("panel.critical"), { exact: true })).toHaveCount(2);
  await expect(dialog.getByText(s("chapters.panel.overall", { percent: "0" }))).toBeVisible();
  await expect(dialog.locator("li", { hasText: label("hours.sunday") })).toHaveCount(0);
  await noSidewaysScroll(page);
  // Review U3: its close button is in view with no scrolling at 375x800.
  await expect(dialog.getByRole("button", { name: s("chapters.panel.close") })).toBeInViewport({
    ratio: 1,
  });
  await shot(page, "chapters-phone-dialog-he-375");
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(open).toBeFocused();
  // Closed by its own button the same way, and what is behind it is live again.
  await open.click();
  await dialog.getByRole("button", { name: s("chapters.panel.close") }).click();
  await expect(dialog).toBeHidden();
  await expect(open).toBeFocused();

  // Criterion 12, en at 1280: the panel beside the chat shows this chapter's list ("Important" on the critical ones)
  // and one small line for the whole; the header has no "N%" button. Another chapter's list is its own.
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto(`/en${setup}`);
  await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
  await expect(button(page, s("chapters.panel.open", { percent: "0" }, "en"))).toBeHidden();
  const en = screen(page, "en");
  await expect(en.panel).toBeVisible();
  await expect(en.panel.locator("li", { hasText: label("location.city", "en") })).toBeVisible();
  await expect(
    en.panel.getByText(s("panel.critical", undefined, "en"), { exact: true }),
  ).toHaveCount(2);
  await expect(
    en.panel.getByText(s("chapters.panel.overall", { percent: "0" }, "en")),
  ).toBeVisible();
  await expect(en.panel.locator("li", { hasText: label("hours.sunday", "en") })).toHaveCount(0);
  await shot(page, "chapters-panel-en-1280");
  await moveTo(page, id, "business", "hours");
  await page.reload();
  await expect(en.panel.locator("li", { hasText: label("hours.sunday", "en") })).toBeVisible();
  await expect(en.panel.locator("li", { hasText: label("location.city", "en") })).toHaveCount(0);
  await noSidewaysScroll(page);
});

test("setup chapters: a viewer reads the chapters, unfolds a recap and opens the panel, and moves nothing", async ({
  page,
  browser,
}) => {
  const id = await newOwner(page, "chaptersviewown", randomPassword());
  await begin(page, id);
  // One answered turn in the business chapter, then the session goes on to hours, which is done: an end card.
  addInterview(id, ["אנחנו בחולון"]);
  await fillHours(page, id);
  await moveTo(page, id, "business", "hours");

  const other = await browser.newContext({ baseURL: webUrl });
  const viewer = await other.newPage();
  await viewer.setViewportSize({ width: 375, height: 800 });
  await viewer.goto("/sign-up");
  await signUp(viewer, emailOf("chaptersviewer"), randomPassword());
  await expect(viewer).toHaveURL(`${webUrl}/businesses`);
  addMember(id, emailOf("chaptersviewer"), "viewer");
  await viewer.goto(`/businesses/${id}/setup`);
  const view = screen(viewer);
  const percent = String(
    (await callApi<{ percent: number }>(page, "GET", `${api(id)}/onboarding-status`)).percent,
  );

  await expect(current(viewer)).toContainText(name("hours"));
  await expect(view.end).toContainText(s("chapters.end.done.hours", { done: "7", total: "7" }));
  // Nothing that moves or passes or puts off, and no composer.
  for (const text of [
    s("chapters.end.continue"),
    s("chapters.back"),
    s("chapters.end.answer"),
    s("skip"),
    s("send"),
  ]) {
    await expect(viewer.getByRole("button", { name: text })).toHaveCount(0);
  }
  await expect(view.composer).toHaveCount(0);
  await expect(viewer.getByText(s("readOnly"))).toBeVisible();
  // The recap of the business chapter unfolds, read-only.
  const recap = viewer.locator('[data-recap="business"]');
  await recap.getByRole("button", { name: new RegExp(s("chapters.recap.open")) }).click();
  await expect(recap).toContainText("אנחנו בחולון");
  // The panel is theirs to open.
  await viewer.getByRole("button", { name: s("chapters.panel.open", { percent }) }).click();
  await expect(viewer.getByRole("dialog")).toBeVisible();
  await viewer.keyboard.press("Escape");
  await expect(viewer.getByRole("dialog")).toBeHidden();
  await shot(viewer, "chapters-viewer-he-375", true);
  await noSidewaysScroll(viewer);
  await other.close();
});
