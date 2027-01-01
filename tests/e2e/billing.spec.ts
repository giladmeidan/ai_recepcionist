import { expect, test, type Page } from "@playwright/test";
import { addMember, closeFirstPeriod, emailOf, startTrial } from "./support/admin-sql";
import { callApi } from "./support/api";
import { randomPassword, signIn, signUp } from "./support/auth";
import { newBusiness } from "./support/details";
import { msg, type Locale } from "./support/messages";
import { webUrl } from "./support/ports";
import { shot } from "./support/shots";

// T452, "חיוב" in a real browser: the subscription (a trial on the placeholder plan, written as `make demo` writes
// it) and the buyer's details for a tax invoice. The owner opens it from the sidebar in Hebrew (RTL), a tax number
// that is not 8 or 9 digits is refused at its field with everything typed kept, a valid one is saved and survives a
// reload, the English page says the same, and an operator reads the plan and sees a line instead of a form.
// Pictures go to `E2E_SHOTS` (`E2E_SHOTS=tasks/evidence/T452 make e2e E2E_ARGS='-g חיוב'`).

test.setTimeout(180_000);

const b = (key: string, locale: Locale = "he") => msg(locale, `Billing.${key}`);
const page_ = (id: string, locale: Locale = "he") =>
  `${locale === "en" ? "/en" : ""}/businesses/${id}/billing`;
const field = (page: Page, name: string, locale: Locale = "he") =>
  page.getByLabel(b(`account.fields.${name}`, locale), { exact: true });

// What the banner at the top gets wrong, if anything: each of its texts against its column (a child of the banner's
// grid, without the column's padding), against every other text, and the columns against the banner, which cuts off
// what spills out of it. An amount must also stay on one line.
async function bannerTextProblems(page: Page): Promise<string[]> {
  return page.locator("[data-subscription]").evaluate((banner) => {
    const inner = (element: Element) => {
      const box = element.getBoundingClientRect();
      const style = getComputedStyle(element);
      return {
        left: box.left + parseFloat(style.paddingLeft),
        right: box.right - parseFloat(style.paddingRight),
      };
    };
    const within = (rect: DOMRect, box: { left: number; right: number }) =>
      rect.left >= box.left - 0.5 && rect.right <= box.right + 0.5;
    const problems: string[] = [];
    const seen: { text: string; rect: DOMRect }[] = [];
    for (const column of Array.from(banner.firstElementChild!.children)) {
      if (!within(column.getBoundingClientRect(), inner(banner)))
        problems.push(`a column is wider than the banner: "${column.textContent}"`);
      const walker = document.createTreeWalker(column, NodeFilter.SHOW_TEXT);
      for (let node = walker.nextNode(); node !== null; node = walker.nextNode()) {
        const text = node.textContent!.trim();
        if (text === "") continue;
        const range = document.createRange();
        range.selectNodeContents(node);
        for (const rect of Array.from(range.getClientRects())) {
          if (!within(rect, inner(column))) problems.push(`"${text}" is wider than its column`);
          for (const other of seen) {
            // A few pixels of two lines' boxes may touch; texts lying over each other share more.
            const across =
              Math.min(rect.right, other.rect.right) - Math.max(rect.left, other.rect.left);
            const down =
              Math.min(rect.bottom, other.rect.bottom) - Math.max(rect.top, other.rect.top);
            if (across > 1 && down > 3) problems.push(`"${text}" lies over "${other.text}"`);
          }
          seen.push({ text, rect });
        }
      }
    }
    for (const amount of Array.from(banner.querySelectorAll("bdi"))) {
      // One line: a box for each run of the direction, all at the same height. The boxes are the text's (a range),
      // because the price's own element is a block in its row and has one box however it breaks.
      const range = document.createRange();
      range.selectNodeContents(amount);
      const tops = Array.from(range.getClientRects(), (rect) => Math.round(rect.top));
      if (new Set(tops).size > 1)
        problems.push(`the amount "${amount.textContent}" is broken over two lines`);
    }
    return problems;
  });
}

