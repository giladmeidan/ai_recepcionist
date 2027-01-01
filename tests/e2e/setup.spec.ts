import { expect, test, type Page } from "@playwright/test";
import { emailOf, runTag } from "./support/admin-sql";
import { callApi } from "./support/api";
import { expectHebrewRtl, randomPassword, signIn, signUp } from "./support/auth";
import { en, he, msg, type Locale } from "./support/messages";
import { webDownUrl, webUrl } from "./support/ports";
import { setHandoff, simulateDraft } from "./support/publish";
import { shot } from "./support/shots";

// T203 step 4, the setup screen and the publish warning, in a real browser. The API behind it has a scripted
// model (`support/chat_api.py`): the extraction records what these texts say ("אין לנו אתר", "בחולון", "תספורת
// נשים <price>") as the owner's, with their words, and "תקלה" fails once; the question is about the first candidate.
// Two sign-ups in all (the brief's limit).

test.setTimeout(180_000);

const s = (key: string, values?: Record<string, string>, locale: Locale = "he") =>
  msg(locale, `Setup.${key}`, values);
const label = (id: string, locale: Locale = "he") => msg(locale, `Catalog.${id}.label`);

async function newOwner(page: Page, user: string, password: string): Promise<string> {
  await page.goto("/sign-up");
  await signUp(page, emailOf(user), password);
  await expect(page).toHaveURL(`${webUrl}/businesses`);
  const { id } = await callApi<{ id: string }>(page, "POST", "/v1/businesses", {
    name: `מספרת הקמה ${runTag()}`,
    time_zone: "Asia/Jerusalem",
    category: "hair_salon",
  });
  return id;
}

function screen(page: Page, locale: Locale = "he") {
  // The panel beside the chat (from 1024 px): the current chapter's own list and one small line for the whole (T224).
  const panel = page.getByRole("complementary", { name: s("panel.title", undefined, locale) });
  return {
    chat: page.getByRole("region", { name: s("chatLabel", undefined, locale) }),
    composer: page.getByLabel(s("composerLabel", undefined, locale)),
    panel,
    percent: panel.getByTestId("overall-percent"),
    missing: (id: string) => panel.locator("li", { hasText: label(id, locale) }),
    echoes: page.getByRole("region", { name: s("echo.title", undefined, locale) }),
    // The bar of the seven chapters, its current one marked (T224).
    stepper: page.getByRole("list", { name: s("chapters.barLabel", undefined, locale) }),
    // The line under the title, "chapter N of 7: <name>" for a screen reader; it takes the focus after a move.
    stepLine: page.locator("header h2[tabindex='-1']"),
    // The two regions a screen reader is told things in, once each.
    said: page.locator('[role="status"].sr-only'),
  };
}

const percentOf = async (page: Page) =>
  Number(/(\d+)%/.exec((await screen(page).percent.textContent())!)![1]);

// Sends an answer and waits for its turn to end: the composer is free again.
async function answer(page: Page, text: string, locale: Locale = "he") {
  const { composer } = screen(page, locale);
  await composer.fill(text);
  await composer.press("Enter");
  await expect(page.getByRole("button", { name: s("send", undefined, locale) })).toBeVisible();
  await expect(page.getByText(s("writing", undefined, locale))).toHaveCount(0);
}

async function noSidewaysScroll(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, "the page does not scroll sideways").toBe(0);
}

