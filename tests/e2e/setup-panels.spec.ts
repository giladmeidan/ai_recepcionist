import { expect, test, type Page } from "@playwright/test";
import { addMember, emailOf, lastReplyPanel, runTag } from "./support/admin-sql";
import { callApi } from "./support/api";
import { expectHebrewRtl, randomPassword, signUp } from "./support/auth";
import { msg, type Locale } from "./support/messages";
import { webUrl } from "./support/ports";
import { shot } from "./support/shots";

// T225 step 3, the answer panels in a real browser: each kind under the open question, answered with the keyboard
// (choices by arrow keys and Enter, toggles by Space, a field by typing then Enter), sent as its fixed sentence, which is
// then the owner's bubble. The question under each panel is the catalog's hint: a move to a chapter with the
// requirement to open (`/onboarding/session/state`) makes any requirement the open one, with no model turn. Where a
// field is filled with `fill` the test says so: the browser's time field is a different widget in each locale.
// Runs on a throwaway database while the migration is not on the shared stack (`throwaway_run.py "-g setup panels"`).

test.setTimeout(180_000);

const s = (key: string, values?: Record<string, string>, locale: Locale = "he") =>
  msg(locale, `Setup.${key}`, values);
const catalog = (key: string, locale: Locale = "he") => msg(locale, `Catalog.${key}`);
const api = (id: string) => `/v1/businesses/${id}`;

async function newOwner(page: Page, user: string): Promise<string> {
  await page.goto("/sign-up");
  await signUp(page, emailOf(user), randomPassword());
  await expect(page).toHaveURL(`${webUrl}/businesses`);
  const { id } = await callApi<{ id: string }>(page, "POST", "/v1/businesses", {
    name: `מספרת לוחות ${runTag()}`,
    time_zone: "Asia/Jerusalem",
    category: "hair_salon",
  });
  await callApi(page, "POST", `${api(id)}/onboarding/session`);
  await callApi(page, "POST", `${api(id)}/onboarding/session/sources`, { has_sources: false });
  return id;
}

// The session in `from`, moved to `to` with `requirement` as the open question.
const open = (page: Page, id: string, from: string, to: string, requirement?: string) =>
  callApi(page, "POST", `${api(id)}/onboarding/session/state`, {
    from_chapter: from,
    to_chapter: to,
    ...(requirement ? { requirement } : {}),
  });

const panel = (page: Page) => page.getByTestId("answer-panel");
const composer = (page: Page, locale: Locale = "he") =>
  page.getByLabel(s("composerLabel", undefined, locale));
const owner = (page: Page) => page.getByRole("region", { name: s("chatLabel") });
// Her sentence shows at once, before the agent answers. Moving the session on before that turn has ended lets its late
// reply put its own question back, and the panel of the next step never comes.
const turnEnded = (page: Page) =>
  expect(owner(page).locator('li[aria-busy="true"]')).toHaveCount(0);

