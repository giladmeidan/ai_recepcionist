import { expect, test, type Page } from "@playwright/test";
import { emailOf, runTag } from "./support/admin-sql";
import { callApi } from "./support/api";
import { expectHebrewRtl, randomPassword, signIn, signUp } from "./support/auth";
import { en, he, msg, type Locale } from "./support/messages";
import { webDownUrl, webUrl } from "./support/ports";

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
  const panel = page.getByRole("complementary", { name: s("panel.title", undefined, locale) });
  const missingCard = panel
    .locator('[data-slot="card"]')
    .filter({ has: page.getByRole("heading", { name: s("panel.missing", undefined, locale) }) });
  return {
    chat: page.getByRole("region", { name: s("chatLabel", undefined, locale) }),
    composer: page.getByLabel(s("composerLabel", undefined, locale)),
    panel,
    percent: panel.getByText(/^\d+%$/),
    missing: (id: string) => missingCard.locator("li", { hasText: label(id, locale) }),
    echoes: page.getByRole("region", { name: s("echo.title", undefined, locale) }),
    stepper: page.getByRole("list", { name: s("stepsLabel", undefined, locale) }),
  };
}

const percentOf = async (page: Page) =>
  Number((await screen(page).percent.textContent())!.replace("%", ""));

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

  // Start. The agent asks first: whether there is a website or a price list, with why. It cannot be put off.
  await page.getByRole("button", { name: s("start.button") }).click();
  const view = screen(page);
  await expect(view.composer).toBeFocused();
  await expect(view.stepper.locator('[aria-current="step"]')).toContainText(s("steps.discovery"));
  await expect(view.chat).toContainText(he("Catalog.setup.sources.hint"));
  await expect(view.chat).toContainText(s("why", { why: he("Catalog.setup.sources.why") }));
  await expect(page.getByRole("button", { name: s("skip") })).toHaveCount(0);
  await expect(view.percent).toHaveText("0%");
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

  // Undo the city: it says so, the city is missing again and the readiness falls.
  const undoCity = echo.getByRole("button", { name: new RegExp(`^${s("echo.undo")}`) }).first();
  await undoCity.click();
  await expect(echo).toContainText(s("echo.undone"));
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
  const nextQuestion = await view.chat.locator("li").last().textContent();

  // Another browser, later: the same interview, and the next missing item.
  const other = await browser.newContext({ baseURL: webUrl });
  const second = await other.newPage();
  await second.goto(`/businesses/${id}/setup`);
  await signIn(second, emailOf("setupowner"), password);
  // Sign-in returns to the business (the layout's own path), and from there to the setup.
  await expect(second).toHaveURL(`${webUrl}/businesses/${id}`);
  await second.goto(`/businesses/${id}/setup`);
  await expect(screen(second).echoes.first()).toContainText(s("echo.undone"));
  await expect(screen(second).chat.locator("li").last()).toHaveText(nextQuestion!);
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

  // The API refusing a send (503): the message is not lost, it is back in the composer, which has the focus.
  await page.goto(`${webDownUrl}/businesses/${id}/setup`);
  const down = screen(page);
  await down.composer.fill("תספורת נשים 150");
  await down.composer.press("Enter");
  await expect(page.getByRole("alert").filter({ hasText: s("refusal.unavailable") })).toBeVisible();
  await expect(down.composer).toHaveValue("תספורת נשים 150");
  await expect(down.composer).toBeFocused();

  // The steps: next and back; a step moved in another tab is a 409 that says so and shows where it is.
  await page.goto(`/businesses/${id}/setup`);
  await page.getByRole("button", { name: s("next") }).click();
  await expect(view.stepper.locator('[aria-current="step"]')).toContainText(s("steps.sources"));
  await expect(page.getByText(s("stepText.sources"))).toBeVisible();
  await page.getByRole("button", { name: s("back") }).click();
  await expect(view.stepper.locator('[aria-current="step"]')).toContainText(s("steps.discovery"));
  await callApi(page, "POST", `/v1/businesses/${id}/onboarding/session/state`, {
    from_state: "discovery",
    to_state: "sources",
  });
  await page.getByRole("button", { name: s("next") }).click();
  await expect(page.getByRole("alert").filter({ hasText: s("problems.stale") })).toBeVisible();
  await expect(view.stepper.locator('[aria-current="step"]')).toContainText(s("steps.sources"));
});

// Fills every critical requirement through the API (decision 2's list): the publish warning then has nothing to say.
async function fillCritical(page: Page, id: string) {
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
  await callApi(page, "PUT", `${base}/preferences`, { handoff_rules: "כשלקוח מבקש אדם" });
}

test("setup in English at 375 and 1280 px by keyboard, and the publish warning", async ({
  page,
}) => {
  const id = await newOwner(page, "setupenglish", randomPassword());
  const setup = `/en/businesses/${id}/setup`;

  for (const width of [375, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    await page.goto(setup);
    await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
    await noSidewaysScroll(page);
  }

  // Keyboard only: start, answer, undo.
  await page.setViewportSize({ width: 375, height: 800 });
  const start = page.getByRole("button", { name: s("start.button", undefined, "en") });
  await start.focus();
  await page.keyboard.press("Enter");
  const view = screen(page, "en");
  await expect(view.composer).toBeFocused();
  await page.keyboard.type("תספורת נשים 120 ש״ח");
  await page.keyboard.press("Enter");
  const echo = view.echoes.first();
  await expect(echo).toContainText("תספורת נשים");
  await expect(echo.locator("q")).toHaveText("תספורת נשים 120");
  await noSidewaysScroll(page);
  const undo = echo.getByRole("button", {
    name: new RegExp(`^${s("echo.undo", undefined, "en")}`),
  });
  await undo.focus();
  await page.keyboard.press("Enter");
  await expect(echo).toContainText(s("echo.undone", undefined, "en"));

  // The steps by keyboard, to READY, which offers publish.
  for (const step of ["sources", "review", "preferences", "ready"]) {
    await page.getByRole("button", { name: s("next", undefined, "en") }).focus();
    await page.keyboard.press("Enter");
    await expect(view.stepper.locator('[aria-current="step"]')).toContainText(
      s(`steps.${step}`, undefined, "en"),
    );
  }
  await noSidewaysScroll(page);

  // "Business Brain" with critical facts missing: the button warns first, lists them, and offers setup or anyway.
  await page.goto(`/en/businesses/${id}/details`);
  const publish = page.getByRole("button", { name: en("Publish.submit"), exact: true });
  await publish.focus();
  await page.keyboard.press("Enter");
  const warning = page.getByRole("heading", { name: en("Publish.warning.title") });
  await expect(warning).toBeFocused();
  const listed = page.locator("form").filter({ has: warning });
  await expect(listed.getByText(en("Catalog.location.phone.label"), { exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: en("Publish.warning.toSetup") })).toHaveAttribute(
    "href",
    setup,
  );
  await noSidewaysScroll(page);
  await page.getByRole("button", { name: en("Publish.warning.anyway") }).click();
  // Nothing to publish yet (no service, no hours): the publish's own refusal, as before T203.
  await expect(page.getByRole("alert").filter({ hasText: en("Publish.refused") })).toBeVisible();

  // Nothing critical missing: no warning, it publishes at once.
  await fillCritical(page, id);
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto(`/businesses/${id}/details`);
  await expectHebrewRtl(page);
  await page.getByRole("button", { name: he("Publish.submit"), exact: true }).click();
  await expect(page.getByRole("heading", { name: he("Publish.warning.title") })).toHaveCount(0);
  await expect(page.getByText(he("Publish.done", { version: "1" }))).toBeVisible();
});