async function noSidewaysScroll(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, "the page does not scroll sideways").toBe(0);
}

test("חיוב: the trial, a refused tax number, a saved one that survives a reload, and English", async ({
  page,
}) => {
  const id = await newBusiness(page, "billing");
  await page.goto(`/businesses/${id}`);

  // A business with no subscription says so, and the details form is there.
  const entry = page
    .getByRole("navigation")
    .getByRole("link", { name: msg("he", "Sidebar.billing"), exact: true });
  await entry.click();
  await page.waitForURL(`${webUrl}${page_(id)}`);
  await expect(entry).toHaveAttribute("aria-current", "page");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(b("title"));
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  await expect(page.locator('[data-subscription="none"]')).toContainText(b("subscription.none"));

  // The trial, as `make demo` leaves it: its state, its period, its last day, the invented prices said so.
  startTrial(id);
  await page.reload();
  const subscription = page.locator('[data-subscription="trialing"]');
  await expect(subscription).toContainText(b("subscription.status.trialing"));
  await expect(subscription.locator("[data-period]")).not.toBeEmpty();
  await expect(subscription.locator("[data-trial-last-day]")).not.toBeEmpty();
  await expect(subscription).toContainText(b("banner.planName.monthly"));
  await expect(page.locator("[data-placeholder-prices]")).toContainText(b("placeholder.title"));
  // T453: this period's usage, a line for each metric of the catalog; a new trial has used nothing yet, and the
  // booking add-on is not on the plan, so its line says so. (The rows themselves are counted in the integration tests.)
  const usage = page.locator("[data-usage]");
  await expect(usage).toContainText(b("usage.title"));
  await expect(usage.locator("[data-metric]")).toHaveCount(3);
  await expect(usage.locator("[data-metric] [data-used='0']")).toHaveCount(3);
  await expect(usage).toContainText(b("usage.notIncluded"));
  // T455: the owner's preview of the period so far (not a bill), and no closed statement yet.
  await expect(page.locator('[data-preview="shown"]')).toBeVisible();
  await expect(page.locator("[data-not-a-bill]")).not.toBeEmpty();
  await expect(page.locator("[data-statements-empty]")).toContainText(b("money.statements.empty"));
  await expect(page.locator("[data-card-none]")).toContainText(b("money.card.none"));
  await shot(page, "billing-trial-he-1280");

  // A tax number of the wrong length: refused at its field, and everything that was typed is still there.
  await field(page, "legal_name").fill("דנה בע״מ");
  await field(page, "tax_number").fill("12345");
  await field(page, "address").fill("הרצל 1, תל אביב");
  await field(page, "billing_email").fill("billing@example.com");
  await page.getByRole("button", { name: b("account.save"), exact: true }).click();
  await expect(page.getByText(b("account.problems.tax_number"))).toBeVisible();
  await expect(field(page, "tax_number")).toHaveAttribute("aria-invalid", "true");
  await expect(field(page, "legal_name")).toHaveValue("דנה בע״מ");
  await expect(field(page, "tax_number")).toHaveValue("12345");
  await expect(field(page, "address")).toHaveValue("הרצל 1, תל אביב");
  await expect(field(page, "billing_email")).toHaveValue("billing@example.com");
  await expect(page.getByText(b("account.saved"), { exact: true })).toHaveCount(0);

  // A valid one, typed with dashes: saved, shown as stored, and still there after a reload.
  await field(page, "tax_number").fill("123-456-789");
  await page.getByRole("button", { name: b("account.save"), exact: true }).click();
  await expect(page.getByText(b("account.saved"), { exact: true })).toBeVisible();
  await expect(field(page, "tax_number")).toHaveValue("123456789");
  // Editing a field again takes the notice away.
  await field(page, "address").fill("הרצל 2, תל אביב");
  await expect(page.getByText(b("account.saved"), { exact: true })).toHaveCount(0);
  await field(page, "address").fill("הרצל 1, תל אביב");
  await page.getByRole("button", { name: b("account.save"), exact: true }).click();
  await expect(page.getByText(b("account.saved"), { exact: true })).toBeVisible();
  await page.reload();
  await expect(field(page, "legal_name")).toHaveValue("דנה בע״מ");
  await expect(field(page, "tax_number")).toHaveValue("123456789");
  await expect(field(page, "address")).toHaveValue("הרצל 1, תל אביב");
  await expect(field(page, "billing_email")).toHaveValue("billing@example.com");
  await noSidewaysScroll(page);
  await page.setViewportSize({ width: 390, height: 900 });
  await noSidewaysScroll(page);
  await shot(page, "billing-saved-he-390");
  await page.setViewportSize({ width: 1280, height: 900 });

  // English: LTR, the same plan, the same stored details.
  await page.goto(page_(id, "en"));
  await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(b("title", "en"));
  await expect(page.locator('[data-subscription="trialing"]')).toContainText(
    b("subscription.status.trialing", "en"),
  );
  await expect(field(page, "tax_number", "en")).toHaveValue("123456789");
  // T459: the details are stored, so the card reads first and the form opens under "Edit details".
  await expect(page.locator("[data-account-summary]")).toContainText("123456789");
  await page.getByText(b("account.edit", "en"), { exact: true }).click();
  await expect(page.getByText(b("account.taxNumberHint", "en"))).toBeVisible();
  await shot(page, "billing-en-1280");

  // T455: a closed period (its statement and line, written as the close writes them) is listed, in both languages,
  // with the gross amount; the empty line is gone.
  closeFirstPeriod(id);
  await page.reload();
  await expect(page.locator("[data-statements-empty]")).toHaveCount(0);
  const statement = page.locator("[data-statement='0']");
  await expect(statement).toBeVisible();
  // T459: a statement's lines and totals are folded under "Details".
  await statement.getByText(b("money.statements.details", "en"), { exact: true }).click();
  await expect(statement.locator("[data-gross='11700']")).toBeVisible();
  await expect(statement.locator("[data-line='base']")).toHaveCount(1);
  await shot(page, "billing-statement-en-1280");
  await page.goto(page_(id));
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  await page
    .locator("[data-statement='0']")
    .getByText(b("money.statements.details"), { exact: true })
    .click();
  await expect(page.locator("[data-statement='0'] [data-gross='11700']")).toBeVisible();
  await noSidewaysScroll(page);
  await shot(page, "billing-statement-he-1280");
});