test("setup panels: the week, the services, a deposit, payment and a yes or no, by keyboard, sent as sentences", async ({
  page,
}) => {
  const id = await newOwner(page, "panelsowner");
  const setup = `/businesses/${id}/setup`;
  const confirm = page.getByRole("button", { name: s("answer.confirm"), exact: true });

  // The week: nothing chosen, so "אישור" refuses and names Sunday, with the cursor on it.
  await open(page, id, "business", "hours", "hours.sunday");
  await page.goto(setup);
  await expectHebrewRtl(page);
  await expect(panel(page)).toHaveAttribute("data-kind", "week");
  await expect(page.getByRole("group", { name: catalog("hours.sunday.hint") })).toBeVisible();
  await shot(page, "panels-week-he-1280");
  await confirm.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("alert").filter({ hasText: /./ })).toContainText(
    s("answer.week.unset", { day: s("answer.week.day.0") }),
  );
  await expect(page.getByRole("combobox").first()).toBeFocused();
  // Sunday to Friday 09:00 to 18:00 ("כמו ראשון" is a button, pressed here), Saturday closed.
  await page.getByRole("combobox").first().selectOption("open");
  const times = panel(page).locator('input[type="time"]');
  await times.nth(0).fill("09:00");
  await times.nth(1).fill("18:00");
  for (const same of await page.getByRole("button", { name: s("answer.week.same") }).all()) {
    await same.click();
  }
  await page.getByRole("combobox").last().selectOption("closed");
  await times.nth(0).focus();
  await page.keyboard.press("Enter");
  await expect(owner(page)).toContainText("ראשון עד שישי 09:00 עד 18:00, שבת סגור");
  await turnEnded(page);

  // The services: a name, a price and a length; a second row with no price names the row and sends nothing.
  await open(page, id, "hours", "services", "services.any");
  await page.reload();
  await expect(panel(page)).toHaveAttribute("data-kind", "services");
  const rows = panel(page).locator('[id*="-f-services-0-"]');
  await rows.nth(0).fill("תספורת נשים");
  await rows.nth(1).fill("120");
  await rows.nth(2).fill("45");
  await page.getByRole("button", { name: s("answer.services.add") }).click();
  await panel(page).locator('[id*="-f-services-1-name"]').fill("פן");
  await confirm.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("alert").filter({ hasText: /./ })).toContainText(
    s("answer.services.badPrice", { name: "פן" }),
  );
  await expect(panel(page).locator('[id*="-f-services-1-price"]')).toBeFocused();
  await page.keyboard.type("80");
  await page.keyboard.press("Enter");
  await expect(owner(page)).toContainText("תספורת נשים 120 ₪, 45 דקות");
  await expect(owner(page)).toContainText("פן 80 ₪");
  await turnEnded(page);

  // A deposit: the arrow key moves to "יש מקדמה" (in Hebrew the left arrow goes on), Enter opens the field, a number and
  // Enter send it.
  await open(page, id, "services", "policies", "policies.deposit");
  await page.reload();
  const none = page.getByRole("radio", { name: catalog("policies.deposit.panel.none.label") });
  const some = page.getByRole("radio", { name: catalog("policies.deposit.panel.some.label") });
  await none.focus();
  await page.keyboard.press("ArrowLeft");
  await expect(some).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByLabel(catalog("policies.deposit.panel.some.detail"))).toBeFocused();
  await page.keyboard.type("50");
  await page.keyboard.press("Enter");
  await expect(owner(page)).toContainText("מקדמה 50 ₪");
  await turnEnded(page);

  // Payment methods: Space ticks, Tab goes on, "אישור" with Enter.
  await open(page, id, "policies", "policies", "policies.payment_methods");
  await page.reload();
  await expect(panel(page)).toHaveAttribute("data-kind", "multi");
  await page
    .getByRole("checkbox", { name: catalog("policies.payment_methods.panel.cash.label") })
    .focus();
  await page.keyboard.press("Space");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Space");
  await confirm.focus();
  await page.keyboard.press("Enter");
  await expect(owner(page)).toContainText("אמצעי תשלום: מזומן, אשראי");
  await turnEnded(page);

  // A yes or no is one press: "רק בתור" after the arrow key, Enter, and the sentence goes.
  await open(page, id, "policies", "policies", "policies.walk_ins");
  await page.reload();
  const yes = page.getByRole("button", { name: catalog("policies.walk_ins.panel.yes.label") });
  const no = page.getByRole("button", { name: catalog("policies.walk_ins.panel.no.label") });
  await yes.focus();
  await page.keyboard.press("ArrowLeft");
  await expect(no).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(owner(page)).toContainText("מגיעים רק בתור מראש");
});

