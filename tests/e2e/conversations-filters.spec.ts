import { expect, test } from "@playwright/test";
import { newBusiness } from "./support/details";
import { msg, type Locale } from "./support/messages";
import { webUrl } from "./support/ports";
import { shot } from "./support/shots";

// T313 (screen review, U1): on "שיחות" the filter row ("הכול", "ממתינות לך", "שאלה ללא מענה", "חסומים") must show every tab
// whole inside the list's card, in both languages, on a phone and on a laptop. "חסומים" is the only way to reach a blocked
// contact, so a tab pushed out of the card (English at 1280 and 390 px, Hebrew at 390 px) was a defect. The row wraps (the
// kit's `wrap`); each tab must be inside the card's box and a click on the blocked one must open it.
// Pictures go to `E2E_SHOTS` (`E2E_SHOTS=tasks/evidence/T313/ux make e2e E2E_ARGS='-g מסנני'`).

test.setTimeout(120_000);

const CASES: Array<[Locale, number]> = [
  ["he", 390],
  ["en", 390],
  ["he", 1280],
  ["en", 1280],
];

test("מסנני שיחות: every filter tab is whole inside the list's card and the blocked one opens, in he and en at 390 and 1280", async ({
  page,
}) => {
  const id = await newBusiness(page, "conversationsfilters");
  for (const [locale, width] of CASES) {
    const c = (key: string) => msg(locale, `Conversations.${key}`);
    await page.setViewportSize({ width, height: 900 });
    await page.goto(`${webUrl}${locale === "en" ? "/en" : ""}/businesses/${id}/conversations`);
    const card = page.locator('[data-panel="list"]');
    const cardBox = (await card.boundingBox())!;
    const tabs = card.getByRole("navigation", { name: c("list.filtersLabel") }).getByRole("link");
    await expect(tabs, `${locale} ${width}: four filters`).toHaveCount(4);
    for (let i = 0; i < 4; i++) {
      const box = (await tabs.nth(i).boundingBox())!;
      const where = `${locale} ${width}: tab ${i} (${await tabs.nth(i).innerText()})`;
      expect(box.x, `${where} starts inside the card`).toBeGreaterThanOrEqual(cardBox.x - 0.5);
      expect(box.x + box.width, `${where} ends inside the card`).toBeLessThanOrEqual(
        cardBox.x + cardBox.width + 0.5,
      );
      await expect(tabs.nth(i), `${where} is on screen`).toBeInViewport({ ratio: 1 });
    }
    await shot(page, `conversations-${locale}-${width}-filters-after`, false);
    await card.getByRole("link", { name: c("list.blocked") }).click();
    await expect(page).toHaveURL(/[?&]filter=blocked/);
    await expect(
      card.getByRole("link", { name: c("list.blocked") }),
      `${locale} ${width}: the blocked tab is the current one`,
    ).toHaveAttribute("aria-current", "page");
  }
});