// T361: the figures of the banner have room at a laptop's widths, with the sidebar beside them: a monthly price, and
// a yearly one in four digits (₪1,990.00), in both languages.
test("חיוב: the banner's texts fit their columns at 1024, 1280 and 1440", async ({ page }) => {
  const monthly = await newBusiness(page, "billingfit");
  startTrial(monthly);
  const { id: yearly } = await callApi<{ id: string }>(page, "POST", "/v1/businesses", {
    name: "מספרה שנתית",
    time_zone: "Asia/Jerusalem",
    category: "hair_salon",
  });
  startTrial(yearly, "yearly");

  const problems: string[] = [];
  for (const [cycle, id] of [
    ["monthly", monthly],
    ["yearly", yearly],
  ] as const) {
    for (const locale of ["he", "en"] as const) {
      await page.goto(page_(id, locale));
      const banner = page.locator('[data-subscription="trialing"]');
      // All four columns are there: the plan, the price, the trial's last day and the estimate.
      await expect(banner).toContainText(b("banner.planName." + cycle, locale));
      await expect(banner).toContainText(b("banner.estimate", locale));
      if (cycle === "yearly")
        await expect(banner.locator("[data-items]")).toContainText("1,990.00");
      for (const width of [1024, 1280, 1440, 390]) {
        await page.setViewportSize({ width, height: 900 });
        await noSidewaysScroll(page);
        if (width === 390) continue;
        for (const problem of await bannerTextProblems(page))
          problems.push(`${cycle} ${locale} ${width}: ${problem}`);
      }
    }
  }
  expect(problems).toEqual([]);
});