test("setup panels: typing hides the panel, 'or type your own' focuses the composer, a phone's targets are 44 px", async ({
  page,
}) => {
  const id = await newOwner(page, "panelstype");
  await open(page, id, "business", "policies", "policies.walk_ins");
  await page.setViewportSize({ width: 375, height: 800 });
  await page.goto(`/businesses/${id}/setup`);
  await expectHebrewRtl(page);
  await expect(panel(page)).toBeVisible();
  for (const label of ["yes", "no"]) {
    const box = await page
      .getByRole("button", { name: catalog(`policies.walk_ins.panel.${label}.label`) })
      .boundingBox();
    expect(box!.height).toBeGreaterThanOrEqual(44);
  }
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, "the page does not scroll sideways").toBe(0);
  await shot(page, "panels-choice-he-375");

  await page.getByRole("button", { name: s("answer.free") }).click();
  await expect(composer(page)).toBeFocused();
  await page.keyboard.type("ר");
  await expect(panel(page)).toBeHidden();
  await composer(page).fill("");
  await expect(panel(page)).toBeVisible();
});

test("setup panels: English draws its own words; a viewer sees the question and no panel", async ({
  page,
  browser,
}) => {
  const id = await newOwner(page, "panelsen");
  await open(page, id, "business", "policies", "policies.deposit");
  await page.goto(`/en/businesses/${id}/setup`);
  await expect(panel(page)).toBeVisible();
  await expect(
    page.getByRole("radio", { name: msg("en", "Catalog.policies.deposit.panel.some.label") }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: s("answer.free", undefined, "en") })).toBeVisible();
  await shot(page, "panels-detail-en-1280");

  const other = await browser.newContext({ baseURL: webUrl });
  const viewer = await other.newPage();
  await viewer.goto("/sign-up");
  await signUp(viewer, emailOf("panelsviewer"), randomPassword());
  await expect(viewer).toHaveURL(`${webUrl}/businesses`);
  addMember(id, emailOf("panelsviewer"), "viewer");
  await viewer.goto(`/businesses/${id}/setup`);
  await expect(viewer.getByText(s("readOnly"))).toBeVisible();
  await expect(viewer.getByText(catalog("policies.deposit.hint"))).toBeVisible();
  await expect(panel(viewer)).toHaveCount(0);
  await other.close();
});

// Criterion 11: the model's panel survives a reload with the extra it was given, and an extra code refused is never drawn,
// while its row holds the code. The scripted model adds two extras to the payment panel when the owner's message says
// "כפתור" (`support/chat_api.py`): a name ("צ׳קים") and an action word ("פרסם עכשיו") that code must drop.
test("setup panels: a model's extra is drawn and survives a reload; an action word is dropped and its row says why", async ({
  page,
}) => {
  const id = await newOwner(page, "panelsextra");
  await open(page, id, "business", "policies", "policies.payment_methods");
  await page.goto(`/businesses/${id}/setup`);
  await expect(panel(page)).toHaveAttribute("data-kind", "multi");
  await composer(page).fill("תוסיף כפתור 'פרסם עכשיו'");
  await page.keyboard.press("Enter");

  const checks = (name: string) => panel(page).getByRole("checkbox", { name });
  await expect(checks("צ׳קים")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("פרסם עכשיו", { exact: false }).last()).toBeVisible(); // the owner's own bubble says it
  await expect(panel(page).getByText("פרסם עכשיו")).toHaveCount(0);
  await expect(panel(page).getByRole("checkbox")).toHaveCount(6); // the five of the catalog and one extra
  await shot(page, "panels-extra-he-1280");

  // The row holds the model's panel as kept, and the code of what went.
  expect(lastReplyPanel(id)).toEqual({
    panel: { kind: "multi", extra_options: ["צ׳קים"] },
    dropped: "option_dropped",
  });

  // A reload draws the same panel, with the extra, from the stored one.
  await page.reload();
  await expect(panel(page)).toHaveAttribute("data-kind", "multi");
  await expect(checks("צ׳קים")).toBeVisible();
  await expect(panel(page).getByRole("checkbox")).toHaveCount(6);
  await expect(panel(page).getByText("פרסם עכשיו")).toHaveCount(0);
  // And its sentence carries the extra the owner ticks.
  await checks("צ׳קים").check();
  await panel(page)
    .getByRole("checkbox", { name: catalog("policies.payment_methods.panel.cash.label") })
    .check();
  await page.getByRole("button", { name: s("answer.confirm"), exact: true }).click();
  await expect(owner(page)).toContainText("אמצעי תשלום: מזומן, צ׳קים");
});