test("setup: start, answer, see it recorded and the readiness rise, undo, reload, another browser, skip, a failure, the steps", async ({
  page,
  browser,
}) => {
  const password = randomPassword();
  const id = await newOwner(page, "setupowner", password);

  // The dashboard links to the setup until READY; the sidebar has it.
  await page.goto(`/businesses/${id}`);
  await page.getByRole("link", { name: he("Dashboard.setupStart") }).click();
  await expect(page).toHaveURL(`${webUrl}/businesses/${id}/setup`);
  await expectHebrewRtl(page);
  const sidebar = page.getByRole("navigation", { name: he("Sidebar.navLabel") });
  await expect(sidebar.locator("[aria-current]")).toHaveText(he("Sidebar.setup"));

  // Start. The setup opens on מקורות, in the chat (T223): the intro, the website field and the files, two buttons, and
  // no composer, "not now" or "to the next step". "אין לי, נמשיך" says there is none and starts the interview.
  await page.getByRole("button", { name: s("start.button") }).click();
  const view = screen(page);
  await expect(view.stepper.locator('[aria-current="step"]')).toContainText(
    s("chapters.name.sources"),
  );
  await expect(view.stepper.locator("li")).toHaveCount(7);
  await expect(view.stepLine).toHaveText(
    new RegExp(s("chapters.announce", { n: "1", total: "7", name: s("chapters.name.sources") })),
  );
  await expect(view.chat).toContainText(s("sourcesStep.intro"));
  await expect(view.chat.getByLabel(he("Website.label"), { exact: true })).toBeVisible();
  await expect(view.chat.getByRole("button", { name: he("Documents.upload") })).toBeVisible();
  const continueButton = view.chat.getByRole("button", { name: s("sourcesStep.continue") });
  const noneButton = view.chat.getByRole("button", { name: s("sourcesStep.none") });
  await expect(continueButton).toBeVisible();
  await expect(view.composer).toHaveCount(0);
  await expect(page.getByRole("button", { name: s("skip") })).toHaveCount(0);
  await expect(page.getByRole("button", { name: s("chapters.back") })).toHaveCount(0);
  // The sources chapter asks nothing: no panel and no "N%" button (review U7).
  await expect(view.panel).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: s("chapters.panel.open", { percent: "0" }) }),
  ).toHaveCount(0);
  await shot(page, "setup-sources-he-1280");
  await page.setViewportSize({ width: 375, height: 812 });
  await expect(continueButton).toBeVisible();
  await shot(page, "setup-sources-he-375");
  await page.setViewportSize({ width: 1280, height: 720 });
  await noneButton.click();
  await expect(view.stepper.locator('[aria-current="step"]')).toContainText(
    s("chapters.name.business"),
  );
  await expect(view.stepLine).toBeFocused();
  await expect(view.composer).toBeVisible();
  const stored = await callApi<{ state: string; has_sources: boolean | null }>(
    page,
    "GET",
    `/v1/businesses/${id}/onboarding/session`,
  );
  expect(stored).toMatchObject({ state: "discovery", has_sources: false });
  // The interview asks what the catalog has, in its words (the website is not a question any more).
  const opened = await callApi<{ open_question: { requirement: string } }>(
    page,
    "GET",
    `/v1/businesses/${id}/onboarding/messages`,
  );
  await expect(view.chat).toContainText(he(`Catalog.${opened.open_question.requirement}.hint`));
  await expect(view.missing("location.city")).toHaveCount(1);

  // Answer. What it recorded is under it, with the owner's words and an undo each; the readiness rises and the city
  // leaves "still missing"; the next question is about the phone, with why.
  await answer(page, "אין לנו אתר, אנחנו בחולון");
  const echo = view.echoes.first();
  await expect(echo).toContainText(s("echo.none", { what: he("DetailsForm.contact.website") }));
  await expect(echo).toContainText("חולון");
  await expect(echo.locator("q")).toHaveText(["חולון", "אין לנו אתר"]);
  await expect(view.chat).toContainText("מה מספר הטלפון של העסק?");
  await expect(view.chat).toContainText(s("why", { why: he("Catalog.location.phone.why") }));
  await expect(view.missing("location.city")).toHaveCount(0);
  const risen = await percentOf(page);
  expect(risen).toBeGreaterThan(0);
  // Announced once, when complete: one of the two regions holds the question.
  await expect(
    page.locator('[role="status"].sr-only').filter({ hasText: "מה מספר הטלפון" }),
  ).toHaveCount(1);

  // Undo the city: its name is the fact; it says so, "בוטל" takes the focus and is announced, the city is missing
  // again and the readiness falls.
  const cityFact = `${he("DetailsForm.contact.city")} חולון`;
  // The pill unfolds to the list; the undo is in it.
  await echo.locator("summary").click();
  const undoCity = echo.getByRole("button", { name: s("echo.undoOf", { name: cityFact }) });
  await undoCity.click();
  await expect(echo).toContainText(s("echo.undone"));
  await expect(echo.locator("[data-undone]")).toBeFocused();
  await expect(view.said.filter({ hasText: s("announce.undone", { name: cityFact }) })).toHaveCount(
    1,
  );
  await expect(view.missing("location.city")).toHaveCount(1);
  expect(await percentOf(page)).toBeLessThan(risen);

  // A reload shows the same.
  await page.reload();
  await expect(view.echoes.first()).toContainText(s("echo.undone"));
  await expect(view.echoes.first()).toContainText(
    s("echo.none", { what: he("DetailsForm.contact.website") }),
  );
  await expect(view.chat).toContainText("מה מספר הטלפון של העסק?");

  // "Not now" puts the phone off: it says so, asks the next thing, and the panel says the phone comes last.
  await page.getByRole("button", { name: s("skip") }).click();
  await expect(view.chat).toContainText(s("skipped"));
  await expect(view.missing("location.phone")).toContainText(s("panel.later"));
  const nextQuestion = (await view.chat.locator("li").last().textContent())!.replace(
    s("skipped"),
    "",
  );

  // Another browser, later: the same interview, and the next missing item.
  const other = await browser.newContext({ baseURL: webUrl });
  const second = await other.newPage();
  await second.goto(`/businesses/${id}/setup`);
  await signIn(second, emailOf("setupowner"), password);
  // Sign-in returns to the business (the layout's own path), and from there to the setup.
  await expect(second).toHaveURL(`${webUrl}/businesses/${id}`);
  await second.goto(`/businesses/${id}/setup`);
  await expect(screen(second).echoes.first()).toContainText(s("echo.undone"));
  await expect(screen(second).chat.locator("li").last()).toHaveText(nextQuestion);
  await other.close();

  // A failed turn: the words say what to do, the owner's message stays, and "try again" sends it.
  await answer(page, "תקלה: תספורת נשים 130");
  await expect(view.chat).toContainText(s("failure.busy"));
  await expect(view.chat).toContainText("תקלה: תספורת נשים 130");
  await page.getByRole("button", { name: s("tryAgain") }).click();
  await expect(view.echoes.last()).toContainText("תספורת נשים");
  await expect(page.getByRole("button", { name: s("tryAgain") })).toHaveCount(0);
  // One question stands: the stored one, and no question of the catalog after it.
  await expect(view.chat.locator("li").last()).not.toContainText(he("Catalog.location.city.hint"));

  // T224, the thinking stages: an answer that records nothing says so, then prepares the next question (the scripted
  // model waits 3 s on "לאט" before its first words); one that records a detail says how many. A reload in the middle
  // has one generic line until the turn ends, and then the question. A failed turn (above) showed none of them.
  await expect(view.chat).not.toContainText(s("chapters.stage.preparing"));
  await view.composer.fill("לאט");
  await view.composer.press("Enter");
  await expect(view.chat).toContainText(s("chapters.stage.nothing"));
  await expect(view.chat).toContainText(s("chapters.stage.preparing"));
  await expect(view.said.filter({ hasText: s("chapters.stage.nothing") })).toHaveCount(1);
  await expect(page.getByRole("button", { name: s("send") })).toBeVisible();
  await expect(view.chat).not.toContainText(s("chapters.stage.preparing"));
  await view.composer.fill("לאט, תספורת נשים 140");
  await view.composer.press("Enter");
  await expect(view.chat).toContainText(s("chapters.stage.recorded", { count: "1" }));
  await expect(view.chat).toContainText(s("chapters.stage.preparing"));
  await page.reload();
  await expect(view.chat).toContainText(s("chapters.stage.working"));
  await expect(view.chat).not.toContainText(s("chapters.stage.reading"));
  await expect(view.chat).not.toContainText(s("chapters.stage.preparing"));
  // The turn ends about 4.4 s after the send (3 s wait, then the scripted question streams in pieces) and a reloaded page
  // follows it by polling every 1.5 s, so the default 5 s left no margin (it passed or failed by the poll's phase).
  await expect(page.getByRole("button", { name: s("send") })).toBeVisible({ timeout: 15_000 });
  await expect(view.chat).not.toContainText(s("chapters.stage.working"));
  await expect(view.echoes.last()).toContainText("תספורת נשים");

  // The API refusing a send (503): the message is not lost, it is back in the composer, which has the focus.
  await page.goto(`${webDownUrl}/businesses/${id}/setup`);
  const down = screen(page);
  await down.composer.fill("תספורת נשים 150");
  await down.composer.press("Enter");
  await expect(page.getByRole("alert").filter({ hasText: s("refusal.unavailable") })).toBeVisible();
  await expect(down.composer).toHaveValue("תספורת נשים 150");
  await expect(down.composer).toBeFocused();

  // The chapters (T224): the owner moves on with "ממשיכים" and back with "לפרק הקודם"; a chapter moved in another tab is a 409
  // that says so and shows where it is. After a move the chapter's line has the focus, and what is said there is
  // announced. REVIEW asks nothing: no question, no "not now", no composer. The chapters between are the owner's to go
  // through (their cards are tested below); here the API moves the session to the review, as a second tab would.
  const moveTo = (from_chapter: string, to_chapter: string) =>
    callApi(page, "POST", `/v1/businesses/${id}/onboarding/session/state`, {
      from_chapter,
      to_chapter,
    });
  await moveTo("business", "review");
  await page.goto(`/businesses/${id}/setup`);
  await expect(view.stepper.locator('[aria-current="step"]')).toContainText(
    s("chapters.name.review"),
  );
  // Its line stands above the chapter's own card (review U7), not in the chat under it; and there is no panel.
  await expect(page.getByTestId("chapter-line")).toHaveText(s("chapters.intro.review"));
  await expect(view.panel).toHaveCount(0);
  // The review chapter takes a message too (T370); the unfolded recap has no box of its own.
  await expect(view.composer).toHaveCount(1);
  await expect(page.getByRole("button", { name: s("skip") })).toHaveCount(0);
  // What was answered in the business chapter is a recap line now: "פתיחה" unfolds it, with no composer, and an undo in it
  // still works.
  const recap = page.locator('[data-recap="business"]');
  await recap.getByRole("button", { name: new RegExp(s("chapters.recap.open")) }).click();
  await expect(recap).toContainText("תספורת נשים");
  await recap.locator("details", { hasText: "תספורת נשים" }).first().locator("summary").click();
  await recap
    .getByRole("button", { name: s("echo.undoOf", { name: "תספורת נשים" }) })
    .first()
    .click();
  await expect(recap.locator("[data-undone]").first()).toContainText(s("echo.undone"));
  await expect(recap.getByRole("textbox")).toHaveCount(0);
  await page.getByRole("button", { name: s("chapters.back") }).click();
  // "עוד כמה פרטים" is not one of the seven: no segment is current, and its line is its name, with no "chapter N of 7".
  await expect(view.stepper.locator('[aria-current="step"]')).toHaveCount(0);
  await expect(view.stepLine).toBeFocused();
  await expect(view.stepLine).toContainText(s("chapters.name.later"));
  await expect(view.stepLine).not.toContainText(
    s("chapters.announce", { n: "5", total: "7", name: "" }),
  );
  await moveTo("later", "review");
  await page.getByRole("button", { name: s("chapters.back") }).click();
  await expect(page.getByRole("alert").filter({ hasText: s("problems.stale") })).toBeVisible();
  await expect(view.stepper.locator('[aria-current="step"]')).toContainText(
    s("chapters.name.review"),
  );

  // Back to the sources, which a step back reaches (has_sources is still false). Another tab answers them first, with
  // "true"; this tab, which still shows the sources, answers "none" (false): refused as stale, it says so and shows
  // the interview where the session is, at the top, in view. Nothing it sent is written: has_sources stays true.
  const hasSourcesOf = async () =>
    (
      await callApi<{ has_sources: boolean | null }>(
        page,
        "GET",
        `/v1/businesses/${id}/onboarding/session`,
      )
    ).has_sources;
  await moveTo("review", "sources");
  await page.goto(`/businesses/${id}/setup`);
  await expect(view.stepper.locator('[aria-current="step"]')).toContainText(
    s("chapters.name.sources"),
  );
  await expect(view.chat).toContainText(s("sourcesStep.intro"));
  expect(await hasSourcesOf()).toBe(false);
  await callApi(page, "POST", `/v1/businesses/${id}/onboarding/session/sources`, {
    has_sources: true,
  });
  await view.chat.getByRole("button", { name: s("sourcesStep.none") }).click();
  const staleAlert = page.getByRole("alert").filter({ hasText: s("problems.stale") });
  await expect(staleAlert).toBeVisible();
  await expect(staleAlert).toBeInViewport();
  await expect(view.stepper.locator('[aria-current="step"]')).toContainText(
    s("chapters.name.business"),
  );
  expect(await hasSourcesOf()).toBe(true);

  // A failure that is not stale: the API is down (503) when the owner answers the sources again, on a phone. The one
  // alert is under the buttons they pressed, in view; the step stays the sources and has_sources stays true.
  await callApi(page, "POST", `/v1/businesses/${id}/onboarding/session/state`, {
    from_chapter: "business",
    to_chapter: "sources",
  });
  const desktop = page.viewportSize()!;
  await page.setViewportSize({ width: 375, height: 800 });
  await page.goto(`${webDownUrl}/businesses/${id}/setup`);
  const apiDown = screen(page);
  await expect(apiDown.stepper.locator('[aria-current="step"]')).toContainText(
    s("chapters.name.sources"),
  );
  await apiDown.chat.getByRole("button", { name: s("sourcesStep.none") }).click();
  const unavailable = page.getByRole("alert").filter({ hasText: s("problems.unavailable") });
  await expect(unavailable).toBeVisible();
  await expect(unavailable).toBeInViewport();
  await expect(
    page.getByRole("alert").filter({ has: page.locator('[data-slot="alert"]') }),
  ).toHaveCount(1);
  await expect(apiDown.stepper.locator('[aria-current="step"]')).toContainText(
    s("chapters.name.sources"),
  );
  await expect(apiDown.chat.getByRole("button", { name: s("sourcesStep.none") })).toBeEnabled();
  expect(await hasSourcesOf()).toBe(true);
  await page.setViewportSize(desktop);

  // The API back: "ממשיכים" with no source says false, and the interview goes on.
  await page.goto(`/businesses/${id}/setup`);
  await view.chat.getByRole("button", { name: s("sourcesStep.continue") }).click();
  await expect(view.stepper.locator('[aria-current="step"]')).toContainText(
    s("chapters.name.business"),
  );
  expect(await hasSourcesOf()).toBe(false);

  // On to READY (spec 3.7): what is still missing, each with its fix. The city (undone above) is the agent's: its
  // button goes back to the interview, where that question is open. A setting goes to its card on the receptionist's
  // screen; neither is a step of the setup.
  await moveTo("business", "review");
  await page.goto(`/businesses/${id}/setup`);
  await page.getByRole("button", { name: s("chapters.end.continue") }).click();
  await expect(view.stepper.locator('[aria-current="step"]')).toContainText(
    s("chapters.name.ready"),
  );
  await expect(page.getByTestId("chapter-line")).toHaveText(s("chapters.intro.ready"));
  const missingCard = page
    .locator('[data-slot="card"]')
    .filter({ has: page.getByRole("heading", { name: s("readyStep.missingTitle") }) });
  const row = (requirement: string) =>
    missingCard.locator("li").filter({ hasText: label(requirement) });
  // The list folds after eight (as the panel's does): the rest is behind "and N more".
  await missingCard.getByRole("button", { expanded: false }).click();
  await expect(row("preferences.handoff_rules").getByRole("link")).toHaveAttribute(
    "href",
    `/businesses/${id}/receptionist#receptionist-boundaries`,
  );
  await expect(row("preferences.handoff_rules").getByRole("link")).toHaveText(
    s("readyStep.toSettings", { describe: he("Receptionist.suggest.describe.label") }),
  );
  await expect(row("preferences.greeting").getByRole("link")).toHaveAttribute(
    "href",
    `/businesses/${id}/receptionist#receptionist-greeting`,
  );
  await expect(row("preferences.tone").getByRole("link")).toHaveAttribute(
    "href",
    `/businesses/${id}/receptionist#receptionist-speech`,
  );
  await shot(page, "ready-missing-1280");
  // Each link lands on its own section of T226's settings screen (opened in a second tab, so this one stays).
  for (const [requirement, anchor] of [
    ["preferences.handoff_rules", "receptionist-boundaries"],
    ["preferences.greeting", "receptionist-greeting"],
    ["preferences.tone", "receptionist-speech"],
  ] as const) {
    const href = await row(requirement).getByRole("link").getAttribute("href");
    const settings = await page.context().newPage();
    await settings.goto(href ?? "");
    await expect(settings.locator(`#${anchor}`)).toBeInViewport();
    if (anchor === "receptionist-boundaries")
      await shot(settings, "ready-link-lands-boundaries-1280", false);
    await settings.close();
  }
  // The settings card, from the old step, comes after the list.
  await expect(page.getByText(he("Receptionist.setupCard.text"))).toBeVisible();
  await expect(
    page
      .locator("main")
      .getByRole("link", { name: he("Receptionist.setupCard.link"), exact: true }),
  ).toHaveAttribute("href", `/businesses/${id}/receptionist`);
  // The publish step is a link to the screen of its own, which does the gating (T307); there is no button here.
  // It is the last step of the go-live checklist (T365).
  const toPublish = page
    .locator('[data-step="publish"]')
    .getByRole("link", { name: he("Publish.link"), exact: true });
  await expect(toPublish).toHaveAttribute("href", `/businesses/${id}/publish`);
  await expect(page.getByRole("button", { name: he("Publish.link") })).toHaveCount(0);
  // The city's button goes to the step that asks it, and that question is open there.
  await row("location.city")
    .getByRole("button", { name: s("readyStep.completeItem", { item: label("location.city") }) })
    .click();
  await expect(view.stepper.locator('[aria-current="step"]')).toContainText(
    s("chapters.name.business"),
  );
  await expect(view.chat.locator(":scope > ol > li").last()).toContainText(
    he("Catalog.location.city.hint"),
  );
  await expect(view.composer).toBeVisible();

  // The publish screen says what stops it, and the setting has its own link, to its card (the defaults hand over, so
  // the owner switched it off).
  await setHandoff(page, id, false);
  await page.goto(`/businesses/${id}/publish`);
  await expect(page.locator('[data-gate="critical_facts"]')).toContainText(label("location.city"));
  const handoff = page.locator('[data-gate="handoff"]');
  await expect(handoff).toContainText(he("Publish.gates.handoff.items.handoff_off"));
  await expect(
    handoff.getByRole("link", { name: he("Publish.gates.handoff.toSettings") }),
  ).toHaveAttribute("href", `/businesses/${id}/receptionist#receptionist-permissions`);
});