test("חיוב: an operator reads the plan and has no form", async ({ page, browser }) => {
  const id = await newBusiness(page, "billingowner");
  startTrial(id);

  const other = await browser.newContext({ baseURL: webUrl });
  const operator = await other.newPage();
  await operator.goto("/sign-up");
  await signUp(operator, emailOf("billingop"));
  await expect(operator).toHaveURL(`${webUrl}/businesses`);
  addMember(id, emailOf("billingop"), "operator");

  await operator.goto(page_(id));
  await expect(operator.locator('[data-subscription="trialing"]')).toContainText(
    b("subscription.status.trialing"),
  );
  await expect(operator.locator("[data-account-hidden]")).toHaveText(b("account.ownersOnly"));
  // T455: money is the owner's and an administrator's: an operator sees neither the preview nor the statements.
  await expect(operator.locator("[data-preview], [data-statements]")).toHaveCount(0);
  await expect(operator.locator("main form")).toHaveCount(0);
  await expect(operator.locator("main").getByRole("button")).toHaveCount(0);
  await other.close();
});

// The texts and controls of a statement that reach outside their card.
const outsideItsCard = (page: Page) =>
  page.locator("[data-statements]").evaluate((card) => {
    const box = card.getBoundingClientRect();
    return Array.from(card.querySelectorAll("[data-statement] *"))
      .filter((element) => {
        const rect = element.getBoundingClientRect();
        return rect.width > 0 && (rect.left < box.left - 0.5 || rect.right > box.right + 0.5);
      })
      .map((element) => element.textContent);
  });