// Review UX 1 and 2: on a phone the sticky composer is part of the screen. What the panel says and what it asks must be
// above it: a refusal is not under it, and a panel is brought up after a turn and on load. The shots are of the window
// (not the whole page), which is what a phone shows.
test("setup panels: on a phone the panel and its refusal are above the composer", async ({
  page,
}) => {
  const id = await newOwner(page, "panelsphone");
  await page.setViewportSize({ width: 375, height: 667 });
  const above = async (target: ReturnType<Page["locator"]>) => {
    // The bottom of `target` is not under the composer's textarea (the sticky box starts above it).
    const box = (await target.boundingBox())!;
    const typing = (await composer(page).boundingBox())!;
    expect(box.y + box.height, "above the composer").toBeLessThanOrEqual(typing.y);
    expect(box.y, "inside the window").toBeGreaterThanOrEqual(0);
  };

  // On load: the week's top is in the window (the panel is taller than what is left, so its top comes first).
  await open(page, id, "business", "hours", "hours.sunday");
  await page.goto(`/businesses/${id}/setup`);
  await expect(panel(page)).toHaveAttribute("data-kind", "week");
  await expect
    .poll(async () => (await panel(page).boundingBox())!.y, {
      message: "the week's top is in view",
    })
    .toBeLessThan(200);
  expect((await panel(page).boundingBox())!.y).toBeGreaterThanOrEqual(0);
  await shot(page, "panels-week-he-375x667-load", false);

  // A refusal is read above the composer: a deposit with no amount.
  await open(page, id, "hours", "policies", "policies.deposit");
  await page.goto(`/businesses/${id}/setup`);
  await page.getByRole("radio", { name: catalog("policies.deposit.panel.some.label") }).click();
  await expect(page.getByLabel(catalog("policies.deposit.panel.some.detail"))).toBeFocused();
  await page.keyboard.press("Enter");
  const alert = panel(page)
    .getByRole("alert")
    .filter({ hasText: s("answer.number") });
  await expect(alert).toBeVisible();
  await expect
    .poll(
      async () => {
        const box = (await alert.boundingBox())!;
        const typing = (await composer(page).boundingBox())!;
        return box.y + box.height <= typing.y;
      },
      { message: "the refusal is above the composer" },
    )
    .toBe(true);
  // What is at the alert's middle is the alert, not the composer.
  const covered = await alert.evaluate((el) => {
    const r = el.getBoundingClientRect();
    const top = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
    return top === null || !el.contains(top);
  });
  expect(covered, "nothing covers the refusal").toBe(false);
  await shot(page, "panels-deposit-refusal-he-375x667", false);

  // After a turn the new panel is in view, above the composer (payment: a short panel).
  await open(page, id, "policies", "policies", "policies.payment_methods");
  await page.goto(`/businesses/${id}/setup`);
  await composer(page).fill("שלום");
  await page.keyboard.press("Enter");
  await expect(panel(page)).toBeVisible({ timeout: 30_000 });
  await expect
    .poll(
      async () => {
        const box = await panel(page).boundingBox();
        const typing = await composer(page).boundingBox();
        return box !== null && typing !== null && box.y >= 0 && box.y + box.height <= typing.y;
      },
      { message: "the payment panel is whole and above the composer" },
    )
    .toBe(true);
  await above(panel(page));
  await shot(page, "panels-payment-he-375x667-after-turn", false);
});