// Fills every critical requirement through the API (decision 2's list): the publish screen's gates then have nothing to say.
async function fillCritical(page: Page, id: string, preferences = true) {
  const base = `/v1/businesses/${id}/brain`;
  await callApi(page, "PUT", `${base}/location`, { city: "חולון", phone: "03-5550000" });
  await callApi(page, "PUT", `${base}/weekly-hours`, {
    days: [0, 1, 2, 3, 4, 5, 6].map((weekday) =>
      weekday === 6
        ? { weekday, is_closed: true }
        : { weekday, is_closed: false, opens_at: "09:00", closes_at: "18:00" },
    ),
  });
  await callApi(page, "POST", `${base}/services`, {
    name: "תספורת נשים",
    price_kind: "fixed",
    price_amount: 120,
  });
  await callApi(page, "PUT", `${base}/policies`, {
    policies: ["cancellation", "late_arrival", "no_show", "deposit", "payment_methods"].map(
      (topic) => ({ topic, statement: "כתוב במדיניות" }),
    ),
  });
  if (preferences) {
    await callApi(page, "PUT", `${base}/preferences`, { handoff_rules: "כשלקוח מבקש אדם" });
  }
}

test("a one-off day: the agent asks which date, and it is kept as a special day (T364)", async ({
  page,
}) => {
  const id = await newOwner(page, "setuponeoff", randomPassword());
  await callApi(page, "POST", `/v1/businesses/${id}/onboarding/session`);
  await callApi(page, "POST", `/v1/businesses/${id}/onboarding/session/sources`, {
    has_sources: false,
  });
  await page.goto(`/businesses/${id}/setup`);
  const view = screen(page);
  await answer(page, "בערב פסח סוגרים מוקדם");
  await expect(view.chat).toContainText(he("Catalog.clarify.date.hint"));
  // It is not a question of the catalog: there is nothing to put off.
  await expect(page.getByRole("button", { name: s("skip") })).toHaveCount(0);
  await answer(page, "ב-14.2.2030, 9:00 עד 14:00");
  const echo = view.echoes.first();
  await expect(echo).toContainText("14 בפברואר 2030");
  await expect(echo).toContainText("09:00–14:00");
  await echo.locator("summary").click();
  await shot(page, "setup-one-off-he-1280");
  await page.setViewportSize({ width: 375, height: 812 });
  await noSidewaysScroll(page);
  await shot(page, "setup-one-off-he-375");
  // "מה המזכירה יודעת" in "מוח עסקי".
  await page.goto(`/businesses/${id}/details?view=facts&section=hours`);
  await expect(page.locator("main")).toContainText("14 בפברואר 2030");
  await expect(page.locator("main")).toContainText("09:00–14:00");
  await noSidewaysScroll(page);
  await shot(page, "details-one-off-he-375");
});