// T460: the owner adds a card with no script, on the demo's marked test page: a card that is declined, then a working
// one in its place, which the worker's next billing tick charges.
test("חיוב: the owner adds a declined card, replaces it, and the new one pays", async ({
  page,
}) => {
  const password = randomPassword();
  const id = await newBusiness(page, "billingcard", password);
  startTrial(id);
  await callApi(page, "PUT", `/v1/businesses/${id}/billing/account`, {
    legal_name: "דנה בע״מ",
    tax_number: "123456789",
    address: "הרצל 1, תל אביב",
    billing_email: "billing@example.com",
  });
  closeFirstPeriod(id);
  await page.goto(page_(id));
  const tile = page.locator("[data-card]");
  await expect(tile.locator("[data-card-none]")).toBeVisible();

  // The consent step, by keyboard: without the tick the browser keeps the form here; Space ticks, Enter goes on.
  await tile.getByRole("link", { name: b("money.card.add") }).click();
  await page.waitForURL(`${webUrl}${page_(id)}/card`);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(b("cardSetup.addTitle"));
  await expect(page.locator("[data-point='charge']")).toHaveText(b("cardSetup.charge"));
  const consent = page.getByRole("checkbox", { name: b("cardSetup.consent") });
  const proceed = page.getByRole("button", { name: b("cardSetup.continue") });
  await proceed.click();
  await expect(consent).not.toBeChecked();
  await expect(page).toHaveURL(`${webUrl}${page_(id)}/card`);
  await noSidewaysScroll(page);
  await shot(page, "card-consent-he-1280");
  await consent.focus();
  await page.keyboard.press("Space");
  await expect(consent).toBeChecked();
  await page.keyboard.press("Tab");
  await expect(proceed).toBeFocused();
  await page.keyboard.press("Enter");

  // The test page says what it is and has nothing to type a card into.
  await page.waitForURL(`${webUrl}${page_(id)}/test-card`);
  await expect(page.locator("[data-test-card-warning]")).toContainText(b("testCard.warningTitle"));
  await expect(page.locator("main input:not([type=hidden])")).toHaveCount(0);
  await page.setViewportSize({ width: 390, height: 900 });
  await noSidewaysScroll(page);
  await shot(page, "card-test-page-he-390");
  await page.getByRole("button", { name: b("testCard.decline") }).click();

  // Saved: its last four and expiry, and no attempt left in the browser. The notice has the focus, so that it is
  // read: it is on the page as it loads.
  await expect(page.locator('[data-card-notice="saved"]')).toBeVisible({ timeout: 30_000 });
  await expect(page.locator('[data-card-notice="saved"]')).toBeFocused();
  await expect(tile.locator('[data-card-last-four="0002"]')).toContainText("/");
  await noSidewaysScroll(page);
  await shot(page, "card-saved-he-390");
  await page.setViewportSize({ width: 1280, height: 900 });
  expect((await page.context().cookies()).map((c) => c.name)).not.toContain("billing-card-setup");

  // The worker charges it, and it is declined: the page says so and offers to replace the card.
  await page.goto(page_(id));
  const statement = page.locator("[data-statement='0'] [data-payment]");
  await expect(async () => {
    await page.reload();
    await expect(statement).toHaveAttribute("data-payment", "retrying", { timeout: 1000 });
  }).toPass({ timeout: 60_000 });
  const alert = page.locator('[data-payment-alert="retrying"]');
  await shot(page, "card-declined-he-1280");
  await page.setViewportSize({ width: 390, height: 900 });
  await noSidewaysScroll(page);
  expect(await outsideItsCard(page)).toEqual([]);
  await shot(page, "card-declined-he-390");
  await page.setViewportSize({ width: 1280, height: 900 });
  await alert.getByRole("link", { name: b("money.card.replace") }).click();

  // Replacing, in English: cancel on the test page leaves the card as it was.
  await page.waitForURL(`${webUrl}${page_(id)}/card`);
  await page.goto(`${page_(id, "en")}/card`);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    b("cardSetup.replaceTitle", "en"),
  );
  const agree = async (locale: Locale) => {
    await page.getByRole("checkbox", { name: b("cardSetup.consent", locale) }).check();
    await page.getByRole("button", { name: b("cardSetup.continue", locale) }).click();
    await page.waitForURL(`${webUrl}${page_(id, locale)}/test-card`);
  };
  await agree("en");
  await shot(page, "card-test-page-en-1280");
  await page.getByRole("button", { name: b("testCard.cancel", "en") }).click();
  await expect(page.locator('[data-card-notice="cancelled"]')).toBeVisible();
  await expect(tile.locator('[data-card-last-four="0002"]')).toBeVisible();

  // Signed out on the way back: sign-in leads to the return address again, which finishes. Nothing was chosen on the
  // test page, so the provider knows of no card and the one on file stays.
  await page.goto(`${page_(id)}/card`);
  await agree("he");
  const held = await page.context().cookies();
  await page.context().clearCookies();
  await page.context().addCookies(held.filter((cookie) => cookie.name === "billing-card-setup"));
  await page.goto("/auth/billing-card");
  await page.waitForURL(/\/sign-in\?next=%2Fauth%2Fbilling-card$/);
  await signIn(page, emailOf("billingcard"), password);
  await expect(page.locator('[data-card-notice="failed"]')).toBeVisible({ timeout: 30_000 });
  await expect(tile.locator('[data-card-last-four="0002"]')).toBeVisible();

  // A working card: saved, and the next tick pays the statement.
  await page.goto(`${page_(id)}/card`);
  await agree("he");
  await page.getByRole("button", { name: b("testCard.approve") }).click();
  await expect(page.locator('[data-card-notice="saved"]')).toBeVisible({ timeout: 30_000 });
  await expect(tile.locator('[data-card-last-four="4242"]')).toBeVisible();
  // The page draws itself again until the payment settles: no reload.
  await expect(statement).toHaveAttribute("data-payment", "paid", { timeout: 60_000 });
  await expect(page.locator("[data-payment-alert]")).toHaveCount(0);
  await shot(page, "card-paid-he-1280");
});