test("setup in English at 375 and 1280 px by keyboard, and the publish gates", async ({ page }) => {
  const id = await newOwner(page, "setupenglish", randomPassword());
  const setup = `/en/businesses/${id}/setup`;

  for (const width of [375, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    await page.goto(setup);
    await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
    await noSidewaysScroll(page);
  }

  // Keyboard only: start, the sources step, answer, undo.
  await page.setViewportSize({ width: 375, height: 800 });
  const start = page.getByRole("button", { name: s("start.button", undefined, "en") });
  await start.focus();
  await page.keyboard.press("Enter");
  const view = screen(page, "en");
  // The setup opens on the sources, in the chat: the intro, the card, two buttons, no composer.
  await expect(view.chat).toContainText(s("sourcesStep.intro", undefined, "en"));
  await expect(view.stepper.locator('[aria-current="step"]')).toContainText(
    s("chapters.name.sources", undefined, "en"),
  );
  await expect(view.composer).toHaveCount(0);
  await noSidewaysScroll(page);
  const none = view.chat.getByRole("button", { name: s("sourcesStep.none", undefined, "en") });
  expect((await none.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  await none.focus();
  await page.keyboard.press("Enter");
  await expect(view.stepper.locator('[aria-current="step"]')).toContainText(
    s("chapters.name.business", undefined, "en"),
  );
  await expect(view.composer).toBeVisible();
  // On a phone: no "Enter sends" hint; no panel under the chat, the header's "N%" opens it in a dialog, where "why we ask"
  // and "and N more" are 44 px to tap and the whole list opens (the policies chapter has the longest list).
  await expect(page.getByText(s("composerHint", undefined, "en"))).toBeHidden();
  await expect(view.panel).toBeHidden();
  const moveChapter = (from_chapter: string, to_chapter: string) =>
    callApi(page, "POST", `/v1/businesses/${id}/onboarding/session/state`, {
      from_chapter,
      to_chapter,
    });
  await moveChapter("business", "policies");
  await page.reload();
  await page
    .getByRole("button", { name: s("chapters.panel.open", { percent: "0" }, "en") })
    .click();
  const dialog = page.getByRole("dialog");
  const why = dialog.locator("summary").first();
  expect((await why.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  const items = dialog.locator("details");
  const before = await items.count();
  const more = dialog.getByRole("button", { expanded: false });
  expect((await more.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  await more.click();
  await expect(dialog.getByRole("button", { expanded: true })).toHaveText(
    s("panel.less", undefined, "en"),
  );
  expect(await items.count()).toBeGreaterThan(before);
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await moveChapter("policies", "business");
  await page.reload();
  await view.composer.focus();
  await page.keyboard.type("תספורת נשים 120 ש״ח");
  await page.keyboard.press("Enter");
  const echo = view.echoes.first();
  await expect(echo).toContainText("תספורת נשים");
  await expect(echo.locator("q")).toHaveText("תספורת נשים 120");
  await noSidewaysScroll(page);
  await echo.locator("summary").click();
  const undo = echo.getByRole("button", {
    name: new RegExp(`^${s("echo.undo", undefined, "en")}`),
  });
  await undo.focus();
  await page.keyboard.press("Enter");
  await expect(echo).toContainText(s("echo.undone", undefined, "en"));

  // The chapters by keyboard, to READY, which offers publish: the review's "ממשיכים".
  await callApi(page, "POST", `/v1/businesses/${id}/onboarding/session/state`, {
    from_chapter: "business",
    to_chapter: "review",
  });
  await page.goto(`/en/businesses/${id}/setup`);
  await page.getByRole("button", { name: s("chapters.end.continue", undefined, "en") }).focus();
  await page.keyboard.press("Enter");
  await expect(view.stepper.locator('[aria-current="step"]')).toContainText(
    s("chapters.name.ready", undefined, "en"),
  );
  await noSidewaysScroll(page);

  // "Business Brain" leads to the publish screen, by keyboard, which lists what stops it (T307).
  await page.goto(`/en/businesses/${id}/details`);
  const toPublish = page.getByRole("link", { name: en("Publish.link"), exact: true });
  await toPublish.focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(`/en/businesses/${id}/publish`);
  const gate = (name: string) => page.locator(`[data-gate="${name}"]`);
  const submit = page.getByRole("button", { name: en("Publish.action.submit", { version: "1" }) });
  await expect(
    gate("critical_facts").getByText(en("Catalog.location.phone.label"), { exact: true }),
  ).toBeVisible();
  // The receptionist's handing over is a gate of its own; the defaults hand over (T301), so it passes here.
  await expect(gate("handoff")).toHaveAttribute("data-passed", "true");
  await expect(
    gate("critical_facts").getByRole("link", { name: en("Publish.gates.critical_facts.toSetup") }),
  ).toHaveAttribute("href", setup);
  // Nothing to publish yet (no service, no hours): the document gate says so; the button cannot be pressed.
  await expect(gate("document")).toContainText(en("Publish.gates.document.no_services"));
  await expect(page.getByRole("checkbox")).toBeDisabled();
  await expect(submit).toBeDisabled();
  await noSidewaysScroll(page);

  // Only the receptionist's settings missing (handing over switched off): the other gates pass, and the handoff gate
  // links to its card, with no "complete with the setup agent", which would ask the agent for what it never asks.
  await fillCritical(page, id, false);
  await setHandoff(page, id, false);
  await page.reload();
  await expect(gate("document")).toHaveAttribute("data-passed", "true");
  await expect(gate("critical_facts")).toHaveAttribute("data-passed", "true");
  await expect(gate("handoff")).toHaveAttribute("data-passed", "false");
  await expect(
    page.getByRole("link", { name: en("Publish.gates.critical_facts.toSetup") }),
  ).toHaveCount(0);
  await expect(gate("handoff")).toContainText(en("Publish.gates.handoff.items.handoff_off"));
  await expect(
    page.getByRole("link", { name: en("Publish.gates.handoff.toSettings") }),
  ).toHaveAttribute("href", `/en/businesses/${id}/receptionist#receptionist-permissions`);
  await expect(submit).toBeDisabled();

  // Every gate passed: ticking the box lets it publish.
  await setHandoff(page, id, true);
  simulateDraft(id);
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto(`/businesses/${id}/publish`);
  await expectHebrewRtl(page);
  await page.getByRole("checkbox", { name: he("Publish.action.firstConfirm") }).check();
  await page.getByRole("button", { name: he("Publish.action.submit", { version: "1" }) }).click();
  await expect(page.getByText(he("Publish.result.done", { version: "1" }))).toBeVisible();
});
